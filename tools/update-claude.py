#!/usr/bin/env python3
"""Apply the repository-reviewed Claude package inside the existing user PRoot.

The desktop can check the official stable index before applying a specific package.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import signal
import shutil
import subprocess
import tempfile
import time
import urllib.request
import urllib.parse

HOME = Path('/config')
ROOT = HOME / 'proot-apps/ghcr.io_linuxserver_proot-apps_claude'
PROOT = str(HOME / '.local/bin/proot')
PACKAGE_PATH = '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin'
APT_BASE = 'https://downloads.claude.ai/claude-desktop/apt/stable/'
INDEX = 'dists/stable/main/binary-amd64/Packages'
CANDIDATE = '.cache/sandbox-claude-update/candidate.json'
REVIEW = '.cache/sandbox-claude-update/review.json'
PANEL_FAILURE = {
    'prepare': 80, 'check': 81, 'download': 82, 'verify': 83,
    'review': 84, 'quit': 85, 'backup': 86, 'install': 87,
}
REVIEWED_SCRIPTS = {
    'e16e367db914e2976f631c686d8faeb0572fc1f78382d10f33526883730c6dba': {
        'postinst': (
            '810054655fbf0321574724d9dc99fcd424923a894cd92f7dfd857ab48bf15134',
            '24b3ed401450bd32c39383357e69ef4ca32d7ff0aabc52bdb887622ac8b0cc38',
        ),
        'postrm': (
            '445ff0e96b370a0e11d24e172f7278ac38169c03a58bc9a6663f45b9d5c484d4',
            'c28cada3460d9decbebc47bf7451963e27f5b681afd79665c4c89d8af9771304',
        ),
    },
}


def official_open(url, offset=0):
    request = urllib.request.Request(url, headers={'Range': f'bytes={offset}-'} if offset else {})
    response = urllib.request.urlopen(request, timeout=25)
    if urllib.parse.urlsplit(response.geturl())[:2] != ('https', 'downloads.claude.ai'):
        response.close()
        raise ValueError('Unexpected Claude download destination.')
    return response


def candidate(index):
    releases = {}
    for paragraph in re.split(r'\n\s*\n', index):
        fields = dict(line.split(': ', 1) for line in paragraph.splitlines()
                      if line and not line[0].isspace() and ': ' in line)
        if fields.get('Package') != 'claude-desktop' or fields.get('Architecture') != 'amd64':
            continue
        version = fields.get('Version', '')
        if not re.fullmatch(r'\d+\.\d+\.\d+', version):
            continue
        filename = f'pool/main/c/claude-desktop/claude-desktop_{version}_amd64.deb'
        digest = fields.get('SHA256', '')
        size = int(fields.get('Size', '0'))
        if fields.get('Filename') != filename or not re.fullmatch(r'[a-f0-9]{64}', digest) or not 0 < size <= 1024**3:
            raise ValueError('Invalid release metadata.')
        spec = dict(version=version, architecture='amd64', filename=filename, size=size, sha256=digest)
        if version in releases and releases[version] != spec:
            raise ValueError('Conflicting metadata for Claude ' + version)
        releases[version] = spec
    if not releases:
        raise ValueError('No supported Claude packages found in the stable index.')
    return releases[max(releases, key=lambda version: tuple(map(int, version.split('.'))))]


def run(*args, **kwargs):
    # dpkg needs the guest's sbin tools even when launched by the desktop panel.
    return subprocess.run([PROOT, '-0', '-R', str(ROOT), '/usr/bin/env',
                           'PATH=' + PACKAGE_PATH, *args], check=True, **kwargs)


def claude_running():
    for entry in Path('/proc').glob('[0-9]*/comm'):
        try:
            if entry.stat().st_uid == os.getuid() and entry.read_text().strip() == 'claude-desktop':
                return True
        except OSError:
            pass
    return False


def claude_windows():
    tree = json.loads(subprocess.check_output(['i3-msg', '-t', 'get_tree'], text=True, timeout=5))
    windows = []
    pending = [tree]
    while pending:
        node = pending.pop()
        if node.get('window_properties', {}).get('class') == 'com.anthropic.Claude':
            window = node.get('window')
            if type(window) is int and window > 0:
                windows.append(window)
        pending.extend(node.get('nodes', []))
        pending.extend(node.get('floating_nodes', []))
    return windows


def claude_background_main():
    processes = {}
    for directory in Path('/proc').glob('[0-9]*'):
        try:
            if directory.stat().st_uid != os.getuid() or (directory / 'comm').read_text().strip() != 'claude-desktop':
                continue
            state, parent, *_ = (directory / 'stat').read_text().rsplit(')', 1)[1].split()
            if state == 'Z':
                continue
            binary = (directory / 'cmdline').read_bytes().split(b'\0', 1)[0]
            processes[int(directory.name)] = (int(parent), binary)
        except (OSError, ValueError):
            continue
    mains = [(pid, binary) for pid, (parent, binary) in processes.items() if parent not in processes]
    if len(mains) != 1 or not re.fullmatch(rb'/config/\.XDG/proot-next-\d+/[a-f0-9]+/claude-desktop', mains[0][1]):
        raise ValueError('Cannot identify one Claude Desktop background process. Quit Claude from its menu and retry.')
    return mains[0][0]


def stop_background_claude():
    pid = claude_background_main()
    process = os.pidfd_open(pid)
    try:
        if claude_windows() or claude_background_main() != pid:
            raise ValueError('Claude Desktop changed while closing. Quit it from its menu and retry.')
        print('Stopping the remaining Claude Desktop background process…', flush=True)
        signal.pidfd_send_signal(process, signal.SIGTERM)
    finally:
        os.close(process)


def quit_desktop():
    windows = claude_windows()
    for window in windows:
        protocols = subprocess.check_output(['xprop', '-id', str(window), 'WM_PROTOCOLS'], text=True, timeout=5)
        if not re.search(r'\bWM_DELETE_WINDOW\b', protocols):
            raise ValueError('Claude did not advertise a normal window close. Quit it manually and retry.')
    if windows:
        print('Requesting a normal exit from Claude Desktop…', flush=True)
    for window in windows:
        reply = subprocess.check_output(['i3-msg', f'[id={window}] kill window'], text=True, timeout=5)
        if not all(item.get('success') for item in json.loads(reply)):
            raise ValueError('Claude could not be closed. Quit it manually and retry.')
    deadline = time.monotonic() + 20
    background_stopped = False
    while claude_running():
        if time.monotonic() >= deadline:
            raise ValueError('Claude is still running. Finish saving or close its quit dialog, then retry.')
        if not background_stopped and not claude_windows():
            stop_background_claude()
            background_stopped = True
        time.sleep(0.5)


def validate_plan(plan):
    """apt's machine-oriented simulation lines must change only Claude."""
    changes = [line.split() for line in plan.splitlines() if line.startswith(('Inst ', 'Remv ', 'Conf '))]
    if not any(row[0] == 'Inst' and row[1] in {'claude-desktop', 'claude-desktop:amd64'} for row in changes):
        raise ValueError('The simulated install did not upgrade Claude; check the log.')
    if any(row[0] == 'Remv' or row[1] not in {'claude-desktop', 'claude-desktop:amd64'} for row in changes):
        raise ValueError('The dependency plan would change other packages; an administrator must check it. Update not installed.')


