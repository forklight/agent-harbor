"""Local authenticated Responses endpoint; never proxy arbitrary destinations or replay a request."""
from collections import OrderedDict
from contextlib import contextmanager
import fcntl
import hmac
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import signal
import ssl
import sys
import threading

from accounts import AccountError, Accounts, private_file
from codex_bridge import Bridge


ADDRESS = ('127.0.0.1', 8318)
ANTHROPIC_ADDRESS = ('127.0.0.1', 8319)
MAX_BODY = 32 * 1024 * 1024


def upstream_tls(host):
    connection = http.client.HTTPSConnection('127.0.0.1', 2080, timeout=180, context=ssl.create_default_context())
    connection.set_tunnel(host, 443)
    return connection


def openai():
    return upstream_tls('api.openai.com')


def anthropic():
    return upstream_tls('api.anthropic.com')


class Router:
    def __init__(self, accounts):
        self.accounts = accounts
        self.lock = threading.Lock()
        self.bridges = {}
        self.sessions = OrderedDict()
        self.counter = 0

    def select(self, state, session, models):
        enabled = {name: item for name, item in state['profiles'].items() if item['enabled']}
        if state['pin'] is not None:
            return enabled.get(state['pin'])
        if not enabled:
            return None
        if models:
            return next(iter(enabled.values()))
        if session and session in self.sessions:
            self.sessions.move_to_end(session)
            return next((entry for entry in enabled.values() if entry['id'] == self.sessions[session]), None)
        name = list(enabled)[self.counter % len(enabled)]
        self.counter += 1
        if session:
            self.sessions[session] = enabled[name]['id']
            if len(self.sessions) > 4096:
                self.sessions.popitem(last=False)
        return enabled[name]

    @contextmanager
    def upstream(self, session, models):
        bridge = None
        with self.lock, self.accounts.locked():
            profile = self.select(self.accounts.read(), session, models)
            if not profile:
                raise AccountError('No available credential.')
            if profile['kind'] == 'api-key':
                connection = anthropic() if self.accounts.provider == 'anthropic' else openai()
                token = profile['key']
            else:
                identity = profile['id']
                if identity not in self.bridges:
                    self.bridges[identity] = Bridge(self.accounts.root, identity)
                bridge = self.bridges[identity]
                if bridge.process.poll() is not None:
                    raise AccountError('Adapter stopped.')
                connection = http.client.HTTPConnection('127.0.0.1', bridge.port, timeout=180)
                token = bridge.token
                bridge.active += 1
        try:
            yield connection, token
        finally:
            connection.close()
            if bridge:
                with self.lock:
                    bridge.active -= 1

    def reap(self, stopping=False):
        with self.lock:
            if not self.bridges:
                return
            state = self.accounts.read() if not stopping else {'profiles': {}}
            active = {entry['id'] for name, entry in state['profiles'].items()
                      if entry['enabled'] and state['pin'] in (None, name)}
            for identity, bridge in list(self.bridges.items()):
                if not bridge.active and (identity not in active or bridge.process.poll() is not None):
                    self.bridges.pop(identity).close()


class Handler(BaseHTTPRequestHandler):
    timeout = 20

    def log_message(self, *args):
        pass

    def error(self, status):
        body = b'{"error":{"message":"Harbor: request unavailable. Check credentials and egress."}}'
        self.send_response_only(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def dispatch(self):
        claude = self.server.router.accounts.provider == 'anthropic'
        auth = self.headers.get_all('Authorization', [])
        if claude:
            auth += ['Bearer ' + key for key in self.headers.get_all('x-api-key', [])]
        if ('Origin' in self.headers or 'Transfer-Encoding' in self.headers or len(auth) != 1 or
                not hmac.compare_digest(auth[0].encode(), self.server.authorization)):
            return self.error(401)
        models = not claude and self.command == 'GET' and self.path == '/v1/models'
        paths = ('/v1/messages', '/v1/messages/count_tokens') if claude else ('/v1/responses', '/v1/responses/compact')
        if not models and not (self.command == 'POST' and self.path in paths):
            return self.error(404)
        body = None
        session = self.headers.get('session_id') or self.headers.get('X-Session-ID') or self.headers.get('conversation_id')
        if not models:
            if (len(self.headers.get_all('Content-Length', [])) != 1 or not self.headers['Content-Length'].isascii()
                    or not self.headers['Content-Length'].isdigit() or len(self.headers['Content-Length']) > 9
                    or self.headers.get_content_type() != 'application/json' or 'Content-Encoding' in self.headers):
                return self.error(400)
            length = int(self.headers['Content-Length'])
            if not 0 < length <= MAX_BODY:
                return self.error(413)
            body = self.rfile.read(length)
            if len(body) != length:
                return self.error(400)
            try:
                request = json.loads(body)
                if not isinstance(request, dict):
                    return self.error(400)
                session = session or request.get('prompt_cache_key')
            except (ValueError, RecursionError):
                return self.error(400)
        if session is not None and (not isinstance(session, str) or len(session) > 512):
            return self.error(400)
        sent = False
        try:
            with self.server.router.upstream(session, models) as (connection, token):
                headers = {'Content-Type': 'application/json', 'Accept-Encoding': 'identity'}
                if claude:
                    headers.update({'x-api-key': token, 'anthropic-version': '2023-06-01'})
                else:
                    headers['Authorization'] = 'Bearer ' + token
                if self.headers.get('Accept') == 'text/event-stream':
                    headers['Accept'] = 'text/event-stream'
                connection.request(self.command, self.path, body, headers)
                response = connection.getresponse()
                if not 200 <= response.status < 300:
                    return self.error(response.status if 400 <= response.status < 600 else 502)
                content = response.headers.get_content_type()
                if content not in ('application/json', 'text/event-stream') or response.getheader('Content-Encoding', 'identity') != 'identity':
                    return self.error(502)
                sent = True
                self.send_response_only(response.status)
                self.send_header('Content-Type', content)
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                while chunk := response.read1(65536):
                    self.wfile.write(chunk)
        except (AccountError, OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
            if not sent:
                self.error(503)

    do_GET = do_POST = dispatch


class Server(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, accounts, address=None):
        self.router = Router(accounts)
        self.authorization = ('Bearer ' + accounts.client()).encode()
        super().__init__(address or (ANTHROPIC_ADDRESS if accounts.provider == 'anthropic' else ADDRESS), Handler)

    def handle_error(self, request, client_address):
        pass

    def server_close(self):
        super().server_close()
        self.router.reap(stopping=True)


def running(accounts):
    with private_file(accounts.root / 'gateway.lock', create=True) as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        return False


def serve(accounts):
    marker = accounts.root / 'gateway.run'
    with private_file(accounts.root / 'gateway.lock', create=True) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with Server(accounts) as server:
            signal.signal(signal.SIGTERM, lambda *_: marker.unlink(missing_ok=True))
            server.timeout = 0.5
            marker.touch(mode=0o600, exist_ok=True)
            try:
                while marker.exists():
                    server.handle_request()
                    server.router.reap()
            finally:
                marker.unlink(missing_ok=True)


if __name__ == '__main__':
    os.umask(0o077)
    serve(Accounts(Path.home(), sys.argv[1] if len(sys.argv) > 1 else 'gpt'))
