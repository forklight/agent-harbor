"""Manage a single CPU deployment on the local Ubuntu host."""
import argparse
import fcntl
import getpass
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from prepare import prepare, read_env, render
import control
import acceptance
import offline
import launch_result
import probe_host
import private_check
import resources
import snapshot
import rollback
import verify
from verify import private_route

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ('firewall', 'singbox', 'webtop')
COMMANDS = {
    'acceptance': 'compare data and runtime state on a separate acceptance host before and after reboot; does not reboot',
    'control': 'start the private task interface on the host; query and diagnostics only by default',
    'capabilities': 'list supported commands and install parameters',
    'init': 'prepare private configuration only; does not start services',
    'install': 'install or continue the current CPU workstation deployment',
    'status': 'show the state of the three containers in this folder',
    'resources': 'read-only sample of workspace container CPU, memory and whole-Linux memory',
    'start': 'start an existing workstation',
    'stop': 'stop this container group; save your work first',
    'doctor': 'host preflight; optionally static, local runtime or full network acceptance',
    'open': 'check local state and show the private access address',
    'app': 'view, install or update apps, or roll back Claude offline',
    'update': 'update only the named app to the version pinned in the repository',
    'backup': 'copy a stopped workstation to a new private folder',
    'restore': 'restore a private snapshot to a new folder without starting services',
    'uninstall': 'after confirmation, remove only the containers of the stopped workstation and keep data',
}
APP_ACTIONS = ('status', 'browser-check', 'install-chrome', 'install-claude', 'setup-keyring', 'update-claude', 'rollback-claude', 'abort-rollback')
FIELDS = {
    'EGRESS_MODE': 'Egress mode: direct or shadowsocks',
    'EGRESS_SERVER_IP': 'Proxy IPv4', 'EGRESS_SERVER_PORT': 'Proxy TCP port',
    'SS_PASSWORD': 'Proxy key', 'DNS_UPSTREAM_IP': 'DNS resolver IPv4',
    'DNS_UPSTREAM_PORT': 'DNS TCP port', 'SANDBOX_TZ': 'Desktop timezone',
    'EXPECTED_EGRESS_IP': 'Expected public IPv4 (may be empty)',
    'SANDBOX_UID': 'Desktop UID', 'SANDBOX_GID': 'Desktop GID',
}


class Failure(Exception):
    def __init__(self, code, hint):
        super().__init__(hint)
        self.code = code


def progress(args, step):
    event = {'command': args.command, 'step': step}
    print(json.dumps(event) if args.json else step, file=sys.stderr, flush=True)


def run(*args, timeout=30, stdin=None):
    try:
        return subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=timeout, stdin=stdin,
                              env={'PATH': os.environ['PATH'], 'HOME': str(Path.home())})
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Failure('command_unavailable', 'Check local dependencies and task state; continue once the command is no longer running.') from error


def docker(*args, timeout=30, stdin=None):
    prefix = [] if os.geteuid() == 0 else ['sudo', '-n']
    return run(*prefix, 'docker', '--host=unix:///var/run/docker.sock', *args, timeout=timeout, stdin=stdin)


def compose(*args, timeout=30):
    return docker('compose', '--env-file', '.env', '-f', 'compose.yaml', *args, timeout=timeout)


PROXY_ONLY = ('EGRESS_SERVER_IP', 'SS_PASSWORD')


def validate(values):
    defaults = read_env(ROOT / '.env.example')
    # EGRESS_MODE may be absent from a .env written before direct mode; it then means shadowsocks.
    if set(values) | {'EGRESS_MODE'} != set(defaults) or any(values[key] != defaults[key] for key in defaults.keys() - FIELDS.keys()):
        raise Failure('template', 'Use the complete default template and keep the pinned images, protocol and file folders.')
    if not all(isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_./+=-]*', value) for key, value in values.items() if key in FIELDS):
        raise Failure('format', 'Check the field characters. Spaces, variable substitution and multi-line values are not accepted.')
    if values['EGRESS_SERVER_PORT'].lstrip('0') == '53':
        raise Failure('port', 'The firewall rejects direct DNS; do not use proxy port 53.')
    try:
        return render(ROOT, values)
    except (ValueError, KeyError, OSError) as error:
        raise Failure('configuration', 'Check the egress mode, IPv4 addresses, ports, timezone and non-root UID/GID. '
                      'Shadowsocks needs a proxy IPv4 and 16-byte Base64 key; direct mode needs both left empty.') from error


