"""Offline desktop navigation, action gates and private network profiles."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'seed/home/.local/lib/harbor-accounts'))
import accounts
import networks
import panel


DIRECT = dict(name='Local', mode='direct', dns='192.0.2.53', dns_port='53', expected='')
PROXY = dict(DIRECT, name='Tunnel', mode='shadowsocks', server='198.51.100.10', server_port='28443',
             expected='203.0.113.10', key='AAAAAAAAAAAAAAAAAAAAAA==')


class NetworkProfiles(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = networks.Networks(accounts.Accounts(Path(directory.name)).root)

    @patch.object(networks.ipaddress.IPv4Address, 'is_global', True)
    def test_private_drafts_and_preference_never_activate_a_route(self):
        with patch.object(networks.http.client, 'HTTPSConnection') as connection, patch.object(panel, 'controls') as controls:
            direct = self.store.change('save', **DIRECT)
            proxy = self.store.change('save', **PROXY)
            self.store.change('prefer', proxy)
            self.store.change('save', proxy, **dict(PROXY, name='Updated', key=''))
            state = networks.Networks(self.store.path.parent).describe()
            self.assertEqual(state['preferred'], proxy)
            self.assertEqual(state['profiles'][direct], DIRECT)
            self.assertEqual(state['profiles'][proxy]['name'], 'Updated')
            self.assertNotIn(PROXY['key'], json.dumps(state))
            self.assertNotIn('key', state['profiles'][proxy])
            self.assertEqual(self.store.path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(self.store.path.read_text())['profiles'][proxy]['key'], PROXY['key'])
            with self.assertRaises(networks.NetworkError):
                self.store.change('remove', proxy)
            with self.assertRaises(networks.NetworkError):
                self.store.change('save', **dict(DIRECT, name='updated'))
            self.store.change('prefer', None)
            self.store.change('remove', proxy)
            self.assertNotIn(PROXY['key'], self.store.path.read_text())
            connection.assert_not_called()
            self.assertFalse(controls.mock_calls)

    def test_invalid_settings_and_unsafe_store_are_refused(self):
        for value in ('localhost', '127.0.0.1', '10.0.0.1', '100.64.0.2', '192.168.1.1', '::1', '224.0.0.1'):
            with self.subTest(value=value), self.assertRaises(networks.NetworkError):
                self.store.change('save', **dict(DIRECT, dns=value))
        with patch.object(networks.ipaddress.IPv4Address, 'is_global', True):
            for invalid in (dict(PROXY, key='invalid'), dict(PROXY, server_port='0'), dict(DIRECT, key=PROXY['key']),
                            dict(DIRECT, dns_port='65536'), dict(DIRECT, name=''), dict(DIRECT, mode='auto')):
                with self.assertRaises(networks.NetworkError):
                    self.store.change('save', **invalid)
        self.assertFalse(self.store.path.exists())
        self.store.path.symlink_to(self.store.path.parent / 'not-a-store')
        with self.assertRaises(OSError):
            self.store.change('save', **DIRECT)

    @patch.object(networks.http.client, 'HTTPSConnection')
    def test_probe_uses_only_workspace_proxy_and_checks_expected_ip(self, connect):
        client = connect.return_value
        response = client.getresponse.return_value
        response.status = 200
        response.read.return_value = b'203.0.113.8'
        with patch.object(networks.ipaddress.IPv4Address, 'is_global', True):
            self.assertEqual(networks.probe('203.0.113.9'), ('203.0.113.8', False))
        client.set_tunnel.assert_called_once_with('api.ipify.org', 443)
        client.request.assert_called_once_with('GET', '/')
        client.request.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            networks.probe(None)
        self.assertEqual([call.args for call in connect.call_args_list], [('127.0.0.1', 2080)] * 2)
        self.assertEqual(client.close.call_count, 2)


class ControlCenter(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.center = panel.Panel.__new__(panel.Panel)
        self.center.accounts = accounts.Accounts(Path(directory.name))
        self.center.last_workspace = self.center.accounts.root / 'workspace'
        self.center.last_number = None
        self.center.refresh = Mock()
        self.center.prompt = Mock(return_value=False)

    @patch.object(panel, 'focus')
    @patch.object(panel.subprocess, 'run')
    def test_empty_workspace_lands_on_harbor_then_remembers_focus(self, run, focus):
        self.center.restore()
        focus.assert_called_once_with('Harbor')
        with patch.object(panel, 'workspace_number', return_value=3):
            self.center.tick()
        self.center.refresh.assert_not_called()
        self.center.restore()
        self.assertEqual(run.call_args.args[0], ['i3-msg', 'workspace number 3'])
        self.center.last_workspace.write_text('9; exec anything')
        self.center.restore()
        self.assertEqual(run.call_count, 1)
        self.assertFalse(self.center.accounts.pool.exists())

    @patch.object(panel, 'label', str)
    @patch.object(panel, 'controls')
    def test_confirmation_and_shared_action_runner(self, controls):
        for operation in ('install-chrome', 'install-claude', 'setup-keyring', 'update-claude', 'update-claude-code',
                          'install-codex', 'install-languages'):
            self.center.desktop_action(operation, 'Test')
        controls.start.assert_not_called()
        self.center.prompt.return_value = True
        self.center.desktop_action('install-chrome', 'Install')
        controls.start.assert_called_once_with('install-chrome')
        self.center.desktop_action('pause-claude-download', 'Pause')
        controls.pause_claude_download.assert_called_once_with()

    def test_all_pages_render_without_credentials_or_networks(self):
        with patch.multiple(panel, create=True, Gtk=MagicMock(), GdkPixbuf=Mock(), Pango=Mock(), SCALE=1), \
                patch.object(panel, 'app_status', return_value=None), patch.object(panel, 'GLib', create=True):
            center = panel.Panel(self.center.accounts)
            self.assertEqual(center.page, 'overview')
            for page in (*panel.PAGES, 'profiles', 'tools'):
                center.navigate(page)
                self.assertIsNotNone(center.state)
            self.assertFalse(center.accounts.pool.exists())
            self.assertFalse(center.networks.path.exists())

    def test_update_actions_follow_desktop_job_and_recovery_state(self):
        spec = importlib.util.spec_from_file_location('center_controls', ROOT / 'desktop/notifications/controls.py')
        controls = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(controls)
        controls.HOME = self.center.accounts.home
        controls.STATE = controls.HOME / '.local/state/sandbox-controls'
        claude = controls.HOME / 'proot-apps/ghcr.io_linuxserver_proot-apps_claude'
        claude.mkdir(parents=True)
        (claude / 'SHALAYER').write_text('installed')
        with patch.object(controls, 'tree', return_value={'Chatgpt'}), patch.object(controls, 'native_apps', return_value=False):
            current = controls.status()
        self.assertTrue(current['chatgpt_running'])
        self.center.native = False
        self.center.state = {'desktop': current}
        self.center.text = Mock()
        self.center.surface = Mock()
        self.center.control = Mock()
        current.update(target_version='2.0.0', claude_update={'state': 'partial', 'received': 2**20, 'size': 2**21})
        self.center.maintenance(current)
        self.assertTrue(any('1.0 / 2.0 MiB' in call.args[0] for call in self.center.text.call_args_list))
        self.assertIn('Resume update', [call.args[0] for call in self.center.control.call_args_list])
        current.update(busy=True, claude_download_pausable=True)
        self.center.control.reset_mock()
        self.center.maintenance(current)
        self.assertIn('Pause download', [call.args[0] for call in self.center.control.call_args_list])
        current.update(busy=False, claude_download_pausable=False)
        current['claude_update']['state'] = 'review'
        self.center.control.reset_mock()
        self.center.maintenance(current)
        self.assertEqual([call.args[0] for call in self.center.control.call_args_list], ['Check for updates', 'Set up keyring'])
        current['apps']['claude']['recovery'] = True
        self.center.control.reset_mock()
        self.center.application('claude', 64, 214, 400)
        self.center.control.return_value.set_sensitive.assert_called_once_with(False)


if __name__ == '__main__':
    unittest.main()
