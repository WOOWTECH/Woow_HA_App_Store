#!/usr/bin/env python3
"""identity_modes.py: after a Home Assistant restore (files 0644, directories 0755) the Agent Connect and Paseo
identity entries and Pi's secret files (settings.json, models.json, auth.json, ...) get 0600/0700 back before any
service starts; nothing else changes.

Run: python3 -I -B tests/identity-modes.test.py (no root needed: the fixture's owner is the current user).
"""
import importlib.util
import os
from pathlib import Path
import re
import shutil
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
# Pi's secret-bearing files as the same restore leaves them (synthetic values, never a real key).
SECRETS = {
    'settings.json': b'{"defaultProvider":"fixture","packages":[]}\n',
    'models.json': b'{"providers":{"fixture":{"apiKey":"sk-fixture-not-a-key","headers":{"x-api-key":"fixture"}}}}\n',
    'auth.json': b'{"fixture":{"type":"api_key","key":"fixture-not-a-key"}}\n',
    'mcp.json': b'{"mcpServers":{"fixture":{"url":"http://127.0.0.1:9/","headers":{"Authorization":"Bearer fixture"}}}}\n',
    'home/.claude/.credentials.json': b'{"claudeAiOauth":{"accessToken":"fixture"}}\n',
    'home/.claude.json': b'{"oauthAccount":{"emailAddress":"fixture"}}\n',
    'home/.codex/auth.json': b'{"OPENAI_API_KEY":"fixture-not-a-key"}\n',
    'home/.codex/config.toml': b'[mcp_servers.fixture]\nurl = "http://127.0.0.1:9/"\n',
    'rclone/rclone.conf': b'[fixture]\ntype = local\n',
}
SECRET_DIRS = ('ai-accounts', 'home/.claude', 'home/.codex', 'rclone')
RESTORED = {**RESTORED, **SECRETS}
UNLISTED = {
    'pi-paseo/daemon/daemon.log': b'log line\n',
    'pi-paseo/daemon/schedules/s1.json': b'{}\n',
    'home/notes.txt': b'user file\n',
    'home/.pi/settings.json': b'{}\n',
    'sessions/s1.jsonl': b'{}\n',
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
        (self.data / 'ai-accounts/claude').mkdir(parents=True)
        for directory in (self.data, self.data / 'pi-paseo', self.data / 'pi-paseo/daemon',
                          self.data / 'pi-paseo/daemon/schedules', self.data / 'home', self.data / 'home/.pi',
                          self.data / 'sessions', self.data / 'ai-accounts/claude',
                          *(self.data / name for name in SECRET_DIRS)):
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
        for name in SECRET_DIRS:
            self.assertEqual(self.mode(name), 0o700, name)
            self.assertEqual(outcome[name], 'changed', name)
        for name in ('home', 'home/.pi', 'sessions', 'ai-accounts/claude'):
            self.assertEqual(self.mode(name), 0o755, f'{name} is not listed and keeps its mode')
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

    def test_restore_of_settings_and_models_only(self):
        """The reported case: a restore of a plain install leaves settings.json and models.json 0644."""
        fresh = Path(self.temp.name) / 'plain' / 'pi-agent'
        fresh.mkdir(parents=True)
        for name in ('settings.json', 'models.json'):
            (fresh / name).write_bytes(SECRETS[name])
            (fresh / name).chmod(0o644)
        outcome = load().repair(fresh, uid=self.uid)
        self.assertEqual({name: outcome[name] for name in ('settings.json', 'models.json')},
                         {'settings.json': 'changed', 'models.json': 'changed'})
        for name in ('settings.json', 'models.json'):
            self.assertEqual(stat.S_IMODE((fresh / name).stat().st_mode), 0o600, name)
            self.assertEqual((fresh / name).read_bytes(), SECRETS[name])
        self.assertEqual(sorted(p.name for p in fresh.iterdir()), ['models.json', 'settings.json'], 'nothing created')
        second = load().repair(fresh, uid=self.uid)
        self.assertEqual(second['settings.json'], 'kept')
        self.assertEqual(second['models.json'], 'kept')

    def outside_state(self, *paths):
        """Mode, inode, mtime, link count and bytes of entries, to show they are untouched."""
        result = {}
        for path in paths:
            info = path.lstat()
            content = path.read_bytes() if stat.S_ISREG(info.st_mode) else None
            result[str(path)] = (stat.S_IMODE(info.st_mode), info.st_ino, info.st_mtime_ns, info.st_nlink, content)
        return result

    def test_secret_paths_symlinked_outside_the_data_directory_are_not_followed(self):
        """A restore (or a user) leaves home/.claude -> /tmp/x and settings.json -> an /etc/passwd-like file."""
        outside = Path(self.temp.name) / 'outside'
        claude_target = outside / 'tmp-x'               # stands in for /tmp/x
        claude_target.mkdir(parents=True)
        claude_target.chmod(0o755)
        (claude_target / '.credentials.json').write_bytes(b'{"outside":true}\n')
        (claude_target / '.credentials.json').chmod(0o644)
        passwd = outside / 'etc' / 'passwd'             # stands in for /etc/passwd
        passwd.parent.mkdir()
        passwd.parent.chmod(0o755)
        passwd.write_bytes(b'root:x:0:0:root:/root:/bin/sh\n')
        passwd.chmod(0o644)
        rclone_target = outside / 'rclone.conf'
        rclone_target.write_bytes(b'[outside]\ntype = local\n')
        rclone_target.chmod(0o644)
        targets = (claude_target, claude_target / '.credentials.json', passwd.parent, passwd, rclone_target)

        shutil.rmtree(self.data / 'home/.claude')
        (self.data / 'home/.claude').symlink_to(claude_target)
        (self.data / 'settings.json').unlink()
        (self.data / 'settings.json').symlink_to(passwd)
        (self.data / 'models.json').unlink()
        (self.data / 'models.json').symlink_to(passwd)
        (self.data / 'rclone/rclone.conf').unlink()
        (self.data / 'rclone/rclone.conf').symlink_to(rclone_target)
        before = self.outside_state(*targets)

        outcome = load().repair(self.data, uid=self.uid)
        self.assertEqual(outcome['home/.claude'], 'symlink')
        self.assertEqual(outcome['home/.claude/.credentials.json'], 'unsafe_parent')
        self.assertEqual(outcome['settings.json'], 'symlink')
        self.assertEqual(outcome['models.json'], 'symlink')
        self.assertEqual(outcome['rclone/rclone.conf'], 'symlink')
        self.assertEqual(self.outside_state(*targets), before, 'no link target outside the data directory changes')
        for name in ('home/.claude', 'settings.json', 'models.json', 'rclone/rclone.conf'):
            self.assertTrue((self.data / name).is_symlink(), f'{name} stays the same link')
        # the real entries next to them are still repaired
        self.assertEqual(outcome['rclone'], 'changed')
        self.assertEqual(self.mode('rclone'), 0o700)
        for name in ('auth.json', 'mcp.json', 'home/.claude.json', 'home/.codex/auth.json'):
            self.assertEqual(outcome[name], 'changed', name)
            self.assertEqual(self.mode(name), 0o600, name)
        # a second run reports the same and still changes nothing outside
        second = load().repair(self.data, uid=self.uid)
        for name in ('home/.claude', 'settings.json', 'models.json', 'rclone/rclone.conf',
                     'home/.claude/.credentials.json'):
            self.assertEqual(second[name], outcome[name], name)
        self.assertEqual(self.outside_state(*targets), before)

    def test_symlinked_home_makes_every_secret_below_it_unsafe_parent(self):
        """home -> a directory outside: nothing under it (Claude Code, Codex logins) is opened or changed."""
        real_home = Path(self.temp.name) / 'outside-home'
        (self.data / 'home').rename(real_home)
        (self.data / 'home').symlink_to(real_home)
        inside = ('home/.claude', 'home/.codex', 'home/.claude/.credentials.json', 'home/.claude.json',
                  'home/.codex/auth.json', 'home/.codex/config.toml')
        targets = [real_home / Path(name).relative_to('home') for name in inside]
        before = self.outside_state(real_home, *targets)
        outcome = load().repair(self.data, uid=self.uid)
        for name in inside:
            self.assertEqual(outcome[name], 'unsafe_parent', name)
        self.assertEqual(self.outside_state(real_home, *targets), before)
        self.assertEqual(outcome['settings.json'], 'changed', 'entries outside home are still repaired')

    def test_restored_hardlinked_auth_json_is_left_alone_and_reported(self):
        """A backup that holds auth.json hard-linked (e.g. to a copy) comes back as two names of one 0644 inode."""
        auth = self.data / 'auth.json'
        copy = self.data / 'auth.json.bak'
        os.link(auth, copy)
        codex_auth = self.data / 'home/.codex/auth.json'
        outside_copy = Path(self.temp.name) / 'codex-auth-outside.json'
        os.link(codex_auth, outside_copy)
        names = (auth, copy, codex_auth, outside_copy)
        before = self.outside_state(*names)
        self.assertEqual(before[str(auth)][1], before[str(copy)][1], 'fixture: one inode')

        outcome = load().repair(self.data, uid=self.uid)
        self.assertEqual(outcome['auth.json'], 'hardlinked')
        self.assertEqual(outcome['home/.codex/auth.json'], 'hardlinked')
        self.assertEqual(self.outside_state(*names), before, 'mode, inode, mtime, link count and bytes unchanged')
        self.assertEqual(stat.S_IMODE(auth.stat().st_mode), 0o644, 'left as restored: narrowing one name narrows both')
        self.assertNotIn('auth.json.bak', outcome, 'an unlisted name is never looked at')
        for name in ('settings.json', 'models.json', 'mcp.json'):
            self.assertEqual(outcome[name], 'changed', f'{name} next to it is still repaired')
        skipped = {name: result for name, result in outcome.items() if result not in ('changed', 'kept', 'missing')}
        self.assertEqual(skipped, {'auth.json': 'hardlinked', 'home/.codex/auth.json': 'hardlinked'},
                         'exactly these are reported as left alone')
        self.assertEqual(load().repair(self.data, uid=self.uid)['auth.json'], 'hardlinked', 'reported again, still untouched')
        self.assertEqual(self.outside_state(*names), before)

    def test_every_secret_entry_is_listed_once(self):
        module = load()
        files = module.FILES + module.SECRET_FILES
        directories = module.DIRECTORIES + module.SECRET_DIRECTORIES
        self.assertEqual(len(files), len(set(files)))
        self.assertEqual(len(directories), len(set(directories)))
        self.assertLessEqual(set(SECRETS), set(module.SECRET_FILES))
        self.assertEqual(set(SECRET_DIRS), set(module.SECRET_DIRECTORIES))
        for name in files + directories:
            self.assertFalse(Path(name).is_absolute() or '..' in Path(name).parts, name)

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
