import hashlib
import json
import os
import plistlib
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import package_release
import build_mac_app


class PublicBundle(unittest.TestCase):
    def test_local_mac_app_has_verified_resources_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp)
            bundle = build_mac_app.build(ROOT, output)
            contents = bundle / 'Contents'
            metadata = plistlib.loads((contents / 'Info.plist').read_bytes())
            executable = contents / 'MacOS' / metadata['CFBundleExecutable']
            self.assertTrue(os.access(executable, os.X_OK))
            self.assertEqual(executable.read_bytes(), (ROOT / 'mac/Launch.sh').read_bytes())
            project = contents / 'Resources/project'
            self.assertEqual(list(package_release.public_files(project)), list(package_release.public_files(ROOT)))
            with self.assertRaises(FileExistsError):
                build_mac_app.build(ROOT, output)
            self.assertTrue(executable.exists())
            with self.assertRaises(ValueError):
                build_mac_app.build(ROOT, ROOT)

    def test_reproducible_executable_bundle(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp)
            first = package_release.build(ROOT, 'v0.1.0-alpha', output)
            second = package_release.build(ROOT, 'v0.1.0-alpha', output / 'second')
            self.assertEqual(first.read_bytes(), second.read_bytes())
            expected = hashlib.sha256(first.read_bytes()).hexdigest()
            self.assertEqual(first.with_suffix('.gz.sha256').read_text(), expected + '  ' + first.name + '\n')
            with tarfile.open(first) as archive:
                self.assertTrue(all(member.isfile() for member in archive))
                archive.extractall(output, filter='data')
            executable = output / 'agent-harbor-v0.1.0-alpha/harbor'
            for name in ('windows_dashboard.pyw', 'windows_workspace.py', 'wsl_guest_probe.py', 'bundle_check.py'):
                self.assertTrue((executable.parent / 'tools' / name).is_file())
            subprocess.run([str(executable), 'doctor', '--static', '--json'], check=True, capture_output=True)
            launcher = executable.parent / 'mac/Harbor.command'
            self.assertTrue(os.access(launcher, os.X_OK))
            for name in ('Dashboard', 'Setup', 'Keyring'):
                self.assertTrue((launcher.parent / (name + '.js')).is_file())
            state = output.resolve() / 'unused'
            result = subprocess.run([launcher, 'diagnose', '--state-dir', state], check=True, capture_output=True)
            report = json.loads(result.stdout)
            self.assertEqual(report['egress'], 'unchecked')
            self.assertEqual(report['vm'], 'absent' if sys.platform == 'darwin' and os.uname().machine == 'arm64'
                             and os.getuid() else 'unverified')
            self.assertFalse(state.exists())
            with self.assertRaises(FileExistsError):
                package_release.build(ROOT, 'v0.1.0-alpha', output)

    def test_windows_zip_matches_tar_and_is_reproducible(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp).resolve()
            version = 'v0.1.0-alpha.1'
            source = package_release.build(ROOT, version, output)
            first = package_release.build(ROOT, version, output, windows_zip=True)
            second = package_release.build(ROOT, version, output / 'second', windows_zip=True)
            self.assertEqual(first.name, 'agent-harbor-v0.1.0-alpha.1-windows.zip')
            self.assertEqual(first.read_bytes(), second.read_bytes())
            expected = hashlib.sha256(first.read_bytes()).hexdigest()
            self.assertEqual(first.with_suffix('.zip.sha256').read_text(), expected + '  ' + first.name + '\n')
            with zipfile.ZipFile(first) as bundle, tarfile.open(source) as archive:
                self.assertEqual(bundle.namelist(), archive.getnames())
                for member in archive:
                    self.assertEqual(bundle.read(member.name), archive.extractfile(member).read())
                    self.assertEqual(bundle.getinfo(member.name).external_attr >> 16, 0o100000 | member.mode)
                bundle.extractall(output / '中文 路径')
            project = output / '中文 路径' / ('agent-harbor-' + version)
            self.assertEqual(len(list(package_release.public_files(project))), len(bundle.namelist()))
            self.assertTrue((project / 'Harbor.cmd').is_file())
            launcher = [sys.executable, '-I', '-B', '-S', '-X', 'utf8', str(project / 'tools/windows_launcher.py'), '--check']
            verified = subprocess.run(launcher, cwd=output, capture_output=True, timeout=20)
            if sys.platform == 'win32':
                self.assertEqual(verified.returncode, 0, verified.stderr)
            else:
                self.assertIn(b'Windows x64', verified.stderr)
            template = project / 'compose.yaml'
            template.write_bytes(template.read_bytes().replace(b'\n', b'\r\n'))
            refused = subprocess.run(launcher, cwd=output, capture_output=True, timeout=20)
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn(b'Source check failed', refused.stderr)
            self.assertNotIn(str(project).encode(), refused.stderr)
            self.assertFalse(list(project.rglob('__pycache__')))
            with self.assertRaises(FileExistsError):
                package_release.build(ROOT, version, output, windows_zip=True)

    def test_nonportable_paths_and_case_aliases_rejected(self):
        for name in ('AUX.txt', 'foo/COM1', 'nested/lpt2.txt', 'dir./a', 'name ', 'a:b', '../x', r'a\b', 'a//b'):
            self.assertFalse(package_release.portable_path(name, Path(name)), name)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            (root / 'public').write_bytes(b'content')
            digest = hashlib.sha256(b'content').hexdigest()
            (root / 'checksums.sha256').write_text(f'{digest}  public\n{digest}  PUBLIC\n')
            with self.assertRaises(ValueError):
                package_release.build(root, 'v0.1.0-alpha', root / 'dist', windows_zip=True)
            self.assertEqual(list((root / 'dist').iterdir()), [])

    def test_unsafe_manifest_even_with_matching_hash(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            for name in ('.env', 'webtop-data/private', 'native-data/private', 'config/sing-box.json',
                         '.harbor/install', '.harbor-accounts/gpt.json', 'backups/file'):
                path = root / name
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(b'synthetic')
                (root / 'checksums.sha256').write_text(hashlib.sha256(path.read_bytes()).hexdigest() + '  ' + name + '\n')
                with self.assertRaises(ValueError):
                    package_release.build(root, 'v0.1.0-alpha', root / 'dist')
            self.assertEqual(list((root / 'dist').iterdir()), [])
            with self.assertRaises(ValueError):
                package_release.build(root, '../bad', root / 'dist')
