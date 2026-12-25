"""Panel permission boundary, operation locks and conservative package preflight."""
import asyncio
import fcntl
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import subprocess
import tarfile
import tempfile
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CONTROLS = load('controls_tests', 'desktop/notifications/controls.py')
UPDATE = load('update_tests', 'tools/update-claude.py')
INSTALL = load('controls_install_tests', 'tools/install-controls.py')
PROOT = load('proot_install_tests', 'tools/install-proot-app.py')
with patch.dict(sys.modules, {'controls': CONTROLS}):
    MANAGE = load('manage_tests', 'desktop/notifications/manage.py')


class ApplicationCommands(unittest.TestCase):
    def test_busy_browser_shortcut_shows_desktop_feedback(self):
        message = 'Another operation is running. Wait for it to finish.'
        with patch.object(CONTROLS, 'start', side_effect=RuntimeError(message)) as start, \
                patch.object(CONTROLS.subprocess, 'run') as dialog:
            self.assertEqual(CONTROLS.open_browser_shortcut(), 1)
            start.assert_called_once_with('open-browser')
            dialog.assert_called_once_with(['xmessage', '-center', message], check=False)

    def test_panel_failure_hints_only_accept_known_categories_for_failed_apps(self):
        value = dict(persistent=True, links='disabled', active=[], failed=['claude'],
                     failures={'chrome': 'package', 'claude': 'cancelled', 'other': 'private'})
        with patch.object(CONTROLS, 'panel_request', return_value=json.dumps(value)):
            self.assertEqual(CONTROLS.panel_status()['failures'], {'claude': 'cancelled'})
        value['failures']['claude'] = 'private.example'
        with patch.object(CONTROLS, 'panel_request', return_value=json.dumps(value)):
            self.assertEqual(CONTROLS.panel_status()['failures'], {})

    def test_both_desktop_entries_request_current_controls(self):
        digest = hashlib.sha256((ROOT / 'desktop/notifications/controls.js').read_bytes()).hexdigest()[:16]
        for entry in ('index-dashboard.html', 'index-web.html'):
            self.assertIn(f'desktop-controls.js?v={digest}"', (ROOT / 'desktop/ime' / entry).read_text())

    def test_panel_launch_and_consent_gates(self):
        current = {'desktop_ready': True, 'panel': {'persistent': True, 'links': 'idle', 'active': []},
                   'apps': {'claude': {'running': False}, 'chrome': {'first_run': True, 'running': False}}}
        with patch.dict(os.environ, {'HARBOR_NATIVE_APPS': 'arm64'}), patch.object(CONTROLS, 'status', return_value=current), \
                patch.object(CONTROLS, 'panel_request', return_value=b'accepted') as request, \
                patch.object(CONTROLS, 'i3') as ipc:
            for action in ('connect-links', 'open-browser'):
                with self.assertRaises(ValueError):
                    CONTROLS.perform(action)
            request.assert_not_called()
            ipc.assert_not_called()
            self.assertIn('guest terminal', CONTROLS.perform('open-claude'))
            ipc.assert_called_once_with('workspace number 2')
            request.assert_called_once_with('claude')
            current['apps']['claude']['running'] = True
            current['apps']['chrome'].update(first_run=False, running=True)
            CONTROLS.perform('connect-links')
            request.assert_called_with('links')
            current['panel']['links'] = 'connecting'
            with self.assertRaises(ValueError):
                CONTROLS.perform('connect-links')
            CONTROLS.perform('disconnect-links')
            request.assert_called_with('disconnect')
            current['panel']['links'] = 'disabled'
            with self.assertRaises(ValueError):
                CONTROLS.perform('connect-links')

    def test_browser_selects_workspace_before_first_run_dialog(self):
        current = {'desktop_ready': True, 'panel': {'active': []}, 'apps': {'chrome': {'running': False}}}
        events = []

        def request(name):
            events.append(name)
            return b'accepted'

        with patch.dict(os.environ, {'HARBOR_NATIVE_APPS': 'arm64'}), patch.object(CONTROLS, 'status', return_value=current), \
                patch.object(CONTROLS, 'i3', side_effect=events.append), patch.object(CONTROLS, 'panel_request', request):
            CONTROLS.perform('open-browser')
            self.assertEqual(events, ['workspace number 1', 'chrome'])
            current['panel']['active'] = ['chrome']
            with self.assertRaises(ValueError):
                CONTROLS.perform('open-browser')
            self.assertEqual(len(events), 2)
            current['apps']['chrome']['running'] = True
            CONTROLS.perform('open-browser')
            self.assertEqual(events[2:], ['[class="^Google-chrome$"] focus'])

    def test_open_chrome_does_not_focus_an_arbitrary_named_profile(self):
        current = {'apps': {'chrome': {'installed': True, 'recovery': False}}}
        with tempfile.TemporaryDirectory() as temp, patch.object(CONTROLS, 'HOME', Path(temp)), \
                patch.object(CONTROLS, 'native_apps', return_value=False), patch.object(CONTROLS, 'i3') as ipc, \
                patch.object(CONTROLS, 'tree', return_value={'Google-chrome'}), patch.object(CONTROLS, 'status', return_value=current):
            CONTROLS.perform('open-browser')
            ipc.assert_called_once_with('[class="^Google-chrome$"] focus')
            registry = Path(temp) / '.harbor-accounts/browsers.json'
            registry.parent.mkdir()
            registry.touch()
            CONTROLS.perform('open-browser')
            ipc.assert_called_with('workspace number 1; exec --no-startup-id /config/.local/bin/sandbox-browser')

    def test_native_desktop_only_focuses_existing_app(self):
        current = {'apps': {'claude': {'running': True, 'installed': False}}}
        with patch.dict(os.environ, {'HARBOR_NATIVE_APPS': 'arm64'}), patch.object(CONTROLS, 'i3') as ipc, \
                patch.object(CONTROLS, 'status', return_value=current), patch.object(subprocess, 'run') as run:
            CONTROLS.perform('open-claude')
            ipc.assert_called_once_with('[class="^com[.]anthropic[.]Claude$"] focus')
            current['apps']['claude']['running'] = False
            for action in ('open-claude', 'install-chrome', 'install-claude', 'setup-keyring', 'update-claude'):
                with self.assertRaises(ValueError):
                    CONTROLS.perform(action)
            self.assertEqual(ipc.call_count, 1)
            run.assert_not_called()

    def test_first_run_is_not_a_browser_window(self):
        prompt = {'window': 1, 'name': 'Google Chrome and ChromeOS Additional Terms of Service'}
        detected = CONTROLS.classes({'floating_nodes': [prompt]})
        self.assertIn(CONTROLS.CHROME_FIRST_RUN, detected)
        self.assertNotIn(CONTROLS.APP_CLASSES['chrome'], detected)
        self.assertNotIn(prompt['name'], detected)

    def test_offline_chrome_stream(self):
        spec = {'layer_size': 4, 'layer_digest': 'sha256:' + hashlib.sha256(b'good').hexdigest()}
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / 'layer'
            PROOT.receive_chrome(io.BytesIO(b'good'), target, spec)
            self.assertEqual(target.read_bytes(), b'good')
            for content in (b'bad', b'good!', b'evil'):
                target.unlink()
                with self.assertRaises(ValueError):
                    PROOT.receive_chrome(io.BytesIO(content), target, spec)

    def test_cli_lock_integrity_and_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            state = home / 'state'
            installer = home / 'installer'
            installer.write_bytes(b'synthetic')
            expected = {'installer': hashlib.sha256(installer.read_bytes()).hexdigest()}
            app = {'recovery': True, 'running': False, 'installed': True, 'present': True}
            status = {'desktop_ready': True, 'apps': {'claude': app}}
            with patch.object(CONTROLS, 'HOME', home), patch.object(CONTROLS, 'STATE', state), \
                    patch.object(CONTROLS, 'status', return_value=status), patch.object(CONTROLS, 'perform') as perform, \
                    patch.object(CONTROLS, 'desktop_env', return_value={}), patch.object(os, 'geteuid', return_value=1000):
                with self.assertRaises(ValueError):
                    MANAGE.manage('update-claude', expected)
                app['recovery'] = False
                with (state / 'action.lock').open('a') as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX)
                    with self.assertRaises(BlockingIOError):
                        MANAGE.manage('update-claude', expected)
                with self.assertRaises(ValueError):
                    MANAGE.manage('update-claude', {'installer': '0' * 64})
                perform.assert_not_called()
                MANAGE.manage('update-claude', expected)
                perform.assert_called_once_with('update-claude', pinned_update=True)
                self.assertEqual(json.loads((state / 'job.json').read_text())['state'], 'succeeded')
                perform.side_effect = RuntimeError('failure')
                with self.assertRaises(RuntimeError):
                    MANAGE.manage('update-claude', expected)
                self.assertEqual(json.loads((state / 'job.json').read_text())['state'], 'failed')


