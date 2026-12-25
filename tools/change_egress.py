"""Change one managed environment's exit or restore its last private configuration."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import time

import harbor
import native_session
import offline
import probe_host
import rollback
import snapshot
import verify

FIELDS = {'EGRESS_MODE', 'EGRESS_SERVER_IP', 'EGRESS_SERVER_PORT', 'SS_PASSWORD', 'EXPECTED_EGRESS_IP',
          'DNS_UPSTREAM_IP', 'DNS_UPSTREAM_PORT'}


def require(condition):
    if not condition:
        raise ValueError('Egress transition refused')


def encode(values):
    return ''.join(f'{key}={value}\n' for key, value in values.items())


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def private(path):
    require(path.resolve() == path and path.is_file() and path.stat().st_uid == os.getuid()
            and not path.stat().st_mode & 0o077 and path.stat().st_nlink == 1)
    return path.read_text()


def replace(path, text):
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        stage = Path(folder) / 'next'
        with stage.open('x') as stream:
            stage.chmod(0o600)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(stage, path)
        directory = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


def checked(result):
    require(result.returncode == 0)
    return result.stdout.strip()


def images():
    result = {}
    for service in harbor.SERVICES:
        tag, identity = checked(harbor.docker('inspect', '--format', '{{.Config.Image}} {{.Image}}',
                                              'sandbox-' + service)).split()
        result[service] = [tag, identity]
    return result


def pinned(references, architecture='arm64'):
    require(set(references) == set(harbor.SERVICES))
    tags = {}
    defaults = harbor.read_env(harbor.ROOT / '.env.example')
    for service, (tag, identity) in references.items():
        offline_tag = re.fullmatch(f'agent-harbor/{service}:[0-9a-f]{{32}}', tag)
        if architecture == 'amd64' and not offline_tag:
            if service == 'firewall':
                require(tag in ('browser-sandbox-firewall', 'browser-sandbox-firewall:latest'))
            else:
                require(tag == defaults[service.upper() + '_IMAGE'])
        else:
            require(offline_tag)
        require(re.fullmatch('sha256:[0-9a-f]{64}', identity))
        require(service == 'firewall' or offline.matches(service, identity, architecture))
        require(checked(harbor.docker('image', 'inspect', '--format', '{{.Id}}', tag)) == identity)
        tags[service] = tag
    return tags


def local_ready(root, values):
    deadline = time.monotonic() + 90
    while True:
        checks = {}
        try:
            verify.runtime(root, checks, False)
            if checks and all(checks.values()) and harbor.configuration()[0] == values:
                return
        except (RuntimeError, subprocess.TimeoutExpired):
            pass
        require(time.monotonic() < deadline)
        time.sleep(2)


def preferred_exit(root):
    directory = root / 'webtop-data/.harbor-accounts'
    require(directory.resolve() == directory and directory.is_dir() and directory.stat().st_uid == os.getuid()
            and not directory.stat().st_mode & 0o077)
    path = directory / 'networks.json'
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 1024 * 1024)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'seed/home/.local/lib/harbor-accounts'))
    try:
        from networks import Networks
        from accounts import AccountError
        try:
            return Networks(directory).selected_egress()
        except AccountError:
            raise ValueError('Invalid private settings') from None
    finally:
        sys.path.pop(0)


def require_exclusive_firewall(services):
    if not services:
        return
    ids = checked(harbor.docker('ps', '-aq', '--no-trunc')).splitlines()
    require(ids and all(re.fullmatch('[a-f0-9]{64}', item) for item in ids))
    template = '{{.Id}} {{.Name}} {{.HostConfig.NetworkMode}}'
    lines = checked(harbor.docker('inspect', '--type', 'container', '--format', template, *ids)).splitlines()
    require(len(lines) == len(ids))
    managed = {'sandbox-' + service for service in services}
    owned = set()
    peers = set()
    for line in lines:
        identity, name, mode = line.split()
        require(identity in ids)
        if name.lstrip('/') in managed:
            owned.add(identity)
        elif mode.startswith('container:'):
            peers.add(mode.removeprefix('container:').lstrip('/'))
    require(len(owned) == len(managed))
    require(not peers.intersection(managed) and not any(identity.startswith(peer) for peer in peers for identity in owned))


def approve(target, restoring):
    require(sys.stdin.isatty())
    mode = target.get('EGRESS_MODE', 'shadowsocks')
    operation = 'restore' if restoring else 'apply'
    print(f'The environment will restart on ONE exit: {mode}. Unsaved work will not resume.')
    if mode == 'shadowsocks':
        print(f"Proxy: {target['EGRESS_SERVER_IP']}:{target['EGRESS_SERVER_PORT']}")
    else:
        print('Direct allows public IPv4 TCP without a proxy tunnel.')
    print(f"DNS: {target['DNS_UPSTREAM_IP']}:{target['DNS_UPSTREAM_PORT']} · expected exit: {target['EXPECTED_EGRESS_IP'] or 'not specified'}")
    require(input(f'Type "{operation} {mode}" to proceed: ') == f'{operation} {mode}')


def change(payload, *, architecture='arm64'):
    root = harbor.ROOT
    state = root / '.harbor'
    journal = state / 'egress.json'
    marker = state / 'install'
    proxy = root / 'config/sing-box.json'
    env = root / '.env'
    require(state.resolve() == state and state.is_dir() and not state.stat().st_mode & 0o077)
    require(not rollback.pending(root).exists() and not rollback.pending(root).is_symlink())
    require(all(verify.integrity(root).values()))
    require((root / 'webtop-data').resolve() == root / 'webtop-data' and (root / 'webtop-data/.local/bin').is_dir())
    native = architecture == 'arm64'
    if native:
        offline.project_mounts(root)
        require(checked(harbor.docker('version', '--format', '{{.Server.Version}} {{.Server.Arch}}')) == '29.5.2 arm64')
    else:
        require(architecture == 'amd64' and not probe_host.is_wsl() and not (root / 'compose.override.yaml').exists())
        require(checked(harbor.docker('version', '--format', '{{.Server.Arch}}')) == 'amd64')
        harbor.require_stopped()
        if payload == 'preferred':
            payload = preferred_exit(root)
    names = checked(harbor.docker('ps', '-a', '--format', '{{.Names}}')).splitlines()
    require(not any(name.startswith('harbor-native-') for name in names))
    current, rendered = harbor.configuration()
    require(private(env) == encode(current))
    existing = private(proxy)
    installed = private(marker)
    manifest = (root / 'checksums.sha256').read_text()
    phase = harbor.egress_state()
    if phase != 'pending':
        require(installed == snapshot.fingerprint(root) and existing == rendered)
    if payload is not None:
        require(phase != 'pending' and isinstance(payload, dict) and payload.keys() == FIELDS)
        require(all(isinstance(value, str) for value in payload.values()))
        target = current | payload
        require(target != current)
        next_proxy = harbor.validate(target)
        if native:
            native_session.workspace()
        record = dict(previous=current, after=digest(encode(target) + manifest), proxy=digest(next_proxy),
                      manifest=digest(manifest), images=images())
    else:
        record = json.loads(private(journal))
        require(record['phase'] in ('pending', 'previous') and record['manifest'] == digest(manifest))
        target = record['previous']
        require(isinstance(target, dict))
        next_proxy = harbor.validate(target)
        require(all(target[key] == current[key] for key in current.keys() - FIELDS))
        fingerprints = {record['after'], digest(encode(target) + manifest)}
        require(snapshot.fingerprint(root) in fingerprints and installed in fingerprints)
        require(digest(existing) in {record['proxy'], digest(next_proxy)})
        if phase == 'previous':
            require(installed == record['after'])
    require((int(target['SANDBOX_UID']), int(target['SANDBOX_GID'])) == (os.getuid(), os.getgid()))
    tags = pinned(record['images'], architecture)
    if native:
        offline.desktop_mounts(root)
    services = harbor.inventory()
    require(phase == 'pending' or set(services) == set(harbor.SERVICES))
    if not native:
        approve(target, payload is None)
        require(harbor.inventory() == services)
        harbor.require_stopped()
        require(private(env) == encode(current) and private(proxy) == existing and private(marker) == installed)
        require((root / 'checksums.sha256').read_text() == manifest and all(verify.integrity(root).values()))
        if payload is not None:
            require(preferred_exit(root) == payload)
        require(pinned(record['images'], architecture) == tags)
        require_exclusive_firewall(services)
    replace(journal, json.dumps(record | {'phase': 'pending'}))
    if services:
        if native:
            checked(harbor.compose('stop', timeout=120))
        harbor.require_stopped()
        checked(harbor.compose('rm', '-f', *services, timeout=120))
    require(not harbor.inventory())
    replace(env, encode(target))
    replace(proxy, next_proxy)
    replace(marker, snapshot.fingerprint(root))
    checked(harbor.compose('config', '--quiet'))
    offline.start_local(root, tags, harbor.compose, lambda stage: None, architecture)
    local_ready(root, target)
    if payload is None:
        journal.unlink()
    else:
        replace(journal, json.dumps(record | {'phase': 'previous'}))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('action', choices=['replace', 'apply-preferred', 'restore'])
    args = parser.parse_args()
    os.umask(0o077)
    try:
        require(platform.system() == 'Linux' and os.getuid())
        architecture = {'aarch64': 'arm64', 'x86_64': 'amd64'}[platform.machine()]
        require(args.action == 'restore' or args.action == ('replace' if architecture == 'arm64' else 'apply-preferred'))
        payload = 'preferred' if args.action == 'apply-preferred' else None
        if args.action == 'replace':
            raw = sys.stdin.buffer.read(4097)
            require(len(raw) <= 4096)
            payload = json.loads(raw)
            require(isinstance(payload, dict))
        with (harbor.ROOT / 'checksums.sha256').open() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            change(payload, architecture=architecture)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, EOFError, RuntimeError, subprocess.SubprocessError, harbor.Failure, KeyboardInterrupt):
        parser.exit(1, 'Egress operation did not finish. Check status.\n')
    print('local-ready')


if __name__ == '__main__':
    main()
