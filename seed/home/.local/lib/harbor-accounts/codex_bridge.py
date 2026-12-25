"""Optional, pinned Linux amd64 adapter for one Codex OAuth grant. No routing policy."""
import fcntl
import hashlib
import http.client
import json
import os
import secrets
import socket
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path

from accounts import AccountError, private_dir, private_file, write_private


CORE_SHA256 = '8e86f50287c8154e3e2f18d866f282f47830501d07c0dcdc471f75f102bf9f0f'
ARCHIVE_SHA256 = '52692c5515cc440714e439494367cba0e098a4cddc5015381b9a815c1e90789e'
PROXY = 'http://127.0.0.1:2080'


def verify(executable):
    with private_file(executable) as stream:
        if hashlib.file_digest(stream.buffer, 'sha256').hexdigest() != CORE_SHA256:
            raise AccountError('Unexpected Codex OAuth adapter build.')


def install(root, source):
    with tempfile.TemporaryDirectory(dir=root) as work:
        archive = Path(work) / 'adapter.tar.gz'
        with archive.open('wb') as output:
            while chunk := source.read(65536):
                if output.tell() + len(chunk) > 26987175:
                    raise AccountError('Unexpected adapter archive size.')
                output.write(chunk)
        with archive.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != ARCHIVE_SHA256:
                raise AccountError('Expected CLIProxyAPI 8.1.3 linux_amd64_no-plugin.tar.gz.')
        executable = Path(work) / 'cli-proxy-api'
        with tarfile.open(archive) as bundle:
            executable.write_bytes(bundle.extractfile('cli-proxy-api').read())
        executable.chmod(0o700)
        verify(executable)
        os.replace(executable, root / executable.name)


def settings(port, token, auth):
    return {
        'config-version': 8,
        'server': {'host': '127.0.0.1', 'port': port, 'discovery': {'enabled': False}},
        'management': {'allow-remote': False, 'secret-key': '', 'disable-control-panel': True,
                       'disable-auto-update-panel': True},
        'access': {'api-keys': [token]}, 'oauth': {'auth-dir': str(auth)},
        'requests': {'proxy-url': PROXY}, 'plugins': {'enabled': False},
        'observability': {'logs': {'debug': False, 'logging-to-file': False, 'request-log': False,
                                   'error-logs-max-files': 0}},
    }


class Bridge:
    def __init__(self, root, identity):
        executable = root / 'cli-proxy-api'
        verify(executable)
        folder = private_dir(root / identity)
        auth = private_dir(folder / 'auth')
        with private_file(auth / 'codex.json') as stream:
            record = json.load(stream)
            if record.get('type') != 'codex' or record.get('disabled') or record.get('proxy_url'):
                raise AccountError('Invalid Codex OAuth record.')
        self.token = secrets.token_hex(32)
        self.lock = private_file(folder / 'worker.lock', create=True)
        self.directory = tempfile.TemporaryDirectory(dir=root)
        self.process = None
        self.active = 0
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with socket.socket() as reservation:
                reservation.bind(('127.0.0.1', 0))
                self.port = reservation.getsockname()[1]
            config = Path(self.directory.name) / 'config.yaml'
            write_private(config, json.dumps(settings(self.port, self.token, auth)))
            self.process = subprocess.Popen(
                [str(executable), '-local-model', '-config', str(config)], cwd=self.directory.name,
                env={'HOME': self.directory.name, 'PATH': '/usr/bin:/bin', 'HTTP_PROXY': PROXY,
                     'HTTPS_PROXY': PROXY, 'NO_PROXY': 'localhost,127.0.0.1'},
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                pass_fds=(self.lock.fileno(),))
            deadline = time.monotonic() + 12
            while self.process.poll() is None and time.monotonic() < deadline:
                probe = http.client.HTTPConnection('127.0.0.1', self.port, timeout=1)
                try:
                    probe.request('GET', '/v1/models', headers={'Authorization': 'Bearer ' + self.token})
                    response = probe.getresponse()
                    if response.status == 200 and json.load(response).get('data'):
                        return
                except (OSError, http.client.HTTPException):
                    pass
                finally:
                    probe.close()
                time.sleep(0.1)
            raise AccountError('Codex OAuth adapter not ready.')
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.directory.cleanup()
        self.lock.close()
