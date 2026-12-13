"""Synthetic files and fake executables only; never use a real service/reset."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

# HA_RESET_SOURCE_ROOT points the tests at another exported source tree.
ROOT = Path(os.environ.get('HA_RESET_SOURCE_ROOT', Path(__file__).resolve().parents[2]))
HELPER = ROOT / 'rootfs/usr/local/bin/woow-reset-pi-state'
INIT = ROOT / 'rootfs/etc/s6-overlay/scripts/init-woow'

class ProductGuard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name); self.root = root
        self.bin = root / 'bin'; self.bin.mkdir()
        fake = self.bin / 'curl'; fake.write_text('#!/bin/sh\necho called >> "$FAKE_CALLS"\nexit 1\n'); fake.chmod(0o755)
        self.data = root / 'data'; self.data.mkdir(); self.pi = self.data / 'pi'; self.pi.mkdir(); (self.pi / 'synthetic').write_text('keep')
        self.claude = self.data / 'claude'; self.claude.mkdir(); (self.claude / 'synthetic').write_text('keep')
        self.receipt = self.data / 'receipt'; self.calls = root / 'calls'
        self.env = dict(PATH=str(self.bin)+':/usr/bin:/bin', LANG='C.UTF-8', PI_AGENT_DATA_DIR=str(self.pi), CLAUDE_LEGACY_DIR=str(self.claude), WOOW_RESET_RECEIPT=str(self.receipt), FAKE_CALLS=str(self.calls), SUPERVISOR_TOKEN='SYNTHETIC_ONLY')
    def run_helper(self, value):
        return subprocess.run(['sh',str(HELPER),value],env=self.env,capture_output=True,text=True,timeout=5)
    def assert_no_effect(self):
        self.assertTrue((self.pi/'synthetic').exists()); self.assertTrue((self.claude/'synthetic').exists()); self.assertFalse(self.calls.exists())
    def test_true_is_blocked_even_after_restart(self):
        for _ in range(2):
            r=self.run_helper('true'); self.assertNotEqual(r.returncode,0); self.assert_no_effect(); self.assertNotIn('SYNTHETIC_ONLY',r.stdout+r.stderr)
    def test_existing_receipt_with_false_or_true_stays_unknown(self):
        self.receipt.write_text('synthetic-old')
        for arg in ('false','true'):
            r=self.run_helper(arg); self.assertNotEqual(r.returncode,0); self.assertEqual(self.receipt.read_text(),'synthetic-old'); self.assert_no_effect()
    def test_missing_receipt_parent_stays_unknown(self):
        self.env['WOOW_RESET_RECEIPT'] = str(self.root/'missing-parent'/'receipt')
        r=self.run_helper('false'); self.assertNotEqual(r.returncode,0); self.assert_no_effect()
    @unittest.skipIf(os.geteuid() == 0, 'root bypasses directory permissions')
    def test_inaccessible_parent_stays_unknown(self):
        self.data.chmod(0)
        try:
            r=self.run_helper('false'); self.assertNotEqual(r.returncode,0); self.assertFalse(self.calls.exists())
        finally:
            self.data.chmod(0o700)
        self.assert_no_effect()
    def test_receipt_symlink_stays_unknown(self):
        self.receipt.symlink_to(self.data/'missing')
        r=self.run_helper('false'); self.assertNotEqual(r.returncode,0); self.assertTrue(self.receipt.is_symlink()); self.assert_no_effect()
    def test_idle_off_stays_usable_and_invalid_rejected(self):
        r=self.run_helper('false'); self.assertEqual(r.returncode,0); self.assertEqual(r.stdout.strip(),'idle'); self.assert_no_effect()
        for arg in ('','True','garbage'):
            r=self.run_helper(arg); self.assertNotEqual(r.returncode,0); self.assert_no_effect()
    def test_every_stop_prints_a_reset_pi_state_line_on_stderr(self):
        # init-woow's stop line says "the reset_pi_state message above gives the
        # reason", so every exit 1 or 2 of the helper must print that message.
        cases = [('true','absent',1), ('true','file',1), ('false','file',1), ('false','symlink',1),
                 ('false','missing-parent',1), ('','absent',2), ('True','absent',2), ('garbage','absent',2)]
        for arg, receipt, code in cases:
            with self.subTest(arg=arg, receipt=receipt):
                saved = self.env['WOOW_RESET_RECEIPT']
                if receipt == 'file': self.receipt.write_text('synthetic-old')
                elif receipt == 'symlink': self.receipt.symlink_to(self.data/'missing')
                elif receipt == 'missing-parent': self.env['WOOW_RESET_RECEIPT'] = str(self.root/'missing-parent'/'receipt')
                try:
                    r = self.run_helper(arg)
                finally:
                    self.env['WOOW_RESET_RECEIPT'] = saved
                    if self.receipt.is_symlink() or self.receipt.exists(): self.receipt.unlink()
                self.assertEqual(r.returncode, code); self.assertNotIn('idle', r.stdout)
                self.assertTrue([l for l in r.stderr.splitlines() if l.startswith('reset_pi_state: ')],
                                f'exit {r.returncode} without a reset_pi_state: line on stderr: {r.stderr!r}')
                self.assert_no_effect()
    def run_init_fragment(self, value, config_fail=False, helper=None):
        source = INIT.read_text(); start=source.index('# --- 3. reset_pi_state'); end=source.index('# --- 4. Workspace dir',start)
        fragment=source[start:end].replace('/usr/local/bin/woow-reset-pi-state', '"$TEST_HELPER"')
        script = """set -e