def configure(stream):
    target = ROOT / '.env'
    if target.exists() or target.is_symlink():
        raise Failure('exists', '.env already exists and is not overwritten; check it, then install directly.')
    values = read_env(ROOT / '.env.example')
    if os.getuid():
        values.update(SANDBOX_UID=str(os.getuid()), SANDBOX_GID=str(os.getgid()))
    if stream:
        supplied = json.load(sys.stdin)
        if not isinstance(supplied, dict) or supplied.keys() - FIELDS.keys():
            raise Failure('fields', 'Only the JSON fields listed in the install guide are accepted.')
        if 'EGRESS_MODE' not in supplied and any(key in supplied for key in PROXY_ONLY):
            # Callers written before direct mode existed send proxy fields without a mode.
            supplied = {'EGRESS_MODE': 'shadowsocks'} | supplied
        values.update(supplied)
    else:
        if not sys.stdin.isatty():
            raise Failure('terminal', 'Enter values in a terminal, or pass JSON with --stdin.')
        for key, label in FIELDS.items():
            if key in PROXY_ONLY + ('EGRESS_SERVER_PORT',) and values['EGRESS_MODE'] != 'shadowsocks':
                continue
            if key == 'SS_PASSWORD':
                values[key] = getpass.getpass(label + ': ')
            else:
                default = '' if key == 'EGRESS_SERVER_IP' else values[key]
                print(f'{label} [{default}]: ', end='', file=sys.stderr, flush=True)
                values[key] = input() or default
    validate(values)
    with tempfile.NamedTemporaryFile(mode='w', dir=ROOT / '.harbor') as output:
        output.writelines(f'{key}={value}\n' for key, value in values.items())
        output.flush()
        os.link(output.name, target)


def configuration(root=None):
    target = (root or ROOT) / '.env'
    if target.is_symlink() or not target.is_file() or target.stat().st_mode & 0o077:
        raise Failure('private_env', 'Run ./harbor init first; an existing .env must be a private regular file (600).')
    values = read_env(target)
    allowed = {f'{key}={value}' for key, value in values.items()}
    if any(line and not line.startswith('#') and line not in allowed for line in target.read_text().splitlines()):
        raise Failure('syntax', 'Use the unquoted KEY=value format the wizard generates.')
    return values, validate(values)


def egress_state():
    journal = ROOT / '.harbor/egress.json'
    if journal.is_symlink():
        return 'pending'
    if not journal.exists():
        return 'none'
    if journal.is_file() and not journal.stat().st_mode & 0o077:
        try:
            record = json.loads(journal.read_text())
            if isinstance(record, dict) and record.get('phase') == 'previous':
                return 'previous'
        except (OSError, ValueError):
            pass
    return 'pending'


def host_checks(native=False):
    linux = platform.system() == 'Linux'
    release = platform.freedesktop_os_release() if linux else {}
    checks = {'ubuntu_24_04_x86_64': release.get('ID') == 'ubuntu' and release.get('VERSION_ID') == '24.04' and platform.machine() == 'x86_64',
              'disk_10_gib': shutil.disk_usage(ROOT).free >= 10 * 1024**3,
              'tailscale_cli': bool(shutil.which('tailscale')),
              'curl': bool(shutil.which('curl')),
              'cpu_template': not (ROOT / 'compose.override.yaml').exists()}
    if native:
        del checks['ubuntu_24_04_x86_64']
        checks['ubuntu_24_04_arm64'] = (release.get('ID') == 'ubuntu' and release.get('VERSION_ID') == '24.04'
                                       and platform.machine() == 'aarch64' and os.geteuid() != 0)
    if checks.get('ubuntu_24_04_x86_64') or checks.get('ubuntu_24_04_arm64'):
        for name, args in [('engine', ('info', '--format', '{{.ServerVersion}}')), ('compose', ('compose', 'version'))]:
            try:
                checks[name] = docker(*args).returncode == 0
            except Failure:
                checks[name] = False
        if native:
            version = docker('version', '--format', '{{.Server.Version}} {{.Server.Arch}}')
            checks['native_engine'] = version.returncode == 0 and version.stdout.strip() == '29.5.2 arm64'
    return checks


def inventory():
    result = docker('ps', '-a', '--format', '{{.Names}}\t{{.State}}\t{{.Label "com.docker.compose.project"}}\t{{.Label "com.docker.compose.project.working_dir"}}\t{{.Label "com.docker.compose.service"}}')
    if result.returncode:
        raise Failure('inventory', 'Cannot read local containers. Check Docker permissions.')
    states = {}
    for line in result.stdout.splitlines():
        name, state, project, folder, service = line.split('\t')
        if project != 'browser-sandbox' and name not in {'sandbox-' + item for item in SERVICES}:
            continue
        if project != 'browser-sandbox' or folder != str(ROOT) or service not in SERVICES or name != 'sandbox-' + service:
            raise Failure('conflict', 'Another deployment uses the same project or container names. Refusing to proceed.')
        states[service] = state
    return states


