"""state_checkpoint.py (0.1.21 stop hook): synthetic databases only, no Hermes, no network.

Runs on the CI runner (Python 3.13, as a normal user) and, in the candidate job, inside the built
image as root (`--user 0`, the image's Python and SQLite), where the script drops to the hermes
account for its SQLite work and where the installed cont-finish hook itself is run once.

Run: python3 test/test-state-checkpoint.py
"""
import fcntl
import hashlib
import json
import os
import pathlib
import pwd
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import unittest

ADDON = pathlib.Path(__file__).resolve().parent.parent
SOURCE = ADDON / "rootfs/opt/woow/state_checkpoint.py"
INSTALLED = pathlib.Path("/opt/woow/state_checkpoint.py")
SCRIPT = str(INSTALLED if os.environ.get("WOOW_TEST_INSTALLED") else SOURCE)
HOOK = ADDON / "rootfs/etc/cont-finish.d/99-woow-state-checkpoint"
MARK_HOOK = ADDON / "rootfs/etc/cont-init.d/04-woow-state-checkpoint-mark"
ROOT = os.geteuid() == 0
CAN_QUIET = hasattr(sqlite3, "SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE") and hasattr(sqlite3.Connection, "setconfig")
HERMES = pwd.getpwnam("hermes") if ROOT else None
AS_HERMES = {"user": HERMES.pw_uid, "group": HERMES.pw_gid, "extra_groups": []} if ROOT else {}

WRITER = r'''
import sqlite3, sys, os, time
db, mode, tag = sys.argv[1], sys.argv[2], sys.argv[3]
c = sqlite3.connect(db, isolation_level=None)
c.execute("PRAGMA journal_mode=WAL"); c.execute("PRAGMA synchronous=OFF"); c.execute("PRAGMA wal_autocheckpoint=0")
c.execute("CREATE TABLE IF NOT EXISTS m(id INTEGER PRIMARY KEY, t TEXT)")
c.execute("BEGIN"); [c.execute("INSERT INTO m(t) VALUES (?)", (tag*400,)) for _ in range(500)]; c.execute("COMMIT")
c.execute("PRAGMA wal_checkpoint(PASSIVE)")
for i in range(50):
    c.execute("INSERT INTO m(t) VALUES (?)", ((tag + str(i)) * 40,))
if mode == "osexit": os._exit(0)
if mode == "hold": print("ready", flush=True); time.sleep(120)
'''