bashio::config() { [ "${FAKE_CONFIG_FAIL:-0}" = 0 ] || return 1; case "$1" in acknowledge_reset_receipt) printf '%s' "${FAKE_ACK:-null}" ;; *) printf '%s' "$FAKE_VALUE" ;; esac; }
bashio::log.error() { :; }
bashio::log.info() { :; }
bashio::log.warning() { :; }
""" + fragment + "\nprintf 'seed-would-run' > \"$FAKE_SEED\"\n"
        env=dict(self.env, DATA=str(self.pi), FAKE_VALUE=value, FAKE_CONFIG_FAIL='1' if config_fail else '0', TEST_HELPER=str(helper or HELPER), FAKE_SEED=str(self.root/'seed'))
        return subprocess.run(['bash','-c',script],env=env,capture_output=True,text=True,timeout=5)
    def test_actual_init_fragment_stops_unknown_before_seed(self):
        for value,fail in [('true',False),('bad',False),('false',True)]:
            with self.subTest(value=value,fail=fail):
                r=self.run_init_fragment(value,fail); self.assertNotEqual(r.returncode,0); self.assertFalse((self.root/'seed').exists()); self.assert_no_effect()
        self.receipt.write_text('synthetic-old'); r=self.run_init_fragment('false'); self.assertNotEqual(r.returncode,0); self.assertEqual(self.receipt.read_text(),'synthetic-old'); self.assertFalse((self.root/'seed').exists())
        self.receipt.unlink(); r=self.run_init_fragment('false'); self.assertEqual(r.returncode,0); self.assertEqual((self.root/'seed').read_text(),'seed-would-run'); self.assert_no_effect()
    def test_preseed_recheck_stops_new_receipt_and_new_true(self):
        # The fake bashio::config here has no cache: it returns the switch's
        # current state on every call. Real bashio (v0.19.0, lib/apps.sh:644-674)
        # serves options from /tmp/.bashio, filled by init-woow's first read, so
        # the 'option' subcase pins only that a true value reaching the recheck
        # stops it, not that an option turned on mid-start is seen.
        source=INIT.read_text(); a=source.index('# --- 3. reset_pi_state'); b=source.index('# --- 4. Workspace dir',a)
        c=source.index('# --- 5. pi-seed',b); d=source.index('PI_DEFAULT_PROVIDER=',c)
        first=source[a:b].replace('/usr/local/bin/woow-reset-pi-state','"$TEST_HELPER"')
        second=source[c:d]
        self.assertIn('check_reset_guard',second)
        prelude="""set -e