def require_stopped():
    if any(state not in ('exited', 'created') for state in inventory().values()):
        raise Failure('online', 'Save your work and run ./harbor stop first, and make sure all containers have stopped.')


def browser_check(report):
    read_apps(report)
    chrome = report['chrome']
    spec = json.loads((ROOT / 'apps.lock.json').read_bytes())['chrome']
    checks = report['checks']
    checks['desktop_ready'] = report['desktop_ready'] and not report['busy']
    checks['chrome_installed'] = chrome['installed'] and chrome['version'] == spec['observed_package_version']
    checks['chrome_window'] = chrome['running']
    checks['chrome_first_run_clear'] = not chrome.get('first_run')
    if checks['chrome_installed']:
        checks.update(verify.chrome_files(ROOT, spec))
    if chrome.get('first_run'):
        raise Failure('chrome_first_run', 'The user must review the Chrome first-run terms in the workspace themselves, then check the browser again.')
    if not all(checks.values()):
        raise Failure('browser_not_ready', 'Check the Chrome install, version and policy; open Chrome on the workspace desktop and try again.')
    report['next'] = 'A Chrome window was detected in the workspace. The user completes email verification and authorization themselves; sign-in was not checked.'


def applications(args, report, states):
    if states != dict.fromkeys(SERVICES, 'running'):
        raise Failure('offline', 'First confirm the three containers are running and the workstation is ready.')
    if args.action == 'browser-check':
        diagnostic('local', report)
        browser_check(report)
        return
    runner = ('exec', '-u', 'abc', 'sandbox-webtop', '/usr/bin/python3',
              '/opt/agent-harbor/notifications/manage.py')
    if args.action != 'status':
        sources = {
            'install-chrome': ('tools/install-proot-app.py', 'apps.lock.json'),
            'install-claude': ('tools/install-proot-app.py', 'apps.lock.json', 'tools/install-secret-service.sh'),
            'setup-keyring': ('tools/install-secret-service.sh',),
            'update-claude': ('tools/update-claude.py', 'claude-update.lock.json'),
        }
        expected = {}
        for name in sources[args.action]:
            folder = 'lib' if name.startswith('tools/') else 'share'
            key = f'.local/{folder}/sandbox/{Path(name).name}'
            expected[key] = hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
        progress(args, args.action)
        if args.action == 'install-chrome' and args.offline:
            spec = json.loads((ROOT / 'apps.lock.json').read_bytes())['chrome']
            name = spec['layer_digest'][7:]
            try:
                layer = offline.verified(args.offline, name, name)
                if layer.stat().st_size != spec['layer_size']:
                    raise ValueError('Layer size mismatch')
            except (ValueError, OSError) as error:
                raise Failure('chrome_bundle', 'Complete the Chrome offline layer with the same-version download tool; no network was attempted.') from error
            with layer.open('rb') as source:
                result = docker('exec', '-i', *runner[1:], args.action, json.dumps(expected), '--offline-stdin',
                                stdin=source, timeout=3600)
        else:
            result = docker(*runner, args.action, json.dumps(expected), timeout=3600)
        if result.returncode:
            raise Failure('application', 'Check desktop readiness, the operation lock, installer digests and app state. If an update fails, check the backup first; do not retry over it.')
        report['steps'].append(args.action)
    read_apps(report)
    if args.action == 'update-claude' and report['claude']['version'] != json.loads((ROOT / 'claude-update.lock.json').read_text())['version']:
        raise Failure('app_version', 'The app version is below the pinned value. Check the update and backup.')
    if args.action.startswith('install-') and not report[args.action.removeprefix('install-')]['installed']:
        raise Failure('app_layer', 'No complete app layer detected. Check install progress and logs.')
    if args.action in ('install-claude', 'setup-keyring') and not report['keyring']:
        raise Failure('keyring', 'The keyring is not fully installed. Close Claude, then check.')


def read_apps(report):
    result = docker('exec', '-u', 'abc', 'sandbox-webtop', '/usr/bin/python3',
                    '/opt/agent-harbor/notifications/manage.py', 'status')
    if result.returncode:
        raise Failure('app_status', 'Cannot read desktop app state. Check containers and tool versions.')
    status = json.loads(result.stdout)
    for name in ('chrome', 'claude'):
        app = status['apps'][name]
        report[name] = {key: app[key] is True for key in ('installed', 'running', 'recovery', 'present')}
        version = app.get('version')
        report[name]['version'] = version if isinstance(version, str) and re.fullmatch(r'[0-9][a-zA-Z0-9.+:~-]{0,63}', version) else None
    report['chrome']['first_run'] = status['apps']['chrome'].get('first_run') is True
    for key in ('busy', 'keyring', 'desktop_ready'):
        report[key] = status[key] is True


