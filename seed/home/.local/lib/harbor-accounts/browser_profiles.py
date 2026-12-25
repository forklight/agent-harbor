"""Separate Chrome user data, with the existing managed workspace network."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
from urllib.parse import urlsplit

from accounts import AccountError, private_dir, private_file, write_private


DEFAULT = 'default'
SOURCES = ('claude', 'chatgpt')


def validate_name(name):
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40 or not name.isprintable():
        raise AccountError('Choose a name of 1–40 printable characters.')
    return name.strip()


class Browsers:
    def __init__(self, home):
        self.home = home
        self.root = private_dir(home / '.harbor-accounts')
        self.path = self.root / 'browsers.json'

    def read(self):
        try:
            with private_file(self.path) as source:
                state = json.load(source)
        except FileNotFoundError:
            return dict(version=1, names={}, bindings=dict.fromkeys(SOURCES, DEFAULT))
        names, bindings = state['names'], state['bindings']
        if (state['version'] != 1 or not isinstance(names, dict) or not isinstance(bindings, dict)
                or set(bindings) != set(SOURCES)
                or not all(re.fullmatch('[a-f0-9]{32}', identity) and validate_name(name) == name
                           for identity, name in names.items())
                or any(identity != DEFAULT and identity not in names for identity in bindings.values())):
            raise AccountError('Invalid browser settings. Check the private profile registry.')
        return state

    def change(self, action, identity=None, name=None, source=None):
        with private_file(self.root / 'browsers.lock', create=True) as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state = self.read()
            names = state['names']
            if action == 'create':
                identity = secrets.token_hex(16)
            elif identity not in names and not (action == 'bind' and identity == DEFAULT):
                raise AccountError('Choose an existing browser profile.')
            if action in ('create', 'rename'):
                name = validate_name(name)
                if name.casefold() == DEFAULT or any(name.casefold() == other.casefold()
                                                     for key, other in names.items() if key != identity):
                    raise AccountError('This name is already in use.')
                names[identity] = name
                if action == 'create':
                    parent = private_dir(self.root / 'browser-data')
                    (parent / identity).mkdir(mode=0o700)
            elif action == 'bind' and source in SOURCES:
                state['bindings'][source] = identity
            elif action == 'forget':
                if identity in state['bindings'].values():
                    raise AccountError('Change the linked application first.')
                del names[identity]
            else:
                raise AccountError('Invalid browser operation.')
            write_private(self.path, json.dumps(state))
            return identity

    def command(self, identity=DEFAULT, *, source=None, url=None):
        if os.environ.get('HARBOR_NATIVE_APPS'):
            raise AccountError('Profiles require the Webtop Chrome launcher.')
        state = self.read()
        if source is not None:
            if source not in SOURCES:
                raise AccountError('Invalid application.')
            identity = state['bindings'][source]
        command = [str(self.home / '.local/bin/sandbox-browser')]
        if identity != DEFAULT:
            if identity not in state['names']:
                raise AccountError('Unknown browser profile.')
            folder = self.root / 'browser-data' / identity
            if not folder.is_dir() or folder.resolve() != folder:
                raise AccountError('Missing or unsafe browser directory. No fallback was opened.')
            private_dir(folder.parent)
            private_dir(folder)
            command.append('--user-data-dir=' + str(folder))
        if url is not None:
            if not url.startswith(('https://', 'http://')) or not url.isprintable() or not urlsplit(url).hostname:
                raise AccountError('Only HTTP and HTTPS links are supported.')
            command.append(url)
        return command


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    actions.add_parser('list')
    actions.add_parser('create').add_argument('name')
    for action in ('open', 'rename', 'forget', 'bind', 'link'):
        sub = actions.add_parser(action)
        if action in ('bind', 'link'):
            sub.add_argument('source', choices=SOURCES)
        sub.add_argument('url' if action == 'link' else 'identity')
        if action == 'rename':
            sub.add_argument('name')
    fields = vars(parser.parse_args())
    action = fields.pop('action')
    try:
        profiles = Browsers(Path.home())
        if action == 'list':
            print(json.dumps(profiles.read()))
        elif action in ('open', 'link'):
            command = profiles.command(**fields)
            os.execv(command[0], command)
        else:
            print(profiles.change(action, **fields))
    except AccountError as error:
        parser.exit(1, str(error) + '\n')
    except (ValueError, TypeError, AttributeError, OSError, KeyError):
        parser.exit(1, 'Browser operation refused. Check profile files and permissions.\n')


if __name__ == '__main__':
    os.umask(0o077)
    main()