class InstallerVerificationError(ValueError):
    pass


def verify_package(spec, path):
    with path.open('rb') as stream:
        return (os.fstat(stream.fileno()).st_size == spec['size']
                and hashlib.file_digest(stream, 'sha256').hexdigest() == spec['sha256'])


def transfer(spec, cached, pause=None):
    if cached.is_file() and not cached.is_symlink():
        print('Verifying the cached official installer…', flush=True)
        if verify_package(spec, cached):
            return
        cached.unlink()
        raise InstallerVerificationError('Cached installer verification failed. Retry to download a new copy.')
    partial = cached.with_suffix('.part')
    if cached.is_symlink() or partial.is_symlink() or (partial.exists() and not partial.is_file()):
        raise ValueError('Unexpected installer cache entry.')
    offset = partial.stat().st_size if partial.exists() else 0
    if offset > spec['size']:
        partial.unlink()
        offset = 0
    if offset == spec['size']:
        if not verify_package(spec, partial):
            partial.unlink()
            raise InstallerVerificationError('Saved installer failed verification; retry to download a new copy.')
        partial.replace(cached)
        return
    url = APT_BASE + spec['filename']
    source = official_open(url, offset) if offset else official_open(url)
    with source as response:
        if offset and response.status == 206:
            expected = f'bytes {offset}-{spec["size"] - 1}/{spec["size"]}'
            if response.headers.get('Content-Range') != expected:
                raise ValueError('Unexpected download range. Kept the previous partial download.')
        elif offset and response.status == 200:
            print('The server ignored the range. Starting a fresh download.', flush=True)
            offset = 0
        elif offset or getattr(response, 'status', 200) != 200:
            raise ValueError('Unexpected response to installer download.')
        receive(spec, response, partial, offset, pause)
    if partial.stat().st_size != spec['size']:
        raise ValueError('Download incomplete. Retry to resume from the saved position.')
    if not verify_package(spec, partial):
        partial.unlink()
        raise InstallerVerificationError('Installer verification failed. Retry to download a new copy.')
    partial.replace(cached)