def sha(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def immutable_rows(db):
    """What the PaaS reader sees: the main file only, never the WAL."""
    c = sqlite3.connect(f"file:{db}?mode=ro&immutable=1", uri=True)
    try:
        return c.execute("SELECT count(*) FROM m").fetchone()[0]
    finally:
        c.close()


def immutable_integrity(db):
    c = sqlite3.connect(f"file:{db}?mode=ro&immutable=1", uri=True)
    try:
        return c.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        c.close()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="woow-ckpt-", dir=os.environ.get("TEST_TMP"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.data = os.path.join(self.tmp, "data")
        os.mkdir(self.data, 0o700)
        if ROOT:
            os.chmod(self.tmp, 0o755)
            os.chown(self.data, HERMES.pw_uid, HERMES.pw_gid)
        self.db = os.path.join(self.data, "state.db")
        self.rescue = os.path.join(self.data, ".woow-wal-rescue")
        self.logs = os.path.join(self.data, "logs")
        self.mark = os.path.join(self.tmp, "run", "errors-log.json")
        self.proc = os.path.join(self.tmp, "proc")  # empty by default: nobody holds anything
        os.mkdir(self.proc)
        self.writer = os.path.join(self.tmp, "w.py")
        pathlib.Path(self.writer).write_text(WRITER)

    def write(self, mode="osexit", tag="x"):
        r = subprocess.run([sys.executable, "-I", self.writer, self.db, mode, tag],
                           capture_output=True, text=True, timeout=60, **AS_HERMES)
        self.assertEqual(r.returncode, 0, r.stderr)

    def run_hook(self, *extra, proc=None):
        cmd = [sys.executable, "-I", SCRIPT, "run", "--db", self.db, "--rescue-dir", self.rescue,
               "--logs-dir", self.logs, "--mark-file", self.mark, "--proc-root", proc or self.proc, *extra]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=60)

    def mark_now(self):
        r = subprocess.run([sys.executable, "-I", SCRIPT, "mark", "--logs-dir", self.logs,
                            "--mark-file", self.mark], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def log_line(self, text):
        os.makedirs(self.logs, exist_ok=True)
        with open(os.path.join(self.logs, "errors.log"), "a") as stream:
            stream.write(f"2026-12-27 10:00:00,000 WARNING persistence.sqlite: {text}\n")

    def snapshot(self):
        return {name: sha(os.path.join(self.data, name))
                for name in ("state.db", "state.db-wal") if os.path.exists(os.path.join(self.data, name))}

    def assert_untouched(self, before, r):
        self.assertEqual(self.snapshot(), before, r.stdout + r.stderr)

    def assert_no_copy(self):
        self.assertFalse(os.path.exists(os.path.join(self.rescue, "routine", "latest")))
        self.assertFalse(os.path.exists(os.path.join(self.rescue, "held")))


@unittest.skipUnless(CAN_QUIET, "needs Python 3.12+ (Connection.setconfig)")
class WriteBack(Base):
    def test_unclosed_writer_is_written_back_and_the_copy_is_complete(self):
        self.write()
        wal_before = os.path.getsize(self.db + "-wal")
        self.assertGreater(wal_before, 0)
        self.assertLess(immutable_rows(self.db), 550)  # what the reader got before 0.1.21
        before = self.snapshot()
        start = time.monotonic()
        r = self.run_hook()
        elapsed = time.monotonic() - start
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"done: WAL {wal_before} bytes -> removed by SQLite", r.stdout)
        self.assertLess(elapsed, 3.5)
        self.assertFalse(os.path.exists(self.db + "-wal"))
        self.assertFalse(os.path.exists(self.db + "-shm"))
        self.assertEqual(immutable_rows(self.db), 550)
        self.assertEqual(immutable_integrity(self.db), "ok")
        # The copy is what was on disk before the checkpoint, byte for byte ...
        latest = os.path.join(self.rescue, "routine", "latest")
        manifest = json.loads(pathlib.Path(latest, "MANIFEST.json").read_text())
        self.assertEqual(sha(os.path.join(latest, "state.db")), before["state.db"])
        self.assertEqual(sha(os.path.join(latest, "state.db-wal")), before["state.db-wal"])
        self.assertEqual(manifest["files"]["state.db-wal"]["size"], wal_before)
        self.assertEqual(manifest["files"]["state.db"]["sha256"], before["state.db"])
        # ... read-only, private, and complete: replayed elsewhere it holds every row.
        for name in os.listdir(latest):
            self.assertEqual(os.stat(os.path.join(latest, name)).st_mode & 0o777, 0o400, name)
        self.assertEqual(os.stat(self.rescue).st_mode & 0o777, 0o700)
        replay = os.path.join(self.tmp, "replay")
        os.mkdir(replay)
        for name in ("state.db", "state.db-wal"):
            shutil.copyfile(os.path.join(latest, name), os.path.join(replay, name))
        c = sqlite3.connect(os.path.join(replay, "state.db"))
        self.assertEqual(c.execute("SELECT count(*) FROM m").fetchone()[0], 550)
        c.close()

    def test_only_the_last_copy_is_kept(self):
        self.write(tag="a")
        self.assertEqual(self.run_hook().returncode, 0)
        self.write(tag="b")
        second = self.snapshot()
        r = self.run_hook()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(os.listdir(os.path.join(self.rescue, "routine")), ["latest"])
        self.assertEqual(sha(os.path.join(self.rescue, "routine", "latest", "state.db-wal")), second["state.db-wal"])
        self.assertEqual(immutable_rows(self.db), 1100)

    def test_leftovers_of_a_cut_run_are_cleaned(self):
        os.makedirs(os.path.join(self.rescue, "routine", ".staging-123"), mode=0o700)
        os.chmod(self.rescue, 0o700)
        pathlib.Path(self.rescue, "routine", ".staging-123", "state.db").write_bytes(b"partial")
        if ROOT:
            for path in (self.rescue, os.path.join(self.rescue, "routine"),
                         os.path.join(self.rescue, "routine", ".staging-123"),
                         os.path.join(self.rescue, "routine", ".staging-123", "state.db")):
                os.chown(path, HERMES.pw_uid, HERMES.pw_gid)
        self.write()
        r = self.run_hook()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(os.listdir(os.path.join(self.rescue, "routine")), ["latest"])

    def test_no_time_left_keeps_the_copy_and_leaves_the_files(self):
        self.write()
        before = self.snapshot()
        r = self.run_hook("--deadline", "0")
        self.assertEqual(r.returncode, 3, r.stdout)
        self.assertIn("no time left", r.stdout)
        self.assert_untouched(before, r)
        self.assertTrue(os.path.isdir(os.path.join(self.rescue, "routine", "latest")))

    def test_the_quarantine_lock_file_is_never_created(self):
        self.write()
        self.assertEqual(self.run_hook().returncode, 0)
        self.assertFalse(os.path.exists(self.db + ".quarantine.lock"))


@unittest.skipUnless(CAN_QUIET, "needs Python 3.12+ (Connection.setconfig)")
class SoleOpener(Base):
    def fake_holder(self, pid, target):
        fd_dir = os.path.join(self.proc, str(pid), "fd")
        os.makedirs(fd_dir)
        os.symlink(target, os.path.join(fd_dir, "7"))

    def test_a_live_holder_seen_in_proc_skips_and_leaves_the_files(self):
        p = subprocess.Popen([sys.executable, "-I", self.writer, self.db, "hold", "x"],
                             stdout=subprocess.PIPE, text=True, **AS_HERMES)
        self.addCleanup(lambda: (p.kill(), p.wait()))
        self.assertEqual(p.stdout.readline().strip(), "ready")
        before = self.snapshot()
        r = self.run_hook(proc="/proc")
        self.assertEqual(r.returncode, 3, r.stdout)
        # On a shared host some other process may be the first reason; either way nothing is touched.
        self.assertTrue(f"still open by pid [{p.pid}]" in r.stdout or "cannot inspect" in r.stdout, r.stdout)
        if ROOT:  # in the image container the scan sees every process: it must name the holder
            self.assertIn(str(p.pid), r.stdout)
        self.assert_untouched(before, r)
        self.assert_no_copy()

    def test_each_family_file_counts_as_held(self):
        self.write()
        self.assertTrue(os.path.exists(self.db + "-shm"))
        for n, name in enumerate(("state.db", "state.db-wal", "state.db-shm")):
            with self.subTest(name=name):
                shutil.rmtree(self.proc)
                os.mkdir(self.proc)
                self.fake_holder(4242 + n, os.path.join(self.data, name))
                before = self.snapshot()
                r = self.run_hook()
                self.assertEqual(r.returncode, 3, r.stdout)
                self.assertIn(f"still open by pid [{4242 + n}]", r.stdout)
                self.assert_untouched(before, r)
                self.assert_no_copy()

    def test_other_open_files_do_not_count(self):
        self.write()
        self.fake_holder(4242, os.path.join(self.tmp, "w.py"))
        r = self.run_hook()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def deleted_stand_in(self, name):
        """What /proc/<pid>/fd shows for a descriptor of a deleted file: "<path> (deleted)", and stat
        on the link reaches the old inode. A real file of exactly that name, next to state.db (same
        device, an inode that is not one of the current three), behaves the same in a fake proc."""
        stand_in = os.path.join(self.data, name + " (deleted)")
        pathlib.Path(stand_in).write_bytes(b"old inode")
        return stand_in

    def test_a_deleted_family_file_counts_as_held(self):
        # A process that still holds a replaced state.db or a removed -wal/-shm generation.
        self.write()
        for n, name in enumerate(("state.db", "state.db-wal", "state.db-shm")):
            with self.subTest(name=name):
                shutil.rmtree(self.proc)
                os.mkdir(self.proc)
                stand_in = self.deleted_stand_in(name)
                self.addCleanup(lambda path=stand_in: os.path.exists(path) and os.unlink(path))
                self.fake_holder(5252 + n, stand_in)
                before = self.snapshot()
                r = self.run_hook()
                self.assertEqual(r.returncode, 3, r.stdout)
                self.assertIn(f"still open by pid [{5252 + n}]", r.stdout)
                self.assert_untouched(before, r)
                self.assert_no_copy()
                os.unlink(stand_in)

    def test_a_deleted_shm_counts_when_no_shm_exists_now(self):
        # Up to the first 0.1.21 candidate only existing sidecars were watched, so a holder of a
        # deleted -shm was missed whenever no new -shm had been created yet.
        self.write()
        os.unlink(self.db + "-shm")
        self.fake_holder(5353, self.deleted_stand_in("state.db-shm"))
        before = self.snapshot()
        r = self.run_hook()
        self.assertEqual(r.returncode, 3, r.stdout)
        self.assertIn("still open by pid [5353]", r.stdout)
        self.assert_untouched(before, r)
        self.assert_no_copy()

    def test_a_deleted_file_of_another_name_does_not_count(self):
        self.write()
        for n, name in enumerate(("other.db-shm", "state.db-shm.bak", "state.db-journal")):
            self.fake_holder(5454 + n, self.deleted_stand_in(name))
        r = self.run_hook()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_real_holder_of_a_deleted_shm_skips(self):
        # The kernel's own "(deleted)" link, not a stand-in: a process keeps -shm open, the file is
        # removed, no new -shm exists.
        self.write()
        holder = ("import sys, time\nf = open(sys.argv[1], 'rb')\nprint('ready', flush=True)\n"
                  "time.sleep(120)\n")
        p = subprocess.Popen([sys.executable, "-I", "-c", holder, self.db + "-shm"],
                             stdout=subprocess.PIPE, text=True, **AS_HERMES)
        self.addCleanup(lambda: (p.kill(), p.wait()))
        self.assertEqual(p.stdout.readline().strip(), "ready")
        os.unlink(self.db + "-shm")
        # Read the holder's descriptors as its own account: root in the image has no
        # CAP_SYS_PTRACE and may not read them (the reason the hook scans twice).
        links = subprocess.run(
            [sys.executable, "-I", "-c", "import os, sys\nd = sys.argv[1]\n"
             "print('\\n'.join(os.readlink(os.path.join(d, f)) for f in os.listdir(d)))",
             f"/proc/{p.pid}/fd"], capture_output=True, text=True, timeout=30, **AS_HERMES)
        self.assertEqual(links.returncode, 0, links.stderr)
        self.assertIn(os.path.realpath(self.db) + "-shm (deleted)", links.stdout.splitlines())
        before = self.snapshot()
        r = self.run_hook(proc="/proc")
        self.assertEqual(r.returncode, 3, r.stdout)
        # As in the live-holder test: on a shared host another process may be the first reason.
        self.assertTrue(f"still open by pid [{p.pid}]" in r.stdout or "cannot inspect" in r.stdout, r.stdout)
        if ROOT:  # in the image the hermes pass sees the holder; nothing else holds the files
            self.assertIn(f"still open by pid [{p.pid}]", r.stdout)
        self.assert_untouched(before, r)
        self.assert_no_copy()

    @unittest.skipIf(ROOT, "root reads any folder; the image's real unreadable case is the hermes processes")
    def test_a_process_whose_files_cannot_be_read_skips(self):
        self.write()
        fd_dir = os.path.join(self.proc, "777", "fd")
        os.makedirs(fd_dir)
        os.chmod(fd_dir, 0)
        self.addCleanup(os.chmod, fd_dir, 0o700)
        before = self.snapshot()
        r = self.run_hook()
        self.assertEqual(r.returncode, 3, r.stdout)
        self.assertIn("cannot inspect the open files of pid [777]", r.stdout)
        self.assert_untouched(before, r)
        self.assert_no_copy()

    def test_hermes_quarantine_lock_held_skips(self):
        self.write()
        lock = os.path.join(self.data, "state.db.quarantine.lock")
        fd = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
        if ROOT:
            os.fchown(fd, HERMES.pw_uid, HERMES.pw_gid)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        before = self.snapshot()
        r = self.run_hook()
        self.assertEqual(r.returncode, 3, r.stdout)
        self.assertIn("quarantine lock is held", r.stdout)
        self.assert_untouched(before, r)
        fcntl.flock(fd, fcntl.LOCK_UN)
        self.assertEqual(self.run_hook().returncode, 0)


@unittest.skipUnless(CAN_QUIET, "needs Python 3.12+ (Connection.setconfig)")
class Quarantine(Base):
    def assert_held(self, before, r, reason):
        self.assertEqual(r.returncode, 3, r.stdout)
        self.assert_untouched(before, r)
        held = os.path.join(self.rescue, "held")
        self.assertEqual(sha(os.path.join(held, "state.db")), before["state.db"])
        self.assertEqual(sha(os.path.join(held, "state.db-wal")), before["state.db-wal"])
        self.assertIn(reason, pathlib.Path(held, "REASON.txt").read_text())
        self.assertFalse(os.path.exists(os.path.join(self.rescue, "routine", "latest")))
        # A held copy is never replaced, and while it is there nothing is checkpointed.
        again = self.run_hook()
        self.assertEqual(again.returncode, 3, again.stdout)
        self.assertIn("a held copy is waiting", again.stdout)
        self.assert_untouched(before, again)

    def test_a_quarantine_warning_of_this_run_holds_a_copy(self):
        self.write()
        self.mark_now()
        self.log_line("Skipping the close-time WAL checkpoint for /opt/data/state.db: this handle observed "
                      "a replaced state.db file. Take a snapshot ...")
        before = self.snapshot()
        r = self.run_hook()
        self.assertIn("Skipping the close-time WAL checkpoint", r.stdout)
        self.assert_held(before, r, "Skipping the close-time WAL checkpoint")

    def test_every_signal_is_recognised(self):
        source = SOURCE.read_text()
        signals = re.search(r"SIGNALS = \((.*?)\n\)", source, re.S).group(1)
        keys = re.findall(r'"([^"]+)"', signals)
        self.assertEqual(len(keys), 6)
        for key in keys:
            with self.subTest(key=key):
                shutil.rmtree(self.data)
                os.mkdir(self.data, 0o700)
                if ROOT:
                    os.chown(self.data, HERMES.pw_uid, HERMES.pw_gid)
                self.write()
                self.mark_now()
                self.log_line(f"... {key} ...")
                before = self.snapshot()
                r = self.run_hook()
                self.assertEqual(r.returncode, 3, r.stdout)
                self.assert_untouched(before, r)

    def test_a_warning_from_before_this_start_is_not_counted(self):
        self.log_line("FATAL: state.db was replaced underneath the gateway; refusing further writes")
        self.mark_now()
        self.log_line("an unrelated warning")
        self.write()
        r = self.run_hook()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_without_a_mark_the_whole_log_counts(self):
        self.log_line("FATAL: session storage stopped writing because another Hermes process ...")
        self.write()
        before = self.snapshot()
        self.assert_held(before, self.run_hook(), "FATAL: session storage")

    def test_a_log_rotated_during_this_run_is_read(self):
        self.log_line("old line")
        self.mark_now()
        os.rename(os.path.join(self.logs, "errors.log"), os.path.join(self.logs, "errors.log.1"))
        self.log_line("Retaining the quarantined connection for /opt/data/state.db unclosed")
        self.write()
        before = self.snapshot()
        self.assert_held(before, self.run_hook(), "Retaining the quarantined connection")

    def test_wal_of_a_replaced_database_fails_quick_check_and_is_held(self):
        # #105670 in miniature: the WAL of one database next to a different main file. SQLite would
        # apply its frames under page numbers that mean something else here.
        self.write()
        other = os.path.join(self.data, "other.db")
        script = ("import sqlite3,sys\nb=sqlite3.connect(sys.argv[1],isolation_level=None)\n"
                  "b.execute('PRAGMA journal_mode=WAL')\n"
                  "b.execute('CREATE TABLE other(k INTEGER PRIMARY KEY, v BLOB)')\n"
                  "b.execute('BEGIN');[b.execute('INSERT INTO other(v) VALUES (randomblob(300))') for _ in range(900)]\n"
                  "b.execute('COMMIT')\nb.execute('CREATE TABLE m(id INTEGER PRIMARY KEY, t TEXT)')\n"
                  "b.execute('PRAGMA wal_checkpoint(TRUNCATE)')\nb.close()\n")
        subprocess.run([sys.executable, "-I", "-c", script, other], check=True, timeout=60, **AS_HERMES)
        self.assertFalse(os.path.exists(other + "-wal"))
        os.replace(other, self.db)
        before = self.snapshot()
        r = self.run_hook()
        self.assertIn("quick_check of state.db with its WAL failed", r.stdout)
        self.assert_held(before, r, "quick_check")


@unittest.skipUnless(CAN_QUIET, "needs Python 3.12+ (Connection.setconfig)")
class Refusals(Base):
    def test_nothing_to_do(self):
        self.assertEqual(self.run_hook().returncode, 0)  # no state.db
        c = sqlite3.connect(self.db)
        c.execute("CREATE TABLE m(id)")
        c.commit()
        c.close()
        if ROOT:
            os.chown(self.db, HERMES.pw_uid, HERMES.pw_gid)
        self.assertEqual(self.run_hook().returncode, 0)  # rollback journal, no WAL
        self.assert_no_copy()

    def test_symlinked_wal_is_refused(self):
        self.write()
        os.rename(self.db + "-wal", self.db + "-wal.real")
        os.symlink(self.db + "-wal.real", self.db + "-wal")
        r = self.run_hook()
        self.assertEqual(r.returncode, 3, r.stdout)
        self.assertTrue(os.path.islink(self.db + "-wal"))
        self.assert_no_copy()

    def test_hardlinked_db_is_refused(self):
        self.write()
        os.link(self.db, os.path.join(self.data, "elsewhere.db"))
        before = self.snapshot()
        r = self.run_hook()
        self.assertEqual(r.returncode, 3, r.stdout)
        self.assert_untouched(before, r)

    def test_big_wal_is_left_alone(self):
        self.write()
        before = self.snapshot()
        r = self.run_hook("--max-wal", "1024")
        self.assertEqual(r.returncode, 3, r.stdout)
        self.assertIn("is over 1024", r.stdout)
        self.assert_untouched(before, r)
        self.assert_no_copy()

    def test_database_too_big_for_a_copy_is_left_alone(self):
        self.write()
        before = self.snapshot()
        r = self.run_hook("--rescue-max", "4096")
        self.assertEqual(r.returncode, 3, r.stdout)
        self.assertIn("for a copy", r.stdout)
        self.assert_untouched(before, r)
        self.assert_no_copy()

    def test_mark_records_where_the_log_ends(self):
        self.log_line("one")
        self.mark_now()
        m = json.loads(pathlib.Path(self.mark).read_text())
        self.assertEqual(m["size"], os.path.getsize(os.path.join(self.logs, "errors.log")))
        os.remove(os.path.join(self.logs, "errors.log"))
        self.mark_now()
        self.assertEqual(json.loads(pathlib.Path(self.mark).read_text()), {"missing": True})


@unittest.skipIf(CAN_QUIET, "this Python can switch off the close-time checkpoint")
class OldPython(Base):
    def test_without_setconfig_nothing_is_opened(self):
        # Without SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE a refusal could not leave the files as found.
        self.write()
        before = self.snapshot()
        r = self.run_hook()
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("cannot switch off SQLite's close-time checkpoint", r.stdout)
        self.assert_untouched(before, r)


class HookFiles(unittest.TestCase):
    """The shell wrappers and the Dockerfile settings the hook relies on."""

    def test_stop_hook(self):
        text = HOOK.read_text()
        code = [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#")]
        self.assertTrue(text.startswith("#!/command/with-contenv sh\n"))
        body = "\n".join(code)
        # The scan runs as root: the Python is not started through s6-setuidgid (it drops to hermes
        # itself, for the files and SQLite); only the one-line log record is written as hermes.
        self.assertIn("\nout=$(timeout -k 0.5 3.5 /opt/hermes/.venv/bin/python3 -I /opt/woow/state_checkpoint.py run)\n", body)
        self.assertEqual(body.count("s6-setuidgid"), 1)
        self.assertIn("/command/s6-setuidgid hermes sh -c", body)
        self.assertEqual(code[-1], "exit 0")
        self.assertNotIn("rm ", body)
        self.assertNotIn("set -e", body)
        self.assertIn("S6_KILL_FINISH_MAXTIME", text)

    def test_stop_hook_writes_one_line_per_stop(self):
        """The wrapper itself, on this runner: real /opt paths swapped for a temp dir, the Python for a stub."""
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="woow-hook-", dir=os.environ.get("TEST_TMP")))
        self.addCleanup(shutil.rmtree, tmp, True)
        data, bindir = tmp / "data", tmp / "bin"
        data.mkdir(); bindir.mkdir()
        (bindir / "s6-setuidgid").write_text('#!/bin/sh\nshift\nexec "$@"\n')
        (bindir / "python3").write_text('#!/bin/sh\n[ -n "$STUB_LINE" ] && echo "$STUB_LINE"\nexit "${STUB_RC:-0}"\n')
        for f in bindir.iterdir():
            f.chmod(0o755)
        hook = tmp / "hook"
        hook.write_text(HOOK.read_text().replace("/command/s6-setuidgid", str(bindir / "s6-setuidgid"))
                        .replace("/opt/hermes/.venv/bin/python3", str(bindir / "python3"))
                        .replace("/opt/data", str(data)))
        log = data / "logs" / "woow-state-checkpoint.log"

        def stop(**env):
            return subprocess.run(["sh", str(hook)], capture_output=True, text=True, timeout=30,
                                  env={"PATH": "/usr/bin:/bin", "WOOW_IMAGE_VERSION": "0.1.22", **env})

        r = stop()  # no WAL: the Python is not run, the line says so
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "")
        (data / "state.db-wal").write_bytes(b"x" * 10)
        r = stop(STUB_LINE="[woow-state-checkpoint] done: WAL 10 bytes -> removed by SQLite; copy in x; 0.20 s")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("[woow-state-checkpoint] done: WAL 10 bytes", r.stdout)  # still on the container output
        r = stop(STUB_LINE="[woow-state-checkpoint] skipped: still open by pid [7]", STUB_RC="3")
        self.assertEqual(r.returncode, 0)
        self.assertIn("not written back (exit 3)", r.stderr)
        r = stop(STUB_RC="124")  # cut by timeout, nothing printed: still a line, and the stop goes on
        self.assertEqual(r.returncode, 0)
        lines = log.read_text().splitlines()
        self.assertEqual(len(lines), 4, lines)
        pattern = r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ 0\.1\.22 exit "
        for line in lines:
            self.assertRegex(line, pattern)
        self.assertTrue(lines[0].endswith("exit 0: no WAL with content, nothing to write back"), lines[0])
        self.assertTrue(lines[1].endswith("exit 0: done: WAL 10 bytes -> removed by SQLite; copy in x; 0.20 s"), lines[1])
        self.assertTrue(lines[2].endswith("exit 3: skipped: still open by pid [7]"), lines[2])
        self.assertTrue(lines[3].endswith("exit 124: nothing to write back"), lines[3])
        self.assertEqual(stat.S_IMODE(log.stat().st_mode), 0o600)
        # Rotation past 256 KiB keeps one older file.
        log.write_text("y" * 262144)
        stop()
        self.assertEqual(len(log.read_text().splitlines()), 1)
        self.assertEqual(os.path.getsize(str(log) + ".1"), 262144)
        # A logs dir that cannot be written does not fail the stop.
        shutil.rmtree(data / "logs")
        (data / "logs").write_text("not a directory")
        r = stop()
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_mark_hook_never_fails_the_start(self):
        code = [l for l in MARK_HOOK.read_text().splitlines() if l.strip() and not l.lstrip().startswith("#")]
        self.assertEqual(code[-1], "exit 0")
        self.assertIn("state_checkpoint.py mark", " ".join(code))

    def test_dockerfile(self):
        dockerfile = (ADDON / "Dockerfile").read_text()
        self.assertIn("S6_KILL_FINISH_MAXTIME=5000", dockerfile)
        self.assertRegex(dockerfile, r"command -v [^\n;]*\btimeout\b")
        for path in ("/etc/cont-finish.d/99-woow-state-checkpoint", "/etc/cont-init.d/04-woow-state-checkpoint-mark"):
            self.assertIn(path, dockerfile)
        # 3.5 s + 0.5 s KILL fits inside the 5 s s6-maximumtime, which fits the 60 s stop budget.
        config = (ADDON / "config.yaml").read_text()
        self.assertIn("timeout: 60", config)

    def test_script_never_unlinks_a_live_sidecar(self):
        source = SOURCE.read_text()
        code = "\n".join(l for l in source.split('"""', 2)[2].splitlines() if not l.strip().startswith("#"))
        for call in ("os.remove(", "os.unlink(", ".unlink(", "VACUUM", "wal_checkpoint(RESTART", "journal_mode=DELETE"):
            self.assertNotIn(call, code)
        self.assertEqual(code.count("wal_checkpoint(TRUNCATE)"), 1)  # one call, after every check
        self.assertIn("SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE", source)


