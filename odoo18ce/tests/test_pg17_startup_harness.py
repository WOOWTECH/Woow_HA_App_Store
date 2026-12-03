"""Host-side state tests only; real PostgreSQL requires the isolated harness."""
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pg17_startup_harness as harness


class StartupStateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def rows(self):
        with sqlite3.connect(self.root / 'startup.sqlite') as db:
            return db.execute('SELECT name,state FROM stages ORDER BY number').fetchall()

    def test_restarts_advance_once_and_complete_is_idempotent(self):
        observed = []
        for stage in harness.STAGES:
            self.assertEqual(harness.run_startup(self.root, observed.append), stage)
        self.assertEqual(observed, list(harness.STAGES))
        self.assertEqual(harness.run_startup(self.root, observed.append), 'complete')
        self.assertEqual(observed, list(harness.STAGES))
        self.assertEqual(self.rows(), [(s, 'done') for s in harness.STAGES])

    def test_failed_operation_is_durable_and_never_retried(self):
        def fail(_stage):
            raise ValueError('operation failed')
        with self.assertRaisesRegex(ValueError, 'operation failed'):
            harness.run_startup(self.root, fail)
        with self.assertRaises(harness.Blocked):
            harness.run_startup(self.root, lambda _: self.fail('retried'))
        self.assertEqual(self.rows(), [('seed', 'failed')])

    def test_lost_reply_after_effect_blocks_next_process(self):
        pid = os.fork()
        if pid == 0:
            harness.run_startup(self.root, lambda _: (self.root / 'effect').touch(), crash_after='seed')
            os._exit(99)
        _, status = os.waitpid(pid, 0)
        self.assertEqual(os.waitstatus_to_exitcode(status), 77)
        self.assertTrue((self.root / 'effect').exists())
        with self.assertRaises(harness.Blocked):
            harness.run_startup(self.root, lambda _: self.fail('replayed'))
        self.assertEqual(self.rows(), [('seed', 'pending')])

    def test_corrupt_sequence_blocks(self):
        ledger = harness.Ledger(self.root)
        ledger.db.execute("INSERT INTO stages VALUES (0,'convert','done')")
        ledger.close()
        with self.assertRaises(harness.Blocked):
            harness.run_startup(self.root, lambda _: self.fail('advanced'))

    def test_competing_processes_serialize_stage_effects(self):
        pids = []
        for _ in range(2):
            pid = os.fork()
            if pid == 0:
                def record(stage):
                    with (self.root / 'effects').open('a') as f:
                        f.write(stage + '\n')
                try:
                    harness.run_startup(self.root, record)
                    os._exit(0)
                except Exception:
                    os._exit(1)
            pids.append(pid)
        for pid in pids:
            self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 0)
        self.assertEqual((self.root / 'effects').read_text().splitlines(), list(harness.STAGES[:2]))
        self.assertEqual(self.rows(), [(s, 'done') for s in harness.STAGES[:2]])


if __name__ == '__main__':
    unittest.main()