def receive(spec, response, partial, offset, pause):
    total = offset
    started = time.monotonic()
    next_report = started + 5
    with partial.open('ab' if offset else 'wb') as output:
        read = getattr(response, 'read1', response.read)
        for block in iter(lambda: read(1024 * 1024), b''):
            if pause:
                pause()
            total += len(block)
            if total > spec['size']:
                partial.unlink()
                raise InstallerVerificationError('The installer exceeds the pinned size.')
            output.write(block)
            now = time.monotonic()
            if now >= next_report:
                speed = (total - offset) / (now - started)
                remaining = max(0, round((spec['size'] - total) / speed))
                print(f'Transferred {total / 1024**2:.1f}/{spec["size"] / 1024**2:.1f} MiB '
                      f'({total / spec["size"]:.0%}) · {speed / 1024:.0f} KiB/s · about {remaining}s left',
                      flush=True)
                next_report = now + 5


def download(spec, target, pausable=False):
    cache = HOME / '.cache/sandbox-claude-update'
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    cached = cache / (spec['sha256'] + '.deb')
    active = cache / 'active-transfer'
    request = cache / 'pause-transfer'
    token = secrets.token_hex(16)

    def pause():
        try:
            paused = request.read_text() == token
        except FileNotFoundError:
            paused = False
        if paused:
            raise SystemExit(75)

    if pausable and not cached.exists():
        active.write_text(token)
        try:
            transfer(spec, cached, pause)
            pause()
        finally:
            active.unlink(missing_ok=True)
    else:
        transfer(spec, cached)
    temporary = target.with_suffix('.tmp')
    shutil.copyfile(cached, temporary)
    if not verify_package(spec, temporary):
        temporary.unlink()
        raise InstallerVerificationError('The installer changed while it was being staged.')
    temporary.replace(target)


class ReviewRequired(ValueError):
    pass


def compare_scripts(control, package_digest=None):
    allowed = REVIEWED_SCRIPTS.get(package_digest, {})
    for name in ('preinst', 'postinst', 'prerm', 'postrm', 'config', 'triggers'):
        old = ROOT / ('var/lib/dpkg/info/claude-desktop.' + name)
        new = control / name
        previous = old.read_bytes() if old.exists() else b''
        replacement = new.read_bytes() if new.exists() else b''
        if previous == replacement:
            continue
        fingerprints = tuple(hashlib.sha256(script).hexdigest() for script in (previous, replacement))
        if allowed.get(name) != fingerprints:
            raise ReviewRequired('Maintainer script changed: ' + name + '; needs a separate review. Update not installed.')


def checked_spec(selection):
    spec = json.loads(selection.read_text())
    filename = f"pool/main/c/claude-desktop/claude-desktop_{spec['version']}_amd64.deb"
    if (not re.fullmatch(r'\d+\.\d+\.\d+', spec['version']) or spec['filename'] != filename
            or spec['architecture'] != 'amd64' or not re.fullmatch(r'[a-f0-9]{64}', spec['sha256'])
            or type(spec['size']) is not int or not 0 < spec['size'] <= 1024**3):
        raise ValueError('Invalid checked release. Check again from the panel.')
    return spec