bashio::config() { case "$1" in acknowledge_reset_receipt) printf null ;; *) if [ -f "$FAKE_SWITCH" ]; then printf true; else printf false; fi ;; esac; }
bashio::log.error() { :; }
"""
        env=dict(self.env,DATA=str(self.pi),TEST_HELPER=str(HELPER),FAKE_SEED=str(self.root/'seed'),FAKE_SWITCH=str(self.root/'switch'))
        for change in ('receipt','option'):
            with self.subTest(change=change):
                action='printf synthetic > "$WOOW_RESET_RECEIPT"' if change=='receipt' else 'printf x > "$FAKE_SWITCH"'
                script=prelude+first+'\n'+action+'\n'+second+'\nprintf seed > "$FAKE_SEED"\n'
                r=subprocess.run(['bash','-c',script],env=env,capture_output=True,text=True,timeout=5)
                self.assertNotEqual(r.returncode,0); self.assertFalse((self.root/'seed').exists()); self.assert_no_effect()
                if self.receipt.exists(): self.receipt.unlink()
                if (self.root/'switch').exists(): (self.root/'switch').unlink()

    def test_change_after_preseed_recheck_is_not_a_lock(self):
        # Runs only the first check and the pre-seed recheck (checks 1-2), never
        # init-woow's final check (check 3): a change made after the pre-seed
        # recheck still reaches the fake seed. The final check is covered by
        # test_final_guard.py; a receipt created after it is pinned there by
        # test_receipt_after_final_check_is_seen_only_by_next_start.
        source=INIT.read_text(); a=source.index('# --- 3. reset_pi_state'); b=source.index('# --- 4. Workspace dir',a)
        c=source.index('# --- 5. pi-seed',b); d=source.index('PI_DEFAULT_PROVIDER=',c)
        first=source[a:b].replace('/usr/local/bin/woow-reset-pi-state','"$TEST_HELPER"'); second=source[c:d]
        prelude="""set -e
bashio::config() { case "$1" in acknowledge_reset_receipt) printf null ;; *) if [ -f "$FAKE_SWITCH" ]; then printf true; else printf false; fi ;; esac; }
bashio::log.error() { :; }
"""
        env=dict(self.env,DATA=str(self.pi),TEST_HELPER=str(HELPER),FAKE_SEED=str(self.root/'seed'),FAKE_SWITCH=str(self.root/'switch'))
        for change in ('receipt','option'):
            with self.subTest(change=change):
                action='printf synthetic > "$WOOW_RESET_RECEIPT"' if change=='receipt' else 'printf true > "$FAKE_SWITCH"'
                script=prelude+first+'\n'+second+'\n'+action+'\nprintf seed > "$FAKE_SEED"\n'
                r=subprocess.run(['bash','-c',script],env=env,capture_output=True,text=True,timeout=5)
                self.assertEqual(r.returncode,0); self.assertTrue((self.root/'seed').exists())
                (self.root/'seed').unlink()
                if self.receipt.exists(): self.receipt.unlink()
                if (self.root/'switch').exists(): (self.root/'switch').unlink()

    def test_init_explicitly_stops_on_unknown_before_seed(self):
        s=INIT.read_text(); reset=s.index('# --- 3. reset_pi_state'); seed=s.index('# --- 5. pi-seed')
        section=s[reset:seed]
        self.assertIn('if ! RESET_RESULT=',section)
        self.assertIn('exit 1',section)
        self.assertNotIn('removed the receipt',section)

if __name__=='__main__': unittest.main(verbosity=2)
