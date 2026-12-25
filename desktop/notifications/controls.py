"""Controller-only, fixed desktop actions. Runs with the Selkies desktop UID."""
import asyncio
import fcntl
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

ACTIONS = {'open-browser', 'open-claude', 'open-terminal', 'open-accounts', 'workspace-browser', 'connect-links', 'disconnect-links',
           'workspace-claude', 'install-chrome', 'install-claude', 'setup-keyring',
           'check-claude-update', 'update-claude', 'update-claude-code'}
LOCAL_TOOLS = {'install-codex', 'install-languages'}
HOME = Path('/config')
STATE = HOME / '.local/state/sandbox-controls'
LIB = HOME / '.local/lib/sandbox'
APP_CLASSES = {'chrome': 'Google-chrome', 'claude': 'com.anthropic.Claude'}
APP_WORKSPACES = {'chrome': '1', 'claude': '2'}
CLAUDE_UPDATE_FAILURES = {
    80: 'Could not prepare the Claude Desktop update. Check for updates again and verify the desktop is ready.',
    81: 'Could not check the official Claude Desktop release feed. Check the workspace connection and retry.',
    82: 'Claude Desktop download stopped. Resume from the saved progress or ask an administrator to pre-stage the package.',
    83: 'The Claude Desktop installer failed verification. Check for updates again before retrying.',
    84: 'Claude Desktop update needs administrator review. The installed version was kept.',
    85: 'Claude Desktop is still running. Save your work, close Claude from its menu, then retry.',
    86: 'Could not back up Claude Desktop. Check available disk space and ask an administrator to review the backup before retrying.',
    87: 'Claude Desktop installation did not finish. Keep the backup and have an administrator recover it before retrying.',
}
FAILURE_REASONS = ('preflight', 'package', 'keyring_input', 'keyring_start', 'container', 'process',
                   'cancelled', 'launcher', 'unknown')
CHROME_FIRST_RUN = object()


def native_apps():
    return os.environ.get('HARBOR_NATIVE_APPS') == 'arm64'


def panel_request(action):
    if not native_apps() or action not in ('status', 'chrome', 'claude', 'links', 'disconnect'):
        raise ValueError('Unsupported native operation.')
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as client:
            client.settimeout(2)
            client.connect('/run/harbor-panel/launch.sock')
            client.sendall(action.encode('ascii'))
            return client.recv(512)
    except OSError:
        return b''


def panel_status():
    try:
        value = json.loads(panel_request('status'))
        if (isinstance(value, dict) and type(value['persistent']) is bool
                and value['links'] in ('disabled', 'idle', 'connecting', 'active', 'failed')
                and all(isinstance(value[key], list) and all(app in APP_CLASSES for app in value[key])
                        for key in ('active', 'failed'))):
            result = {key: value[key] for key in ('persistent', 'active', 'failed', 'links')}
            failures = value.get('failures')
            if isinstance(failures, dict):
                result['failures'] = {app: failures[app] for app in value['failed'] if failures.get(app) in FAILURE_REASONS}
            return result
    except (KeyError, TypeError, ValueError):
        pass
    return None


def desktop_env():
    env = dict(os.environ)
    # i3 owns the actual session bus; Selkies can start before the desktop does.
    for path in Path('/proc').glob('[0-9]*/comm'):
        try:
            if path.stat().st_uid != os.getuid() or path.read_text().strip() != 'i3':
                continue
            values = dict(item.split('=', 1) for item in (path.parent / 'environ').read_text().split('\0') if '=' in item)
            for key in ('DISPLAY', 'XAUTHORITY', 'DBUS_SESSION_BUS_ADDRESS', 'XDG_RUNTIME_DIR', 'I3SOCK'):
                if key in values:
                    env[key] = values[key]
            break
        except (OSError, ValueError):
            pass
    env.update(HOME=str(HOME), PATH='/config/.local/bin:/usr/local/bin:/usr/bin:/bin',
               HTTP_PROXY='http://127.0.0.1:2080', HTTPS_PROXY='http://127.0.0.1:2080',
               http_proxy='http://127.0.0.1:2080', https_proxy='http://127.0.0.1:2080')
    return env


