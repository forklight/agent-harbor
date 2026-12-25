"""Harbor Control Center. Runs as the desktop user, without a web listener."""
import fcntl
from functools import lru_cache
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

from accounts import AccountError, Accounts, private_file, write_private
from browser_profiles import Browsers, DEFAULT, SOURCES
import manage
import networks
from toolchain import Toolchain, TOOLS

sys.path.insert(0, '/opt/agent-harbor/notifications')
try:
    import controls
except ImportError:
    controls = None


PAGES = {'overview': 'Overview', 'applications': 'Applications', 'gpt': 'Credentials',
         'networks': 'Networks', 'system': 'System'}
CONFIRMATIONS = {
    'install-codex': 'Verify and link the pinned Codex CLI for this desktop and installed Claude layer? No login is performed.',
    'install-languages': 'Install the pinned Python, Node.js and uv tools through the current workspace proxy?',
    'install-chrome': 'Install the pinned Chrome app in this workspace?',
    'install-claude': 'Install the pinned Claude app and its keyring components?',
    'setup-keyring': 'Install keyring components inside Claude? Quit Claude first.',
    'update-claude': 'Save your work first. Harbor will quit Claude, back it up and apply the checked update.',
    'update-claude-code': 'Run the official updater using the configured Claude Code release channel?',
}


def app_status():
    if controls:
        try:
            return controls.status()
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            pass
    return None


def workspace_number():
    result = subprocess.run(['i3-msg', '-t', 'get_workspaces'], capture_output=True, check=True, timeout=2)
    return next((item['num'] for item in json.loads(result.stdout) if item['focused']), None)


def focus(target):
    command = {'Harbor': 'workspace "0: Harbor"', 'Chrome': '[class="^Google-chrome$"] focus',
               'Claude': '[class="^com[.]anthropic[.]Claude$"] focus', 'ChatGPT': '[class="^Chatgpt$"] focus'}
    result = subprocess.run(['i3-msg', command[target]], capture_output=True, timeout=3)
    return result.returncode == 0 and all(item['success'] for item in json.loads(result.stdout))


def styled(widget, *names):
    for name in names:
        widget.get_style_context().add_class(name)
    return widget


def label(text, style='body'):
    return styled(Gtk.Label(label=text, xalign=0, valign=Gtk.Align.CENTER), style)


def button(text, callback, style='plain'):
    widget = styled(Gtk.Button(label=text, valign=Gtk.Align.CENTER), style)
    widget.connect('clicked', lambda source: callback())
    return widget


@lru_cache(maxsize=48)
def svg(width, height, shapes, scale):
    loader = GdkPixbuf.PixbufLoader.new_with_type('svg')
    loader.write((f'<svg xmlns="http://www.w3.org/2000/svg" width="{round(width * scale)}" '
                  f'height="{round(height * scale)}" viewBox="0 0 {width} {height}">{shapes}</svg>').encode())
    loader.close()
    return loader.get_pixbuf()


def image(width, height, shapes):
    return Gtk.Image.new_from_pixbuf(svg(width, height, shapes, SCALE))


ICONS = {
    'keyboard': 'M2 4h20v16H2z M6 8h.1M10 8h.1M14 8h.1M18 8h.1M6 12h.1M10 12h.1M14 12h.1M18 12h.1M8 16h8',
    'key': 'M9 12a7 7 0 1 1 4 4l-2 2H8v3H3v-4z M16 8h.2',
    'shield': 'M12 2l8 4v6q0 6-8 10-8-4-8-10V6z M9 12l2 2 4-4',
    'pin': 'M7 2h10v3l-2 1v5l4 4v1H5v-1l4-4V6L7 5z M12 16v6',
    'window': 'M2 4h20v16H2z M2 9h20M5 6.5h.2M8 6.5h.2',
    'info': 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 7h.1M12 11v6',
    'copy': 'M8 8h13v13H8z M4 16H3V3h13v1',
    'network': 'M9 2h6v6H9zM12 8v4M5 16v-4h14v4M2 16h6v6H2zM16 16h6v6h-6z',
    'arrow': 'M5 19L19 5M6 5h13v13', 'plus': 'M5 12h14M12 5v14',
    'pause': 'M6 3h4v18H6zM14 3h4v18h-4z', 'stop': 'M4 4h16v16H4z',
    'lock': 'M3 11h18v10H3zM7 11V8a5 5 0 0 1 10 0v3M12 15v2',
}


def icon(name, size=16, color='#596574'):
    path = (f'<path stroke="{color}" fill="none" stroke-width="1.8" stroke-linecap="round" '
            f'stroke-linejoin="round" d="{ICONS[name]}"/>')
    return Gtk.Image.new_from_pixbuf(svg(24, 24, path, SCALE * size / 24))


def routing_art(active, height, claude=False):
    width = 204 if claude else 160
    source = 20 if claude else 12
    target = width - 12
    center = height // 2 if claude else round(height * 0.61)
    shapes = []
    for index, connected in enumerate(active):
        destination = 60 + index * 92 if claude else 52 + index * 103
        color = '#f66925' if connected else '#48535b'
        if connected or claude:
            shapes.append(f'<path d="M{source} {center} C{source+110} {center} {target-95} {destination} {target} {destination}" stroke="{color}" fill="none" stroke-width="3"/>')
        if claude:
            shapes.append(f'<circle cx="{target}" cy="{destination}" r="6.5" fill="{color if connected else "#88939b"}"/>')
        else:
            shapes.append(socket_dot(target, destination, connected))
    shapes.append(socket_dot(source, center, any(active), 15 if claude else 11))
    return image(width, height, ''.join(shapes))


def socket_dot(left, top, active, radius=11):
    return (f'<circle cx="{left}" cy="{top}" r="{radius}" fill="#20252a" stroke="#c8cdd1" stroke-width="2"/>'
            f'<circle cx="{left}" cy="{top}" r="{radius-5}" fill="{"#f66925" if active else "#747f88"}"/>')


def box(*children, vertical=False, gap=10, style='row'):
    direction = Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL
    result = styled(Gtk.Box(orientation=direction, spacing=round(gap * SCALE)), style)
    for child in children:
        if child is None:
            result.pack_start(Gtk.Box(), True, True, 0)
        else:
            result.pack_start(child, False, False, 0)
    return result


