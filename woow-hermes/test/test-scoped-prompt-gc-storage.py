#!/usr/bin/env python3
"""Candidate-image regressions on v0.23.6's real schema and write transactions.

Use only synthetic temporary data; --unpatched is a negative control on the
pristine upstream image. No model, network, plugin or account is needed.
"""
import hashlib
from contextlib import closing
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, os.environ.get("HERMES_SRC", "/opt/hermes"))
UNPATCHED = "--unpatched" in sys.argv
if UNPATCHED:
    sys.argv.remove("--unpatched")


class StorageDeletion(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        os.environ["HERMES_HOME"] = str(self.root)
        os.environ["PYTEST_CURRENT_TEST"] = "woow-scoped-gc::synthetic"
        from persistence.sqlite._holder import StoreHolder
        from persistence.sqlite.conversation._store import sessions
        self.sessions = sessions
        self.db = StoreHolder(self.root / "state.db")
        self.addCleanup(self.db.close)
        self.orphan = self.prompt("unrelated-orphan")
        self.add("control", "referenced-control")

    def write(self, sql, params=()):
        return self.db._execute_write(lambda conn: conn.execute(sql, params).rowcount)

    def prompt(self, text):
        digest = hashlib.sha256(text.encode()).hexdigest()
        self.write("INSERT OR IGNORE INTO system_prompts(hash,prompt) VALUES(?,?)", (digest, text))
        return digest

    def add(self, sid, prompt=None, **kwargs):
        self.sessions.create_session(self.db, session_id=sid, source="cli", system_prompt=prompt, **kwargs)
        # Native construction does its own global prompt housekeeping. Seed
        # this deletion-only control AFTER that unrelated setup operation.
        self.assertEqual(self.prompt("unrelated-orphan"), self.orphan)
        return hashlib.sha256(prompt.encode()).hexdigest() if prompt else None

    def rows(self, table):
        with closing(sqlite3.connect(self.db.db_path)) as conn:
            return conn.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()

    def hashes(self):
        return {row[0] for row in self.rows("system_prompts")}

    def delete(self, sid, batch=False, **kwargs):
        self.assertIn(self.orphan, self.hashes(), "orphan must exist immediately before deletion")
        fn = self.sessions.delete_sessions if batch else self.sessions.delete_session
        return fn(self.db, [sid] if batch else sid, media_root=str(self.root / "media"), **kwargs)

    def test_owned_prompt_and_exact_return_values(self):
        for batch in (False, True):
            sid = "batch" if batch else "single"
            owned = self.add(sid, sid)
            result = self.delete(sid, batch)
            self.assertEqual(result, (1, (sid,)) if batch else (sid,))
            self.assertNotIn(owned, self.hashes())
            self.assertIn(self.orphan, self.hashes())
            self.assertIsNotNone(self.sessions.get_session(self.db, "control"))

    def test_shared_prompts_and_cross_column_tool_references(self):
        shared = self.add("owned", "shared")
        self.add("survivor")
        self.write("UPDATE sessions SET tool_names=? WHERE id='survivor'", (shared,))
        self.delete("owned")
        self.assertIn(shared, self.hashes())
        self.delete("survivor", batch=True)
        self.assertNotIn(shared, self.hashes())
        self.assertIn(self.orphan, self.hashes())

    def test_delegate_cascade_preserves_branches(self):
        self.add("parent", "parent")
        delegate = self.add("delegate", "delegate", parent_session_id="parent", model_config={"_delegate_from": "parent"})
        self.add("branch", "branch", parent_session_id="delegate", model_config={"_branched_from": "delegate"})
        removed = self.delete("parent")
        self.assertEqual(set(removed), {"parent", "delegate"})
        self.assertNotIn(delegate, self.hashes())
        self.assertIsNone(self.sessions.get_session(self.db, "branch")["parent_session_id"])
        self.assertIn(self.orphan, self.hashes())

    def test_compression_lineage_and_shared_prompt_survive(self):
        self.add("root", "root")
        self.add("tip", "tip", parent_session_id="root")
        self.write("UPDATE sessions SET end_reason='compression' WHERE id='root'")
        self.add("external", "root")
        removed = self.delete("tip", include_compression_chain=True)
        self.assertEqual(set(removed), {"root", "tip"})
        self.assertIn(hashlib.sha256(b"root").hexdigest(), self.hashes())
        self.assertIn(self.orphan, self.hashes())

    def test_guarded_single_refuses_and_bulk_skips_before_gc(self):
        self.add("guarded", "guarded")
        self.add("allowed", "allowed")
        skipped = []
        with patch.object(self.sessions, "_guarded_ids", side_effect=lambda holder, conn, ids: set(ids) & {"guarded"}):
            with self.assertRaises(self.sessions.SessionActiveWriteGuardError):
                self.delete("guarded", exclude_active_write_guards=True)
            count, removed = self.sessions.delete_sessions(
                self.db, ["guarded", "allowed"], exclude_active_write_guards=True,
                skipped_ids=skipped, media_root=str(self.root / "media"))
        self.assertEqual((count, removed, skipped), (1, ("allowed",), ["guarded"]))
        self.assertIsNotNone(self.sessions.get_session(self.db, "guarded"))
        self.assertIn(hashlib.sha256(b"guarded").hexdigest(), self.hashes())
        self.assertIn(self.orphan, self.hashes())

    def test_absent_and_empty_deletes_are_noops(self):
        before = self.rows("system_prompts")
        self.assertEqual(self.delete("missing"), ())
        self.assertEqual(self.sessions.delete_sessions(self.db, [], media_root=str(self.root)), (0, ()))
        self.assertEqual(self.rows("system_prompts"), before)

    def test_expected_target_fence_preserves_data(self):
        self.add("owned", "owned")
        before = self.rows("sessions")
        self.assertEqual(self.delete("owned", expected_delete_ids=["different"]), ())
        self.assertEqual(self.rows("sessions"), before)

    def test_gc_failure_rolls_back_retirement_and_deletion(self):
        for batch in (False, True):
            sid = "batch-rollback" if batch else "single-rollback"
            self.add(sid, sid)
            self.write("CREATE TRIGGER fail_gc BEFORE DELETE ON system_prompts BEGIN SELECT RAISE(ABORT,'synthetic failure'); END")
            before = {t: self.rows(t) for t in ("sessions", "messages", "system_prompts")}
            with self.assertRaises(sqlite3.IntegrityError):
                self.delete(sid, batch)
            self.assertEqual({t: self.rows(t) for t in before}, before)
            self.write("DROP TRIGGER fail_gc")

    def test_capturing_and_reclaiming_prompts_share_write_transaction(self):
        self.add("owned", "owned")
        statements = []
        self.db._conn.set_trace_callback(statements.append)
        self.delete("owned")
        self.db._conn.set_trace_callback(None)
        begin = next(i for i, s in enumerate(statements) if s.startswith("BEGIN"))
        capture = next(i for i, s in enumerate(statements) if s.startswith("SELECT system_prompt_hash, tool_names"))
        reclaim = next(i for i, s in enumerate(statements) if s.startswith("DELETE FROM system_prompts"))
        commit = next(i for i, s in enumerate(statements) if s == "COMMIT")
        self.assertLess(begin, capture)
        self.assertLess(capture, reclaim)
        self.assertLess(reclaim, commit)


if __name__ == "__main__":
    spec = importlib.util.spec_from_file_location("patcher", Path(__file__).resolve().parents[1] / "patches/scoped-prompt-gc.py")
    patcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(patcher)
    source = Path(os.environ.get("HERMES_SRC", "/opt/hermes")) / patcher.STORAGE_SOURCE
    assert hashlib.sha256(source.read_bytes()).hexdigest() == patcher.SPECS[patcher.STORAGE_SOURCE][0 if UNPATCHED else 1]
    unittest.main(verbosity=2)
