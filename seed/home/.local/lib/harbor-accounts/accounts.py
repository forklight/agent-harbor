"""Workspace-only account controls. Claude owns its OAuth session and keyring."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import tempfile
import tomllib


class AccountError(Exception):
    pass


def private_dir(path):
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise AccountError('Expected a private account directory (0700).')
    return path


def private_file(path, *, create=False):
    flags = os.O_RDWR | os.O_CREAT if create else os.O_RDONLY
    stream = os.fdopen(os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600), 'r')
    info = os.fstat(stream.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid() or info.st_mode & 0o077:
        stream.close()
        raise AccountError('Expected a private account file (0600).')
    return stream


def write_private(path, text):
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as output:
        try:
            output.write(text)
            output.flush()
            os.fsync(output.fileno())
            os.replace(output.name, path)
        finally:
            Path(output.name).unlink(missing_ok=True)


def secret(kind, value):
    if kind == 'api-key' and re.fullmatch(r'[A-Za-z0-9._~-]{12,512}', value):
        return value
    if kind == 'codex-oauth':
        record = json.loads(value)
        required = ('access_token', 'refresh_token', 'account_id')
        if (isinstance(record, dict) and record.get('type') == 'codex' and not record.get('disabled')
                and all(isinstance(record.get(key), str) and record[key] for key in required)):
            fields = (*required, 'type', 'id_token', 'email', 'expired', 'last_refresh')
            return {key: record[key] for key in fields if isinstance(record.get(key), str)}
    raise AccountError('Expected an OpenAI API key or an enabled Codex OAuth JSON record.')


def check_name(name):
    if not re.fullmatch(r'[a-z][a-z0-9_-]{0,30}', name) or name.startswith('sk-'):
        raise AccountError('Use a short non-secret alias: lowercase letters, digits, _ or -.')


class Accounts:
    def __init__(self, home, provider='gpt'):
        if provider not in ('gpt', 'anthropic'):
            raise AccountError('Unknown provider.')
        self.home = home
        self.provider = provider
        self.root = private_dir(home / '.harbor-accounts')
        self.paused = self.root / 'claude.paused'
        if provider == 'anthropic':
            self.root = private_dir(self.root / 'anthropic')
        self.pool = self.root / f'{provider}.json'

    @contextmanager
    def locked(self):
        with private_file(self.root / 'accounts.lock', create=True) as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def read(self):
        try:
            with private_file(self.pool) as stream:
                state = json.load(stream)
        except FileNotFoundError:
            return {'version': 1, 'pin': None, 'profiles': {}}
        if state['version'] != 1:
            raise AccountError('Unsupported account store version.')
        for name, profile in state['profiles'].items():
            check_name(name)
            if self.provider == 'anthropic' and profile['kind'] != 'api-key':
                raise AccountError('Only Anthropic API keys are supported.')
            if (type(profile['enabled']) is not bool or profile['kind'] not in ('api-key', 'codex-oauth')
                    or not re.fullmatch('[a-f0-9]{32}', profile['id'])):
                raise AccountError('Invalid account record.')
            if profile['kind'] == 'api-key':
                secret('api-key', profile['key'])
        if state['pin'] is not None and state['pin'] not in state['profiles']:
            raise AccountError('Invalid account selection.')
        return state

    def describe(self):
        state = self.read()
        return {self.provider: {'pin': state['pin'], 'profiles': [
            {'alias': name, 'kind': entry['kind'], 'enabled': entry['enabled']}
            for name, entry in state['profiles'].items()]},
            'claude': self.claude_status()}

    def claude_status(self):
        return {'mode': 'official-oauth', 'launch_enabled': not self.paused.exists(), 'session': 'managed-by-claude'}

    def change(self, action, name=None, kind=None, value=None):
        if self.provider == 'anthropic' and (kind not in (None, 'api-key') or action in ('pin', 'pool')):
            raise AccountError('Use separate Anthropic API keys, not desktop sessions.')
        with self.locked():
            state = self.read()
            profiles = state['profiles']
            if action == 'pool':
                state['pin'] = None
            else:
                check_name(name)
                if action == 'add':
                    if name in profiles:
                        raise AccountError('Alias already exists. Use replace to rotate it.')
                elif name not in profiles:
                    raise AccountError('Unknown GPT alias.')
                if action in ('remove', 'replace') and profiles[name]['kind'] == 'codex-oauth':
                    with private_file(self.root / profiles[name]['id'] / 'worker.lock', create=True) as lock:
                        try:
                            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        except BlockingIOError:
                            raise AccountError('Disable the OAuth account and wait for active requests to finish first.') from None
                if action in ('add', 'replace'):
                    material = secret(kind, value)
                    old = profiles.get(name, {})
                    entry = {'id': secrets.token_hex(16), 'kind': kind, 'enabled': old.get('enabled', True)}
                    if kind == 'api-key':
                        entry['key'] = material
                    else:
                        directory = private_dir(self.root / entry['id'])
                        write_private(private_dir(directory / 'auth') / 'codex.json', json.dumps(material))
                    profiles[name] = entry
                elif action == 'remove':
                    if state['pin'] == name:
                        raise AccountError('Choose another alias or pool mode before removing the pinned account.')
                    old = profiles.pop(name)
                elif action in ('enable', 'disable'):
                    profiles[name]['enabled'] = action == 'enable'
                elif action == 'pin':
                    if not profiles[name]['enabled']:
                        raise AccountError('Enable this account before selecting it.')
                    state['pin'] = name
                else:
                    raise AccountError('Unknown account operation.')
            write_private(self.pool, json.dumps(state))
            if action in ('remove', 'replace') and old['kind'] == 'codex-oauth':
                shutil.rmtree(self.root / old['id'])

    def claude(self, enabled):
        if enabled:
            self.paused.unlink(missing_ok=True)
        else:
            write_private(self.paused, 'Launch paused; official session unchanged.\n')

    def client(self):
        with self.locked():
            path = self.root / 'client-token'
            config = private_dir(self.root / 'codex') / 'config.toml' if self.provider == 'gpt' else None
            try:
                with private_file(path) as stream:
                    token = stream.read()
                if not re.fullmatch('[a-f0-9]{64}', token):
                    raise AccountError('Invalid local client token.')
            except FileNotFoundError:
                if config and config.exists():
                    raise AccountError('Client token missing. Check the private backup before reconnecting.')
                token = secrets.token_hex(32)
                write_private(path, token)
            if config is None:
                return token
            if config.exists() or config.is_symlink():
                with private_file(config) as stream:
                    settings = tomllib.loads(stream.read())
                provider = settings.get('model_providers', {}).get('harbor', {})
                if (settings.get('model_provider') != 'harbor' or provider.get('wire_api') != 'responses'
                        or provider.get('base_url') != 'http://127.0.0.1:8318/v1'
                        or provider.get('experimental_bearer_token') != token):
                    raise AccountError('Harbor client settings changed; check the private profile before starting.')
            else:
                write_private(config, 'model_provider = "harbor"\n\n[model_providers.harbor]\n'
                              'name = "Harbor"\nbase_url = "http://127.0.0.1:8318/v1"\n'
                              'wire_api = "responses"\nsupports_websockets = false\n'
                              f'experimental_bearer_token = "{token}"\n')
            return token