class PackagePreflight(unittest.TestCase):
    def test_package_commands_use_guest_admin_path(self):
        desktop_path = '/config/.local/bin:/usr/local/bin:/usr/bin:/bin'
        with patch.dict(os.environ, {'PATH': desktop_path}), patch.object(UPDATE.subprocess, 'run') as run:
            UPDATE.run('/usr/bin/dpkg', '--audit')
            run.assert_called_once_with([
                UPDATE.PROOT, '-0', '-R', str(UPDATE.ROOT), '/usr/bin/env',
                'PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin',
                '/usr/bin/dpkg', '--audit',
            ], check=True)
            self.assertEqual(os.environ['PATH'], desktop_path)

    def simulate_update(self, home, fail_install=False):
        root = home / 'proot-apps/ghcr.io_linuxserver_proot-apps_claude'
        root.mkdir(parents=True)
        (root / 'SHALAYER').write_text('synthetic layer')
        public = home / '.local/share/sandbox'
        public.mkdir(parents=True)
        (public / 'claude-update.lock.json').write_text(json.dumps({
            'version': '6.0', 'architecture': 'amd64', 'filename': 'pool/test.deb',
            'size': 4, 'sha256': '0' * 64}))
        real_run = subprocess.run
        installed = [False]

        def fake_run(*args, **kwargs):
            if args[0] == '/usr/bin/dpkg-query':
                return types.SimpleNamespace(stdout='6.0' if installed[0] else '5.0')
            if args[0] == '/usr/bin/dpkg-deb':
                if args[1] == '-f':
                    return types.SimpleNamespace(stdout='Package: claude-desktop\nVersion: 6.0\nArchitecture: amd64\n')
                Path(args[-1]).mkdir()
            if args[0] == '/usr/bin/apt-get':
                return types.SimpleNamespace(stdout='Inst claude-desktop [5.0] (6.0 local [amd64])\nConf claude-desktop (6.0 local [amd64])')
            if args[:3] == ('/usr/bin/dpkg', '--force-confold', '-i'):
                backup = home / '.local/state/sandbox-backups'
                archives = list(backup.glob('*.tar.gz'))
                self.assertEqual(len(archives), 1)
                with tarfile.open(archives[0]) as archive:
                    self.assertIn(str((root / 'SHALAYER').relative_to(home)), archive.getnames())
                self.assertEqual(archives[0].stat().st_mode & 0o777, 0o600)
                self.assertTrue((home / '.local/state/sandbox-apps/claude.updating').exists())
                if fail_install:
                    raise subprocess.CalledProcessError(1, 'synthetic dpkg')
                installed[0] = True
            return types.SimpleNamespace(stdout='')

        def process(args, **kwargs):
            if args[0] == 'tar':
                return real_run(args, **kwargs)
            return types.SimpleNamespace(returncode=1)

        with patch.object(UPDATE, 'HOME', home), patch.object(UPDATE, 'ROOT', root), \
                patch.object(UPDATE.os, 'geteuid', return_value=1000), \
                patch.dict(os.environ, {'HTTPS_PROXY': 'http://127.0.0.1:2080'}), \
                patch.object(UPDATE, 'claude_running', return_value=False), \
                patch.object(UPDATE, 'download', side_effect=lambda spec, target: target.write_bytes(b'test')), \
                patch.object(UPDATE, 'run', side_effect=fake_run), \
                patch.object(UPDATE.subprocess, 'run', side_effect=process):
            UPDATE.main()

    def test_private_backup_precedes_install_and_success_clears_marker(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            self.simulate_update(home)
            self.assertFalse((home / '.local/state/sandbox-apps/claude.updating').exists())

    def test_failed_install_keeps_backup_and_recovery_marker(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            with self.assertRaises(subprocess.CalledProcessError):
                self.simulate_update(home, fail_install=True)
            marker = home / '.local/state/sandbox-apps/claude.updating'
            self.assertTrue(Path(marker.read_text().strip()).is_file())

    def test_dependency_changes_and_removals_are_refused(self):
        UPDATE.validate_plan('Inst claude-desktop [5.0] (6.0 local-deb [amd64])\nConf claude-desktop (6.0 local-deb [amd64])')
        for plan in ('', 'Inst other-package (1.0)', 'Inst claude-desktop (6.0)\nRemv important-package [1.0]',
                     'Inst claude-desktop (6.0)\nInst dependency (1.0)'):
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                UPDATE.validate_plan(plan)

    def test_changed_maintainer_scripts_require_review(self):
        with tempfile.TemporaryDirectory() as temp:
            root, control = Path(temp) / 'root', Path(temp) / 'control'
            old = root / 'var/lib/dpkg/info'
            old.mkdir(parents=True)
            control.mkdir()
            (old / 'claude-desktop.postinst').write_text('original')
            (control / 'postinst').write_text('original')
            with patch.object(UPDATE, 'ROOT', root):
                UPDATE.compare_scripts(control)
                (control / 'postinst').write_text('unexpected change')
                with self.assertRaises(ValueError):
                    UPDATE.compare_scripts(control)
                reviewed = tuple(hashlib.sha256(text).hexdigest() for text in (b'original', b'unexpected change'))
                with patch.dict(UPDATE.REVIEWED_SCRIPTS, {'reviewed-package': {'postinst': reviewed}}):
                    UPDATE.compare_scripts(control, 'reviewed-package')
                    with self.assertRaises(UPDATE.ReviewRequired):
                        UPDATE.compare_scripts(control, 'different-package')
                    (old / 'claude-desktop.postinst').write_text('different baseline')
                    with self.assertRaises(UPDATE.ReviewRequired):
                        UPDATE.compare_scripts(control, 'reviewed-package')

    def test_bad_download_does_not_leave_installable_package(self):
        import io
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / 'package.deb'
            with patch.object(UPDATE, 'HOME', Path(temp)), \
                    patch.object(UPDATE, 'official_open', return_value=io.BytesIO(b'incorrect')):
                with self.assertRaises(ValueError):
                    UPDATE.download({'filename': 'pool/test.deb', 'size': 9, 'sha256': '0' * 64}, target)
            self.assertFalse(target.exists())

    def test_stable_index_selects_newest_amd64_and_rejects_unexpected_filename(self):
        def record(version, architecture='amd64'):
            return (f'Package: claude-desktop\nVersion: {version}\nArchitecture: {architecture}\n'
                    f'Filename: pool/main/c/claude-desktop/claude-desktop_{version}_{architecture}.deb\n'
                    f'Size: 4\nSHA256: {"a" * 64}\n')

        metadata = '\n'.join((record('19.2.0'), record('19.10.0'), record('25.0.0', 'arm64')))
        self.assertEqual(UPDATE.candidate(metadata)['version'], '19.10.0')
        with self.assertRaises(ValueError):
            UPDATE.candidate(metadata.replace('pool/main/', '../'))

    def test_quit_targets_only_claude_and_checks_normal_close_protocol(self):
        tree = json.dumps({'nodes': [
            {'window': 41, 'window_properties': {'class': 'com.anthropic.Claude'}},
            {'window': 42, 'window_properties': {'class': 'Google-chrome'}},
        ]})
        with patch.object(UPDATE.subprocess, 'check_output',
                          side_effect=[tree, 'WM_PROTOCOLS(ATOM): protocols  WM_DELETE_WINDOW', '[{"success":true}]']) as command, \
                patch.object(UPDATE, 'claude_running', return_value=False):
            UPDATE.quit_desktop()
            self.assertEqual(command.call_args_list[-1].args[0], ['i3-msg', '[id=41] kill window'])
        with patch.object(UPDATE.subprocess, 'check_output', side_effect=[tree, 'WM_TAKE_FOCUS']) as command:
            with self.assertRaisesRegex(ValueError, 'normal window close'):
                UPDATE.quit_desktop()
            self.assertEqual(command.call_count, 2)

    def test_quit_handles_claude_left_in_background(self):
        with patch.object(UPDATE, 'claude_windows', return_value=[]), \
                patch.object(UPDATE, 'claude_running', side_effect=[True, False]), \
                patch.object(UPDATE, 'stop_background_claude') as stop, \
                patch.object(UPDATE.time, 'sleep'):
            UPDATE.quit_desktop()
            stop.assert_called_once_with()

    def test_panel_checks_and_installs_as_separate_operations(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(CONTROLS, 'HOME', Path(temp)), \
                patch.object(CONTROLS, 'native_apps', return_value=False), \
                patch.object(CONTROLS, 'status', return_value={'apps': {'claude': {'version': '18.0.1'}}}), \
                patch.object(CONTROLS.subprocess, 'run') as runner:
            self.assertEqual(CONTROLS.perform('check-claude-update'), 'Claude Desktop is up to date.')
            runner.assert_called_once_with(['/usr/bin/python3', str(CONTROLS.LIB / 'update-claude.py'), '--check'],
                                           check=True)
            CONTROLS.perform('update-claude')
            runner.assert_called_with(['/usr/bin/python3', str(CONTROLS.LIB / 'update-claude.py'), '--apply-checked'],
                                      check=True)
            CONTROLS.perform('update-claude', pinned_update=True)
            runner.assert_called_with(['/usr/bin/python3', str(CONTROLS.LIB / 'update-claude.py')], check=True)

    def test_updater_failure_stage_reaches_panel_without_raw_error(self):
        def fail_after_backup(_operation, report):
            report('install')
            raise OSError('private path')

        with patch.object(UPDATE, 'main', side_effect=fail_after_backup), patch('builtins.print'):
            code = UPDATE.panel_main('--apply-checked')
        with patch.object(CONTROLS, 'native_apps', return_value=False), \
                patch.object(CONTROLS.subprocess, 'run', side_effect=subprocess.CalledProcessError(code, 'updater')), \
                patch.object(CONTROLS, 'status', return_value={'apps': {'claude': {'version': '18.0.1'}}}):
            with self.assertRaisesRegex(CONTROLS.ClaudeUpdateFailure, 'Keep the backup') as result:
                CONTROLS.perform('update-claude')
            self.assertNotIn('private path', str(result.exception))

    def test_resume_requires_exact_range_and_verifies_assembled_package(self):
        data = b'abcdefgh'
        spec = {'filename': 'pool/test.deb', 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
        with tempfile.TemporaryDirectory() as temp:
            cache = Path(temp) / 'release.deb'
            partial = cache.with_suffix('.part')
            partial.write_bytes(data[:4])
            response = io.BytesIO(data[4:])
            response.status = 206
            response.headers = {'Content-Range': 'bytes 3-7/8'}
            with patch.object(UPDATE, 'official_open', return_value=response):
                with self.assertRaisesRegex(ValueError, 'Unexpected download range'):
                    UPDATE.transfer(spec, cache)
            self.assertEqual(partial.read_bytes(), data[:4])
            response = io.BytesIO(data[4:])
            response.status = 206
            response.headers = {'Content-Range': 'bytes 4-7/8'}
            with patch.object(UPDATE, 'official_open', return_value=response) as source:
                UPDATE.transfer(spec, cache)
                source.assert_called_once_with(UPDATE.APT_BASE + spec['filename'], 4)
            self.assertEqual(cache.read_bytes(), data)
            self.assertFalse(partial.exists())

    def test_review_is_scoped_to_candidate_and_installed_version(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(CONTROLS, 'HOME', Path(temp)):
            cache = Path(temp) / '.cache/sandbox-claude-update'
            cache.mkdir(parents=True)
            digest = 'a' * 64
            (cache / 'candidate.json').write_text(json.dumps(dict(version='19.0.1', sha256=digest, size=4)))
            (cache / f'{digest}.deb').write_bytes(b'test')
            (cache / 'review.json').write_text(json.dumps(dict(sha256=digest, installed='18.0.1')))
            self.assertEqual(CONTROLS.claude_update_status('18.0.1')[1]['state'], 'review')
            self.assertEqual(CONTROLS.claude_update_status('18.1.1')[1]['state'], 'downloaded')

    def test_pause_during_transfer_preserves_received_bytes(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(UPDATE, 'HOME', Path(temp)):
            cache = Path(temp) / '.cache/sandbox-claude-update'
            data = b'test package'
            spec = dict(filename='pool/test.deb', size=len(data), sha256=hashlib.sha256(data).hexdigest())

            def request_pause(_url):
                (cache / 'pause-transfer').write_text((cache / 'active-transfer').read_text())
                return io.BytesIO(data)

            with patch.object(UPDATE, 'official_open', side_effect=request_pause):
                with self.assertRaises(SystemExit) as paused:
                    UPDATE.download(spec, Path(temp) / 'package.deb', pausable=True)
            self.assertEqual(paused.exception.code, 75)
            self.assertTrue((cache / (spec['sha256'] + '.part')).is_file())
            self.assertFalse((cache / 'active-transfer').exists())

    def test_preloaded_package_is_verified_before_use(self):
        import hashlib
        with tempfile.TemporaryDirectory() as temp, patch.object(UPDATE, 'HOME', Path(temp)):
            cache = Path(temp) / '.cache/sandbox-claude-update'
            cache.mkdir(parents=True)
            data = b'validated package'
            digest = hashlib.sha256(data).hexdigest()
            cached = cache / (digest + '.deb')
            target = Path(temp) / 'package.deb'
            spec = {'filename': 'pool/test.deb', 'size': len(data), 'sha256': digest}
            with patch.object(UPDATE.urllib.request, 'urlopen') as urlopen:
                cached.write_bytes(data)
                UPDATE.download(spec, target)
                self.assertEqual(target.read_bytes(), data)
                cached.write_bytes(b'x' * len(data))
                target.unlink()
                with self.assertRaises(ValueError):
                    UPDATE.download(spec, target)
                self.assertFalse(target.exists())
                urlopen.assert_not_called()


class OperationState(unittest.TestCase):
    def test_unknown_command_cannot_spawn(self):
        with patch.object(CONTROLS.subprocess, 'Popen') as spawn:
            for action in ('exec id', 'open-browser;id', 'install-chrome --replace'):
                with self.assertRaises(ValueError):
                    CONTROLS.start(action)
            spawn.assert_not_called()

    def test_lock_excludes_second_request_and_survives_missing_job_process(self):
        import fcntl
        with tempfile.TemporaryDirectory() as temp, patch.object(CONTROLS, 'STATE', Path(temp)):
            with (Path(temp) / 'action.lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assertTrue(CONTROLS.busy())
                with patch.object(CONTROLS.os, 'geteuid', return_value=1000), self.assertRaises(RuntimeError):
                    CONTROLS.start('open-terminal')
            self.assertFalse(CONTROLS.busy())
            CONTROLS.write_job({'state': 'running', 'action': 'update-claude'})
            with patch.object(CONTROLS, 'HOME', Path(temp)), patch.object(CONTROLS, 'tree', return_value=set()):
                value = CONTROLS.status()
            self.assertEqual(value['job']['state'], 'interrupted')

    def test_update_recovery_prevents_launch(self):
        with patch.object(CONTROLS, 'status', return_value={'apps': {'claude': {'installed': True, 'recovery': True}}}), patch.object(CONTROLS, 'i3') as ipc:
            with self.assertRaises(ValueError):
                CONTROLS.perform('open-claude')
            ipc.assert_not_called()

    def test_cli_updater_uses_only_native_launcher(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(CONTROLS, 'HOME', Path(temp)):
            launcher = Path(temp) / '.local/bin/claude'
            launcher.parent.mkdir(parents=True)
            version = Path(temp) / '.local/share/claude/versions/2.1.311'
            version.parent.mkdir(parents=True)
            version.touch(mode=0o700)
            with patch.object(CONTROLS.subprocess, 'run') as run:
                with self.assertRaises(ValueError):
                    CONTROLS.perform('update-claude-code')
                run.assert_not_called()
                launcher.symlink_to(version)
                self.assertEqual(CONTROLS.claude_code_version(), '2.1.311')
                CONTROLS.perform('update-claude-code')
                run.assert_called_once_with([str(launcher), 'update'], cwd=Path(temp),
                                            check=True, timeout=900)


class HelperInstallation(unittest.TestCase):
    def test_account_control_only_opens_local_menu(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(CONTROLS, 'HOME', Path(temp)), \
                patch.object(CONTROLS, 'i3') as i3, patch.object(CONTROLS, 'native_apps', return_value=False):
            with self.assertRaises(ValueError):
                CONTROLS.perform('open-accounts')
            binary = Path(temp) / '.local/bin/harbor-accounts'
            binary.parent.mkdir(parents=True)
            binary.touch()
            CONTROLS.perform('open-accounts')
            i3.assert_called_once_with('exec --no-startup-id /config/.local/bin/harbor-accounts panel')

    def test_upgrade_backs_up_helpers_and_preserves_personal_data(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            bins = home / '.local/bin'
            bins.mkdir(parents=True)
            (bins / 'sandbox-launcher').write_text('launcher')
            (bins / 'sandbox-claude-desktop').write_text('old launcher')
            (home / 'personal').write_text('private sentinel')
            INSTALL.install(ROOT, home)
            self.assertEqual((home / 'personal').read_text(), 'private sentinel')
            backups = list((home / '.local/state/sandbox-controls-template-backups').glob('*/.local/bin/sandbox-claude-desktop'))
            self.assertEqual(backups[0].read_text(), 'old launcher')
            self.assertEqual((bins / 'sandbox-launcher').read_text(), 'launcher')
            self.assertTrue(os.access(bins / 'harbor-accounts', os.X_OK))
            self.assertTrue((home / '.local/lib/harbor-accounts/manage.py').is_file())
            for asset in ('panel.py', 'panel.css', 'networks.py', 'toolchain.py', 'browser_profiles.py'):
                self.assertTrue((home / '.local/lib/harbor-accounts' / asset).is_file())
            for name in ('apps.lock.json', 'chrome-managed.json', 'claude-pa.desktop'):
                self.assertTrue((home / '.local/share/sandbox' / name).is_file())

    def test_symlink_destination_is_refused_before_writing(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp) / 'home'
            (home / '.local/bin').mkdir(parents=True)
            (home / '.local/bin/sandbox-launcher').write_text('launcher')
            external = Path(temp) / 'external'
            external.mkdir()
            (home / '.local/lib').symlink_to(external)
            with self.assertRaises(ValueError):
                INSTALL.install(ROOT, home)
            self.assertEqual(list(external.iterdir()), [])


class ApiBoundary(unittest.TestCase):
    def test_requests_require_controller_same_origin_header_and_allowlisted_action(self):
        class HttpError(Exception):
            def __init__(self, **kwargs):
                pass
        web = types.SimpleNamespace(**{name: HttpError for name in (
            'HTTPForbidden', 'HTTPBadRequest', 'HTTPConflict', 'HTTPServiceUnavailable')},
            json_response=lambda value, **kwargs: value)
        routes = {}
        router = types.SimpleNamespace(add_get=lambda path, handler: routes.update({path: handler}),
                                       add_post=lambda path, handler: routes.update({path: handler}))
        viewer = [False]
        with patch.dict(sys.modules, {'aiohttp': types.SimpleNamespace(web=web)}):
            CONTROLS.install(types.SimpleNamespace(router=router),
                             types.SimpleNamespace(_viewer_ceiling=lambda request: viewer[0]), '')
        handler = routes['/api/desktop-controls/action']

        def request(headers=None, payload=None):
            async def read(size):
                return json.dumps(payload or {'action': 'open-terminal'}).encode()[:size]
            return types.SimpleNamespace(headers=headers or {}, content_type='application/json',
                                         content=types.SimpleNamespace(read=read))

        with patch.object(CONTROLS, 'start') as start:
            for headers, payload, is_viewer in [({}, None, False),
                    ({'X-Harbor-Action': '1', 'Sec-Fetch-Site': 'cross-site'}, None, False),
                    ({'X-Harbor-Action': '1'}, None, True),
                    ({'X-Harbor-Action': '1'}, {'action': 'exec arbitrary'}, False),
                    ({'X-Harbor-Action': '1'}, {'action': 'install-codex'}, False),
                    ({'X-Harbor-Action': '1'}, {'action': 'install-languages'}, False),
                    ({'X-Harbor-Action': '1'}, {'action': 'open-terminal', 'command': 'id'}, False)]:
                viewer[0] = is_viewer
                with self.assertRaises(HttpError):
                    asyncio.run(handler(request(headers, payload)))
            start.assert_not_called()
            viewer[0] = False
            result = asyncio.run(handler(request({'X-Harbor-Action': '1', 'Sec-Fetch-Site': 'same-origin'})))
            self.assertTrue(result['accepted'])
            start.assert_called_once_with('open-terminal')


if __name__ == '__main__':
    unittest.main()
