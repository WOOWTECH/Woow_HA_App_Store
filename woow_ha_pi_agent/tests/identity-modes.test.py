#!/usr/bin/env python3
"""identity_modes.py: after a Home Assistant restore (files 0644, directories 0755) the Agent Connect and Paseo
identity entries get 0600/0700 back before Agent Connect starts; nothing else changes.

Run: python3 -I -B tests/identity-modes.test.py (no root needed: the fixture's owner is the current user).
"""
import importlib.util
import os
from pathlib import Path
import re
import stat
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / 'rootfs/usr/local/lib/pi-agent-runtime/identity_modes.py'
INIT = ROOT / 'rootfs/etc/s6-overlay/scripts/pi-agent-init'
PLUGIN_SRC = os.environ.get('PASEO_PLUGIN_SRC')  # optional: an unpacked Agent Connect src/ to cross-check names


def load():
    spec = importlib.util.spec_from_file_location('identity_modes', MODULE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# As a real 0.15.43/0.15.44 backup holds them (names from backup B, 2026-12-25) plus a user file next to them.
RESTORED = {
    'pi-paseo/host-registration.json': b'{"fixture":"host"}\n',
    'pi-paseo/state.json': b'{"installationId":"synthetic"}\n',
    'pi-paseo/image-seed.json': b'{"seeded":true}\n',
    'pi-paseo/supervisor.json': b'{}\n',
    'pi-paseo/daemon-instance.private.json': b'{"schema":1}\n',
    'pi-paseo/runtime.lock': b'{"pid":1}\n',
    'pi-paseo/daemon/.pi-paseo-owner.json': b'{"installationId":"synthetic"}\n',
    'pi-paseo/daemon/.pi-paseo-pid-transition.guard': b'',
    'pi-paseo/daemon/daemon-keypair.json': b'{"fixture":"not-a-key"}\n',
    'pi-paseo/daemon/server-id': b'synthetic\n',
    'pi-paseo/daemon/cli-client-id': b'synthetic-client\n',
    'pi-paseo/daemon/config.json': b'{"features":{"dictation":{"enabled":true}}}\n',
}
UNLISTED = {
    'pi-paseo/daemon/daemon.log': b'log line\n',
    'pi-paseo/daemon/schedules/s1.json': b'{}\n',
    'home/notes.txt': b'user file\n',
    'auth.json': b'{}\n',
}


class IdentityModes(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='identity-modes-')
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name) / 'pi-agent'
        self.uid = os.getuid()
        for name, payload in {**RESTORED, **UNLISTED}.items():
            file = self.data / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(payload)
            file.chmod(0o644)
            os.utime(file, ns=(1234567890000000000, 1234567890000000000))
        for directory in (self.data, self.data / 'pi-paseo', self.data / 'pi-paseo/daemon',
                          self.data / 'pi-paseo/daemon/schedules', self.data / 'home'):
            directory.chmod(0o755)

    def mode(self, name):
        return stat.S_IMODE((self.data / name).lstat().st_mode)

    def snapshot(self):
        result = {}
        for path in sorted(self.data.rglob('*')):
            info = path.lstat()
            content = path.read_bytes() if path.is_file() and not path.is_symlink() else None
            result[str(path.relative_to(self.data))] = (info.st_ino, info.st_mtime_ns, content)
        return result

    def test_restored_identity_gets_private_modes_and_nothing_else_changes(self):
        before = self.snapshot()
        outcome = load().repair(self.data, uid=self.uid)
        for name in RESTORED:
            self.assertEqual(self.mode(name), 0o600, name)
            self.assertEqual(outcome[name], 'changed', name)
        self.assertEqual(self.mode('pi-paseo'), 0o700)
        self.assertEqual(self.mode('pi-paseo/daemon'), 0o700)
        for name in UNLISTED:
            self.assertEqual(self.mode(name), 0o644, f'{name} is not an identity file and keeps its mode')
        self.assertEqual(self.mode('pi-paseo/daemon/schedules'), 0o755)
        self.assertEqual(stat.S_IMODE(self.data.stat().st_mode), 0o755, 'the data root is not touched')
        # same inodes, same bytes, same mtimes, no entry added or removed
        self.assertEqual(self.snapshot(), before)

    def test_idempotent_and_missing_entries_are_not_created(self):
        repair = load().repair
        repair(self.data, uid=self.uid)
        before = {name: self.mode(name) for name in RESTORED}
        second = repair(self.data, uid=self.uid)
        self.assertEqual({name: self.mode(name) for name in RESTORED}, before)
        self.assertNotIn('changed', second.values())
        self.assertEqual(second['pi-paseo/pairing.private.json'], 'missing')
        self.assertFalse((self.data / 'pi-paseo/pairing.private.json').exists())

    def test_fresh_install_without_agent_connect_state(self):
        empty = Path(self.temp.name) / 'fresh'
        empty.mkdir()
        outcome = load().repair(empty, uid=self.uid)
        self.assertEqual(set(outcome.values()), {'missing'})
        self.assertEqual(list(empty.iterdir()), [])
        self.assertEqual(load().repair(Path(self.temp.name) / 'absent', uid=self.uid), {})

    def test_narrows_only_never_widens(self):
        (self.data / 'pi-paseo/daemon/server-id').chmod(0o400)
        (self.data / 'pi-paseo/daemon/config.json').chmod(0o640)
        load().repair(self.data, uid=self.uid)
        self.assertEqual(self.mode('pi-paseo/daemon/server-id'), 0o400)
        self.assertEqual(self.mode('pi-paseo/daemon/config.json'), 0o600)

    def test_links_other_owners_and_odd_types_are_left_alone(self):
        outside = Path(self.temp.name) / 'outside.json'
        outside.write_bytes(b'{}\n')
        outside.chmod(0o644)
        keypair = self.data / 'pi-paseo/daemon/daemon-keypair.json'
        keypair.unlink()
        keypair.symlink_to(outside)
        hard = self.data / 'pi-paseo/daemon/server-id'
        hard.unlink()
        os.link(outside, hard)
        fifo = self.data / 'pi-paseo/daemon/cli-client-id'
        fifo.unlink()
        os.mkfifo(fifo, 0o644)
        outcome = load().repair(self.data, uid=self.uid)
        self.assertEqual(outcome['pi-paseo/daemon/daemon-keypair.json'], 'symlink')
        self.assertEqual(outcome['pi-paseo/daemon/server-id'], 'hardlinked')
        self.assertEqual(outcome['pi-paseo/daemon/cli-client-id'], 'other_type')
        self.assertEqual(stat.S_IMODE(outside.stat().st_mode), 0o644, 'a link target outside is never changed')
        self.assertEqual(stat.S_IMODE(fifo.lstat().st_mode), 0o644)
        # a different owner (the fixture cannot chown without root: ask for another uid instead)
        other = load().repair(self.data, uid=self.uid + 1)
        self.assertEqual(other['pi-paseo/state.json'], 'other_owner')

    def test_symlinked_directory_is_not_followed(self):
        real = Path(self.temp.name) / 'elsewhere'
        (self.data / 'pi-paseo/daemon').rename(real)
        (self.data / 'pi-paseo/daemon').symlink_to(real)
        real.chmod(0o755)
        (real / 'server-id').chmod(0o644)
        outcome = load().repair(self.data, uid=self.uid)
        self.assertEqual(outcome['pi-paseo/daemon'], 'symlink')
        self.assertEqual(outcome['pi-paseo/daemon/server-id'], 'unsafe_parent')
        self.assertEqual(stat.S_IMODE(real.stat().st_mode), 0o755)
        self.assertEqual(stat.S_IMODE((real / 'server-id').stat().st_mode), 0o644)

    def test_init_runs_it_after_ownership_and_never_aborts_the_start(self):
        text = INIT.read_text()
        ownership = text.index('pi-agent-runtime/ownership.py')
        call = re.search(r'^/usr/bin/python3 -I -B /usr/local/lib/pi-agent-runtime/identity_modes\.py \\\n\s+\|\| bashio::log\.warning ', text, re.M)
        self.assertIsNotNone(call, 'pi-agent-init must call identity_modes.py with a warning fallback')
        self.assertLess(ownership, call.start(), 'ownership first: the modes are checked for the service user')

    @unittest.skipUnless(PLUGIN_SRC, 'set PASEO_PLUGIN_SRC to an unpacked Agent Connect src/ to cross-check')
    def test_every_state_file_the_plugin_names_is_covered(self):
        module = load()
        source = '\n'.join(p.read_text() for p in Path(PLUGIN_SRC).glob('*.mjs'))
        named = set()
        for base, prefix in (('stateDir', 'pi-paseo/'), ('paseoHome', 'pi-paseo/daemon/')):
            for match in re.finditer(base + r",\s*'([^'/]+\.(?:json|lock|log|guard))'", source):
                named.add(prefix + match.group(1))
        named |= {'pi-paseo/daemon/.pi-paseo-pid-transition.guard'}
        self.assertTrue(named)
        self.assertLessEqual(named, set(module.FILES), sorted(named - set(module.FILES)))


if __name__ == '__main__':
    unittest.main()