def classes(node):
    result = {node.get('window_properties', {}).get('class')} if node.get('window') else set()
    if node.get('window') and node.get('name') == 'Google Chrome and ChromeOS Additional Terms of Service':
        result.add(CHROME_FIRST_RUN)
    for child in node.get('nodes', []) + node.get('floating_nodes', []):
        result.update(classes(child))
    return result


def tree():
    output = subprocess.run(['i3-msg', '-t', 'get_tree'], env=desktop_env(),
                            capture_output=True, text=True, check=True, timeout=3)
    return classes(json.loads(output.stdout))


def i3(command):
    result = subprocess.run(['i3-msg', command], env=desktop_env(), check=True,
                            capture_output=True, text=True, timeout=5)
    if not all(item.get('success') for item in json.loads(result.stdout)):
        raise RuntimeError('The desktop did not accept the operation. Check i3 state.')


def state_dir():
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    STATE.chmod(0o700)


def claude_update_status(installed):
    cache = HOME / '.cache/sandbox-claude-update'
    try:
        spec = json.loads((cache / 'candidate.json').read_text())
        version, digest, size = spec['version'], spec['sha256'], spec['size']
        if not (re.fullmatch(r'\d+\.\d+\.\d+', version) and re.fullmatch(r'[a-f0-9]{64}', digest)
                and type(size) is int and 0 < size <= 1024**3):
            return None, None
    except (OSError, TypeError, ValueError, KeyError):
        return None, None
    try:
        blocked = json.loads((cache / 'review.json').read_text()) == {'sha256': digest, 'installed': installed}
    except (OSError, ValueError):
        blocked = False
    result = {'state': 'review' if blocked else 'available', 'received': 0, 'size': size}
    for suffix in ('deb', 'part'):
        package = cache / f'{digest}.{suffix}'
        try:
            if package.is_symlink() or not package.is_file():
                continue
            received = package.stat().st_size
        except OSError:
            continue
        if suffix == 'deb' and received == size:
            result.update(received=size)
            if not blocked:
                result['state'] = 'downloaded'
            break
        if suffix == 'part' and 0 < received <= size:
            result.update(received=received)
            if not blocked:
                result['state'] = 'partial'
    return version, result


def write_job(value):
    temporary = STATE / 'job.tmp'
    temporary.write_text(json.dumps(value, ensure_ascii=False))
    temporary.replace(STATE / 'job.json')