def seed(values, fingerprint, marker, data, proxy):
    pending = marker.parent / 'pending'
    if pending.is_symlink() or (marker.parent / 'home').exists():
        raise Failure('existing', 'Check the staging area. Existing data is not taken over.')
    if os.getuid() and (int(values['SANDBOX_UID']), int(values['SANDBOX_GID'])) != (os.getuid(), os.getgid()):
        raise Failure('owner', 'Use the non-root UID/GID of the current host administrator.')
    if not pending.exists():
        if data.exists() or proxy.exists():
            raise Failure('existing', 'Only clean installs are supported; refusing to overwrite an existing environment.')
        with tempfile.TemporaryDirectory(dir=marker.parent) as temp:
            stage = Path(temp) / 'pending'
            stage.mkdir(mode=0o700)
            home = stage / 'home'
            prepare(ROOT, data=home, target=stage / 'proxy')
            home.chmod(0o700)
            (stage / 'install').write_text(fingerprint)
            (stage / 'inode').write_text(str(home.stat().st_ino))
            stage.rename(pending)
    if any(path.is_symlink() for path in pending.iterdir()) or (pending / 'install').read_text() != fingerprint:
        raise Failure('changed', 'The staging area changed. Check the configuration and delivered version first.')
    if proxy.exists():
        if not proxy.samefile(pending / 'proxy'):
            raise Failure('existing', 'The proxy configuration was not generated by this install.')
    else:
        os.link(pending / 'proxy', proxy)
    home = pending / 'home'
    if home.exists() and not data.exists():
        home.rename(data)
    if home.exists() or not data.is_dir() or str(data.stat().st_ino) != (pending / 'inode').read_text():
        raise Failure('existing', 'The data folder does not match the staging record. Install stopped.')
    os.link(pending / 'install', marker)
    for name in ('install', 'proxy', 'inode'):
        (pending / name).unlink()
    pending.rmdir()


def start_native(values):
    def checked(*arguments):
        result = docker(*arguments)
        if result.returncode:
            raise Failure('native_start', 'Cannot confirm container state. Check status first; do not rebuild the firewall on its own.')
        return result.stdout

    def inspect():
        containers = json.loads(checked('inspect', *['sandbox-' + name for name in SERVICES]))
        checks = verify.container_checks(ROOT, values, containers)
        for key in ('all_containers_running', 'firewall_healthy'):
            checks.pop(key)
        if not containers[0]['State']['Running']:
            checks.pop('loopback_publish_only')
        bindings = containers[0]['HostConfig'].get('PortBindings')
        if (not all(checks.values()) or not verify.native_restart_disabled(containers)
                or bindings != {'3001/tcp': [{'HostIp': '127.0.0.1', 'HostPort': '3001'}]}
                or not verify.native_files(ROOT, containers[2])
                or any(item['State']['Status'] not in ('created', 'exited', 'running') for item in containers)):
            raise Failure('native_policy', 'Start policy, workspace or network configuration does not match. Check the original deployment; existing containers are not rewritten.')
        return containers

    containers = inspect()
    firewall, proxy, desktop = containers
    identities = [item['Id'] for item in containers]
    if not firewall['State']['Running']:
        if proxy['State']['Running'] or desktop['State']['Running']:
            raise Failure('native_start', 'The firewall is stopped but dependent services are still running. Save your work and stop the whole service group first.')
        checked('start', firewall['Id'])
    deadline = time.monotonic() + 45
    for index in (1, 2):
        while True:
            current = inspect()
            if ([item['Id'] for item in current] != identities
                    or not all(item['State']['Running'] for item in current[:index])):
                raise Failure('native_start', 'Container state changed during startup. Startup stopped.')
            health = current[0]['State'].get('Health', {}).get('Status')
            if health == 'healthy':
                break
            if health != 'starting' or time.monotonic() >= deadline:
                raise Failure('native_firewall', 'The firewall is not ready. Dependent services are not started.')
            time.sleep(1)
        ipv4 = checked('exec', firewall['Id'], 'iptables', '-S', 'OUTPUT')
        ipv6 = checked('exec', firewall['Id'], 'ip6tables', '-S', 'OUTPUT')
        if not verify.firewall_matches(ROOT, values, ipv4, ipv6):
            raise Failure('native_firewall', 'Firewall rules do not match the current configuration. Dependent services are not started.')
        if not current[index]['State']['Running']:
            checked('start', identities[index])


