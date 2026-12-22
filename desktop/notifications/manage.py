"""Synchronous, non-root application management using the desktop action lock."""
import fcntl
import hashlib
import json
import os
import sys
import subprocess
import time

import controls


def manage(action, expected, offline=False):
    if os.geteuid() == 0:
        raise ValueError('Desktop user required')
    if controls.native_apps():
        raise ValueError('Use the native application session on ARM64')
    if action not in ('install-chrome', 'install-claude', 'setup-keyring', 'update-claude'):
        raise ValueError('Unknown operation')
    controls.state_dir()
    with (controls.STATE / 'action.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for relative, digest in expected.items():
            path = controls.HOME / relative
            if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError('Installer or lock has changed')
        current = controls.status()
        app = current['apps']['chrome' if action == 'install-chrome' else 'claude']
        if app['recovery'] or app['running'] or not current['desktop_ready']:
            raise ValueError('Check desktop, application or recovery status')
        if action.startswith('install-') and app['present']:
            raise ValueError('Existing application directory')
        if not action.startswith('install-') and not app['installed']:
            raise ValueError('Application not installed')
        job = {'action': action, 'state': 'running', 'started': int(time.time()), 'message': 'CLI'}
        controls.write_job(job)
        try:
            os.environ.update(controls.desktop_env())
            if offline:
                if action != 'install-chrome':
                    raise ValueError('Offline input is limited to Chrome')
                subprocess.run(['/usr/bin/python3', str(controls.LIB / 'install-proot-app.py'),
                                'chrome', '--offline-stdin'], check=True)
            elif action == 'update-claude':
                controls.perform(action, pinned_update=True)
            else:
                controls.perform(action)
        except Exception:
            job.update(state='failed', message='CLI operation failed. Check install and recovery state.')
            raise
        else:
            job.update(state='succeeded', message='CLI operation finished. Check the apps.')
        finally:
            controls.write_job(job)


if __name__ == '__main__':
    os.umask(0o077)
    if sys.argv[1] == 'status':
        current = controls.status()
        print(json.dumps({key: current[key] for key in ('apps', 'busy', 'desktop_ready', 'keyring')}))
    else:
        manage(sys.argv[1], json.loads(sys.argv[2]), sys.argv[3:] == ['--offline-stdin'])
