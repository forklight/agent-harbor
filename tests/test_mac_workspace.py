import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import mac_workspace as mac
import guest_import


class MacWorkspace(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state = Path(directory.name).resolve()
        self.profile = 'harbor-abcdef012345'
        self.workspace = mac.Workspace(self.state, self.profile)

    def test_version_preflight_stops_before_workspace_or_prompt(self):
        with patch.object(mac.platform, 'system', return_value='Darwin'), patch.object(mac.platform, 'machine', return_value='arm64'), \
                patch.object(os, 'getuid', return_value=501), patch.object(mac.shutil, 'which', return_value='/bin/tool'), \
                patch.object(mac.shutil, 'disk_usage') as usage, patch.object(subprocess, 'check_output') as version, \
                patch.object(mac, 'Workspace') as workspace, patch.object(mac, 'setup_dialog') as prompt:
            usage.return_value.free = 20 * 1024**3
            for state in (self.state, self.state / 'absent'):
                args = mac.argparse.Namespace(action='diagnose', state_dir=state)
                for output, reason in [('colima version 0.10.30\nprivate', 'colima_incompatible'),
                                       (subprocess.TimeoutExpired('private', 8), 'colima_unconfirmed')]:
                    version.side_effect = [output]
                    report = mac.execute(args)
                    self.assertEqual(report['blockers'], [reason])
                    self.assertEqual(report['vm'], 'unverified' if state.exists() else 'absent')
                    self.assertNotIn('private', json.dumps(report))
                    self.assertEqual(version.call_args.args[0], ['colima', 'version'])
                    self.assertEqual(version.call_args.kwargs['timeout'], 8)
                    self.assertNotIn('open', mac.mac_dashboard.actions(report))
            self.assertFalse((self.state / 'absent').exists())
            workspace.assert_not_called()
            prompt.assert_not_called()

    def test_service_start_requires_complete_success_and_redacts_failures(self):
        success = {'command': 'start', 'ok': True, 'services': dict.fromkeys(mac.harbor.SERVICES, 'running')}
        with patch.object(subprocess, 'run') as run:
            run.return_value = subprocess.CompletedProcess([], 0, json.dumps(success))
            self.workspace.start_services()
            self.assertEqual(run.call_args.args[0][-1], mac.GUEST + './harbor start --experimental-arm64 --json')
            self.assertTrue(run.call_args.kwargs['capture_output'])
            for code, reason in [('native_firewall', 'firewall'), ('native_policy', 'policy'), ('incomplete', 'services'),
                                 ('private', 'unconfirmed')]:
                data = {'command': 'start', 'ok': False, 'error': code, 'hint': 'private'}
                run.return_value = subprocess.CompletedProcess([], 1, json.dumps(data), 'private')
                with self.assertRaises(mac.OpenError) as failure:
                    self.workspace.start_services()
                self.assertEqual(failure.exception.reason, reason)
                self.assertNotIn('private', str(failure.exception))
            for status, report in [(255, success), (0, success | {'services': {}}), (0, success | {'command': 'status'})]:
                run.return_value = subprocess.CompletedProcess([], status, json.dumps(report))
                with self.assertRaises(mac.OpenError):
                    self.workspace.start_services()

    def test_no_adoption_or_host_secret_inheritance(self):
        with patch.dict(os.environ, {'SSH_AUTH_SOCK': '/private/socket', 'DOCKER_HOST': 'tcp://example.invalid',
                                     'SS_PASSWORD': 'synthetic', 'COLIMA_HOME': '/other'}):
            env = mac.environment(self.state)
            self.assertFalse({'SSH_AUTH_SOCK', 'DOCKER_HOST', 'SS_PASSWORD', 'COLIMA_HOME'}.intersection(env))
            self.assertEqual(env['DOCKER_CONFIG'], str(self.state / 'docker'))
        for profile in ('default', '../other', 'harbor-123', '-p', 'harbor-abcdefgh1234'):
            with self.assertRaises(mac.Error):
                mac.Workspace(self.state, profile)
        with patch.object(mac, 'inventory', return_value={self.profile: 'Stopped'}), patch.object(subprocess, 'run') as run:
            with self.assertRaises(mac.Error):
                self.workspace.create()
            run.assert_not_called()

    def form_values(self):
        return {'EGRESS_MODE': 'shadowsocks', 'EGRESS_SERVER_IP': '192.0.2.10', 'EGRESS_SERVER_PORT': '28443',
                'SS_PASSWORD': 'AAAAAAAAAAAAAAAAAAAAAA==', 'DNS_UPSTREAM_IP': '192.0.2.11',
                'DNS_UPSTREAM_PORT': '53', 'SANDBOX_TZ': 'Etc/UTC', 'EXPECTED_EGRESS_IP': ''}

    @unittest.skipUnless(sys.platform == 'darwin', 'Requires AppKit')
    def test_native_form_controls_and_validation(self):
        script = (ROOT / 'mac/Setup.js').read_text()
        probe = '''function run() {
            const expected = SYNTHETIC;
            const form = setupForm(expected);
            const replacement = setupForm(expected, true);
            const changed = readForm(replacement.fields);
            const network = Object.assign({}, expected);
            delete network.SANDBOX_TZ;
            function matches(actual, fields) {
                return Object.keys(actual).length === Object.keys(fields).length &&
                    Object.keys(fields).every(key => actual[key] === fields[key]);
            }
            if (fieldError(changed) !== null || !matches(changed, network) ||
                !replacement.fields.SS_PASSWORD.isKindOfClass($.NSSecureTextField)) throw Error('invalid replacement');
            replacement.fields.EGRESS_MODE.selectItemAtIndex(0);
            const direct = readForm(replacement.fields);
            if (fieldError(direct) !== null || !matches(direct, Object.assign({}, network,
                {EGRESS_MODE: 'direct', EGRESS_SERVER_IP: '', SS_PASSWORD: ''}))) throw Error('invalid direct exit');
            const values = readForm(form.fields);
            if (!form.fields.SS_PASSWORD.isKindOfClass($.NSSecureTextField)) throw Error('not secure');
            if (fieldError(values) !== null || !matches(values, expected)) throw Error('invalid form');
            for (const [name, bad] of [['EGRESS_SERVER_IP', 'host'], ['EGRESS_SERVER_PORT', '53'],
                ['SS_PASSWORD', 'invalid'], ['EXPECTED_EGRESS_IP', '192.0.2.999'], ['DNS_UPSTREAM_IP', ''],
                ['DNS_UPSTREAM_PORT', '65536'], ['SANDBOX_TZ', 'Invalid/Zone']]) {
                if (fieldError(Object.assign({}, values, {[name]: bad}))[0] !== name) throw Error(name);
            }
            return 'ok';
        }'''
        result = subprocess.run(['/usr/bin/osascript', '-l', 'JavaScript', '-e', script, '-e',
                                 probe.replace('SYNTHETIC', json.dumps(self.form_values()))],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.stdout.strip(), 'ok', result.stderr)

    @unittest.skipUnless(sys.platform == 'darwin', 'Requires AppKit')
    def test_keyring_dialog_both_modes(self):
        probe = '''function run() {
            for (const create of [true, false]) {
                const fields = keyringForm(create).fields;
                if (fields.length !== (create ? 2 : 1)) throw Error('field count');
                if (!fields.every(field => field.isKindOfClass($.NSSecureTextField))) throw Error('field type');
                for (const value of ['', '   ', '密'.repeat(342)]) {
                    fields.forEach(field => field.stringValue = value);
                    if (validatedAnswer(fields) !== null) throw Error('invalid input accepted');
                }
                fields[0].stringValue = '示例';
                if (create && validatedAnswer(fields) !== null) throw Error('mismatch');
                fields.forEach(field => field.stringValue = '示例');
                if (validatedAnswer(fields) !== '示例') throw Error('valid input refused');
            }
            return 'ok';
        }'''
        result = subprocess.run(['/usr/bin/osascript', '-l', 'JavaScript', '-e', (ROOT / 'mac/Keyring.js').read_text(),
                                 '-e', probe], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.stdout.strip(), 'ok', result.stderr)

    def test_keyring_request_restricts_command_and_cancels_on_failure(self):
        identifier = b'a' * 32
        with patch.object(subprocess, 'run') as prompt, patch.object(sys, 'stderr', io.StringIO()) as errors:
            for request in [b'unknown ', b'unlock extra ', b'create; ']:
                with self.assertRaises(mac.Error):
                    mac.keyring_reply(request + identifier + b'\n')
            prompt.assert_not_called()
            prompt.return_value = subprocess.CompletedProcess([], 0, b'"synthetic"')
            self.assertEqual(mac.keyring_reply(b'unlock ' + identifier + b'\n'), identifier + b' "synthetic"\n')
            self.assertNotIn('synthetic', repr(prompt.call_args))
            self.assertEqual(prompt.call_args.args[0][-1], 'unlock')
            for result in [subprocess.TimeoutExpired('osascript', 300), subprocess.CompletedProcess([], 0, b'null'),
                           subprocess.CompletedProcess([], 0, b'broken')]:
                prompt.side_effect = [result]
                self.assertEqual(mac.keyring_reply(b'create ' + identifier + b'\n'), identifier + b' null\n')
            self.assertNotIn('synthetic', errors.getvalue())

    def test_dialog_secret_sent_only_to_pinned_guest_stdin(self):
        values = self.form_values()
        selection = {'folder': str(self.state), 'values': values}
        with patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, json.dumps(selection))) as prompt:
            folder, payload = mac.setup_dialog()
            self.assertNotIn(values['SS_PASSWORD'], repr(prompt.call_args))
            self.assertEqual(folder, self.state)
            self.assertEqual(json.loads(payload), values)
        present = subprocess.CompletedProcess([], 0, b'present\n')
        with patch.object(self.workspace, 'guest', return_value=present) as guest, patch.object(subprocess, 'run') as init:
            self.workspace.install({}, False, payload)
            init.assert_called_once()
            args = init.call_args.args[0]
            self.assertIn('-T', args)
            self.assertIn('StrictHostKeyChecking=yes', args)
            self.assertIn('test ! -e .env && ./harbor init --stdin --json', args[-1])
            self.assertEqual(init.call_args.kwargs['input'], payload)
            self.assertNotIn(values['SS_PASSWORD'], repr((args, init.call_args.kwargs['env'], guest.call_args_list)))
            self.assertTrue(init.call_args.kwargs['capture_output'])

    def test_cancelled_or_invalid_dialog_never_creates_state(self):
        args = mac.argparse.Namespace(action='open', state_dir=self.state / 'new', setup_dialog=True)
        values = self.form_values()
        with patch.object(mac.platform, 'system', return_value='Darwin'), patch.object(mac.platform, 'machine', return_value='arm64'), \
                patch.object(os, 'getuid', return_value=501), patch.object(sys.stdin, 'isatty', return_value=True), \
                patch.object(mac.shutil, 'which', return_value='available'), patch.object(mac.shutil, 'disk_usage') as disk, \
                patch.object(subprocess, 'check_output', return_value='colima version 0.10.3\n'), \
                patch.object(subprocess, 'run') as prompt, patch.object(mac.Workspace, 'create') as create:
            disk.return_value.free = 32 * 1024**3
            for change in [None, {'SANDBOX_UID': '123'}, {'SS_PASSWORD': 'invalid'}, {'EGRESS_SERVER_PORT': '53'}]:
                selection = None if change is None else {'folder': str(self.state), 'values': values | change}
                prompt.return_value = subprocess.CompletedProcess([], 0, json.dumps(selection))
                with self.assertRaises(mac.Error) as failure:
                    mac.execute(args)
                self.assertNotIn(values['SS_PASSWORD'], str(failure.exception))
                self.assertFalse(args.state_dir.exists())
            create.assert_not_called()

    @unittest.skipUnless(os.getuid(), 'Mac launcher requires a regular user')
    def test_dialog_first_open_then_reuse_without_prompt(self):
        args = mac.argparse.Namespace(action='open', state_dir=self.state / 'new', setup_dialog=True, stdin=False,
                                      port=33093, no_browser=True, allow_links=False, offline=None)
        payload = json.dumps(self.form_values()).encode()
        status = json.dumps({'services': dict.fromkeys(mac.harbor.SERVICES, 'running')})
        with patch.object(mac.platform, 'system', return_value='Darwin'), patch.object(mac.platform, 'machine', return_value='arm64'), \
                patch.object(sys.stdin, 'isatty', return_value=True), patch.object(sys, 'stdout', io.StringIO()), \
                patch.object(mac.shutil, 'which', return_value='available'), patch.object(mac.shutil, 'disk_usage') as disk, \
                patch.object(subprocess, 'check_output', return_value='colima version 0.10.3\n'), \
                patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, status)), \
                patch.object(mac, 'bundle_files', return_value={}) as bundle, \
                patch.object(mac, 'setup_dialog', return_value=(self.state, payload)) as dialog, \
                patch.object(mac, 'Workspace') as workspace:
            disk.return_value.free = 32 * 1024**3
            mac.execute(args)
            mac.execute(args)
            dialog.assert_called_once()
            bundle.assert_called_once_with(self.state)
            workspace.return_value.first_boot.assert_called_once()
            workspace.return_value.install.assert_called_once_with({}, False, payload)
            self.assertEqual(workspace.return_value.display.call_count, 2)
            self.assertEqual({path.name for path in args.state_dir.iterdir()}, {'profile', 'docker'})

    def test_no_resume_when_config_changes(self):
        self.workspace.config = self.state / 'config'
        self.workspace.config.write_text('changed')
        (self.state / 'config.sha256').write_text('0' * 64)
        with patch.object(mac, 'inventory', return_value={self.profile: 'Stopped'}), patch.object(subprocess, 'run') as run:
            with self.assertRaises(mac.Error):
                self.workspace.check(start=True)
            (self.state / 'config.sha256').write_text(mac.offline.digest(self.workspace.config))
            self.assertFalse(self.workspace.check())
            run.assert_not_called()

    def test_first_boot_probe_checks_real_directory_and_service_state(self):
        with patch.object(self.workspace, 'create'), patch.object(self.workspace, 'check', side_effect=mac.GuestTimeout()), \
                patch.object(self.workspace, 'authenticate'), patch.object(sys, 'stdout', io.StringIO()), \
                patch.object(self.workspace, 'pinned_status', return_value='Running'), \
                patch.object(self.workspace, 'bootstrap', return_value='') as probe:
            with self.assertRaises(mac.Error):
                self.workspace.first_boot()
        command = probe.call_args.args[0]
        shell = '''systemctl() { echo "$SERVICE"; }
docker() {
    if [ "$1" = ps ]; then echo "$CONTAINERS"; return "$RESULT"; fi
    echo "$ENGINE"
}
'''
        env = {'HOME': str(self.state), 'SERVICE': 'failed', 'CONTAINERS': '', 'ENGINE': '29.5.2 arm64', 'RESULT': '0'}

        def inspect(**changes):
            return subprocess.run(['bash', '-c', shell + command], cwd=self.state, env=env | changes,
                                  text=True, capture_output=True)

        self.assertEqual(inspect().stdout, 'empty-failed-boot\n')
        for change in [{'SERVICE': 'running'}, {'SERVICE': 'inactive'}, {'CONTAINERS': 'exited'},
                       {'RESULT': '1'}, {'ENGINE': 'other'}]:
            self.assertNotEqual(inspect(**change).returncode, 0)
        staging = self.state / '.harbor-import.pending'
        staging.mkdir()
        self.assertNotEqual(inspect().returncode, 0)
        staging.rename(self.state / 'harbor-local')
        self.assertNotEqual(inspect().returncode, 0)
        (self.state / 'harbor-local').rmdir()
        (self.state / 'harbor-local').symlink_to(staging)
        self.assertNotEqual(inspect().returncode, 0)

    def test_first_boot_normal_or_untrusted_never_restarts(self):
        with patch.object(self.workspace, 'create'), patch.object(self.workspace, 'check') as check, \
                patch.object(self.workspace, 'bootstrap') as probe, patch.object(subprocess, 'run') as run:
            check.return_value = True
            self.workspace.first_boot()
            check.return_value = False
            with self.assertRaises(mac.Error):
                self.workspace.first_boot()
            for failure in (mac.Error('identity'), subprocess.TimeoutExpired('bootstrap', 30),
                            subprocess.CalledProcessError(1, 'ssh')):
                check.side_effect = failure
                with self.assertRaises(type(failure)):
                    self.workspace.first_boot()
            probe.assert_not_called()
            run.assert_not_called()

    def test_first_boot_recovers_only_once_and_reauthenticates(self):
        self.workspace.config = self.state / 'config'
        self.workspace.config.write_text('pinned')
        (self.state / 'config.sha256').write_text(mac.offline.digest(self.workspace.config))
        for second in (None, subprocess.TimeoutExpired('ssh', 30)):
            states = [{self.profile: state} for state in ('Running', 'Running', 'Running', 'Stopped', 'Stopped')]
            with patch.object(self.workspace, 'create'), patch.object(mac, 'inventory', side_effect=states), \
                    patch.object(self.workspace, 'guest', side_effect=[subprocess.TimeoutExpired('ssh', 30), second]), \
                    patch.object(self.workspace, 'authenticate') as authenticate, patch.object(sys, 'stdout', io.StringIO()), \
                    patch.object(self.workspace, 'bootstrap', return_value='empty-failed-boot\n'), \
                    patch.object(subprocess, 'run') as run:
                if second:
                    with self.assertRaises(mac.GuestTimeout):
                        self.workspace.first_boot()
                else:
                    self.workspace.first_boot()
                self.assertEqual(authenticate.call_count, 3)
                self.assertEqual([call.args[0] for call in run.call_args_list], [
                    ['colima', 'stop', self.profile],
                    ['colima', 'start', '-p', self.profile, '--activate=false', '--save-config=false']])

    def test_first_boot_rejects_inconclusive_or_busy_guest(self):
        with patch.object(self.workspace, 'create'), patch.object(self.workspace, 'check', side_effect=mac.GuestTimeout()), \
                patch.object(self.workspace, 'authenticate'), patch.object(sys, 'stdout', io.StringIO()), \
                patch.object(self.workspace, 'pinned_status', return_value='Running') as status, \
                patch.object(self.workspace, 'bootstrap') as probe, patch.object(subprocess, 'run') as run:
            for result in ('', 'empty-failed-boot\nextra', subprocess.CalledProcessError(1, 'probe'),
                           subprocess.TimeoutExpired('probe', 30)):
                probe.side_effect = [result]
                with self.assertRaises(mac.Error):
                    self.workspace.first_boot()
            run.assert_not_called()
            probe.side_effect = ['empty-failed-boot\n']
            status.side_effect = ['Running', 'Running', 'Running']
            with self.assertRaisesRegex(mac.Error, 'Could not confirm the guest stopped'):
                self.workspace.first_boot()
            run.assert_called_once()

    def test_guest_timeout_stops_after_authentication(self):
        self.workspace.config = self.state / 'config'
        self.workspace.config.write_text('pinned')
        (self.state / 'config.sha256').write_text(mac.offline.digest(self.workspace.config))
        with patch.object(mac, 'inventory', return_value={self.profile: 'Running'}), \
                patch.object(self.workspace, 'authenticate') as authenticate, \
                patch.object(self.workspace, 'guest', side_effect=subprocess.TimeoutExpired('ssh', 30)) as guest:
            with self.assertRaisesRegex(mac.Error, 'SSH session or Docker check timed out'):
                self.workspace.check()
            authenticate.assert_called_once()
            guest.assert_called_once()

    def test_check_egress_requires_complete_report_without_echoing_guest_output(self):
        checks = {'direct_public_blocked': True, 'direct_drop_observed': True, 'proxy_returns_public_ipv4': True, 'egress': True}
        report = {'command': 'doctor', 'mode': 'egress', 'checks': checks, 'ok': True, 'extra': 'synthetic-private'}
        with patch.object(subprocess, 'run') as run, patch.object(sys, 'stdout', io.StringIO()) as output:
            for change in ({}, {'expected_public_egress': True}):
                run.return_value = subprocess.CompletedProcess([], 0, json.dumps(dict(report, checks=checks | change)))
                self.assertEqual(self.workspace.check_egress(), 'matched' if change else 'unspecified')
            self.assertNotIn('synthetic-private', output.getvalue())
            self.assertEqual(run.call_args.args[0][-1], mac.GUEST + './harbor doctor --experimental-arm64 --egress --json')
            for key, message in [('direct_public_blocked', 'direct'), ('network_probes_allowed', 'skipped'),
                                 ('direct_drop_observed', 'direct'),
                                 ('proxy_returns_public_ipv4', 'proxy'), ('expected_public_egress', 'does not match'),
                                 ('egress', 'did not fully pass'), ('firewall_healthy', 'did not fully pass')]:
                run.return_value = subprocess.CompletedProcess([], 1, json.dumps(dict(report, checks=checks | {key: False})))
                with self.assertRaisesRegex(mac.Error, message):
                    self.workspace.check_egress()
            for code, payload in [(255, report), (1, report), (0, dict(report, checks={})),
                                  (0, dict(report, mode='local')), (0, dict(report, ok=False)), (0, [])]:
                run.return_value = subprocess.CompletedProcess([], code, json.dumps(payload))
                with self.assertRaises(mac.Error):
                    self.workspace.check_egress()

    def test_json_egress_returns_one_redacted_result(self):
        command = [ROOT / 'mac/Harbor.command', 'check-egress', '--json', '--state-dir', self.state / 'absent']
        failure = subprocess.run(command, capture_output=True, timeout=10)
        self.assertEqual(failure.returncode, 1)
        self.assertEqual(json.loads(failure.stdout), {'schema': 1, 'ok': False, 'egress': 'failed', 'egress_detail': 'unconfirmed'})
        self.assertEqual(failure.stderr, b'')
        with patch.object(sys, 'argv', ['mac_workspace.py', 'check-egress', '--json']), \
                patch.object(mac, 'execute', return_value='matched'), patch.object(mac.os, 'umask'), \
                patch.object(sys, 'stdout', io.StringIO()) as output:
            mac.main()
            self.assertEqual(json.loads(output.getvalue()), {'schema': 1, 'ok': True, 'egress': 'passed', 'egress_detail': 'matched'})

    def test_egress_shortcut_cancel_and_missing_guest(self):
        supported = mac.platform.system() == 'Darwin' and mac.platform.machine() == 'arm64' and os.getuid()
        refusal = 'No managed' if supported else 'Only for a regular user on an Apple Silicon'
        for answer, code, message in [('no', 0, 'Cancelled'), ('CHECK', 1, refusal)]:
            result = subprocess.run([ROOT / 'mac/Check-Egress.command', '--state-dir', self.state / 'absent'],
                                    input=answer + '\n', text=True, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertIn(message, result.stdout + result.stderr)
            self.assertFalse((self.state / 'absent').exists())

    @unittest.skipUnless(os.getuid(), 'Mac launcher requires a regular user')
    def test_check_egress_while_open_never_starts_guest(self):
        profile = self.state / 'profile'
        profile.write_text(self.profile)
        args = mac.argparse.Namespace(action='check-egress', state_dir=self.state)
        with profile.open() as lock, patch.object(mac.platform, 'system', return_value='Darwin'), \
                patch.object(mac.platform, 'machine', return_value='arm64'), \
                patch.object(mac.shutil, 'which', return_value='available'), \
                patch.object(subprocess, 'check_output', return_value='colima version 0.10.3\n'), \
                patch.object(mac.Workspace, 'check', return_value=False) as check, \
                patch.object(mac.Workspace, 'check_egress') as probe:
            mac.fcntl.flock(lock, mac.fcntl.LOCK_EX | mac.fcntl.LOCK_NB)
            with self.assertRaisesRegex(mac.Error, 'is stopped'):
                mac.execute(args)
            check.assert_called_once_with(start=False)
            probe.assert_not_called()
            check.return_value = True
            mac.execute(args)
            probe.assert_called_once()
            args.action = 'resources'
            args.samples = 5
            with patch.object(mac.Workspace, 'guest') as guest:
                mac.execute(args)
                guest.assert_called_once_with(mac.GUEST + './harbor resources --experimental-arm64 --samples 5 --json', timeout=180)
                guest.side_effect = subprocess.CalledProcessError(1, 'ssh')
                with self.assertRaisesRegex(mac.Error, 'Resource sampling did not finish'):
                    mac.execute(args)
                check.return_value = False
                with self.assertRaisesRegex(mac.Error, 'is stopped'):
                    mac.execute(args)
                self.assertEqual(guest.call_count, 2)
                args.managed = True
                check.return_value = True
                guest.side_effect = None
                guest.return_value.stdout = b'{}'
                with patch.object(mac.mac_dashboard, 'progress') as progress:
                    self.assertEqual(mac.execute(args), b'{}')
                progress.assert_called_once_with('resources')
                guest.assert_called_with(mac.GUEST + './harbor resources --experimental-arm64 --samples 3 --json',
                                         capture_output=True, timeout=60)
                check.assert_called_with(start=False)
            check.assert_called_with(start=False)

    def test_only_loopback_forward_and_pinned_guest(self):
        args = self.workspace.ssh('example', terminal=True, port=33093)
        self.assertEqual(args[args.index('-L') + 1], '127.0.0.1:33093:127.0.0.1:3001')
        self.assertEqual(args[-2], 'lima-colima-' + self.profile)
        for option in ('StrictHostKeyChecking=yes', 'NoHostAuthenticationForLocalhost=no',
                       'ExitOnForwardFailure=yes', 'ControlPath=none', 'ForwardAgent=no',
                       'UserKnownHostsFile=' + str(self.state / 'known_hosts')):
            self.assertIn(option, args)
        for key, value in (('--mount', 'none'), ('--port-forwarder', 'none')):
            self.assertEqual(mac.START[mac.START.index(key) + 1], value)
        for flag in ('--activate=false', '--template=false', '--ssh-config=false', '--ssh-agent=false', '--vz-rosetta=false'):
            self.assertIn(flag, mac.START)

    @unittest.skipUnless(sys.platform == 'darwin', 'Mac OpenSSH verification')
    def test_proof_binds_current_challenge_and_host_key(self):
        signer = self.state / 'synthetic'
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(signer)], check=True)
        public = mac.public_key(signer.with_suffix('.pub').read_text())
        (self.state / 'signers').write_text(self.profile + ' ' + public + '\n')
        nonce = 'a' * 64
        signature = subprocess.check_output(['ssh-keygen', '-q', '-Y', 'sign', '-n', 'harbor-local', '-f', str(signer)],
                                            text=True, input=nonce + '\n' + public + '\n')
        hosts = self.state / 'known_hosts'
        with patch.object(self.workspace, 'bootstrap', return_value=public + '\n' + signature) as proof, \
                patch.object(mac.secrets, 'token_hex', return_value=nonce) as challenge:
            self.workspace.authenticate()
            expected = self.profile + ' ' + public + '\n'
            self.assertEqual(hosts.read_text(), expected)
            challenge.return_value = 'b' * 64
            with self.assertRaises(mac.Error):
                self.workspace.authenticate()
            challenge.return_value = nonce
            proof.return_value = 'ssh-ed25519 AAAA\n' + signature
            with self.assertRaises(mac.Error):
                self.workspace.authenticate()
            self.assertEqual(hosts.read_text(), expected)

    def test_transfer_only_selected_public_files(self):
        (self.state / '.env').write_text('synthetic')
        selected = self.state / ('a' * 64)
        selected.write_bytes(b'public')
        stream = io.BytesIO()
        mac.transfer(stream, {selected.name: selected})
        stream.seek(0)
        with tarfile.open(fileobj=stream) as archive:
            self.assertEqual(archive.extractfile('images/' + selected.name).read(), b'public')
            self.assertEqual(archive.getmember('project/mac/Harbor.command').mode, 0o755)
            self.assertEqual(archive.getmember('project/mac/Check-Egress.command').mode, 0o755)
            self.assertFalse(any(Path(item.name).name == '.env' or not item.isfile() for item in archive))
        selected.unlink()
        selected.symlink_to(self.state / '.env')
        with self.assertRaises(OSError):
            mac.transfer(io.BytesIO(), {selected.name: selected})

    def test_foreign_tls_listener_never_opens_browser(self):
        with patch.object(self.workspace, 'guest', return_value=subprocess.CompletedProcess([], 0, 'pinned')), \
                patch.object(mac, 'local_certificate', return_value='different'), patch.object(subprocess, 'Popen') as start, \
                patch.object(subprocess, 'run') as run:
            process = start.return_value.__enter__.return_value
            process.poll.return_value = None
            with self.assertRaisesRegex(mac.Error, 'certificate'):
                self.workspace.display(33093, True, False)
            process.terminate.assert_called_once()
            run.assert_not_called()

    def test_private_guest_parent_with_readable_web_assets(self):
        stream = io.BytesIO()
        mac.transfer(stream, {})
        (self.state / '.harbor-identity').mkdir(mode=0o700)
        subprocess.run(['sh', '-c', mac.IMPORT], input=stream.getvalue(), cwd=self.state,
                       env={**os.environ, 'HOME': str(self.state)}, check=True)
        guest = self.state / 'harbor-local'
        self.assertEqual(guest.stat().st_mode & 0o777, 0o700)
        self.assertEqual((guest / 'project/desktop/ime/index-dashboard.html').stat().st_mode & 0o777, 0o644)
        self.assertEqual((guest / 'project/harbor').stat().st_mode & 0o777, 0o755)

    def test_import_failure_cleans_only_its_stage_and_refuses_duplicates(self):
        (self.state / '.harbor-identity').mkdir(mode=0o700)
        existing = self.state / '.harbor-import.existing'
        existing.mkdir()
        def attempt():
            return subprocess.run(['sh', '-c', mac.IMPORT], input=b'incomplete', cwd=self.state,
                                  env={**os.environ, 'HOME': str(self.state)}, capture_output=True, timeout=15)
        self.assertNotEqual(attempt().returncode, 0)
        self.assertEqual(list(self.state.glob('.harbor-import.*')), [existing])
        target = self.state / 'harbor-local'
        self.assertFalse(target.exists())
        target.symlink_to(self.state / 'absent')
        self.assertNotEqual(attempt().returncode, 0)
        self.assertTrue(target.is_symlink())
        target.unlink()
        descriptor = os.open(self.state / '.harbor-identity', os.O_RDONLY)
        try:
            mac.fcntl.flock(descriptor, mac.fcntl.LOCK_EX)
            self.assertIn(b'BlockingIOError', attempt().stderr)
        finally:
            os.close(descriptor)

    def test_incomplete_guest_bundle_never_receives_credentials(self):
        present = subprocess.CompletedProcess([], 0, b'present\n')
        with patch.object(self.workspace, 'guest', side_effect=[present, present, subprocess.CalledProcessError(1, 'check')]) as guest, \
                patch.object(subprocess, 'run') as init, self.assertRaises(subprocess.CalledProcessError):
            self.workspace.install(None, False, b'private')
        self.assertIn('bundle_check.py --arch arm64 --profile desktop', guest.call_args.args[0])
        init.assert_not_called()

    def test_recovery_stages_validate_files_and_lock_without_reading_secrets(self):
        guest = self.state / 'harbor-local'
        expected = mac.offline.digest(ROOT / 'checksums.sha256')
        with patch.object(subprocess, 'check_output', return_value=b'') as docker:
            self.assertEqual(guest_import.inspect(guest, expected), 'import')
            docker.return_value = b'foreign'
            with self.assertRaises(ValueError):
                guest_import.inspect(guest, expected)
            docker.return_value = b''
            (guest / 'images').mkdir(parents=True)
            project = guest / 'project'
            for name, data, mode in mac.package_release.public_files(ROOT):
                path = project / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                path.chmod(mode)
            self.assertEqual(guest_import.inspect(guest, expected), 'configure')
            with (project / 'checksums.sha256').open() as lock:
                mac.fcntl.flock(lock, mac.fcntl.LOCK_SH)
                with self.assertRaises(BlockingIOError):
                    guest_import.inspect(guest, expected)
            env = project / '.env'
            env.write_bytes(b'\xff')
            env.chmod(0o600)
            self.assertEqual(guest_import.inspect(guest, expected), 'install')
            env.chmod(0o644)
            with self.assertRaises(ValueError):
                guest_import.inspect(guest, expected)
            env.unlink()
            env.symlink_to(project / 'absent')
            with self.assertRaises(ValueError):
                guest_import.inspect(guest, expected)
            env.unlink()
            with self.assertRaises(ValueError):
                guest_import.inspect(guest, '0' * 64)
            (project / 'harbor').write_text('changed')
            with self.assertRaises(ValueError):
                guest_import.inspect(guest, expected)

    @unittest.skipUnless(os.getuid(), 'Mac launcher requires a regular user')
    def test_restore_requires_consent_and_resumes_only_matching_archive(self):
        state = self.state / 'new'
        archive = self.state / ('harbor-private-' + 'a' * 64 + '.tar')
        archive.write_bytes(b'fixture')
        args = mac.argparse.Namespace(action='restore-backup', state_dir=state, managed=True, retry=False,
                                      archive=archive, offline=self.state / 'bundle')
        with patch.object(mac.platform, 'system', return_value='Darwin'), patch.object(mac.platform, 'machine', return_value='arm64'), \
                patch.object(mac.shutil, 'which', return_value='available'), patch.object(mac.mac_dashboard, 'progress'), \
                patch.object(mac, 'colima_blocker', return_value=None), patch.object(mac.shutil, 'disk_usage') as usage, \
                patch.object(mac.private_check, 'check', return_value='damaged') as check, \
                patch.object(mac.mac_dashboard, 'confirm_restore', return_value=False) as consent, \
                patch.object(mac, 'bundle_files', return_value={}), patch.object(mac, 'Workspace') as workspace:
            self.assertEqual(mac.execute(args), 'damaged')
            check.return_value = 'verified'
            usage.return_value.free = 16 * 1024**3
            self.assertEqual(mac.execute(args), 'space')
            consent.assert_not_called()
            usage.return_value.free = 20 * 1024**3
            self.assertIsNone(mac.execute(args))
            self.assertFalse(state.exists())
            workspace.assert_not_called()
            consent.return_value = True
            guest = workspace.return_value
            guest.recovery_stage.return_value = 'import'
            guest.install.side_effect = [OSError('interrupted'), None]
            with self.assertRaises(OSError):
                mac.execute(args)
            pending = state / 'installing.sha256'
            self.assertTrue(pending.read_text().startswith('restore:'))
            with self.assertRaises(mac.Error):
                mac.execute(args)
            with self.assertRaises(mac.Error):
                mac.execute(mac.argparse.Namespace(action='resume', state_dir=state, managed=True))
            args.retry = True
            args.archive = archive.with_name(archive.name.replace('a' * 64, 'b' * 64))
            args.archive.write_bytes(b'other')
            with self.assertRaises(mac.Error):
                mac.execute(args)
            guest.check.assert_not_called()
            args.archive = archive
            guest.recovery_stage.return_value = 'install'
            self.assertEqual(mac.execute(args), 'ready')
            guest.first_boot.assert_called_once()
            self.assertEqual(guest.install.call_args.args, (None, False))
            self.assertEqual(guest.install.call_args.kwargs['backup'][0], archive)
            self.assertFalse(pending.exists())
            with self.assertRaises(mac.Error):
                mac.execute(args)

    def test_restore_transfer_rejects_replacement_after_selection(self):
        archive = self.state / ('harbor-private-' + 'a' * 64 + '.tar')
        archive.write_bytes(b'fixture')
        backup = (archive, archive.lstat())
        stream = io.BytesIO()
        mac.transfer(stream, {}, backup)
        stream.seek(0)
        with tarfile.open(fileobj=stream) as payload:
            self.assertEqual(payload.getmember(archive.name).mode, 0o600)
            self.assertEqual(payload.extractfile(archive.name).read(), b'fixture')
        archive.rename(self.state / 'old')
        archive.write_bytes(b'other')
        with self.assertRaises(mac.Error):
            mac.transfer(io.BytesIO(), {}, backup)

    def test_managed_resume_requires_matching_marker_and_never_reprompts_configured_guest(self):
        (self.state / 'profile').write_text(self.profile)
        pending = self.state / 'installing.sha256'
        args = mac.argparse.Namespace(action='resume', state_dir=self.state, managed=True, stdin=False)
        with patch.object(mac.platform, 'system', return_value='Darwin'), patch.object(mac.platform, 'machine', return_value='arm64'), \
                patch.object(mac.shutil, 'which', return_value='available'), patch.object(mac.mac_dashboard, 'progress'), \
                patch.object(subprocess, 'check_output', return_value='colima version 0.10.3\n'), \
                patch.object(mac, 'setup_dialog') as prompt, patch.object(mac, 'bundle_files') as bundle, \
                patch.object(mac, 'Workspace') as workspace:
            with self.assertRaises(mac.Error):
                mac.execute(args)
            pending.write_text('0' * 64)
            with self.assertRaises(mac.Error):
                mac.execute(args)
            workspace.return_value.check.assert_not_called()
            pending.write_text(mac.offline.digest(ROOT / 'checksums.sha256'))
            workspace.return_value.recovery_stage.return_value = 'install'
            workspace.return_value.install.side_effect = [OSError('interrupted'), None]
            with self.assertRaises(OSError):
                mac.execute(args)
            self.assertTrue(pending.exists())
            mac.execute(args)
            self.assertFalse(pending.exists())
            workspace.return_value.install.assert_called_with(None, False, None)
            workspace.return_value.ready.assert_called_once()
            prompt.assert_not_called()
            bundle.assert_not_called()