def deploy(args, report):
    command = args.command
    values, expected = configuration()
    data = ROOT / 'webtop-data'
    proxy = ROOT / 'config/sing-box.json'
    marker = ROOT / '.harbor/install'
    fingerprint = snapshot.fingerprint(ROOT)
    states = inventory()
    native = getattr(args, 'experimental_arm64', False)
    if native:
        active = docker('ps', '-a', '--format', '{{.Names}}')
        if active.returncode:
            raise Failure('inventory', 'Cannot confirm whether native apps are still running.')
        sessions = sorted(set(active.stdout.splitlines()) & {'harbor-native-chrome', 'harbor-native-claude'})
        report['native_sessions'] = sessions
        if sessions and command not in ('status', 'resources'):
            raise Failure('native_busy', 'Save your work and quit native apps before operating on the base.')
    if command == 'status':
        report['services'] = {name: states.get(name, 'absent') for name in SERVICES}
        report['rollback_pending'] = rollback.pending(ROOT).exists()
        report['egress_change'] = egress_state()
        if native:
            report['last_failures'] = launch_result.read(ROOT / '.harbor')
            from native_session import session_status
            report['native_apps'] = {
                app: session_status(app) if 'harbor-native-' + app in sessions else {'state': 'absent', 'passed': False}
                for app in ('chrome', 'claude')
            }
        return
    if data.is_symlink() or proxy.is_symlink() or marker.is_symlink():
        raise Failure('symlink', 'Refusing to deploy through a symlink.')
    if command == 'stop':
        if not marker.is_file():
            raise Failure('unmanaged', 'Refusing to stop a workstation not managed by the wizard.')
        if states and compose('stop', timeout=120).returncode:
            raise Failure('stop', 'Stop failed. Check container state.')
        require_stopped()
        return
    if marker.exists() and marker.read_text() != fingerprint:
        raise Failure('changed', 'Configuration or delivered files changed. Check the backup and upgrade process first.')
    if command == 'app' and args.action == 'abort-rollback':
        if not marker.is_file():
            raise Failure('unmanaged', 'Only the rollback of the current managed workstation can be undone.')
        rollback.abort(ROOT, require_stopped)
        report['steps'].append('abort-rollback')
        return
    if rollback.pending(ROOT).exists() or rollback.pending(ROOT).is_symlink():
        raise Failure('rollback_pending', 'The switch has not finished. Stay stopped, check, then run ./harbor app abort-rollback.')
    if command == 'install' and not marker.exists():
        if states or (ROOT / 'native-data').exists() or (ROOT / 'native-data').is_symlink():
            raise Failure('existing', 'Only clean installs are supported; refusing to overwrite an existing environment.')
        progress(args, 'prepare')
        seed(values, fingerprint, marker, data, proxy)
        report['steps'].append('prepared')
    if not marker.exists():
        raise Failure('unmanaged', 'Only a workstation installed by this wizard can be started.')
    if not (data / '.local/bin').is_dir() or not proxy.is_file() or proxy.stat().st_mode & 0o077 or proxy.read_text() != expected:
        raise Failure('drift', 'The data folder or proxy configuration is missing, inconsistent or too permissive. Check against the backup; do not overwrite.')
    if command == 'acceptance':
        if states != dict.fromkeys(SERVICES, 'running'):
            raise Failure('offline', 'Not all services were seen running. Record the actual state; do not start automatically.')
        acceptance.collect(ROOT, args, report, fingerprint, diagnostic, read_apps)
        return
    if command == 'resources':
        try:
            report['resources'] = resources.sample(docker, inventory, SERVICES, args.samples, ROOT if native else None)
            if native:
                report['native_sessions'] = ['harbor-native-' + app for app in ('chrome', 'claude')
                                             if app in report['resources']['summary']]
        except (OSError, ValueError, KeyError) as error:
            raise Failure('resources', 'Could not get a complete sample. Check that the base and app sessions are stable and Docker stats permissions.') from error
        return
    if command == 'open':
        if states != dict.fromkeys(SERVICES, 'running'):
            raise Failure('offline', 'The workstation is not running. Check status first.')
        diagnostic('local', report)
        result = run('tailscale', 'serve', 'status', '--json')
        if result.returncode:
            raise Failure('serve', 'Check the local Tailscale Serve state and read permissions.')
        checks, url = private_route(json.loads(result.stdout))
        report['checks'].update(checks)
        if not url:
            raise Failure('serve', 'No unique private HTTPS entry found. Check Serve routes and Funnel state.')
        report['url'] = url
        return
    if command == 'uninstall':
        if not args.confirm:
            raise Failure('confirmation', 'Back up and stop the workstation first; add --confirm once you accept that only this container group is removed.')
        require_stopped()
        if states:
            progress(args, 'remove_containers')
            if compose('rm', '-f', *[name for name in SERVICES if name in states], timeout=120).returncode or inventory():
                raise Failure('uninstall', 'Could not confirm all containers were removed. Check status; the work folder is not deleted.')
            report['steps'].append('remove_containers')
        report['next'] = 'Workstation containers removed. Data, configuration, images, networks and access settings are kept; check the private entry separately.'
        return
    if command == 'backup':
        progress(args, 'snapshot')
        report['snapshot'] = snapshot.backup(ROOT, args.target, require_stopped)
        report['next'] = 'Private copy verified. Keep it private and rehearse restore in a separate folder.'
        return
    if command in ('app', 'update'):
        if args.action == 'rollback-claude':
            progress(args, args.action)
            report['rollback'] = rollback.apply(ROOT, args.source, require_stopped)
            report['steps'].append(args.action)
            report['next'] = 'App layer switched; still stopped. After starting, check versions, sign-in and files.'
            return
        applications(args, report, states)
        return
    if command != 'install' and set(states) != set(SERVICES):
        raise Failure('incomplete', 'Containers are incomplete. Check status, then continue install.')
    progress(args, 'config')
    if compose('config', '--quiet').returncode:
        raise Failure('config', 'Check the Compose configuration.')
    report['steps'].append('config')
    steps = []
    if command == 'install' and args.offline and set(states) != set(SERVICES):
        def offline_step(name):
            progress(args, name)
            report['offline_stage'] = name

        try:
            offline.install(ROOT, args.offline, values, docker, compose, offline_step, 'arm64' if native else 'amd64')
        except (OSError, ValueError, KeyError) as error:
            raise Failure('offline_install', 'Check offline folder integrity, Docker image storage and the current stage; it will not fall back to pulling online.') from error
        report['steps'].append('offline_install')
    elif command == 'install' and set(states) != set(SERVICES):
        steps.extend([('pull', ['pull', 'singbox', 'webtop']), ('build', ['build', 'firewall']),
                      ('up', ['up', '-d', '--no-recreate'])])
    elif any(state != 'running' for state in states.values()):
        if native:
            progress(args, 'start')
            start_native(values)
            report['steps'].append('start')
        else:
            steps.append(('start', ['start']))
    for name, arguments in steps:
        progress(args, name)
        if compose(*arguments, timeout=1800).returncode:
            raise Failure(name, 'Check Docker, disk and image access; check status, then retry the original command.')
        report['steps'].append(name)
    report['services'] = inventory()
    if report['services'] != dict.fromkeys(SERVICES, 'running'):
        raise Failure('startup', 'Not all containers are running. Check the local Compose logs.')
    report['next'] = 'Base running. Run ./harbor doctor --local first; before signing in, install and open Chrome in the workspace, then run ./harbor app browser-check.'
    if native:
        report['next'] = 'Experimental base running; apps not accepted yet. Run ./harbor doctor --experimental-arm64 --local first.'


