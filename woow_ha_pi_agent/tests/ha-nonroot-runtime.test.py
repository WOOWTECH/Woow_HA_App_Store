"""Offline migration + actual service launcher seam; root cases are mandatory in CI."""
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
MIGRATOR = ROOT / 'rootfs/usr/local/lib/pi-agent-runtime/ownership.py'
LAUNCHER = ROOT / 'rootfs/usr/local/bin/pi-agent-as-user'


def load():
    spec = importlib.util.spec_from_file_location('ownership', MIGRATOR)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Migration(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='ha-nonroot-')
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.base.chmod(0o755)
        self.data = self.base / 'pi-agent'
        self.data.mkdir(mode=0o700)
        self.files = {
            'auth.json': b'{"fixture":"synthetic-not-authenticated"}\n',
            'settings.json': b'{"packages":[]}\n',
            'mcp.json': b'{"mcpServers":{}}\n',
            'home/.claude/.credentials.json': b'{"fixture":true}\n',
            'home/.codex/auth.json': b'{"fixture":true}\n',
            'home/.omnigent/config.json': b'{"enabled":false}\n',
            'home/.omnigent/codex-native/fixture/sessions/history.jsonl': b'{"fixture":"history"}\n',
            'pi-paseo/state.json': b'{"installationId":"synthetic-installation","enabled":false}\n',
            'pi-paseo/image-seed.json': b'{"seeded":false}\n',
            'pi-paseo/daemon/server-id': b'synthetic-server\n',
            'pi-paseo/daemon/daemon-keypair.json': b'{"fixture":"not-a-real-key"}\n',
            'pi-paseo/daemon/config.json': b'{"fixture":true}\n',
            'sessions/history.jsonl': b'{"fixture":"pi-history"}\n',
        }
        for name, payload in self.files.items():
            file = self.data / name
            file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            file.write_bytes(payload)
            file.chmod(0o600)
            os.utime(file, ns=(1234567890000000000, 1234567890000000000))
        self.before = {name: (file.stat().st_ino, file.stat().st_mode, file.stat().st_mtime_ns)
                       for name in self.files for file in [self.data / name]}

    def test_preserve_upgrade_bytes_modes_identity_and_off_state_twice(self):
        migrate = load().migrate
        migrate(self.data)
        migrate(self.data)
        for name, payload in self.files.items():
            file = self.data / name
            self.assertEqual(file.read_bytes(), payload)
            info = file.stat()
            self.assertEqual((info.st_uid, info.st_gid), (1000, 1000))
            self.assertEqual((info.st_ino, info.st_mode, info.st_mtime_ns), self.before[name])

    def test_external_symlink_target_is_never_modified(self):
        outside = self.base / 'external-secret'
        outside.write_bytes(b'synthetic external')
        outside.chmod(0o600)
        before = outside.stat()
        (self.data / 'external-link').symlink_to(outside)
        load().migrate(self.data)
        self.assertEqual(outside.stat(), before)
        self.assertTrue((self.data / 'external-link').is_symlink())

    def test_closed_internal_hardlinks_keep_inode_bytes_modes_and_are_idempotent(self):
        original = self.data / 'auth.json'
        alias = self.data / 'home/credential-alias'
        os.link(original, alias)
        info = original.stat()
        original_inode = info.st_ino
        migrate = load().migrate
        first = migrate(self.data)
        first_state = original.stat()
        second = migrate(self.data)
        self.assertEqual(second['changed'], 0)
        self.assertEqual(original.stat(), first_state)
        self.assertEqual(alias.stat(), first_state)
        self.assertEqual((first_state.st_ino, first_state.st_nlink), (original_inode, 2))
        self.assertEqual((first_state.st_uid, first_state.st_gid), (1000, 1000))
        self.assertEqual((first_state.st_mode, first_state.st_mtime_ns), (info.st_mode, info.st_mtime_ns))
        self.assertEqual(alias.read_bytes(), self.files['auth.json'])
        # Unique file inodes + directories, not both aliases of the same inode.
        directories = sum(p.is_dir() for p in self.data.rglob('*')) + 1
        self.assertEqual(first['visited'], len(self.files) + directories)

    def test_hardlink_refuses_before_any_ownership_mutation(self):
        file = self.data / 'auth.json'
        os.link(file, self.base / 'external-hardlink')
        before = file.stat()
        with self.assertRaisesRegex(ValueError, 'hardlink'):
            load().migrate(self.data)
        self.assertEqual(file.stat(), before)
        self.assertEqual(self.data.stat().st_uid, os.getuid())

    def test_root_symlink_refused(self):
        link = self.base / 'link'
        link.symlink_to(self.data, target_is_directory=True)
        with self.assertRaises(OSError) as caught:
            load().migrate(link)
        self.assertIn(caught.exception.errno, (20, 40))

    def test_special_file_refused(self):
        os.mkfifo(self.data / 'fifo')
        with self.assertRaisesRegex(ValueError, 'special'):
            load().migrate(self.data)

    def test_same_device_nested_mount_is_refused(self):
        nested = self.data / 'home'
        with self.assertRaisesRegex(ValueError, 'mount'):
            load().migrate(self.data, mountpoints={str(nested)})
        self.assertEqual(self.data.stat().st_uid, os.getuid())

    @unittest.skipUnless(os.getuid() == 0, 'root ownership fixture is required separately in CI')
    def test_foreign_owner_refused_before_migration(self):
        os.chown(self.data / 'auth.json', 1234, 1234)
        with self.assertRaisesRegex(ValueError, 'owner'):
            load().migrate(self.data)
        self.assertEqual(self.data.stat().st_uid, 0)
        self.assertEqual((self.data / 'settings.json').stat().st_uid, 0)

    @unittest.skipUnless(os.getuid() == 0, 'root legacy-PID fixture is required separately in CI')
    def test_absent_legacy_root_pid_is_retained_without_uid_forgery(self):
        pidfile = self.data / 'pi-paseo/daemon/paseo.pid'
        raw = json.dumps(dict(pid=99999999, uid=0, heartbeat=True, piPaseoProtocol='linux-flock-v1')).encode()
        pidfile.write_bytes(raw)
        pidfile.chmod(0o600)
        original = pidfile.stat()
        result = load().migrate(self.data)
        self.assertTrue(result['legacyPidQuarantined'])
        self.assertFalse(pidfile.exists())
        retained, = pidfile.parent.glob('.paseo.pid.root-migration-*')
        self.assertEqual(retained.read_bytes(), raw)
        self.assertEqual(retained.stat().st_ino, original.st_ino)
        self.assertEqual((retained.stat().st_uid, retained.stat().st_mode & 0o777), (1000, 0o600))
        self.assertFalse(load().migrate(self.data)['legacyPidQuarantined'])

    @unittest.skipUnless(os.getuid() == 0, 'root legacy-PID fixture is required separately in CI')
    def test_present_legacy_pid_refuses_without_changing_data(self):
        pidfile = self.data / 'pi-paseo/daemon/paseo.pid'
        pidfile.write_text(json.dumps(dict(pid=os.getpid(), uid=0, heartbeat=True, piPaseoProtocol='linux-flock-v1')))
        original = pidfile.stat()
        with self.assertRaisesRegex(ValueError, 'legacy_root_pid_present'):
            load().migrate(self.data)
        after = pidfile.stat()
        self.assertEqual((after.st_ino, after.st_mode, after.st_uid, after.st_gid, after.st_size, after.st_mtime_ns),
                         (original.st_ino, original.st_mode, original.st_uid, original.st_gid, original.st_size, original.st_mtime_ns))
        self.assertEqual(self.data.stat().st_uid, 0)

    @unittest.skipUnless(os.getuid() == 0, 'root Store migration fixture is required separately in CI')
    def test_store_hook_requires_migration_and_rejects_wrong_owner(self):
        import hashlib
        spec = importlib.util.spec_from_file_location('history_hook', ROOT / 'upgrade-check/native_history_upgrade.py')
        hook = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hook)
        shared, state = self.base / 'hook-data', self.base / 'hook-state'
        shared.mkdir()
        state.mkdir()
        before = {'DATA_DIR_DATA': shared, 'HOOK_STATE_DIR': state,
                  'version': '0.15.30', 'imageHash': hashlib.sha256(b'old').hexdigest()}
        after = dict(before, version='0.15.31', imageHash=hashlib.sha256(b'new').hexdigest())
        hook.seed(before)
        with self.assertRaisesRegex(ValueError, 'data_drift'):
            hook.verify(after)
        load().migrate(shared / 'pi-agent')
        hook.verify(after)
        manifest = json.loads((state / 'native-history-seed.json').read_text())
        first = next(name for name in manifest['files'] if not name.startswith('paseo/'))
        os.chown(shared / 'pi-agent/home/.omnigent/codex-native' / first, 0, 0)
        with self.assertRaisesRegex(ValueError, 'data_drift'):
            hook.verify(after)

    @unittest.skipUnless(os.getuid() == 0, 'real root-to-user seam is required separately in CI')
    def test_actual_launcher_drops_real_effective_saved_ids_groups_capabilities(self):
        load().migrate(self.data)
        env = {'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': str(self.data / 'home')}
        result = subprocess.run([str(LAUNCHER), sys.executable, '-I', '-c',
            'import os,pathlib,json; assert os.getresuid()==(1000,)*3; '
            'assert os.getresgid()==(1000,)*3; assert os.getgroups()==[]; '
            's=pathlib.Path("/proc/self/status").read_text(); '
            'assert "CapEff:\\t0000000000000000" in s; '
            'assert "NoNewPrivs:\\t1" in s; '
            'p=pathlib.Path(os.environ["HOME"])/"seam-proof"; p.write_text("ok"); '
            'print(json.dumps({"uid":os.getuid(),"gid":os.getgid()}))'],
            env=env, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {'uid': 1000, 'gid': 1000})


if __name__ == '__main__':
    if '--require-root' in sys.argv:
        sys.argv.remove('--require-root')
        assert os.getuid() == 0, 'CI must execute the root migration and launcher seam'
    unittest.main(verbosity=2)
