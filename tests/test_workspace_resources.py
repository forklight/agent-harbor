"""Exercise managed browser identities and shared desktop tools with synthetic state."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'seed/home/.local/lib/harbor-accounts'))
from accounts import AccountError
from browser_profiles import Browsers
import toolchain


class WorkspaceResources(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name).resolve()
        self.profiles = Browsers(self.home)
        self.tools = toolchain.Toolchain(self.home)

    def test_identity_uses_stable_opaque_directory_and_preserves_default(self):
        first = self.profiles.change('create', name='Personal')
        second = self.profiles.change('create', name='Work')
        self.profiles.change('bind', first, source='claude')
        self.profiles.change('bind', second, source='chatgpt')
        self.profiles.change('rename', first, name='Work / example; $()')
        saved = Browsers(self.home)
        self.assertEqual(len(saved.command()), 1)
        self.assertEqual(saved.command(first), saved.command(source='claude'))
        self.assertEqual(saved.command(second), saved.command(source='chatgpt'))
        self.assertNotEqual(saved.command(first), saved.command(second))
        for identity in (first, second):
            launcher, flag = saved.command(identity)
            self.assertEqual(launcher, str(self.home / '.local/bin/sandbox-browser'))
            self.assertEqual(flag, '--user-data-dir=' + str(saved.root / 'browser-data' / identity))
            self.assertEqual(Path(flag.split('=', 1)[1]).stat().st_mode & 0o777, 0o700)
        self.assertEqual(saved.path.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(AccountError):
            saved.change('forget', first)
        saved.change('bind', 'default', source='claude')
        saved.change('forget', first)
        self.assertTrue((saved.root / 'browser-data' / first).is_dir())
        with self.assertRaises(AccountError):
            saved.command(first)

    def test_no_proxy_override_or_default_fallback(self):
        identity = self.profiles.change('create', name='Identity')
        self.profiles.change('bind', identity, source='claude')
        for value in ('--proxy-server=other', 'file:///tmp/test', 'javascript:alert(1)', 'https://', 'https://test/\n'):
            with self.assertRaises(AccountError):
                self.profiles.command(source='claude', url=value)
        url = 'https://example.invalid/?code=test&state=$(false)'
        self.assertEqual(self.profiles.command(source='claude', url=url)[-1], url)
        folder = self.profiles.root / 'browser-data' / identity
        folder.rmdir()
        with self.assertRaises(AccountError):
            self.profiles.command(source='claude', url=url)
        folder.symlink_to(self.home)
        with self.assertRaises(AccountError):
            self.profiles.command(identity)
        state = self.profiles.read()
        state['bindings']['claude'] = '../outside'
        self.profiles.path.write_text(json.dumps(state))
        with self.assertRaises(AccountError):
            self.profiles.command(source='claude')

    def test_claude_link_shim_preserves_literal_url_and_selects_bound_profile(self):
        identity = self.profiles.change('create', name='Claude')
        self.profiles.change('bind', identity, source='claude')
        shim = (ROOT / 'seed/home/.local/lib/sandbox-links/xdg-open').read_text()
        capture = self.home / 'nc'
        capture.write_text('#!/bin/sh\ncat\n')
        capture.chmod(0o700)
        url = 'https://example.invalid/?q=one&x=\'$(false);whoami'
        command = subprocess.check_output(['bash', '-c', shim.replace('/config/', str(self.home) + '/'), 'link', url],
                                          env=dict(os.environ, PATH=str(self.home) + os.pathsep + os.environ['PATH']), text=True)
        target = self.home / '.local/bin/harbor-accounts'
        target.parent.mkdir(parents=True)
        target.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
        target.chmod(0o700)
        self.assertEqual(subprocess.check_output(['bash', '-c', command], text=True).splitlines(),
                         ['browser', 'link', 'claude', url])

    def test_existing_guest_and_desktop_use_same_verified_cli(self):
        guest = self.tools.guest
        (guest / 'etc').mkdir(parents=True)
        (guest / 'etc/os-release').touch()
        (guest / 'SHALAYER').write_text('synthetic')
        source = self.home / 'synthetic'
        source.write_text('#!/bin/sh\nprintf "%s\\n" "$CODEX_HOME" "$@"\n')
        with patch.object(toolchain, 'CODEX_DIGEST', hashlib.sha256(source.read_bytes()).hexdigest()):
            self.tools.publish_codex(source)
            self.tools.publish_codex()
            env = dict(os.environ, CODEX_HOME='')
            for launcher in [self.tools.bins / 'codex', guest / 'usr/local/bin/codex']:
                result = subprocess.check_output([launcher, '--version'], text=True, env=env)
                self.assertEqual(result.splitlines(), [str(self.profiles.root / 'codex'), '--version'])
                blocked = subprocess.run([launcher, 'exec'], capture_output=True, text=True, env=env)
                self.assertNotEqual(blocked.returncode, 0)
                self.assertIn('Credentials', blocked.stderr)
                result = subprocess.check_output([launcher, 'exec', 'literal; $(false)'], text=True,
                                                 env=dict(os.environ, CODEX_HOME=str(self.home / 'test-profile')))
                self.assertEqual(result.splitlines(), [str(self.home / 'test-profile'), 'exec', 'literal; $(false)'])
            self.assertTrue(self.tools.describe()['codex']['shared'])
            self.assertFalse((self.profiles.root / 'client-token').exists())
            self.assertFalse((self.home / '.codex').exists())
            (self.profiles.root / 'codex').mkdir()
            (self.profiles.root / 'codex/config.toml').write_text('synthetic')
            self.assertEqual(subprocess.check_output([guest / 'usr/local/bin/codex', 'exec'], text=True, env=env).splitlines(),
                             [str(self.profiles.root / 'codex'), 'exec'])
            (self.tools.codex / 'codex').write_text('tampered')
            with self.assertRaises(ValueError):
                self.tools.publish_codex()

    def test_unverified_tool_and_conflicting_entry_not_published(self):
        source = self.home / 'invalid'
        source.write_text('not a pinned executable')
        with self.assertRaises(ValueError):
            self.tools.publish_codex(source)
        self.assertFalse(self.tools.codex.exists())
        entry = self.tools.bins / 'codex'
        self.assertFalse(entry.exists())
        entry.symlink_to(source)
        with self.assertRaises(ValueError):
            self.tools.publish_codex(source)
        self.assertEqual(entry.resolve(), source)
        self.assertEqual(source.read_text(), 'not a pinned executable')

    def test_relink_upgrades_only_the_known_legacy_launcher(self):
        source = self.home / 'synthetic'
        source.write_text('synthetic build')
        with patch.object(toolchain, 'CODEX_DIGEST', hashlib.sha256(source.read_bytes()).hexdigest()):
            self.tools.publish_codex(source)
            launcher = self.tools.codex / 'launcher'
            expected = launcher.read_bytes()
            launcher.write_bytes(b'personal launcher')
            with self.assertRaises(ValueError):
                self.tools.publish_codex()
            self.assertEqual(launcher.read_bytes(), b'personal launcher')
            launcher.write_bytes(b'legacy launcher')
            with patch.object(toolchain, 'LEGACY_LAUNCHER_DIGEST', hashlib.sha256(b'legacy launcher').hexdigest()):
                self.tools.publish_codex()
            self.assertEqual(launcher.read_bytes(), expected)
            self.assertEqual(launcher.stat().st_mode & 0o777, 0o700)
