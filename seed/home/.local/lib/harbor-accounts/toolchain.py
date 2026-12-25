"""Publish verified tools to the desktop and its Claude app, never to the host."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import stat
import subprocess
import tempfile


CODEX_VERSION = '0.180.0-alpha.5.1'
CODEX_DIGEST = '80b151d2cfd5870be61ffc168c2b001fa34cd10ed6421e3416f9bb70e82e2ceb'
LEGACY_LAUNCHER_DIGEST = '78df20f2ac74d0aabe9a118656e5d42befa7ee76a32aa56436ba76a12b03b976'
TOOLS = {'codex': 'Codex CLI', 'claude': 'Claude Code', 'python3': 'Python', 'node': 'Node.js', 'uv': 'uv'}


def directory(home, path):
    if not path.is_relative_to(home) or path.resolve() != path:
        raise ValueError('Unsafe tool directory')
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def verify_binary(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError('Expected the pinned Codex executable')
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != CODEX_DIGEST:
            raise ValueError('Unexpected Codex build')


class Toolchain:
    def __init__(self, home):
        self.home = home.resolve()
        self.prefix = self.home / '.local/share/sandbox-devtools'
        self.codex = self.prefix / ('codex-' + CODEX_VERSION)
        self.bins = self.home / '.local/bin'
        self.guest = self.home / 'proot-apps/ghcr.io_linuxserver_proot-apps_claude'
        self.incoming = self.home / '.local/share/sandbox/codex'

    def guest_ready(self):
        return ((self.guest / 'SHALAYER').is_file() and (self.guest / 'etc/os-release').is_file()
                and not (self.guest / 'DOWNLOADING').exists()
                and not (self.home / '.local/state/sandbox-apps/claude.updating').exists())

    def describe(self):
        try:
            lock = json.loads((self.prefix / 'installed.lock.json').read_text())
            versions = {'python3': lock['python'], 'node': lock['node']['version'], 'uv': lock['uv']['version']}
        except (OSError, ValueError, TypeError, KeyError):
            versions = {}
        result = {}
        for name in TOOLS:
            entry = self.bins / name
            guest_entry = self.guest / 'usr/local/bin' / name
            try:
                target = entry.resolve()
                installed = entry.is_file() and os.access(entry, os.X_OK)
                shared = installed and self.guest_ready() and guest_entry.resolve() == target
                version = versions.get(name) if target.is_relative_to(self.prefix) else None
                if name == 'codex' and target == self.codex / 'launcher':
                    installed = installed and os.access(self.codex / 'codex', os.X_OK)
                    version = CODEX_VERSION
                if name == 'claude' and target.parent == self.home / '.local/share/claude/versions':
                    version = target.name
                result[name] = dict(installed=installed, shared=installed and shared, version=version if installed else None)
            except (RuntimeError, OSError):
                result[name] = dict(installed=False, shared=False, version=None)
        return result

    def publish_codex(self, source=None):
        binary = self.codex / 'codex'
        launcher = self.codex / 'launcher'
        entry = self.bins / 'codex'
        links = {entry: launcher}
        if self.guest_ready():
            links[self.guest / 'usr/local/bin/codex'] = entry
        for link in links:
            directory(self.home, link.parent)
            if link.is_symlink():
                if (link.parent / link.readlink()).resolve() != launcher:
                    raise ValueError('Unrelated Codex link')
            elif link.exists():
                raise ValueError('Unrelated Codex installation')
        directory(self.home, self.prefix)
        if self.codex.is_symlink():
            raise ValueError('Unsafe Codex directory')
        default = shlex.quote(str(self.home / '.harbor-accounts/codex'))
        wrapper = ("#!/bin/sh\nset -eu\numask 077\n"
                   f'default={default}\n'
                   'export CODEX_HOME="${CODEX_HOME:-$default}"\n'
                   'if [ "$CODEX_HOME" = "$default" ] && [ ! -r "$CODEX_HOME/config.toml" ]; then\n'
                   '    case "$#:${1:-}" in 1:--version|1:-V|1:--help|1:-h) ;;\n'
                   '    *)\n'
                   "        echo 'Harbor client configuration unavailable. Check Credentials in workspace 0.' >&2\n"
                   '        exit 1 ;;\n    esac\nfi\n'
                   f'exec {shlex.quote(str(binary))} "$@"\n')
        if not self.codex.exists():
            if source is None:
                source = self.incoming if self.incoming.exists() else Path('/usr/lib/chatgpt/resources/codex')
            if not stat.S_ISREG(source.lstat().st_mode) or source.stat().st_size > 512 * 1024**2:
                raise ValueError('Invalid Codex file')
            with tempfile.TemporaryDirectory(dir=self.prefix) as temp:
                stage = Path(temp) / 'verified'
                stage.mkdir(mode=0o700)
                shutil.copyfile(source, stage / 'codex')
                verify_binary(stage / 'codex')
                (stage / 'launcher').write_text(wrapper)
                for item in stage.iterdir():
                    item.chmod(0o700)
                stage.rename(self.codex)
        else:
            verify_binary(binary)
            if not stat.S_ISREG(launcher.lstat().st_mode) or launcher.stat().st_size > 4096:
                raise ValueError('Unexpected existing launcher')
            existing = launcher.read_bytes()
            if existing != wrapper.encode():
                if hashlib.sha256(existing).hexdigest() != LEGACY_LAUNCHER_DIGEST:
                    raise ValueError('Unexpected existing launcher')
                with tempfile.TemporaryDirectory(dir=self.codex) as temp:
                    replacement = Path(temp) / 'launcher'
                    replacement.write_text(wrapper)
                    replacement.chmod(0o700)
                    replacement.replace(launcher)
        for link, target in links.items():
            if not link.is_symlink():
                link.symlink_to(target)

    def install_languages(self):
        script = self.home / '.local/lib/sandbox/install-devtools.py'
        lock = self.home / '.local/share/sandbox/devtools.lock.json'
        command = ['/usr/bin/python3', str(script), '--lock', str(lock)]
        if self.guest_ready():
            command.extend(['--guest-root', str(self.guest)])
        subprocess.run(command, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['status', 'install-codex', 'install-languages'])
    parser.add_argument('--source', type=Path)
    args = parser.parse_args()
    tools = Toolchain(Path.home())
    if args.action == 'status':
        print(json.dumps(tools.describe()))
        return
    if (os.getuid() == 0 or tools.home != Path('/config') or platform.system() != 'Linux'
            or platform.machine() != 'x86_64' or os.environ.get('HARBOR_NATIVE_APPS')):
        parser.error('Run inside the amd64 desktop as its ordinary user.')
    try:
        lock_path = directory(tools.home, tools.prefix) / 'install.lock'
        with os.fdopen(os.open(lock_path, os.O_CREAT | os.O_NOFOLLOW | os.O_WRONLY | os.O_NONBLOCK, 0o600), 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if args.action == 'install-codex':
                tools.publish_codex(args.source)
            else:
                tools.install_languages()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        parser.exit(1, 'Check the pinned build, existing tool links and installation status. No login was attempted.\n')
    print('Toolchain installed. Open a new terminal to check the commands.')


if __name__ == '__main__':
    os.umask(0o077)
    main()
