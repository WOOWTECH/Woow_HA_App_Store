"""The final reset check at the end of init-woow: detection before services.

Synthetic files, fake executables and a test hook only (see init_fragment).
A hook plays a writer outside the add-on's control at a fixed point; it is
not a real concurrent process. What is pinned here is detection before the
services that depend on init-woow start, not prevention: the seed writes made
before the final check stay, and a receipt created after it is seen only by
the next start. "Before the services start" means init-woow exits non-zero
without logging done; that s6-rc then does not start its dependents is
documented s6 behaviour, observed on a built image when the first check
failed and still unverified there for the final check.

Only the receipt arm is a mid-start detector. The fake bashio::config has no
cache; real bashio (v0.19.0, lib/apps.sh:644-674) serves the options from
/tmp/.bashio, filled at the latest by init-woow's first option read, before
the first check (upstream's base-app-log-level may fill it earlier; that
order was not verified), so in a real start the final check sees the option
value the first check saw.
"""
import os
from pathlib import Path
import tempfile
import unittest

from init_fragment import DONE, STEPS, UNAVAILABLE, UNKNOWN, Harness, restore_permissions

ROOT = Path(os.environ.get('HA_RESET_SOURCE_ROOT', Path(__file__).resolve().parents[2]))
INIT = ROOT / 'rootfs/etc/s6-overlay/scripts/init-woow'


class FinalGuard(unittest.TestCase):
    def harness(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        h = Harness(ROOT, tmp.name)
        self.addCleanup(restore_permissions, h.receipt_parent)
        return h

    def assert_stopped_at_final_check(self, h, r, message):
        out = r.stdout + r.stderr
        self.assertNotEqual(r.returncode, 0, out)
        self.assertNotIn(DONE, r.stdout, 'services must not be released after the final check fails')
        self.assertIn(message, r.stdout)
        for step in STEPS:
            self.assertEqual(h.count(step), 1, f'{step} should have run once before the final check')
        self.assertNotIn('SYNTHETIC_ONLY', out)

    def test_normal_start_reaches_done(self):
        h = self.harness(); r = h.run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(DONE, r.stdout)
        self.assertEqual(h.seeded.read_text(), 'seeded')
        self.assertFalse(os.path.lexists(h.receipt))
        for step in STEPS:
            self.assertEqual(h.count(step), 1)
        self.assertEqual((h.fake_root / 'envdir/PI_AGENT_DATA_DIR').read_text(), str(h.data))

    def test_receipt_created_during_init_stops_before_dependents(self):
        for step in STEPS:
            with self.subTest(step=step):
                h = self.harness(); r = h.run(hook_at=step, action='receipt')
                self.assertEqual((h.calls / 'hook-fired').read_text(), step + '\n')
                self.assert_stopped_at_final_check(h, r, UNKNOWN)
                self.assertEqual(h.receipt.read_text(), 'synthetic-late-receipt', 'the receipt must be kept for review')
                # Detection only: what was seeded before the final check stays.
                self.assertEqual(h.seeded.read_text(), 'seeded')

    def test_unknown_results_at_final_check_stop(self):
        # 'option' pins only that a true value reaching the final check stops
        # the start; with real bashio's cache an option turned on mid-start does
        # not reach it (see the module docstring).
        cases = [('option', UNKNOWN), ('config-fail', UNAVAILABLE), ('symlink', UNKNOWN), ('unsearchable', UNKNOWN)]
        for action, message in cases:
            with self.subTest(action=action):
                if action == 'unsearchable' and os.geteuid() == 0:
                    self.skipTest('root bypasses directory permissions; the unsearchable-parent case is not exercised')
                h = self.harness(); r = h.run(hook_at='seed-extensions', action=action)
                self.assertEqual((h.calls / 'hook-fired').read_text(), 'seed-extensions\n')
                self.assert_stopped_at_final_check(h, r, message)

    def test_receipt_after_final_check_is_seen_only_by_next_start(self):
        h = self.harness()
        first = h.run()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertIn(DONE, first.stdout)
        h.receipt.write_text('synthetic-after-final-check')  # this start is not stopped: not a lock
        second = h.run()
        self.assertNotEqual(second.returncode, 0)
        self.assertIn(UNKNOWN, second.stdout)
        self.assertNotIn('workspace directory', second.stdout, 'next start must stop before the workspace step')
        self.assertEqual(h.count('pi-seed'), 1, 'next start must stop before pi-seed')
        self.assertEqual(h.receipt.read_text(), 'synthetic-after-final-check')

    def test_final_check_is_the_last_step_of_init_woow(self):
        s = INIT.read_text()
        code = [l.strip() for l in s.splitlines() if l.strip() and not l.lstrip().startswith('#')]
        self.assertEqual(code.count('check_reset_guard'), 3, 'expected: before workspace, before pi-seed, final')
        self.assertEqual(code[-2:], ['check_reset_guard', 'bashio::log.info "init-woow: done"'])
        positions = [i for i, l in enumerate(s.splitlines()) if l.strip() == 'check_reset_guard']
        lines = s.splitlines()
        self.assertLess(positions[0], next(i for i, l in enumerate(lines) if l.startswith('# --- 4. Workspace dir')))
        seed = next(i for i, l in enumerate(lines) if l.startswith('PI_DEFAULT_PROVIDER='))
        self.assertLess(positions[1], seed)
        self.assertGreater(positions[2], next(i for i, l in enumerate(lines) if 'seed-extensions.mjs' in l))


if __name__ == '__main__': unittest.main(verbosity=2)