class Panel:
    def __init__(self, accounts):
        self.accounts = accounts
        self.browsers = Browsers(accounts.home)
        self.tools = Toolchain(accounts.home)
        self.native = os.environ.get('HARBOR_NATIVE_APPS') == 'arm64'
        self.networks = networks.Networks(accounts.root)
        self.probing = False
        self.probe_message = 'Not tested · checks api.ipify.org only on request'
        self.mode = networks.MODES.get(os.environ.get('HARBOR_EGRESS_MODE'), 'Deployment managed')
        self.last_workspace = accounts.root / 'workspace'
        self.last_number = None
        self.state = None
        self.dialog = None
        self.page = 'overview'
        self.setup = False
        self.menu = None
        self.window = Gtk.Window(title='Agent Harbor')
        self.window.set_focus_on_map(False)
        self.window.set_default_size(round(1360 * SCALE), round(818 * SCALE))
        self.window.connect('delete-event', self.leave)
        self.window.connect('destroy', lambda *_: Gtk.main_quit())
        self.scroll = Gtk.ScrolledWindow()
        self.window.add(self.scroll)
        self.body = Gtk.Fixed()
        self.body.set_halign(Gtk.Align.CENTER)
        self.body.set_valign(Gtk.Align.START)
        self.body.set_size_request(round(1360 * SCALE), round(818 * SCALE))
        self.scroll.add(self.body)
        self.refresh()
        self.window.show_all()
        self.window.connect('focus-in-event', self.on_focus)
        GLib.timeout_add_seconds(5, self.tick)

    def restore(self):
        try:
            with private_file(self.last_workspace) as saved:
                number = int(saved.read(4))
        except (OSError, ValueError, AccountError):
            number = 0
        if number == 0:
            focus('Harbor')
        elif 1 <= number <= 10:
            subprocess.run(['i3-msg', 'workspace number ' + str(number)], capture_output=True, timeout=3)
        return False

    def tick(self):
        try:
            number = workspace_number()
            if number is not None and 0 <= number <= 10 and number != self.last_number:
                write_private(self.last_workspace, str(number))
                self.last_number = number
            if number == 0:
                self.refresh()
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            pass
        return True

    def leave(self, *_):
        subprocess.run(['i3-msg', 'workspace back_and_forth'], capture_output=True, timeout=3)
        return True

    def on_focus(self, *_):
        self.refresh()
        return False

    def go(self, app):
        if focus(app):
            return
        if app == 'Claude':
            self.run('claude', 'open')
        elif app == 'ChatGPT':
            self.run('gpt', 'launch')
        else:
            manage.detached([str(self.accounts.home / '.local/bin/sandbox-browser')])

    def prompt(self, title, content, accept, destructive=False):
        dialog = Gtk.Dialog(title=title, transient_for=self.window, modal=True, resizable=False)
        self.dialog = dialog
        dialog.get_content_area().add(styled(content, 'form'))
        dialog.add_button('Cancel' if accept else 'Close', Gtk.ResponseType.CANCEL)
        if accept:
            styled(dialog.add_button(accept, Gtk.ResponseType.OK), 'danger' if destructive else 'primary')
        dialog.show_all()
        try:
            return dialog.run() == Gtk.ResponseType.OK
        finally:
            dialog.get_content_area().remove(content)
            dialog.destroy()
            self.dialog = None

    def run(self, *args, material=None, provider='gpt'):
        try:
            if material is not None:
                store = self.accounts if provider == 'gpt' else Accounts(self.accounts.home, provider)
                store.change(*args, material)
            else:
                manage.action(self.accounts, list(args))
        except AccountError as error:
            self.prompt('Action unavailable', label(str(error)), None)
            return False
        except (ValueError, OSError, KeyError, TypeError, RecursionError):
            self.prompt('Action unavailable', label('Check the credential format and private file permissions.'), None)
            return False
        self.refresh()
        return True

    def edit(self, entry=None, provider='gpt'):
        alias = Gtk.Entry(placeholder_text='Alias · lowercase, e.g. studio', max_length=31)
        kind = Gtk.ComboBoxText()
        kind.append('api-key', 'OpenAI API key' if provider == 'gpt' else 'Anthropic API key')
        if provider == 'gpt':
            kind.append('codex-oauth', 'Codex OAuth JSON')
        kind.set_active_id(entry['kind'] if entry else 'api-key')
        if entry:
            alias.set_text(entry['alias'])
            alias.set_editable(False)
        secret = Gtk.Entry(visibility=False, placeholder_text='API key or single-line JSON' if provider == 'gpt' else 'API key')
        secret.set_input_purpose(Gtk.InputPurpose.PASSWORD)
        content = box(alias, kind, secret, label('Stored unencrypted in a private workspace file.', 'muted'),
                      label('Pool only keys with equivalent data access.', 'muted'), vertical=True)
        try:
            if self.prompt('Replace credential' if entry else 'Add credential', content, 'Replace' if entry else 'Add', bool(entry)):
                self.run('replace' if entry else 'add', alias.get_text().strip(), kind.get_active_id(),
                         material=secret.get_text().strip(), provider=provider)
        finally:
            secret.set_text('')

    def remove(self, name, provider='gpt'):
        if self.prompt('Remove credential', label(f'Remove {name} locally? This cannot be undone and does not revoke the key.'), 'Remove', True):
            self.run(provider, 'remove', name)

    def put(self, widget, left, top, width=-1, height=-1):
        if width > 0 or height > 0:
            widget.set_size_request(round(width * SCALE) if width > 0 else -1,
                                    round(height * SCALE) if height > 0 else -1)
        self.body.put(widget, round(left * SCALE), round(top * SCALE))
        return widget

    def surface(self, style, left, top, width, height):
        return self.put(styled(Gtk.Box(), style), left, top, width, height)

    def text(self, value, left, top, style='body', width=-1, height=24):
        widget = label(value, style)
        if width > 0:
            widget.set_ellipsize(Pango.EllipsizeMode.END)
            widget.set_tooltip_text(value)
        return self.put(widget, left, top, width, height)

    def control(self, caption, callback, left, top, width, style='outline', glyph=None, height=40):
        widget = button(caption, callback, style)
        if glyph:
            color = '#ffffff' if style in ('primary', 'secondary') else '#28313a'
            widget.set_image(icon(glyph, color=color))
            widget.set_always_show_image(True)
        return self.put(widget, left, top, width, height)

    def navigate(self, page, setup=False):
        self.page = page
        self.setup = setup
        self.state = None
        self.scroll.get_vadjustment().set_value(0)
        self.refresh()

    def shortcuts(self):
        self.prompt('Shortcuts', box(label('Control + Return, then press:'), label('A     Harbor'),
                    label('1     Browser'), label('2     Claude'), label('3     ChatGPT'),
                    label('D     Applications'), vertical=True), None)

    def header(self):
        self.surface('nav', 0, 0, 1360, 76)
        logo = ('<path d="M5 2h7v30H5zM27 2h7v30h-7z" fill="#161b20"/>'
                '<path d="M12 16h15" stroke="#f46a27" stroke-width="5"/>'
                '<path d="M2 37q4-4 9 0t9 0t9 0t8 0" stroke="#ff6829" stroke-width="3" fill="none"/>')
        self.put(image(40, 42, logo), 59, 18)
        self.text('Agent Harbor', 114, 18, 'brand', height=40)
        self.surface('line', 300, 26, 1, 24)
        selected = 'gpt' if self.page in ('claude', 'keys') else self.page
        if self.page in ('profiles', 'tools'):
            selected = 'applications'
        for index, (page, title) in enumerate(PAGES.items()):
            left = 318 + index * 142
            tab = self.control(title, lambda target=page: self.navigate(target), left, 18, 134, 'navlink')
            if self.native and page == 'gpt':
                tab.set_sensitive(False)
                tab.set_tooltip_text('Native apps manage their own sign-in.')
            if page == selected:
                styled(tab, 'active')
                self.surface('accent-line', left + 16, 72, 102, 4)
        self.control('Shortcuts', self.shortcuts, 1074, 18, 121, 'plain', 'keyboard')
        self.surface('line', 1210, 26, 1, 24)
        for offset, caption in enumerate(('−', '×')):
            self.control(caption, self.leave, 1227 + offset * 44, 18, 40, 'symbol').set_tooltip_text('Return to previous workspace')

    def desktop_action(self, action, caption):
        if action in CONFIRMATIONS and not self.prompt(caption, label(CONFIRMATIONS[action]), 'Continue'):
            return
        try:
            if action == 'pause-claude-download':
                controls.pause_claude_download()
            else:
                controls.start(action)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            self.prompt('Action unavailable', label('Check desktop status and the activity log before retrying.'), None)
        self.refresh()

    def action_button(self, caption, action, left, top, width, enabled=True, style='outline'):
        current = self.state['desktop']
        available = current and current['desktop_ready'] and not current['busy']
        if action == 'pause-claude-download':
            available = current and current['claude_download_pausable']
        control = self.control(caption, lambda: self.desktop_action(action, caption), left, top, width, style)
        control.set_sensitive(bool(enabled and available))

    def application(self, name, left, top, width):
        current = self.state['desktop']
        self.surface('card', left, top, width, 176)
        self.text({'chrome': 'Chrome', 'claude': 'Claude Desktop', 'chatgpt': 'ChatGPT Desktop'}[name],
                  left + 24, top + 20, 'section', width - 48, 32)
        if not current:
            self.text('Desktop controls unavailable', left + 24, top + 62, 'warning')
            return
        if name == 'chatgpt':
            running = current.get('chatgpt_running', False)
            installed = os.access('/usr/lib/chatgpt/codex-launcher', os.X_OK)
            detail = 'Running' if running else 'Uses the GPT gateway' if installed else 'Managed externally'
            self.text(detail, left + 24, top + 62, 'success' if running else 'muted')
            if running or installed:
                self.control('Open', lambda: self.go('ChatGPT'), left + 24, top + 110, 124, 'primary', 'arrow')
            elif not self.native:
                self.control('Credentials', lambda: self.navigate('gpt'), left + 24, top + 110, 136)
            return
        app = current['apps'][name]
        can_open = self.native or app['installed']
        enabled = True
        if self.native:
            launcher = current['panel']
            enabled = app['running'] or (launcher and name not in launcher['active'])
            detail = 'Native launcher' if enabled else 'Waiting for native launcher'
        elif app['recovery']:
            detail, enabled = 'Update interrupted · check activity', False
        elif not can_open:
            detail, enabled = ('Incomplete installation', False) if app['present'] else ('Not installed', True)
        elif name == 'claude' and current['claude_paused'] and not app['running']:
            detail, enabled = 'Launch paused in Credentials', False
        else:
            detail = 'Installed'
        if app['running'] and enabled:
            detail = 'Running'
        if app.get('first_run'):
            detail, enabled = 'Finish Chrome setup in workspace 1', False
        if app['version'] and enabled:
            detail += '  ·  ' + app['version']
        self.text(detail, left + 24, top + 62, 'success' if app['running'] else 'muted', width - 48)
        action = ('open-browser' if name == 'chrome' else 'open-claude') if can_open else 'install-' + name
        self.action_button('Open' if can_open else 'Install', action, left + 24, top + 110, 124, enabled, 'primary')
        if name == 'claude' and not self.native:
            self.control('Sign-in', lambda: self.navigate('claude'), left + 160, top + 110, 110)
        if name == 'chrome' and not self.native:
            self.control('Profiles', lambda: self.navigate('profiles'), left + 160, top + 110, 110)

    def activity(self, top):
        current = self.state['desktop']
        self.surface('card', 64, top, 1232, 116)
        self.text('Latest activity', 90, top + 19, 'section', height=32)
        job = current and current['job']
        detail = 'No recent operations.' if current else 'Desktop controls unavailable. Check the desktop helpers.'
        if job:
            detail = '  ·  '.join((job['action'], job['state'], job.get('message', '')))
        self.text(detail, 90, top + 61, 'warning' if job and job['state'] in ('failed', 'interrupted') else 'muted', 970)
        self.control('View log', lambda: self.navigate('system'), 1120, top + 38, 144, 'outline', 'arrow')

    def home_page(self):
        overview = self.page == 'overview'
        current = self.state['desktop']
        self.text('Overview' if overview else 'Applications', 64, 106, 'title', height=48)
        intro = 'Open an app or install Chrome to get started. Use the bottom bar to switch workspaces.'
        if self.native:
            intro = 'Connect the native launcher to open applications. Sign in from each application.'
        elif not overview:
            intro = 'All apps and browser profiles use one environment exit. Jobs continue when you leave.'
            self.control('Browser profiles', lambda: self.navigate('profiles'), 905, 109, 196, 'outline', 'window')
            self.control('Toolchain', lambda: self.navigate('tools'), 1116, 109, 180, 'primary', 'keyboard')
        self.text(intro, 65, 158, 'sub')
        for index, name in enumerate(('chrome', 'claude', 'chatgpt')):
            self.application(name, 64 + 416 * index, 214, 400)
        if overview:
            pool = self.state['gpt']
            enabled = sum(item['enabled'] for item in pool['profiles'])
            detail = pool.get('error') or f'GPT  ·  {enabled} enabled  /  {len(pool["profiles"])} saved'
            if self.native:
                detail = 'Sign-in managed by native applications'
            for index, (page, title, summary, note) in enumerate((
                    ('gpt', 'Credentials', detail, 'Claude  ·  Official sign-in'),
                    ('networks', 'Networks', self.mode, self.probe_message))):
                left = 64 + index * 626
                self.surface('dark', left, 418, 606, 190)
                self.text(title, left + 30, 444, 'white-title', height=42)
                self.text(summary, left + 30, 502, 'white', 548, 34)
                self.text(note, left + 30, 549, 'light', 548)
                if page != 'gpt' or not self.native:
                    self.control('Manage', lambda target=page: self.navigate(target), left + 446, 444, 128, 'secondary', 'arrow')
        elif current:
            self.maintenance(current)
        self.activity(638)

    def maintenance(self, current):
        self.surface('card', 64, 418, 1232, 190)
        if self.native:
            self.text('Native application links', 90, 444, 'section', height=32)
            links = (current['panel'] or {}).get('links', 'disabled')
            self.text('Experimental · synthetic data only  /  ' + links, 90, 494, 'muted')
            if links in ('active', 'connecting'):
                self.action_button('Disconnect', 'disconnect-links', 990, 450, 210)
            elif links != 'disabled':
                self.action_button('Connect links', 'connect-links', 990, 450, 210,
                                   all(app['running'] for app in current['apps'].values()))
            return
        app = current['apps']['claude']
        self.text('Claude maintenance', 90, 436, 'section', height=34)
        detail = 'Install Claude Desktop first.'
        if app['installed']:
            available = not app['recovery']
            detail = 'Keyring installed' if current['keyring'] else 'Quit Claude before setting up the keyring.'
            self.action_button('Check for updates', 'check-claude-update', 90, 532, 182, available)
            update = current['claude_update']
            target = current['target_version']
            if target and target != app['version'] and update:
                detail = f'{target}  ·  {update["state"]}  ·  {update["received"] / 1048576:.1f} / {update["size"] / 1048576:.1f} MiB'
                if update['state'] == 'review':
                    detail += '  ·  Administrator review required'
                elif current['claude_download_pausable']:
                    self.action_button('Pause download', 'pause-claude-download', 284, 532, 192)
                else:
                    caption = 'Resume update' if update['state'] == 'partial' else 'Quit & update' if app['running'] else 'Update Desktop'
                    self.action_button(caption, 'update-claude', 284, 532, 192, available)
            if not current['keyring']:
                self.action_button('Set up keyring', 'setup-keyring', 490, 532, 166, available and not app['running'])
        self.text(detail, 90, 482, 'muted', 790)
        if current['claude_code_version']:
            self.text('Claude Code  ·  ' + current['claude_code_version'], 946, 482, 'muted', 318)
            self.action_button('Update Claude Code', 'update-claude-code', 946, 532, 226)

    def tools_page(self):
        self.text('Toolchain', 64, 106, 'title', height=48)
        self.text('Persistent tools · shared project directory /config/projects · one network for all commands', 64, 162, 'sub')
        self.action_button('Open terminal', 'open-terminal', 1100, 114, 196, style='primary')
        self.surface('card', 64, 214, 1232, 346)
        for left, title in [(94, 'Tool'), (416, 'Managed version'), (774, 'Desktop entry'), (1010, 'Claude link')]:
            self.text(title, left, 236, 'muted')
        for index, (name, title) in enumerate(TOOLS.items()):
            item = self.state['tools'][name]
            top = 278 + index * 54
            self.surface('line', 94, top - 10, 1170, 1)
            self.text(title, 94, top, 'section', height=32)
            self.text(item['version'] or '—', 416, top + 4, 'body', 330)
            for left, key in ((774, 'installed'), (1010, 'shared')):
                self.text('Available' if item[key] else 'Not linked', left, top + 4, 'success' if item[key] else 'muted')
        self.action_button('Install / link Codex', 'install-codex', 66, 582, 210)
        self.action_button('Install Python + Node', 'install-languages', 290, 582, 232)
        self.control('Setup help', self.tool_help, 548, 582, 156, 'plain', 'info')
        self.activity(650)

    def tool_help(self):
        self.prompt('Shared developer tools', box(
            label('Codex uses the local ChatGPT bundle or the pinned executable at'),
            label('/config/.local/share/sandbox/codex', 'bold'),
            label('Start the GPT gateway in Credentials before using Codex.'),
            label('Claude Code is managed by its own installer. Updates are in Applications.'),
            label('Claude link checks explicit links in the app layer, not inherited PATH.'),
            label('Use project virtual environments for separate dependencies.'), vertical=True), None)

    def browser_change(self, action, **fields):
        try:
            self.browsers.change(action, **fields)
        except AccountError as error:
            self.prompt('Profile not changed', label(str(error)), None)
        except (ValueError, TypeError, OSError, KeyError, AttributeError):
            self.prompt('Profile not changed', label('Check the private registry and permissions.'), None)
        self.refresh()

    def edit_browser(self, identity=None):
        entry = Gtk.Entry(width_chars=34, max_length=40)
        if identity:
            entry.set_text(self.state['profiles']['names'][identity])
        if self.prompt('Rename profile' if identity else 'New browser profile',
                       box(label('Display name'), entry, label('Separate cookies · shared downloads and network', 'muted'),
                           vertical=True), 'Save'):
            self.browser_change('rename' if identity else 'create', identity=identity, name=entry.get_text())

    def forget_browser(self, identity):
        if self.prompt('Remove from list', label('Existing browser data and open windows will not be deleted.'), 'Remove', True):
            self.browser_change('forget', identity=identity)

    def open_browser(self, identity):
        try:
            command = self.browsers.command(identity)
            controls.i3('workspace number 1')
            manage.detached(command)
        except (AccountError, OSError, KeyError, ValueError, TypeError, RuntimeError, subprocess.SubprocessError):
            self.prompt('Launch not confirmed', label('Check Chrome and the selected profile. No alternate profile was opened.'), None)

    def bind_browser(self, source):
        state = self.state['profiles']
        choice = Gtk.ComboBoxText()
        choice.append(DEFAULT, 'Default')
        for identity, name in state['names'].items():
            choice.append(identity, name)
        choice.set_active_id(state['bindings'][source])
        message = ('Applies to HTTP links from the updated Claude launcher.' if source == 'claude' else
                   'Only for clients using the Harbor link command, not external containers.')
        if self.prompt('Open links with', box(label(message), choice, vertical=True), 'Save'):
            self.browser_change('bind', identity=choice.get_active_id(), source=source)

    def profiles_page(self):
        store = self.state['profiles']
        self.text('Browser profiles', 64, 106, 'title', height=48)
        self.text('Independent Chrome cookies and sign-in. Files, desktop user and network are shared.', 65, 162, 'sub')
        if store is None:
            self.text('Cannot read the browser registry. Check file permissions before opening a profile.', 65, 240, 'warning')
            return
        self.control('New profile', self.edit_browser, 1116, 114, 180, 'primary', 'plus')
        names = {DEFAULT: 'Default', **store['names']}
        for index, source in enumerate(SOURCES):
            left = 64 + index * 626
            self.surface('dark', left, 210, 606, 132)
            self.text('Claude · browser links' if source == 'claude' else 'ChatGPT · Harbor links only', left + 30, 230, 'light')
            self.text(names[store['bindings'][source]], left + 30, 270, 'white-title', 360, 40)
            self.control('Change', lambda key=source: self.bind_browser(key), left + 444, 258, 130, 'secondary')
        current = self.state['desktop']
        chrome = current and current['apps']['chrome']
        ready = current and current['desktop_ready'] and chrome['installed'] and not chrome.get('first_run') and not current['busy']
        self.text('Open in workspace 1' if ready else 'Install Chrome or wait for the current operation to finish.', 65, 370, 'muted')
        for index, (identity, name) in enumerate(names.items()):
            top = 418 + 106 * index
            self.surface('card', 64, top, 1232, 94)
            self.text(name, 94, top + 18, 'section', 610, 34)
            self.text('Original Chrome data' if identity == DEFAULT else 'Persistent · separate user data', 94, top + 52, 'muted')
            if identity != DEFAULT:
                self.control('Rename', lambda key=identity: self.edit_browser(key), 862, top + 27, 112)
                self.control('Remove', lambda key=identity: self.forget_browser(key), 986, top + 27, 112).set_sensitive(
                    identity not in store['bindings'].values())
            self.control('Open', lambda key=identity: self.open_browser(key), 1116, top + 27, 148, 'primary', 'arrow').set_sensitive(bool(ready))

    def system_page(self):
        self.text('System', 64, 106, 'title', height=48)
        self.action_button('Open terminal', 'open-terminal', 1100, 112, 192, style='primary')
        self.text('Activity log', 65, 194, 'section', height=36)
        current = self.state['desktop']
        if not current:
            self.text('Desktop controls unavailable. Check the desktop helpers.', 65, 250, 'warning')
            return
        job = current['job']
        if job:
            self.text('  ·  '.join((job['action'], job['state'], job.get('message', ''))), 65, 242, 'muted', 1210)
        view = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                            left_margin=20, right_margin=20, top_margin=18, bottom_margin=18)
        view.get_buffer().set_text(current['log'] or 'No activity yet.')
        scroll = Gtk.ScrolledWindow()
        scroll.add(view)
        self.put(scroll, 64, 290, 1232, 394)
        reminder = ('Connect the native launcher, then open the browser from Applications.' if self.native else
                    'First time here? Install Chrome in Applications, complete sign-in, then set up your providers in Credentials.')
        self.text(reminder, 65, 720, 'sub', 1210)

    def change_network(self, action, identity, **fields):
        try:
            self.networks.change(action, identity, **fields)
        except networks.NetworkError as error:
            self.prompt('Network not saved', label(str(error)), None)
            return False
        except (OSError, ValueError, TypeError, AttributeError, KeyError, AccountError):
            self.prompt('Network not saved', label('Check the private network store and permissions.'), None)
            return True
        self.refresh()
        return True

    def edit_network(self, identity=None):
        record = self.state['networks']['profiles'].get(identity, {})
        mode = Gtk.ComboBoxText()
        for value, caption in networks.MODES.items():
            mode.append(value, caption)
        mode.set_active_id(record.get('mode', 'direct'))
        entries = {}

        def field(name, caption, default=''):
            entry = Gtk.Entry(width_chars=32)
            entry.set_text(record.get(name, default))
            entries[name] = entry
            return box(label(caption), None, entry)

        proxy = box(field('server', 'Server IPv4'), field('server_port', 'Server port', '28443'),
                    field('key', 'SS-2022 key'), vertical=True)
        entries['key'].set_visibility(False)
        entries['key'].set_placeholder_text('Blank keeps existing key' if record.get('server') else '16 bytes in Base64')
        mode.connect('changed', lambda source: proxy.set_sensitive(source.get_active_id() == 'shadowsocks'))
        proxy.set_sensitive(mode.get_active_id() == 'shadowsocks')
        content = box(field('name', 'Name'), box(label('Type'), None, mode), proxy,
                      field('dns', 'DNS IPv4', os.environ.get('HARBOR_DNS_IP', '')),
                      field('dns_port', 'DNS TCP port', os.environ.get('HARBOR_DNS_PORT', '53')),
                      field('expected', 'Expected IPv4 (optional)'),
                      label('Saving does not switch the live environment exit.', 'muted'),
                      label('Keys are stored unencrypted in your private workspace file.', 'muted'), vertical=True)
        while self.prompt('Edit network' if identity else 'Add network', content, 'Save profile'):
            fields = {name: entry.get_text().strip() for name, entry in entries.items()
                      if mode.get_active_id() == 'shadowsocks' or name not in ('key', 'server', 'server_port')}
            if self.change_network('save', identity, mode=mode.get_active_id(), **fields):
                break
        entries['key'].set_text('')

    def remove_network(self, identity, name):
        if self.prompt('Delete profile', label(f'Remove {name} and its saved settings?'), 'Delete', True):
            self.change_network('remove', identity)

    def check_network(self):
        if self.probing:
            return
        self.probing = True
        self.probe_message = 'Checking current exit…'
        self.refresh()

        def complete(message):
            self.probing = False
            self.probe_message = time.strftime('%H:%M:%S  ·  ') + message
            self.refresh()
            return False

        def check():
            try:
                address, matches = networks.probe(os.environ.get('HARBOR_EXPECTED_IP'))
                message = address + ('  ·  Exit reachable' if matches else '  ·  Expected IP mismatch')
            except (OSError, ValueError, http.client.HTTPException):
                message = 'Exit check failed · no fallback attempted'
            GLib.idle_add(complete, message)

        threading.Thread(target=check, daemon=True).start()

    def networks_page(self):
        store = self.state['networks']
        self.text('Networks', 64, 106, 'title', height=48)
        self.text('One environment exit for every app, CLI and browser profile. No automatic fallback.', 65, 158, 'sub')
        self.control('Add network', self.edit_network, 1114, 115, 180, 'primary', 'plus').set_sensitive(store is not None)
        self.surface('dark', 64, 216, 1232, 178)
        self.text('Current environment exit', 94, 240, 'light')
        self.text(self.mode, 94, 270, 'white-title', height=42)
        dns = os.environ.get('HARBOR_DNS_IP')
        resolver = f'{dns}:{os.environ.get("HARBOR_DNS_PORT", "53")}' if dns else 'Managed by deployment'
        self.text('DNS  ·  ' + resolver, 94, 330, 'light', 440)
        self.text('Last exit check', 566, 240, 'light')
        self.text(self.probe_message, 566, 276, 'white', 482, 36)
        self.text('HTTPS via workspace proxy  ·  api.ipify.org', 566, 330, 'light')
        self.control('Test connection', self.check_network, 1080, 284, 184, 'secondary', 'network').set_sensitive(not self.probing)
        self.text('Saved profiles', 65, 428, 'section', height=34)
        self.text('Preferred is not active until an administrator confirms a stopped environment switch.', 65, 470, 'muted')
        self.control('Switch instructions', self.network_help, 1080, 444, 210, 'outline', 'info')
        if store is None:
            self.text('Cannot read private network profiles. Check the file format and permissions.', 65, 532, 'warning')
            return
        if not store['profiles']:
            self.surface('card', 64, 524, 1232, 118)
            self.text('No saved profiles', 94, 546, 'section', height=36)
            self.text('Add Direct or Shadowsocks 2022 to prepare another network.', 94, 592, 'muted')
        for index, (identity, record) in enumerate(store['profiles'].items()):
            top = 520 + index * 112
            preferred = identity == store['preferred']
            self.surface('card', 64, top, 1232, 100)
            self.text(record['name'], 94, top + 16, 'section', 350, 34)
            self.text(networks.MODES[record['mode']] + '  ·  Saved', 94, top + 54, 'muted')
            self.text('DNS  ·  ' + record['dns'] + ':' + record['dns_port'], 474, top + 20, 'bold', 330)
            self.text('Expected exit  ·  ' + (record['expected'] or 'Any public IPv4'), 474, top + 54, 'muted', 330)
            self.control('Preferred' if preferred else 'Set preferred',
                         lambda target=None if preferred else identity: self.change_network('prefer', target),
                         844, top + 30, 162, 'accent' if preferred else 'outline', 'pin')
            self.control('Edit', lambda target=identity: self.edit_network(target), 1020, top + 30, 104)
            self.control('Delete', lambda target=identity, name=record['name']: self.remove_network(target, name),
                         1136, top + 30, 120).set_sensitive(not preferred)

    def network_help(self):
        self.prompt('Switch the entire environment', box(
            label('All apps share one exit. Changing it stops running tasks.'),
            label('1. Select a preferred profile, save your work and make a private backup.'),
            label('2. On a managed Linux amd64 host, the administrator runs:'),
            label('./harbor stop', 'bold'),
            label('python3 tools/change_egress.py apply-preferred', 'bold'),
            label('3. Verify the target before confirming. Reconnect and test the exit.'),
            label('External app containers must be detached first. No automatic fallback.'),
            label('On native ARM64 use the host launcher instead.', 'muted'), vertical=True), None)

    def actions(self, source, entry, provider):
        menu = Gtk.Menu()
        self.menu = menu
        for caption, callback in [('Replace', lambda: self.edit(entry, provider)),
                                  ('Remove', lambda: self.remove(entry['alias'], provider))]:
            item = Gtk.MenuItem(label=caption)
            if caption == 'Remove' and entry['alias'] == self.state[provider]['pin']:
                item.set_sensitive(False)
            item.connect('activate', lambda widget, action=callback: action())
            menu.append(item)
        menu.show_all()
        menu.popup_at_widget(source, Gdk.Gravity.SOUTH_EAST, Gdk.Gravity.NORTH_EAST, Gtk.get_current_event())

    def more(self, entry, provider, left, top):
        widget = styled(Gtk.Button(label='•••'), 'more')
        widget.set_tooltip_text('Replace or remove ' + entry['alias'])
        widget.connect('clicked', lambda source: self.actions(source, entry, provider))
        self.put(widget, left, top, 42, 40)

    def toggle(self, name, enabled, provider='gpt'):
        if not enabled or self.prompt('Disable credential', label(f'Sessions using {name} may stop working.'), 'Disable', True):
            self.run(provider, 'disable' if enabled else 'enable', name)

    def gateway(self, running, provider='gpt'):
        if not running or self.prompt('Stop proxy', label('Stop accepting new requests? Active requests will finish.'), 'Stop', True):
            self.run(provider, 'stop' if running else 'start')

    def profile(self, entry, pin, top):
        name = entry['alias']
        enabled = entry['enabled']
        selected = name == pin
        self.text(name, 568, top + 21, 'section' if enabled else 'inactive', 352, 32)
        key = entry['kind'] == 'api-key'
        self.put(icon('key' if key else 'shield'), 568, top + 58)
        self.text('API key' if key else 'Codex OAuth', 591, top + 53, 'muted')
        self.text('Enabled' if enabled else 'Disabled', 950, top + 39, 'body' if enabled else 'muted')
        switch = self.control('', lambda: self.toggle(name, enabled), 1024, top + 38, 48, 'switch', height=27)
        switch.set_image(image(48, 27, f'<rect width="48" height="27" rx="13.5" fill="{"#22272b" if enabled else "#cbd2d9"}"/>'
                               f'<circle cx="{34 if enabled else 14}" cy="13.5" r="9.5" stroke="#191b1e" stroke-width="2" '
                               f'fill="{"#ff8649" if enabled else "#ffffff"}"/>'))
        switch.set_always_show_image(True)
        switch.get_accessible().set_name(('Disable ' if enabled else 'Enable ') + name)
        switch.set_tooltip_text('Unpin before disabling' if selected and enabled else ('Disable ' if enabled else 'Enable ') + name)
        switch.set_sensitive(not selected or not enabled)
        if selected or enabled:
            self.control('Unpin' if selected else 'Pin',
                         lambda: self.run('gpt', 'pool') if selected else self.run('gpt', 'pin', name),
                         1104, top + 32, 94, 'accent' if selected else 'outline', 'pin')
        self.more(entry, 'gpt', 1217, top + 32)

    def gpt_page(self):
        pool = self.state['gpt']
        pin = pool['pin']
        entries = pool['profiles']
        count = sum(entry['enabled'] for entry in entries)
        running = pool['gateway'] == 'running'
        self.text('GPT credentials', 76, 111, 'title', height=46)
        self.text(f'{count} of {len(entries)} enabled', 348, 122, 'sub')
        self.control('Add credential', self.edit, 1120, 118, 164, 'primary', 'plus')
        height = max(414, 103 * len(entries) + 2)
        self.surface('card', 76, 188, 1208, height)
        self.surface('hub', 76, 188, 330, height)
        self.text('GPT gateway', 106, 217, 'hub-title')
        self.text('●  ' + pool['gateway'].capitalize(), 300, 217, 'online' if running else 'light')
        self.text(f'{pin} pinned' if pin else 'Session rotation', 104, 282, 'headline', 280, 42)
        message = f'New sessions cycle through {count} credentials.' if count != 1 else 'New sessions use one credential.'
        if pin:
            message = f'All requests use {pin}.'
        if not count or pool.get('error'):
            message = pool.get('error') or 'Enable a credential to start routing.'
        self.text(message, 106, 331, 'light', 272)
        self.control('Stop gateway' if running else 'Start gateway', lambda: self.gateway(running),
                     104, height + 120, 143, 'secondary', 'stop' if running else None).set_sensitive(
                         running or (pool['gateway'] == 'stopped' and count > 0))
        self.text('127.0.0.1:8318', 263, height + 128, 'mono')
        active = [running and item['enabled'] and pin in (None, item['alias']) for item in entries]
        self.put(routing_art(active, height), 394, 188)
        if not entries:
            self.text('Add an API key or Codex OAuth credential to get started.', 568, 382, 'sub')
        for index, entry in enumerate(entries):
            top = 188 + 103 * index
            if index:
                self.surface('line', 568, top, 692, 1)
            self.profile(entry, pin, top)
        self.put(icon('info'), 78, height + 205)
        hint = (f'Unpin {pin} to resume rotation across enabled credentials.' if pin else
                'Enabled reflects your local settings, not account quota. Pin a credential to use it for all new requests.')
        self.text(hint, 101, height + 201, 'muted')
        top = height + 256
        self.surface('card', 76, top, 1208, 104)
        self.put(icon('window', 27, '#c54b1f'), 106, top + 38)
        self.control('Claude Desktop  ›', lambda: self.navigate('claude'), 144, top + 20, 190, 'link')
        self.text('Sign in or switch accounts in the Claude app.', 154, top + 56, 'sub')
        self.control('Connection settings', lambda: self.navigate('claude'), 724, top + 32, 172, 'plain')
        self.claude_buttons(top + 32)
        self.body.set_size_request(round(1360 * SCALE), round((top + 148) * SCALE))

    def claude_buttons(self, top):
        allowed = self.state['claude']['launch_enabled']
        self.control('Pause auto-launch' if allowed else 'Resume auto-launch',
                     lambda: self.run('claude', 'pause' if allowed else 'resume'), 909, top, 186,
                     'outline', 'pause' if allowed else None)
        self.control('Open Claude', lambda: self.go('Claude'), 1106, top, 148, 'primary', 'arrow')

    def proxy_mode(self, enable):
        pool = self.state['anthropic']
        if not enable:
            if pool['gateway'] == 'running':
                self.gateway(True, 'anthropic')
            elif pool['gateway'] == 'stopped':
                self.navigate('claude')
        elif not pool['profiles']:
            self.navigate('claude', True)
        elif pool['gateway'] == 'stopped':
            self.navigate('keys')

    def claude_page(self):
        proxy = self.state['anthropic']
        running = proxy['gateway'] == 'running'
        entries = proxy['profiles']
        local = self.setup or running or self.page == 'keys'
        self.text('Credentials', 64, 106, 'title', height=46)
        self.text('Choose how each provider connects in this workspace.', 65, 155, 'sub')
        self.surface('card', 952, 114, 344, 54)
        self.text('●  Local proxy ' + proxy['gateway'], 970, 129, 'success' if running else 'bold')
        self.surface('line', 1160, 127, 1, 28)
        start = self.control('Stop proxy' if running else 'Start proxy', lambda: self.gateway(running, 'anthropic'),
                             1164, 121, 124, 'plain', 'stop' if running else None)
        start.set_sensitive(running or (proxy['gateway'] == 'stopped' and any(item['enabled'] for item in entries)))
        self.text('Providers', 64, 213, 'section')
        enabled = sum(item['enabled'] for item in self.state['gpt']['profiles'])
        description = f'Official + proxy · {len(entries)} key' + ('s' if len(entries) != 1 else '') if running else 'Official · Claude Desktop'
        for index, (name, detail) in enumerate([('GPT', f'Local proxy · {enabled} enabled'), ('Claude', description), ('Gemini', 'Not supported yet')]):
            top = 260 + index * 90
            selected = index == 1
            widget = self.control('', lambda: self.navigate('gpt'), 64, top, 282, 'selected' if selected else 'provider', height=82)
            widget.set_sensitive(index == 0)
            self.put(icon('arrow' if selected else 'network', 21, '#f66925' if selected else '#596574'), 81, top + 31)
            self.text(name, 118, top + 14, 'white' if selected else 'section')
            self.text(detail, 118, top + 41, 'light' if selected else 'muted')
        self.surface('line', 64, 540, 264, 1)
        self.control('＋    Add provider', lambda: self.prompt('Providers', label('GPT and Claude are currently supported.'), None), 65, 554, 160, 'plain')
        self.text('Set up local proxy' if self.setup else 'Connection settings', 388, 201, 'heading', height=44)
        self.surface('dark', 388, 264, 908, 212)
        self.text('Claude', 418, 331, 'white-title', height=40)
        self.text('Connection mode', 418, 373, 'light')
        for enabled, caption, detail in [(False, 'Official only', 'Keep Claude Desktop on official sign-in.'),
                                         (True, 'Official + local proxy', 'Only clients set to the Harbor endpoint use this pool.')]:
            top = 287 + 92 * enabled
            selected = enabled == local
            self.control('', lambda choice=enabled: self.proxy_mode(choice), 778, top, 490,
                         'chosen' if selected else 'choice', height=74)
            self.text(caption, 804, top + 11, 'hub-title')
            self.text(detail, 804, top + 36, 'light')
            self.text('◉' if selected else '○', 1220, top + 23, 'radio-on' if selected else 'radio')
        self.put(routing_art([not local, local], 212, True), 574, 264)
        self.body.set_size_request(round(1360 * SCALE), round(818 * SCALE))
        if self.setup:
            self.key_form()
        elif local:
            self.proxy_list(entries)
        else:
            self.surface('card', 388, 500, 908, 258)
            self.put(icon('shield', 25, '#139965'), 418, 533)
            self.text('Managed by Claude Desktop', 458, 530, 'section', height=30)
            self.text('Harbor does not read your sign-in credentials or route this app through the local proxy.', 418, 577, 'sub')
            self.text('Sign in, switch accounts or sign out in Claude Desktop.', 418, 606, 'sub')
            self.surface('line', 418, 657, 848, 1)
            self.text('Auto-launch is ' + ('on' if self.state['claude']['launch_enabled'] else 'off'), 418, 695, 'bold')
            if entries:
                self.control('Saved keys', lambda: self.navigate('keys'), 659, 687, 135, 'plain')
            self.claude_buttons(687)

    def key_form(self):
        self.surface('card', 388, 497, 908, 294)
        self.text('Add an Anthropic API key', 414, 518, 'section', height=30)
        self.text('Claude Desktop stays signed in. Harbor never imports its session.', 414, 550, 'sub')
        self.text('Alias', 414, 590, 'bold')
        self.text('API key', 670, 590, 'bold')
        alias = self.put(Gtk.Entry(placeholder_text='studio', max_length=31), 414, 618, 238, 43)
        secret = self.put(Gtk.Entry(visibility=False), 670, 618, 600, 43)
        secret.set_input_purpose(Gtk.InputPurpose.PASSWORD)
        secret.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY, 'view-reveal-symbolic')
        secret.connect('icon-press', lambda field, *_: field.set_visibility(not field.get_visibility()))
        self.put(icon('lock'), 414, 679)
        self.text('Stored unencrypted in a private file in this workspace.', 438, 674, 'muted')

        def save():
            if self.run('add', alias.get_text().strip().lower(), 'api-key', material=secret.get_text().strip(), provider='anthropic'):
                secret.set_text('')
                self.navigate('keys')
                self.run('anthropic', 'start')

        self.control('Cancel', lambda: self.navigate('claude'), 943, 726, 100)
        self.control('✓   Save and enable proxy', save, 1054, 726, 216, 'primary')

    def proxy_list(self, entries):
        extra = max(0, len(entries) - 1) * 80
        self.body.set_size_request(round(1360 * SCALE), round((818 + extra) * SCALE))
        self.surface('card', 388, 497, 908, 294 + extra)
        self.text('Claude credentials', 414, 520, 'section', height=30)
        self.control('Add credential', lambda: self.edit(provider='anthropic'), 1102, 513, 168, 'primary', 'plus')
        for index, entry in enumerate(entries):
            top = 571 + index * 80
            self.surface('line', 414, top, 856, 1)
            self.put(icon('key', 22), 415, top + 30)
            self.text(entry['alias'], 453, top + 15, 'section', 440)
            self.text('Anthropic API key', 453, top + 41, 'muted')
            self.text('●  Enabled' if entry['enabled'] else '○  Disabled', 945, top + 27, 'success' if entry['enabled'] else 'muted')
            self.control('Disable' if entry['enabled'] else 'Enable',
                         lambda item=entry: self.toggle(item['alias'], item['enabled'], 'anthropic'), 1110, top + 20, 104)
            self.more(entry, 'anthropic', 1230, top + 20)
        self.surface('line', 414, 651 + extra, 856, 1)
        endpoint = 'http://127.0.0.1:8319'
        self.text('Proxy endpoint', 414, 671 + extra, 'bold')
        self.text(endpoint, 558, 671 + extra, 'sub')
        self.control('Copy endpoint', lambda: Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(endpoint, -1),
                     1102, 663 + extra, 168, 'outline', 'copy').set_tooltip_text('Authenticate with ~/.harbor-accounts/anthropic/client-token')
        self.put(icon('shield', 18, '#139965'), 415, 736 + extra)
        self.text('Claude Desktop still uses official sign-in.', 446, 733 + extra)
        self.control('Open Claude', lambda: self.go('Claude'), 1102, 725 + extra, 168, 'outline', 'arrow')

    def refresh(self):
        if self.dialog or (self.menu and self.menu.get_visible()) or (self.setup and self.state is not None):
            return True
        state = manage.snapshot(self.accounts) if self.page in ('overview', 'gpt', 'claude', 'keys') else {}
        if self.page in ('overview', 'applications', 'system', 'profiles', 'tools'):
            state['desktop'] = app_status()
        if self.page == 'tools':
            state['tools'] = self.tools.describe()
        if self.page == 'profiles':
            try:
                state['profiles'] = self.browsers.read()
            except (OSError, ValueError, TypeError, AttributeError, KeyError, AccountError):
                state['profiles'] = None
        if self.page in ('overview', 'networks'):
            state['probe'] = self.probe_message
        if self.page == 'networks':
            try:
                state['networks'] = self.networks.describe()
            except (OSError, ValueError, TypeError, AttributeError, KeyError, AccountError):
                state['networks'] = None
        if state == self.state:
            return True
        if self.page == 'keys' and not state['anthropic']['profiles']:
            self.page = 'claude'
        self.state = state
        for child in self.body.get_children():
            child.destroy()
        self.header()
        if self.page in ('overview', 'applications'):
            self.home_page()
        elif self.page == 'tools':
            self.tools_page()
        elif self.page == 'profiles':
            self.profiles_page()
        elif self.page == 'networks':
            self.networks_page()
        elif self.page == 'system':
            self.system_page()
        elif self.page == 'gpt':
            self.gpt_page()
        else:
            self.claude_page()
        self.body.show_all()
        return True


