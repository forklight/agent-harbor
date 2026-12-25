"""Synthetic workspace profiles and loopback-only Responses fixtures."""
import concurrent.futures
import fcntl
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import tomllib
import unittest
from unittest.mock import patch

LIB = Path(__file__).resolve().parents[1] / 'seed/home/.local/lib/harbor-accounts'
sys.path.insert(0, str(LIB))
import accounts
import codex_bridge
import gateway
import manage
import panel


def oauth(number):
    return json.dumps({'type': 'codex', 'account_id': f'fixture{number}', 'email': 'hidden@example.invalid',
                       'access_token': f'private-access-{number}', 'refresh_token': f'private-refresh-{number}',
                       'proxy_url': 'direct', 'base_url': 'https://example.invalid'})


class Workspace(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.accounts = accounts.Accounts(self.home)

    def cli(self, *args, data='', ok=True):
        result = subprocess.run([sys.executable, '-B', str(LIB / 'manage.py'), *args],
                                input=data, capture_output=True, text=True, timeout=10,
                                env={'HOME': str(self.home), 'PATH': os.environ['PATH']})
        self.assertEqual(result.returncode, 0 if ok else 1, result.stderr)
        for secret in ('private-', 'hidden@example.invalid', 'access_token', 'refresh_token', 'account_id'):
            self.assertNotIn(secret, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_private_cli_and_independent_claude(self):
        for number in range(4):
            report = self.cli('gpt', 'add', f'user{number}', 'codex-oauth', data=oauth(number))
        self.assertEqual(len(report['gpt']['profiles']), 4)
        self.assertEqual(report['claude']['mode'], 'official-oauth')
        self.cli('gpt', 'add', 'user0', 'api-key', data='private-openai', ok=False)
        self.cli('gpt', 'add', '../unsafe', 'api-key', data='private-openai', ok=False)
        self.cli('gpt', 'add', 'bad', 'codex-oauth', data=oauth(0).replace('codex', 'claude'), ok=False)
        self.cli('gpt', 'add', 'bad', 'api-key', data='private-value\nX: test', ok=False)
        self.cli('gpt', 'pin', 'user2')
        self.cli('gpt', 'remove', 'user2', ok=False)
        saved = self.accounts.pool.read_bytes()
        self.assertFalse(self.cli('claude', 'pause')['claude']['launch_enabled'])
        self.cli('claude', 'open', ok=False)
        self.assertEqual(self.accounts.pool.read_bytes(), saved)
        self.cli('gpt', 'pool')
        self.cli('gpt', 'disable', 'user1')
        self.cli('gpt', 'replace', 'user1', 'api-key', data='private-replacement')
        self.assertFalse(self.accounts.read()['profiles']['user1']['enabled'])
        self.cli('gpt', 'enable', 'user1')
        self.cli('gpt', 'remove', 'user0')
        self.assertFalse(self.cli('status')['claude']['launch_enabled'])
        self.assertTrue(self.cli('claude', 'resume')['claude']['launch_enabled'])
        records = list(self.accounts.root.glob('*/auth/codex.json'))
        self.assertEqual(len(records), 2)
        for record in records:
            self.assertNotIn('proxy_url', json.loads(record.read_text()))
            self.assertNotIn('base_url', json.loads(record.read_text()))
        for path in self.accounts.root.rglob('*'):
            self.assertEqual(path.stat().st_mode & 0o077, 0)

    def test_panel_reuses_workspace_and_background_does_not_steal_focus(self):
        with accounts.private_file(self.accounts.root / 'panel.lock', create=True) as lock, \
                patch.object(Path, 'home', return_value=self.home), patch.object(panel, 'focus') as focus:
            fcntl.flock(lock, fcntl.LOCK_EX)
            panel.main(background=True)
            focus.assert_not_called()
            panel.main(background=False)
            focus.assert_called_once_with('Harbor')
        with tempfile.TemporaryDirectory() as empty, patch.object(Path, 'home', return_value=Path(empty)), \
                patch.dict(sys.modules, {'gi': None}):
            panel.main(background=True)
            self.assertTrue((Path(empty) / '.harbor-accounts/panel.lock').is_file())
            self.assertFalse((Path(empty) / '.harbor-accounts/gpt.json').exists())

    def test_panel_snapshot_is_redacted_and_does_not_launch_or_hash_adapters(self):
        self.accounts.change('add', 'demo', 'codex-oauth', oauth(1))
        self.accounts.change('add', 'other', 'api-key', 'private-openai-key')
        with patch.object(codex_bridge, 'verify') as verify, patch.object(manage, 'detached') as launch:
            state = manage.snapshot(self.accounts)
            verify.assert_not_called()
            launch.assert_not_called()
        self.assertEqual(state['gpt']['gateway'], 'stopped')
        self.assertEqual([item['alias'] for item in state['gpt']['profiles']], ['demo', 'other'])
        for item in state['gpt']['profiles']:
            self.assertEqual(set(item), {'alias', 'enabled', 'kind'})
        self.assertNotIn('private-', json.dumps(state))

    def test_claude_never_needs_gpt_or_its_tokens(self):
        layer = self.home / 'proot-apps/ghcr.io_linuxserver_proot-apps_claude'
        layer.mkdir(parents=True)
        (layer / 'SHALAYER').touch()
        self.accounts.pool.write_text('private-bad-config')
        with patch.object(manage, 'detached') as launch:
            manage.action(self.accounts, ['claude', 'open'])
            launch.assert_called_once_with([str(self.home / '.local/bin/sandbox-claude-desktop')])
        self.assertIn('error', self.cli('claude', 'pause')['gpt'])
        self.assertTrue(self.accounts.paused.exists())
        self.assertEqual(self.accounts.pool.read_text(), 'private-bad-config')

    def test_no_link_following_or_overwriting_codex_home(self):
        (self.home / '.codex').mkdir()
        original = self.home / '.codex/config.toml'
        original.write_text('original')
        self.accounts.pool.symlink_to(original)
        self.cli('gpt', 'add', 'one', 'api-key', data='private-synthetic', ok=False)
        self.accounts.pool.unlink()
        token = self.accounts.client()
        self.assertEqual(self.accounts.client(), token)
        self.assertEqual(original.read_text(), 'original')
        config = tomllib.loads((self.accounts.root / 'codex/config.toml').read_text())
        provider = config['model_providers'][config['model_provider']]
        self.assertEqual(provider['base_url'], 'http://127.0.0.1:8318/v1')
        self.assertEqual(provider['experimental_bearer_token'], token)
        self.assertNotIn(token, json.dumps(self.cli('status')))
        profile = self.accounts.root / 'codex/config.toml'
        changed = profile.read_text().replace('127.0.0.1', 'example.invalid')
        profile.write_text(changed)
        with self.assertRaises(accounts.AccountError):
            self.accounts.client()
        self.assertEqual(profile.read_text(), changed)

    def test_unverified_oauth_adapter_never_runs(self):
        self.cli('gpt', 'install-adapter', data='not the pinned release', ok=False)
        self.assertFalse((self.accounts.root / 'cli-proxy-api').exists())
        binary = self.accounts.root / 'cli-proxy-api'
        binary.touch(mode=0o700)
        self.accounts.change('add', 'example', 'codex-oauth', oauth(1))
        self.assertEqual(self.cli('status')['gpt']['oauth_adapter'], 'invalid')
        with patch.object(subprocess, 'Popen') as popen, self.assertRaises(accounts.AccountError):
            codex_bridge.Bridge(self.accounts.root, self.accounts.read()['profiles']['example']['id'])
        popen.assert_not_called()

    def test_concurrent_writes_and_round_robin(self):
        def add(number):
            self.accounts.change('add', f'alias{number}', 'api-key', f'private-test-{number}')
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            list(pool.map(add, range(8)))
        router = gateway.Router(self.accounts)
        state = self.accounts.read()
        self.assertEqual(len(state['profiles']), 8)
        sequence = [router.select(state, None, False)['id'] for _ in range(16)]
        self.assertEqual(len(set(sequence)), 8)
        self.assertEqual(sequence[:8], sequence[8:])

    def test_no_direct_transport(self):
        with patch.object(http.client, 'HTTPSConnection') as https:
            gateway.openai()
            self.assertEqual(https.call_args.args, ('127.0.0.1', 2080))
            https.return_value.set_tunnel.assert_called_once_with('api.openai.com', 443)
            self.assertTrue(https.call_args.kwargs['context'].check_hostname)
            gateway.anthropic()
            https.return_value.set_tunnel.assert_called_with('api.anthropic.com', 443)

    def test_anthropic_store_is_optional_and_independent(self):
        self.cli('gpt', 'add', 'shared', 'api-key', data='private-openai')
        self.assertFalse((self.accounts.root / 'anthropic').exists())
        saved = self.accounts.pool.read_bytes()
        self.cli('claude', 'pause')
        state = self.cli('anthropic', 'add', 'shared', 'api-key', data='private-anthropic')
        self.assertEqual(state['anthropic']['profiles'], [{'alias': 'shared', 'kind': 'api-key', 'enabled': True}])
        self.assertEqual(state['anthropic']['gateway'], 'stopped')
        self.assertFalse(state['claude']['launch_enabled'])
        self.cli('anthropic', 'add', 'other', 'codex-oauth', data=oauth(1), ok=False)
        self.cli('anthropic', 'disable', 'shared')
        self.cli('anthropic', 'start', ok=False)
        self.cli('anthropic', 'remove', 'shared')
        self.assertEqual(self.accounts.pool.read_bytes(), saved)
        self.assertTrue(self.accounts.paused.exists())


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        data = self.rfile.read(int(self.headers['Content-Length']))
        self.server.received.append((self.path, dict(self.headers), data))
        status = self.server.upstream_status
        self.send_response(status)
        self.send_header('Content-Type', 'text/event-stream')
        self.end_headers()
        if status == 200:
            self.wfile.write(b'data: {"type":"response.completed"}\n\n')
        else:
            self.wfile.write(b'private-upstream-error')


class Requests(unittest.TestCase):
    def listen(self, server):
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = accounts.Accounts(Path(folder.name))
        for alias in ('one', 'two'):
            self.store.change('add', alias, 'api-key', 'private-openai-' + alias)
        self.upstream = self.listen(ThreadingHTTPServer(('127.0.0.1', 0), Fixture))
        self.upstream.received = []
        self.upstream.upstream_status = 200
        self.server = self.listen(gateway.Server(self.store, ('127.0.0.1', 0)))
        mock = patch.object(gateway, 'openai', lambda: http.client.HTTPConnection(*self.upstream.server_address))
        mock.start()
        self.addCleanup(mock.stop)

    def send(self, session=None, *, expected=200, path='/v1/responses', extra=None, body=b'{}'):
        headers = {'Authorization': 'Bearer ' + self.store.client(), 'Cookie': 'never-forward',
                   'Content-Type': 'application/json', 'X-Api-Key': 'never-forward'}
        if session:
            headers['session_id'] = session
        headers.update(extra or {})
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=4)
        try:
            conn.request('POST', path, body, headers)
            response = conn.getresponse()
            data = response.read()
            self.assertEqual(response.status, expected)
            self.assertNotIn(b'private-', data)
            if expected == 200:
                self.assertIn(b'response.completed', data)
                forwarded = self.upstream.received[-1][1]
                self.assertNotIn('Cookie', forwarded)
                self.assertNotIn('X-Api-Key', forwarded)
                return forwarded['Authorization']
        finally:
            conn.close()

    def test_messages_only_accept_local_proxy_auth_and_isolate_headers(self):
        proxy = accounts.Accounts(self.store.home, 'anthropic')
        proxy.change('add', 'team', 'api-key', 'private-anthropic-key')
        server = self.listen(gateway.Server(proxy, ('127.0.0.1', 0)))
        self.assertNotEqual(proxy.client(), self.store.client())
        self.assertFalse((proxy.root / 'codex').exists())

        def send(path, code, **headers):
            connection = http.client.HTTPConnection(*server.server_address, timeout=4)
            with self.subTest(path=path, expected=code):
                try:
                    connection.request('POST', path, b'{}', {'Content-Type': 'application/json', **headers})
                    response = connection.getresponse()
                    self.assertEqual(response.status, code)
                    self.assertNotIn(b'private-', response.read())
                finally:
                    connection.close()

        auth = {'x-api-key': proxy.client()}
        with patch.object(gateway, 'anthropic', lambda: http.client.HTTPConnection(*self.upstream.server_address)):
            send('/v1/messages', 401, **{'x-api-key': self.store.client()})
            send('/v1/messages', 401, Origin='null', **auth)
            send('/v1/messages', 401, Authorization='Bearer ' + proxy.client(), **auth)
            send('/v1/responses', 404, **auth)
            self.send(path='/v1/messages', expected=404)
            self.assertEqual(self.upstream.received, [])
            send('/v1/messages', 200, Cookie='never-forward', **auth)
            headers = {name.lower(): value for name, value in self.upstream.received[-1][1].items()}
            self.assertEqual(headers['x-api-key'], 'private-anthropic-key')
            self.assertEqual(headers['anthropic-version'], '2023-06-01')
            self.assertNotIn('authorization', headers)
            self.assertNotIn('cookie', headers)
            send('/v1/messages/count_tokens', 200, Authorization='Bearer ' + proxy.client())
            proxy.change('disable', 'team')
            send('/v1/messages', 503, **auth)
            self.assertEqual(len(self.upstream.received), 2)

    def test_real_http_pool_pin_hot_disable_and_no_replay(self):
        self.assertEqual(self.send('first'), 'Bearer private-openai-one')
        self.assertEqual(self.send('second'), 'Bearer private-openai-two')
        self.assertEqual(self.send('second'), 'Bearer private-openai-two')
        self.store.change('disable', 'two')
        self.send('second', expected=503)
        self.assertEqual(self.send('third'), 'Bearer private-openai-one')
        self.store.change('enable', 'two')
        self.store.change('pin', 'two')
        self.assertEqual(self.send('new'), 'Bearer private-openai-two')
        self.store.change('disable', 'two')
        self.send('new', expected=503)
        self.store.change('pool')
        self.upstream.upstream_status = 429
        self.send(expected=429)
        self.assertEqual(len(self.upstream.received), 6)
        self.store.change('disable', 'one')
        self.send(expected=503)

    def test_mixed_oauth_and_key_routing(self):
        self.store.change('replace', 'two', 'codex-oauth', oauth(2))
        with patch.object(gateway, 'Bridge') as create:
            worker = create.return_value
            worker.port = self.upstream.server_port
            worker.process.poll.return_value = None
            worker.active = 0
            worker.token = 'private-adapter'
            self.assertEqual(self.send(), 'Bearer private-openai-one')
            self.assertEqual(self.send(), 'Bearer private-adapter')
            self.store.change('disable', 'two')
            self.server.router.reap()
            worker.close.assert_called_once()
            self.assertEqual(self.send(), 'Bearer private-openai-one')
        self.store.change('enable', 'two')
        self.store.change('pin', 'two')
        self.send(expected=503)
        self.assertEqual(len(self.upstream.received), 3)

    def test_no_management_destination_override_or_browser_requests(self):
        self.send(extra={'Authorization': 'Bearer wrong'}, expected=401)
        self.send(extra={'Origin': 'https://example.invalid'}, expected=401)
        self.send(path='/v8/management/config', expected=404)
        self.send(path='http://127.0.0.1:2080/v1/responses', expected=404)
        self.send(body=b'not JSON', expected=400)
        self.assertEqual(self.upstream.received, [])

    def test_proxy_and_adapter_policy(self):
        config = codex_bridge.settings(10001, 'private', '/private')
        self.assertEqual(config['server']['host'], '127.0.0.1')
        self.assertFalse(config['management']['secret-key'])
        self.assertEqual(config['requests']['proxy-url'], 'http://127.0.0.1:2080')
        self.assertFalse(config['plugins']['enabled'])
