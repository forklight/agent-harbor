"""Manage GPT profiles and Claude's independent official sign-in inside Webtop."""
import getpass
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import warnings

from accounts import AccountError, Accounts
import codex_bridge
import gateway


USAGE = '''harbor-accounts [status | panel | menu]
harbor-accounts gpt add|replace ALIAS api-key|codex-oauth   (hidden prompt or stdin)
harbor-accounts gpt enable|disable|remove|pin ALIAS
harbor-accounts gpt pool|start|stop|launch
harbor-accounts gpt install-adapter < pinned.tar.gz
harbor-accounts anthropic add|replace ALIAS api-key   (hidden prompt or stdin)
harbor-accounts anthropic enable|disable|remove ALIAS
harbor-accounts anthropic start|stop
harbor-accounts claude open|pause|resume'''


def read_secret():
    if sys.stdin.isatty():
        with warnings.catch_warnings():
            warnings.simplefilter('error', getpass.GetPassWarning)
            return getpass.getpass('Secret (one line, hidden): ').strip()
    data = sys.stdin.read(65537)
    if len(data) > 65536:
        raise AccountError('Input exceeds 64 KiB.')
    return data.strip()


def detached(command, **kwargs):
    return subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True, **kwargs)


def start(accounts):
    marker = accounts.root / 'gateway.run'
    if gateway.running(accounts):
        if marker.exists():
            accounts.client()
            return
        raise AccountError('Gateway is starting or draining requests.')
    if not any(item['enabled'] for item in accounts.read()['profiles'].values()):
        raise AccountError('Enable a credential first.')
    marker.unlink(missing_ok=True)
    child = detached([sys.executable, '-B', str(Path(__file__).with_name('gateway.py')), accounts.provider],
                     env={'HOME': str(accounts.home), 'PATH': '/usr/bin:/bin'})
    for _ in range(60):
        if child.poll() is not None:
            break
        if marker.exists() and gateway.running(accounts):
            return
        time.sleep(0.05)
    raise AccountError('Start not confirmed. Check the local port and account status before retrying.')


def action(accounts, args):
    if args[:1] == ['anthropic']:
        accounts = Accounts(accounts.home, 'anthropic')
    match args:
        case ['gpt' | 'anthropic', ('add' | 'replace') as operation, name, ('api-key' | 'codex-oauth') as kind]:
            accounts.change(operation, name, kind, read_secret())
        case ['gpt' | 'anthropic', ('enable' | 'disable' | 'remove' | 'pin') as operation, name]:
            accounts.change(operation, name)
        case ['gpt', 'pool']:
            accounts.change('pool')
        case ['gpt', 'install-adapter']:
            if sys.stdin.isatty():
                raise AccountError('Use stdin to supply the pinned Linux amd64 archive.')
            codex_bridge.install(accounts.root, sys.stdin.buffer)
        case ['gpt' | 'anthropic', 'start']:
            start(accounts)
        case ['gpt' | 'anthropic', 'stop']:
            (accounts.root / 'gateway.run').unlink(missing_ok=True)
        case ['gpt', 'launch']:
            launcher = Path('/usr/lib/chatgpt/codex-launcher')
            if not os.access(launcher, os.X_OK):
                raise AccountError('Install the official Linux desktop app first or connect an external client.')
            start(accounts)
            detached([str(launcher), '--ozone-platform=x11', '--proxy-server=http://127.0.0.1:2080',
                      '--user-data-dir=' + str(accounts.root / 'desktop')],
                     env={**os.environ, 'CODEX_HOME': str(accounts.root / 'codex')})
            return 'Launch requested. Verify the Harbor profile in the desktop window.'
        case ['claude', ('pause' | 'resume') as operation]:
            accounts.claude(operation == 'resume')
            return 'Future launches changed. Existing sessions and the official keyring were not touched.'
        case ['claude', 'open']:
            if accounts.paused.exists():
                raise AccountError('Resume Claude launches first.')
            layer = accounts.home / 'proot-apps/ghcr.io_linuxserver_proot-apps_claude'
            if not (layer / 'SHALAYER').is_file():
                raise AccountError('Install Claude Desktop from Harbor first.')
            detached([str(accounts.home / '.local/bin/sandbox-claude-desktop')])
            return 'Use the official Claude account menu to sign in, switch accounts or sign out.'
        case ['status']:
            pass
        case _:
            raise AccountError(USAGE)