def busy():
    state_dir()
    with (STATE / 'action.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def claude_code_version():
    launcher = HOME / '.local/bin/claude'
    versions = HOME.resolve() / '.local/share/claude/versions'
    try:
        target = launcher.resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    if target.parent == versions and target.is_file() and os.access(target, os.X_OK):
        return target.name
    return None


def status():
    state_dir()
    try:
        windows, ready = tree(), True
    except (OSError, ValueError, subprocess.SubprocessError):
        windows, ready = set(), False
    apps = {}
    for name in ('chrome', 'claude'):
        root = HOME / ('proot-apps/ghcr.io_linuxserver_proot-apps_' + name)
        marker = root / 'SHALAYER'
        installed = marker.is_file() and marker.stat().st_size > 0 and not (root / 'DOWNLOADING').exists()
        version = None
        # Read dpkg's plain status database without starting an application/PRoot.
        try:
            package = 'claude-desktop' if name == 'claude' else 'google-chrome-stable'
            for paragraph in (root / 'var/lib/dpkg/status').read_text().split('\n\n'):
                fields = dict(line.split(': ', 1) for line in paragraph.splitlines() if ': ' in line and not line.startswith(' '))
                if fields.get('Package') == package:
                    version = fields.get('Version')
                    break
        except OSError:
            pass
        recovery = name == 'claude' and (HOME / '.local/state/sandbox-apps/claude.updating').exists()
        apps[name] = {'installed': bool(installed), 'present': root.exists(), 'recovery': recovery,
                      'running': APP_CLASSES[name] in windows, 'version': version}
    apps['chrome']['first_run'] = CHROME_FIRST_RUN in windows
    root = HOME / 'proot-apps/ghcr.io_linuxserver_proot-apps_claude'
    target, update = claude_update_status(apps['claude']['version'])
    try:
        job = json.loads((STATE / 'job.json').read_text())
    except (OSError, ValueError):
        job = None
    active = busy()
    if job and job['state'] == 'running' and not active:
        job['state'] = 'interrupted'
        job['message'] = 'Operation interrupted. Check the log before acting; it will not retry automatically.'
    try:
        with (STATE / 'action.log').open('rb') as log:
            log.seek(0, 2)
            log.seek(max(0, log.tell() - 6000))
            tail = log.read().decode('utf-8', errors='replace')
    except OSError:
        tail = ''
    pausable = (active and job and job['action'] == 'update-claude'
                and (HOME / '.cache/sandbox-claude-update/active-transfer').is_file())
    return {'desktop_ready': ready, 'apps': apps, 'target_version': target, 'claude_update': update,
            'chatgpt_running': 'Chatgpt' in windows,
            'accounts_available': not native_apps() and (HOME / '.local/bin/harbor-accounts').is_file(),
            'claude_paused': not native_apps() and (HOME / '.harbor-accounts/claude.paused').exists(),
            'claude_download_pausable': bool(pausable),
            'native': native_apps(), 'panel': panel_status() if native_apps() else None,
            'claude_code_version': claude_code_version(),
            'keyring': (root / 'usr/bin/gnome-keyring-daemon').exists(),
            'busy': active, 'job': job, 'log': tail}


def start(action):
    if action not in ACTIONS | LOCAL_TOOLS:
        raise ValueError('Unknown desktop action')
    if os.geteuid() == 0:
        raise ValueError('Desktop actions must run as the ordinary desktop user')
    state_dir()
    lock = (STATE / 'action.lock').open('a')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.chmod(lock.name, 0o600)
        write_job({'action': action, 'state': 'running', 'started': int(time.time()), 'message': 'Running…'})
        with (STATE / 'action.log').open('w') as output:
            os.chmod(output.name, 0o600)
            subprocess.Popen([sys.executable, str(Path(__file__).resolve()), action, str(lock.fileno())],
                             env=desktop_env(), stdin=subprocess.DEVNULL, stdout=output, stderr=output,
                             start_new_session=True, pass_fds=(lock.fileno(),))
    except BlockingIOError:
        raise RuntimeError('Another operation is running. Wait for it to finish.') from None
    finally:
        lock.close()


class ClaudeUpdateFailure(RuntimeError):
    pass


def perform(action, *, pinned_update=False):
    if action in LOCAL_TOOLS:
        if native_apps():
            raise ValueError('Tool installation requires amd64 Webtop.')
        subprocess.run([str(HOME / '.local/bin/harbor-accounts'), 'tools', action], check=True)
        return 'Tools installed. Check availability in Applications → Toolchain.'
    if action in ('connect-links', 'disconnect-links'):
        if not native_apps():
            raise ValueError('Native apps only.')
        current = status()
        panel = current['panel']
        if not panel or panel['links'] == 'disabled':
            raise ValueError('The launcher has not authorized link forwarding.')
        if (action == 'connect-links') == (panel['links'] in ('connecting', 'active')):
            raise ValueError('Link state changed. Refresh and check.')
        if action == 'connect-links' and (not current['desktop_ready'] or current['apps']['chrome']['first_run']
                                          or not all(current['apps'][app]['running'] for app in APP_CLASSES)):
            raise ValueError('First make sure both app windows are open.')
        if panel_request('links' if action == 'connect-links' else 'disconnect') != b'accepted':
            raise ValueError('Link operation not confirmed. Check the current state first.')
        return 'Link operation submitted. Check the forwarding process state.'
    if native_apps() and action in {'install-chrome', 'install-claude', 'setup-keyring', 'check-claude-update', 'update-claude'}:
        raise ValueError('The ARM64 lab uses separate app containers; amd64 install and update inside the desktop are not supported.')
    if action in {'open-browser', 'open-claude'}:
        name = 'chrome' if action == 'open-browser' else 'claude'
        destination = 'workspace number ' + APP_WORKSPACES[name]
        current = status()
        if name == 'claude' and current.get('claude_paused') and not current['apps'][name]['running']:
            raise ValueError('Resume Claude launches from Accounts first.')
        if name == 'chrome' and current['apps']['chrome'].get('first_run'):
            raise ValueError('Handle the Chrome first-run prompt on the desktop; do not launch it again.')
        if native_apps():
            if not current['apps'][name]['running']:
                if not current.get('desktop_ready') or not current.get('panel'):
                    raise ValueError('Connect the native launcher in the guest first.')
                if name in current['panel']['active']:
                    raise ValueError('A launch request is already pending. Check the desktop or launcher.')
                i3(destination)
                result = panel_request(name)
                if result == b'busy':
                    raise ValueError('A launch request is already pending. Wait for the app window or check the guest terminal.')
                if result != b'accepted':
                    raise ValueError('Launch request not confirmed. Check state first; it will not retry automatically.')
                return 'Launch requested. Unlock the keyring in the Mac password window or the guest terminal.' if name == 'claude' and current['panel']['persistent'] else 'Launch requested. Wait for the app window.'
            i3('[class="^' + APP_CLASSES[name].replace('.', '[.]') + '$"] focus')
            return
        if not current['apps'][name]['installed']:
            raise ValueError('Finish installing the app first; an existing incomplete folder needs an administrator to check it.')
        if current['apps'][name]['recovery']:
            raise ValueError('The Claude update has not finished. Check the log and recover first.')
        named_profiles = name == 'chrome' and (HOME / '.harbor-accounts/browsers.json').exists()
        if not named_profiles and APP_CLASSES[name] in tree():
            i3('[class="^' + APP_CLASSES[name].replace('.', '[.]') + '$"] focus')
        else:
            launcher = 'sandbox-browser' if name == 'chrome' else 'sandbox-claude-desktop'
            i3(destination + '; exec --no-startup-id /config/.local/bin/' + launcher)
    elif action == 'open-accounts':
        if native_apps() or not (HOME / '.local/bin/harbor-accounts').is_file():
            raise ValueError('Accounts requires the Webtop desktop helpers.')
        i3('exec --no-startup-id /config/.local/bin/harbor-accounts panel')
    elif action == 'open-terminal':
        i3('exec --no-startup-id /config/.local/bin/sandbox-terminal')
    elif action.startswith('workspace-'):
        name = 'chrome' if action == 'workspace-browser' else 'claude'
        i3('workspace number ' + APP_WORKSPACES[name])
    elif action in {'install-chrome', 'install-claude'}:
        name = action.removeprefix('install-')
        subprocess.run(['/usr/bin/python3', str(LIB / 'install-proot-app.py'), name], check=True)
        if name == 'claude':
            subprocess.run(['/bin/bash', str(LIB / 'install-secret-service.sh')], check=True)
    elif action == 'setup-keyring':
        app = status()['apps']['claude']
        if not app['installed'] or app['running'] or app['recovery']:
            raise ValueError('Finish installing or recovering Claude and quit it normally before setting up the keyring.')
        subprocess.run(['/bin/bash', str(LIB / 'install-secret-service.sh')], check=True)
    elif action in {'check-claude-update', 'update-claude'}:
        arguments = ['/usr/bin/python3', str(LIB / 'update-claude.py')]
        if action == 'check-claude-update':
            arguments.append('--check')
        elif not pinned_update:
            if (claude_update_status(status()['apps']['claude']['version'])[1] or {}).get('state') == 'review':
                raise ClaudeUpdateFailure(CLAUDE_UPDATE_FAILURES[84])
            arguments.append('--apply-checked')
        try:
            subprocess.run(arguments, check=True)
        except subprocess.CalledProcessError as error:
            if error.returncode == 75 and action == 'update-claude' and not pinned_update:
                return 'Download paused. Resume when ready.'
            if not pinned_update and error.returncode in CLAUDE_UPDATE_FAILURES:
                raise ClaudeUpdateFailure(CLAUDE_UPDATE_FAILURES[error.returncode]) from error
            raise
        if action == 'check-claude-update':
            if (HOME / '.cache/sandbox-claude-update/candidate.json').is_file():
                return 'Update available. Save your work before starting it.'
            return 'Claude Desktop is up to date.'
    elif action == 'update-claude-code':
        if not claude_code_version():
            raise ValueError('No updatable native Claude Code install detected.')
        subprocess.run([str(HOME / '.local/bin/claude'), 'update'], cwd=HOME,
                       check=True, timeout=900)
    else:
        raise ValueError('Unknown desktop action')


def pause_claude_download():
    cache = HOME / '.cache/sandbox-claude-update'
    current = status()
    if not current['claude_download_pausable']:
        raise RuntimeError('There is no Claude Desktop download to pause.')
    try:
        token = (cache / 'active-transfer').read_text()
    except FileNotFoundError:
        raise RuntimeError('The download has already finished.') from None
    if not re.fullmatch(r'[a-f0-9]{32}', token):
        raise RuntimeError('The download is not ready to pause.')
    (cache / 'pause-transfer').write_text(token)


def install(app, supervisor, api_prefix):
    from aiohttp import web

    def guard(request, mutation=False):
        if supervisor._viewer_ceiling(request):
            raise web.HTTPForbidden(text='Desktop control permission required')
        if request.headers.get('Sec-Fetch-Site') in {'cross-site', 'same-site'}:
            raise web.HTTPForbidden(text='Same-origin access required')
        if mutation and (request.headers.get('X-Harbor-Action') != '1' or request.content_type != 'application/json'):
            raise web.HTTPForbidden(text='Panel operation request required')

    async def get_status(request):
        guard(request)
        return web.json_response(await asyncio.to_thread(status), headers={'Cache-Control': 'no-store'})

    async def action(request):
        guard(request, mutation=True)
        data = await request.content.read(257)
        if len(data) > 256:
            raise web.HTTPBadRequest(text='Request too large')
        try:
            value = json.loads(data)
            if not isinstance(value, dict) or set(value) != {'action'} or not isinstance(value['action'], str) or value['action'] not in ACTIONS | {'pause-claude-download'}:
                raise ValueError()
        except (ValueError, UnicodeError):
            raise web.HTTPBadRequest(text='Unknown operation')
        try:
            if value['action'] == 'pause-claude-download':
                await asyncio.to_thread(pause_claude_download)
            else:
                await asyncio.to_thread(start, value['action'])
        except RuntimeError as error:
            raise web.HTTPConflict(text=str(error))
        except (ValueError, OSError):
            raise web.HTTPServiceUnavailable(text='Cannot start the operation. Check the desktop user and install tools.')
        return web.json_response({'accepted': True}, status=202, headers={'Cache-Control': 'no-store'})

    app.router.add_get(api_prefix + '/api/desktop-controls/status', get_status)
    app.router.add_post(api_prefix + '/api/desktop-controls/action', action)


def open_browser_shortcut():
    try:
        start('open-browser')
    except RuntimeError as error:
        message = str(error)
    except (ValueError, OSError):
        message = 'Could not start Chrome. Check Harbor actions and the launcher.'
    else:
        return 0
    subprocess.run(['xmessage', '-center', message], check=False)
    return 1


if __name__ == '__main__':
    # The inherited fd holds the operation lock even if Selkies restarts.
    os.umask(0o077)
    if sys.argv[1:] == ['open-browser'] and native_apps():
        sys.exit(open_browser_shortcut())
    action, descriptor = sys.argv[1:]
    with os.fdopen(int(descriptor), 'a'):
        job = {'action': action, 'state': 'running', 'started': int(time.time())}
        try:
            if os.geteuid() == 0:
                raise ValueError('Run as the ordinary desktop user')
            message = perform(action) or ('Claude Code update check finished. The installed version is used on next launch.'
                       if action == 'update-claude-code' else 'Done. Open the app and check its interface.')
            job.update(state='succeeded', message=message)
        except Exception as error:
            print(str(error), flush=True)
            message = (str(error) if isinstance(error, ClaudeUpdateFailure)
                       else 'Operation failed. Check the log; it will not retry automatically.')
            job.update(state='failed', message=message)
        write_job(job)