def stage_on_host(home):
    cache = (home / CANDIDATE).parent
    if not cache.is_dir() or cache.is_symlink() or cache.stat().st_uid != os.geteuid():
        raise ValueError('Run as the owner of the deployment cache after checking for updates in Harbor.')
    os.umask(0o077)
    with (cache / 'update.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        spec = checked_spec(home / CANDIDATE)
        transfer(spec, cache / (spec['sha256'] + '.deb'))
        print('Verified and staged Claude Desktop ' + spec['version'], flush=True)


def main(operation=None, report_stage=lambda stage: None):
    if os.geteuid() == 0:
        raise SystemExit('Run as the ordinary Webtop user, not root')
    os.umask(0o077)
    os.environ.update(DEBIAN_FRONTEND='noninteractive', LC_ALL='C')
    if not os.environ.get('HTTPS_PROXY') and not os.environ.get('https_proxy'):
        raise SystemExit('The configured HTTP proxy environment is required')
    if not (ROOT / 'SHALAYER').is_file() or (ROOT / 'DOWNLOADING').exists():
        raise SystemExit('Finish the baseline Claude install first.')
    marker = HOME / '.local/state/sandbox-apps/claude.updating'
    if marker.exists():
        raise SystemExit('The previous update has not finished; check the log and backup and recover as the guide describes.')
    cache = HOME / '.cache/sandbox-claude-update'
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    cache.chmod(0o700)
    with (cache / 'update.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        selection = HOME / CANDIDATE
        if operation == '--check':
            report_stage('check')
            selection.unlink(missing_ok=True)
            with official_open(APT_BASE + INDEX) as response:
                limit = 4 * 1024**2
                index = response.read(limit + 1)
            if len(index) > limit:
                raise ValueError('Claude release index exceeds the size limit.')
            spec = candidate(index.decode())
            current = run('/usr/bin/dpkg-query', '-W', '-f=${Version}', 'claude-desktop',
                          capture_output=True, text=True).stdout.strip()
            comparison = subprocess.run([PROOT, '-R', str(ROOT), '/usr/bin/dpkg', '--compare-versions',
                                         spec['version'], 'gt', current])
            if comparison.returncode == 1:
                print('Already at or ahead of the stable release: ' + current, flush=True)
                return
            comparison.check_returncode()
            with tempfile.NamedTemporaryFile(mode='w', dir=cache, delete=False) as pending:
                json.dump(spec, pending)
            Path(pending.name).replace(selection)
            print('Stable Claude Desktop release: ' + spec['version'], flush=True)
            return
        checked = operation in {'--apply-checked', '--preflight'}
        if not checked and claude_running():
            raise SystemExit('Quit Claude normally from its menu, then update. The app is not ended automatically.')
        lockfile = HOME / '.local/share/sandbox/claude-update.lock.json'
        spec = checked_spec(selection) if checked else json.loads(lockfile.read_text())
        review = HOME / REVIEW
        current = run('/usr/bin/dpkg-query', '-W', '-f=${Version}', 'claude-desktop', capture_output=True, text=True).stdout
        if current == spec['version']:
            print('Already at the version verified in the repository: ' + current, flush=True)
            return
        newer = subprocess.run([PROOT, '-R', str(ROOT), '/usr/bin/dpkg', '--compare-versions', current, 'gt', spec['version']])
        if newer.returncode == 0:
            raise SystemExit('The current version is newer; it will not be downgraded to the version verified in the repository.')
        if newer.returncode != 1:
            raise SystemExit('Cannot compare versions; not updated.')
        with tempfile.TemporaryDirectory(prefix='package-', dir=cache) as temporary:
            folder = Path(temporary)
            deb = folder / 'claude-desktop.deb'
            report_stage('download')
            print('Downloading and verifying Claude ' + spec['version'] + '…', flush=True)
            if operation == '--apply-checked':
                download(spec, deb, pausable=True)
            else:
                download(spec, deb)
            report_stage('verify')
            fields = run('/usr/bin/dpkg-deb', '-f', str(deb), 'Package', 'Version', 'Architecture', capture_output=True, text=True).stdout
            expected = {'Package: claude-desktop', 'Version: ' + spec['version'], 'Architecture: ' + spec['architecture']}
            if set(fields.strip().splitlines()) != expected:
                raise ValueError('The installer identity does not match the pinned version.')
            control = folder / 'control'
            run('/usr/bin/dpkg-deb', '-e', str(deb), str(control))
            report_stage('review')
            try:
                compare_scripts(control, spec['sha256'])
                audit = run('/usr/bin/dpkg', '--audit', capture_output=True, text=True).stdout
                if audit.strip():
                    raise ReviewRequired('The app layer has an unfinished package operation; check dpkg --audit first.')
                plan = run('/usr/bin/apt-get', '-s', '--no-install-recommends', 'install', str(deb), capture_output=True, text=True).stdout
                print(plan, flush=True)
                validate_plan(plan)
            except (ValueError, subprocess.CalledProcessError):
                if checked:
                    pending = review.with_suffix('.tmp')
                    pending.write_text(json.dumps({'sha256': spec['sha256'], 'installed': current}))
                    pending.replace(review)
                raise
            if checked:
                review.unlink(missing_ok=True)
            if operation == '--preflight':
                print('Claude Desktop package passed preflight; no installation was performed.', flush=True)
                return
            report_stage('quit')
            if operation == '--apply-checked' and claude_running():
                quit_desktop()
            if claude_running():
                raise ValueError('Claude was reopened; quit it and try again.')
            report_stage('backup')
            backups = HOME / '.local/state/sandbox-backups'
            backups.mkdir(parents=True, exist_ok=True, mode=0o700)
            backups.chmod(0o700)
            backup = backups / ('claude-' + time.strftime('%Y%m%d-%H%M%S') + '.tar.gz')
            paths = [ROOT.relative_to(HOME), Path('.config/Claude'), Path('.local/share/keyrings'),
                     Path('.local/bin/sandbox-claude-desktop'), Path('.local/share/dbus-1/services'),
                     Path('.local/share/applications'), Path('.config/mimeapps.list')]
            paths = [str(path) for path in paths if (HOME / path).exists()]
            marker.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            marker.write_text(str(backup) + '\n')
            if claude_running():
                marker.unlink()
                report_stage('quit')
                raise ValueError('Claude was reopened; quit it and try again.')
            # Reserve the private archive exclusively; never overwrite an earlier backup.
            with backup.open('xb') as output:
                print('Backing up the app layer and personal state: ' + str(backup), flush=True)
                subprocess.run(['tar', '-czf', '-', '-C', str(HOME), *paths], stdout=output, check=True)
            backup.chmod(0o600)
            protected = [ROOT / 'usr/bin/xdg-open', HOME / '.local/bin/sandbox-claude-desktop']
            before = {path: path.read_bytes() for path in protected if path.exists()}
            print('Backup done. Installing the update; if it fails, keep the backup and recover as the guide describes.', flush=True)
            report_stage('install')
            run('/usr/bin/dpkg', '--force-confold', '-i', str(deb))
            audit = run('/usr/bin/dpkg', '--audit', capture_output=True, text=True).stdout
            if audit.strip():
                raise ValueError('dpkg audit reported problems after install; check the log and backup.')
            for path, data in before.items():
                if path.read_bytes() != data:
                    path.write_bytes(data)
                    print('Restored the proxy/authorization redirect entry: ' + str(path), flush=True)
            installed = run('/usr/bin/dpkg-query', '-W', '-f=${Version}', 'claude-desktop', capture_output=True, text=True).stdout
            if installed != spec['version']:
                raise ValueError('The installed version does not match; check the backup.')
            marker.unlink()
            print('Update done: ' + installed + '. Open Claude and check sign-in.', flush=True)


def panel_main(operation):
    stage = 'prepare'

    def report(value):
        nonlocal stage
        stage = value

    try:
        main(operation, report)
    except InstallerVerificationError as error:
        print(str(error), flush=True)
        return PANEL_FAILURE['verify']
    except (Exception, SystemExit) as error:
        if isinstance(error, SystemExit) and error.code == 75:
            return 75
        print(f'{stage}: {error}', flush=True)
        return PANEL_FAILURE[stage]
    return 0


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser()
    operation = parser.add_mutually_exclusive_group()
    operation.add_argument('--check', action='store_const', const='--check', dest='operation')
    operation.add_argument('--apply-checked', action='store_const', const='--apply-checked', dest='operation')
    operation.add_argument('--preflight', action='store_const', const='--preflight', dest='operation')
    operation.add_argument('--stage-on-host', type=Path, metavar='DESKTOP_HOME')
    args = parser.parse_args()
    if args.stage_on_host:
        stage_on_host(args.stage_on_host)
    elif args.operation in {'--check', '--apply-checked'}:
        raise SystemExit(panel_main(args.operation))
    else:
        main(args.operation)