def diagnostic(mode, report):
    checks = report['checks']
    report['mode'] = mode
    flags = [] if mode == 'runtime' else ['--' + mode]
    result = run(sys.executable, 'tools/verify.py', '--json', *flags, timeout=180)
    summary = json.loads(result.stdout) if result.stdout else {}
    checks.update(summary.get('results', {}))
    if mode == 'egress':
        for key in verify.egress_required(read_env(ROOT / '.env')):
            checks[key] = checks.get(key) is True
    checks[mode] = result.returncode == 0 and summary.get('mode') == mode and summary.get('passed') is True and all(checks.values())
    if not checks[mode]:
        raise Failure(mode, 'Check the failed items, container readiness and network isolation. Full acceptance also needs Serve; the local check does no public probing.')


def execute(args, report):
    checks = report['checks']
    checks['integrity'] = run(sys.executable, 'tools/verify.py', '--static').returncode == 0
    if not checks['integrity']:
        raise Failure('integrity', 'Delivered files failed verification. Check against a trusted source; do not just refresh the digests.')
    if args.command == 'control':
        if os.geteuid() == 0:
            raise Failure('operator', 'Start as a regular host administrator, not root.')
        control.serve(ROOT, args.allow)
        return
    if args.command == 'capabilities':
        report.update(schema=1, commands=COMMANDS, app_actions=APP_ACTIONS,
                      install={'host': 'ubuntu-24.04-x86_64', 'profile': 'cpu', 'protocol': '2022-blake3-aes-128-gcm',
                               'egress_modes': ['direct', 'shadowsocks'], 'default_egress_mode': 'direct',
                               'fields': list(FIELDS), 'input': 'stdin-json',
                               'required': {'direct': [], 'shadowsocks': ['EGRESS_MODE', 'EGRESS_SERVER_IP', 'SS_PASSWORD']},
                               'offline': '--offline DIRECTORY', 'required_apps': ['chrome'],
                               'browser_check': 'app browser-check', 'chrome_offline': 'app install-chrome --offline DIRECTORY'},
                      doctor={'--static': 'files', '--local': 'local-only', '--egress': 'public-probes-without-serve',
                              '--runtime': 'public-probes-and-serve'},
                      versions={'claude_update': json.loads((ROOT / 'claude-update.lock.json').read_text())['version']})
        return
    if args.command == 'init':
        configure(args.stdin)
        return
    if args.command == 'restore':
        progress(args, 'restore')
        loader = private_check.load if args.archive else None
        report['snapshot'] = snapshot.restore(ROOT, args.source, args.target, configuration, loader)
        report['next'] = 'Restored to a separate folder; services not started. Check permissions, files and host, then run install.'
        return
    if args.command == 'doctor' and args.static:
        return
    if args.command not in ('status', 'stop') and egress_state() == 'pending':
        raise Failure('egress_pending', 'The egress change has not finished. Restore the previous egress first; do not reinstall.')
    if getattr(args, 'experimental_arm64', False):
        if args.command == 'install' and not args.offline:
            raise Failure('native_offline', 'An experimental ARM64 install requires an --offline folder; it does not fall back to an online install.')
        if args.command == 'doctor' and args.runtime:
            raise Failure('native_local', 'On ARM64, use --local for local diagnostics, or --egress to verify public egress separately.')
        checks.update(host_checks(native=True))
    else:
        checks.update(host_checks())
    needs_serve = args.command == 'open' or (args.command in ('doctor', 'acceptance') and args.runtime)
    if not needs_serve:
        checks.pop('tailscale_cli', None)
    if args.command in ('status', 'resources', 'stop', 'backup', 'uninstall') or (args.command == 'app' and args.action in ('rollback-claude', 'abort-rollback')):
        for key in ('disk_10_gib', 'curl', 'cpu_template'):
            checks.pop(key, None)
    if args.command == 'doctor':
        mode = 'local' if args.local else 'egress' if args.egress else 'runtime' if args.runtime else None
        if (ROOT / '.env').exists():
            configuration()
            checks['configuration'] = True
        elif all(checks.values()) and not mode:
            report['next'] = ('Separate test guest only: ./harbor install --experimental-arm64 --offline DIRECTORY'
                              if args.experimental_arm64 else 'For a first install, run ./harbor install.')
        if mode and all(checks.values()):
            if not checks.get('configuration') or set(inventory()) != set(SERVICES):
                raise Failure('missing', 'Finish the deployment first.')
            diagnostic(mode, report)
    if not all(checks.values()):
        raise Failure('preflight', 'Check the Ubuntu version, free space, dependencies, CPU template and sudo -v authorization; see the troubleshooting guide for runtime items.')
    if args.command == 'install' and not (ROOT / '.env').exists():
        configure(args.stdin)
    elif args.command == 'install' and args.stdin:
        raise Failure('exists', 'Configuration already exists; drop --stdin to continue the install.')
    if args.command != 'doctor':
        deploy(args, report)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest='command', required=True)
    for name, description in COMMANDS.items():
        command = commands.add_parser(name, help=description, description=description, allow_abbrev=False)
        command.add_argument('--json', action='store_true')
        if name in ('install', 'doctor', 'status', 'resources', 'start', 'stop', 'backup', 'uninstall'):
            command.add_argument('--experimental-arm64', action='store_true', help='separate Ubuntu ARM64 test guest only; not official support')
        if name == 'acceptance':
            command.add_argument('phase', choices=['before-reboot', 'after-reboot'])
            command.add_argument('run_id', help='acceptance run ID; use the same value both times, e.g. test-01')
            command.add_argument('--runtime', action='store_true', help='also check Serve and run public probes; needs separate authorization')
        if name == 'control':
            command.add_argument('--allow', action='append', choices=sorted(control.OPT_IN), default=[])
        if name == 'uninstall':
            command.add_argument('--confirm', action='store_true', help='remove only stopped Harbor containers; keep private data')
        if name == 'update':
            command.add_argument('component', choices=['claude'], help='apply the pinned Claude Desktop package only')
        if name == 'app':
            command.add_argument('action', choices=APP_ACTIONS)
            command.add_argument('source', nargs='?', type=Path, help='rollback-claude only: absolute path of the offline backup from before the update')
        if name == 'restore':
            command.add_argument('--archive', action='store_true', help='restore directly from your own trusted private .tar under its original name, without overwriting existing folders')
            command.add_argument('source', type=Path)
        if name in ('backup', 'restore'):
            command.add_argument('target', type=Path)
        if name in ('init', 'install'):
            command.add_argument('--stdin', action='store_true', help='read configuration JSON from stdin')
        if name == 'resources':
            command.add_argument('--samples', type=int, default=3, metavar='1..30')
        if name in ('install', 'app'):
            command.add_argument('--offline', type=Path, metavar='DIRECTORY', help='install the base or Chrome from a verified local folder, without falling back to downloading')
        if name == 'doctor':
            mode = command.add_mutually_exclusive_group()
            mode.add_argument('--static', action='store_true', help='only verify repository checksums')
            mode.add_argument('--local', action='store_true', help='check local containers and loopback without public probes or Serve')
            mode.add_argument('--egress', action='store_true', help='check local isolation, proxy IPv4 and blocked direct TCP without Serve')
            mode.add_argument('--runtime', action='store_true', help='include network probes and Serve checks')
    args = parser.parse_args()
    if args.command == 'resources' and not 1 <= args.samples <= 30:
        parser.error('Sample count must be between 1 and 30')
    if args.command == 'app' and args.offline and args.action != 'install-chrome':
        parser.error('Only install-chrome supports offline application installation')
    if args.command == 'acceptance' and not re.fullmatch('[a-z0-9][a-z0-9-]{0,31}', args.run_id):
        parser.error('Use a short lowercase alphanumeric run ID with optional hyphens')
    if args.command == 'app' and (args.action == 'rollback-claude') != (args.source is not None):
        parser.error('Only rollback-claude requires a snapshot directory')
    report = {'command': args.command, 'checks': {}, 'steps': [], 'ok': False}
    if args.command == 'update':
        args.action = 'update-claude'
        report['component'] = args.component
    try:
        os.umask(0o077)
        with (ROOT / 'checksums.sha256').open() as lock:
            if probe_host.is_wsl() and args.command not in ('capabilities', 'status', 'stop') and not (
                    args.command == 'doctor' and args.static):
                raise Failure('wsl_unverified', 'WSL has not passed runtime acceptance. Use the Windows lab preflight; do not deploy directly.')
            if args.command not in ('doctor', 'status', 'resources', 'open', 'capabilities', 'control'):
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                (ROOT / '.harbor').mkdir(mode=0o700, exist_ok=True)
            if (ROOT / '.harbor').is_symlink():
                raise Failure('symlink', 'Refusing a linked state folder.')
            execute(args, report)
        report['ok'] = True
    except Failure as error:
        report.update(error=error.code, hint=str(error))
    except snapshot.SnapshotError as error:
        report.update(error='snapshot', hint=str(error))
    except acceptance.EvidenceError as error:
        report.update(error='acceptance', hint=str(error))
    except BlockingIOError:
        report.update(error='busy', hint='Another management operation is running. Check status later.')
    except (OSError, ValueError, KeyError, TypeError, EOFError, KeyboardInterrupt):
        report.update(error='input_or_io', hint='Check input format, permissions and disk; continue once you have confirmed current progress.')
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        for name, description in report.get('commands', {}).items():
            print(f'{name:14} {description}')
        for key, value in report['checks'].items():
            print('PASS' if value else 'FAIL', key)
        for service, state in report.get('services', {}).items():
            print(service, state)
        for app, evidence in report.get('native_apps', {}).items():
            descriptions = {'absent': 'not started', 'ready': 'window and renderer isolation checks passed',
                            'awaiting_consent': 'review first-run terms on the desktop', 'unverified': 'not passed yet'}
            print(app, descriptions[evidence['state']])
            if evidence['state'] == 'absent' and app in report.get('last_failures', {}):
                print(app, 'last panel launch failure category:', report['last_failures'][app])
        if 'snapshot' in report:
            print(report['snapshot'])
        for service, metrics in report.get('resources', {}).get('summary', {}).items():
            print(service, 'median / peak', ' '.join(f"{key}: {value['median']} / {value['peak']}" for key, value in metrics.items()))
        if report.get('rollback_pending'):
            print('Rollback not finished. Stay stopped and check.')
        if 'rollback' in report:
            print(report['rollback'])
        if 'url' in report:
            print(report['url'])
        if args.command in ('app', 'update') and 'desktop_ready' in report:
            for name in ('chrome', 'claude', 'desktop_ready', 'busy', 'keyring'):
                print(name, report[name])
        print(report.get('hint') or report.get('next') or 'OK')
    return 0 if report['ok'] else 1
