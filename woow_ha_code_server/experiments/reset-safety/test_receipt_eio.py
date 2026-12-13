"""strace only our own process and an owned synthetic receipt; no real service.

tests/reset-pi-state.sh (and so CI) runs this file. When strace is missing or
cannot trace and inject here (ptrace denied, injection unsupported), every
test is reported as skipped with the reason; a skip is not a pass. Once the
preflight succeeds, a trace without an injected syscall is a failure.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(os.environ.get('HA_RESET_SOURCE_ROOT', Path(__file__).resolve().parents[2]))
HELPER = ROOT / 'rootfs/usr/local/bin/woow-reset-pi-state'
INIT = ROOT / 'rootfs/etc/s6-overlay/scripts/init-woow'
SEARCH_PATH = '/usr/bin:/bin'  # the PATH the tests below give strace


def strace_unavailable():
    """Why strace cannot trace and inject here, or None when it can."""
    if shutil.which('strace', path=SEARCH_PATH) is None:
        return f'strace is not installed in {SEARCH_PATH}'
    with tempfile.TemporaryDirectory() as d:
        trace = Path(d) / 'trace'
        try:
            r = subprocess.run(['strace', '-qq', '-f', '-P', str(Path(d) / 'probe'), '-e', 'inject=newfstatat:error=EIO',
                                '-o', str(trace), 'true'], env={'PATH': SEARCH_PATH, 'LANG': 'C.UTF-8'},
                               capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return f'strace could not run: {exc}'
        if r.returncode != 0 or not trace.exists():
            detail = (r.stderr.strip().splitlines() or ['no output'])[-1]
            return f'strace cannot trace or inject here (ptrace denied or injection unsupported): {detail}'
    return None


STRACE_SKIP = strace_unavailable()
if STRACE_SKIP and os.environ.get('GITHUB_ACTIONS') == 'true':
    print(f'::warning title=test_receipt_eio.py skipped::{STRACE_SKIP}', file=sys.stderr)


@unittest.skipIf(STRACE_SKIP, STRACE_SKIP or '')
class ReceiptEio(unittest.TestCase):
    def test_eio_does_not_seed_or_modify_receipt(self):
        source=INIT.read_text(); a=source.index('# --- 3. reset_pi_state'); b=source.index('# --- 4. Workspace dir',a)
        fragment=source[a:b].replace('/usr/local/bin/woow-reset-pi-state','"$TEST_HELPER"')
        script='set -e\nbashio::config() { case "$1" in acknowledge_reset_receipt) printf null ;; *) printf false ;; esac; }\nbashio::log.error() { :; }\n'+fragment+'\nprintf seed > "$FAKE_SEED"\n'
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); receipt=p/'receipt'; receipt.write_text('synthetic'); trace=p/'trace'
            env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','WOOW_RESET_RECEIPT':str(receipt),'DATA':str(p/'pi'),'TEST_HELPER':str(HELPER),'FAKE_SEED':str(p/'seed'),'SUPERVISOR_TOKEN':'SYNTHETIC_ONLY'}
            r=subprocess.run(['strace','-qq','-f','-P',str(receipt),'-e','inject=newfstatat:error=EIO','-o',str(trace),'bash','-c',script],env=env,text=True,capture_output=True,timeout=10)
            self.assertTrue(trace.exists(), 'strace unavailable or denied; not a valid green')
            trace_text=trace.read_text(); self.assertIn('(INJECTED)',trace_text,'target syscall was not injected')
            self.assertNotEqual(r.returncode,0,'EIO must prevent startup')
            self.assertFalse((p/'seed').exists(),'EIO must not reach seed')
            self.assertEqual(receipt.read_text(),'synthetic'); self.assertNotIn('SYNTHETIC_ONLY',r.stdout+r.stderr)

    def test_eio_at_final_check_stops_before_done(self):
        # Inject EIO only into the third helper run, the final check after every seed step.
        from init_fragment import DONE, STEPS, UNKNOWN, Harness
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); wrapper=p/'helper-wrapper'; trace=p/'trace'; count=p/'helper-runs'
            wrapper.write_text('#!/bin/sh\nn=$(( $(cat "$HELPER_RUNS" 2>/dev/null || echo 0) + 1 ))\necho "$n" > "$HELPER_RUNS"\n'
                               'if [ "$n" -ge 3 ]; then exec strace -qq -f -P "$WOOW_RESET_RECEIPT" -e inject=newfstatat:error=EIO -o "$TRACE" "$REAL_HELPER" "$@"; fi\n'
                               'exec "$REAL_HELPER" "$@"\n'); wrapper.chmod(0o755)
            h=Harness(ROOT,p/'start',helper=wrapper)
            r=h.run(HELPER_RUNS=str(count),TRACE=str(trace),REAL_HELPER=str(HELPER))
            self.assertEqual(count.read_text().strip(),'3','expected a third, final reset check after the seed steps')
            self.assertTrue(trace.exists(),'strace unavailable or denied; not a valid green')
            self.assertIn('(INJECTED)',trace.read_text(),'target syscall was not injected')
            self.assertNotEqual(r.returncode,0,'EIO at the final check must stop the start')
            self.assertNotIn(DONE,r.stdout); self.assertIn(UNKNOWN,r.stdout)
            for step in STEPS: self.assertEqual(h.count(step),1)
            self.assertFalse(os.path.lexists(h.receipt)); self.assertNotIn('SYNTHETIC_ONLY',r.stdout+r.stderr)

    def test_eio_during_link_or_unlink_stops_and_deletes_nothing(self):
        # The real helper, acknowledging a receipt in 0.1.21's format; EIO injected into linkat or unlinkat (only the
        # acknowledgement makes these calls). link: nothing changes; unlink: the receipt keeps both names.
        rid='2026-12-12T01:02:03Z'
        for call in ('linkat','unlinkat'):
            with self.subTest(call=call), tempfile.TemporaryDirectory() as d:
                p=Path(d); receipt=p/'.woow-reset-pi-state'; kept=p/f'.woow-reset-pi-state.acknowledged-{rid}'; trace=p/'trace'
                receipt.write_text(rid+'\n'); ino=receipt.stat().st_ino
                env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','WOOW_RESET_RECEIPT':str(receipt),'SUPERVISOR_TOKEN':'SYNTHETIC_ONLY'}
                r=subprocess.run(['strace','-qq','-f','-e',f'inject={call}:error=EIO','-o',str(trace),'sh',str(HELPER),'false',rid],
                                 env=env,text=True,capture_output=True,timeout=10)
                self.assertTrue(trace.exists(), 'strace unavailable or denied; not a valid green')
                injected=[l for l in trace.read_text().splitlines() if '(INJECTED)' in l]
                self.assertEqual(len(injected),1,injected)
                self.assertIn(f'.woow-reset-pi-state.acknowledged-{rid}' if call=='linkat' else '.woow-reset-pi-state"',injected[0])
                self.assertEqual((r.returncode,r.stdout),(1,''))
                self.assertEqual(r.stderr,(f'reset_pi_state: acknowledging receipt {receipt} (receipt id {rid}) failed (state unknown); '
                    f'start stopped for review. No data was deleted; the receipt is under {receipt} or {kept}, or both. '
                    'See the add-on Documentation, section "Recovering from a stopped start".\n'))
                self.assertEqual((receipt.read_text(),receipt.stat().st_ino),(rid+'\n',ino))
                if call=='linkat':
                    self.assertFalse(os.path.lexists(kept))
                else:
                    self.assertEqual((kept.stat().st_ino,receipt.stat().st_nlink),(ino,2))

if __name__=='__main__': unittest.main(verbosity=2)