@unittest.skipUnless(ROOT and pathlib.Path("/etc/cont-finish.d/99-woow-state-checkpoint").exists()
                     and INSTALLED.exists(), "only inside the built image, as root")
class InstalledHook(unittest.TestCase):
    """The real hook file with its real paths, in a throwaway container of the candidate image."""

    def test_installed_hook_writes_back_as_hermes(self):
        db = "/opt/data/state.db"
        self.assertFalse(os.path.exists(db), "run this only in a disposable container")
        self.assertEqual(pathlib.Path("/opt/woow/state_checkpoint.py").read_bytes(), SOURCE.read_bytes())
        self.assertTrue(shutil.which("timeout"))
        writer = "/tmp/woow-ckpt-writer.py"
        pathlib.Path(writer).write_text(WRITER)
        subprocess.run(["/opt/hermes/.venv/bin/python3", "-I", writer, db, "osexit", "x"], check=True,
                       **AS_HERMES, timeout=60)
        self.assertGreater(os.path.getsize(db + "-wal"), 0)
        mark = subprocess.run(["sh", "/etc/cont-init.d/04-woow-state-checkpoint-mark"], capture_output=True,
                              text=True, timeout=30)
        self.assertEqual(mark.returncode, 0, mark.stderr)
        start = time.monotonic()
        r = subprocess.run(["sh", "/etc/cont-finish.d/99-woow-state-checkpoint"], capture_output=True,
                           text=True, timeout=30)
        elapsed = time.monotonic() - start
        print(f"installed hook: {elapsed:.2f} s; {r.stdout.strip()}", flush=True)
        self.assertEqual(r.returncode, 0)
        self.assertIn("done: WAL", r.stdout)
        self.assertLess(elapsed, 4.0)
        # 0.1.22: the one-line record in logs/, written as hermes.
        record = "/opt/data/logs/woow-state-checkpoint.log"
        lines = pathlib.Path(record).read_text().splitlines()
        self.assertEqual(len(lines), 1, lines)
        self.assertRegex(lines[0], r" exit 0: done: WAL \d+ bytes -> removed by SQLite")
        self.assertEqual(os.stat(record).st_uid, HERMES.pw_uid)
        self.assertFalse(os.path.exists(db + "-wal"))
        self.assertEqual(immutable_rows(db), 550)
        latest = "/opt/data/.woow-wal-rescue/routine/latest"
        st = os.stat(latest)
        self.assertEqual((st.st_uid, st.st_gid), (HERMES.pw_uid, HERMES.pw_gid))
        for name in os.listdir(latest):
            self.assertEqual(os.stat(os.path.join(latest, name)).st_uid, HERMES.pw_uid)


if __name__ == "__main__":
    print("python", sys.version.split()[0], "sqlite", sqlite3.sqlite_version, "root" if ROOT else "user",
          "setconfig" if CAN_QUIET else "no-setconfig")
    unittest.main(verbosity=2)