def main(background):
    global Gtk, Gdk, GdkPixbuf, GLib, Pango, SCALE
    home = Path.home()
    accounts = Accounts(home)
    with private_file(accounts.root / 'panel.lock', create=True) as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if not background:
                focus('Harbor')
            return
        try:
            import gi
            gi.require_version('Gtk', '3.0')
            from gi.repository import GLib
            GLib.set_prgname('HarborAccounts')
            from gi.repository import Gtk, Gdk, GdkPixbuf, Pango
        except (ImportError, ValueError):
            if not background:
                terminal = home / '.local/bin/sandbox-terminal'
                os.execl(terminal, str(terminal), '-geometry', '82x26', '-e', str(home / '.local/bin/harbor-accounts'), 'menu')
            return
        screen = Gdk.Screen.get_default()
        area = screen.get_display().get_monitor(0).get_geometry()
        SCALE = max(0.75, min(2, area.width / 1360, (area.height - 74) / 818))
        css = Path(__file__).with_name('panel.css').read_text()
        provider = Gtk.CssProvider()
        provider.load_from_data(re.sub(r'(\d+)px', lambda match: f'{round(int(match[1]) * SCALE)}px', css).encode())
        Gtk.StyleContext.add_provider_for_screen(screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        panel = Panel(accounts)
        if background:
            GLib.idle_add(panel.restore)
        else:
            focus('Harbor')
        Gtk.main()


if __name__ == '__main__':
    os.umask(0o077)
    main(sys.argv[1:] == ['background'])