def pool_snapshot(accounts):
    try:
        pool = accounts.describe()[accounts.provider]
        pool['gateway'] = ('stopped' if not gateway.running(accounts) else
                           'running' if (accounts.root / 'gateway.run').exists() else 'draining')
        return pool
    except (ValueError, TypeError, AccountError, OSError, AttributeError, KeyError):
        return {'error': 'Store unreadable; check format and permissions.', 'profiles': [], 'pin': None,
                'gateway': 'unknown'}


def snapshot(accounts):
    proxy = {'profiles': [], 'gateway': 'stopped', 'pin': None}
    if (accounts.root / 'anthropic').exists():
        try:
            proxy = pool_snapshot(Accounts(accounts.home, 'anthropic'))
        except (AccountError, OSError):
            proxy.update(error='Check Anthropic directory permissions.', gateway='unknown')
    return {'gpt': pool_snapshot(accounts), 'claude': accounts.claude_status(), 'anthropic': proxy}


def status(accounts):
    result = snapshot(accounts)
    try:
        codex_bridge.verify(accounts.root / 'cli-proxy-api')
        result['gpt']['oauth_adapter'] = 'verified'
    except FileNotFoundError:
        result['gpt']['oauth_adapter'] = 'not installed'
    except (AccountError, OSError):
        result['gpt']['oauth_adapter'] = 'invalid'
    return result


def menu(accounts):
    choices = {'1': 'gpt add', '2': 'gpt replace', '3': 'gpt enable', '4': 'gpt disable',
               '5': 'gpt remove', '6': 'gpt pin', '7': 'gpt pool', '8': 'gpt start', '9': 'gpt stop',
               'g': 'gpt launch', 'c': 'claude open', 'p': 'claude pause', 'r': 'claude resume'}
    message = ''
    while True:
        current = status(accounts)
        pool = current['gpt']
        print('\033[2J\033[HHarbor / Accounts                                        q  Close')
        print('\nGPT    Gateway:', pool['gateway'], '  Routing:', 'pinned: ' + pool['pin'] if pool['pin'] else 'pool')
        print('  Optional Codex OAuth adapter:', pool['oauth_adapter'])
        for entry in pool['profiles']:
            print('  {:32} {:15} {}'.format(entry['alias'], entry['kind'], 'enabled' if entry['enabled'] else 'disabled'))
        if pool.get('error'):
            print('  ' + pool['error'])
        elif not pool['profiles']:
            print('  No credentials yet. Add an API key or Codex OAuth record.')
        print('\n  1 Add    2 Replace    3 Enable    4 Disable    5 Remove')
        print('  6 Pin    7 Pool       8 Start     9 Stop       g Open ChatGPT')
        print('\nClaude / Official OAuth    Launch:', 'allowed' if current['claude']['launch_enabled'] else 'paused')
        print('  c Open / switch account    p Pause launches    r Resume')
        print('\n' + message)
        choice = input('Choose an action: ').strip().lower()
        if choice == 'q':
            return
        message = ''
        if choice not in choices:
            continue
        args = choices[choice].split()
        if choice in ('1', '2', '3', '4', '5', '6'):
            args.append(input('Non-secret alias: ').strip())
        if choice in ('1', '2'):
            print('Stored in private workspace files, not encrypted. OAuth requires the optional adapter.')
            kind = input('1 OpenAI API key   2 Codex OAuth JSON   Other: cancel > ')
            if kind not in ('1', '2'):
                continue
            args.append('api-key' if kind == '1' else 'codex-oauth')
        if choice in ('2', '5') and input('Discard the old local credential? Type yes: ') != 'yes':
            continue
        try:
            message = action(accounts, args) or 'Done.'
        except AccountError as error:
            message = str(error)
        except (ValueError, OSError, getpass.GetPassWarning):
            message = 'Check the input and private file permissions.'


def main(args):
    os.umask(0o077)
    if args in (['--help'], ['-h']):
        print(USAGE)
        return 0
    try:
        accounts = Accounts(Path.home())
        if args == ['menu']:
            menu(accounts)
        else:
            message = action(accounts, args or ['status'])
            print(json.dumps({'ok': True, **status(accounts), 'message': message}))
        return 0
    except AccountError as error:
        print(json.dumps({'ok': False, 'error': str(error)}))
    except (ValueError, KeyError, TypeError, AttributeError, OSError, EOFError, KeyboardInterrupt,
            RecursionError, getpass.GetPassWarning):
        print(json.dumps({'ok': False, 'error': 'Check input, private files and workspace permissions.'}))
    return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
