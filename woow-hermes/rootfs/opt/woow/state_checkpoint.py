"""Write a stopped Hermes state.db's WAL back into the main file before a cold backup (add-on 0.1.21).

`run` is called by /etc/cont-finish.d/99-woow-state-checkpoint, as root, on every stop of the add-on:
s6-overlay runs cont-finish.d after every s6-rc service (dashboard, profile gateways, nginx, relay)
is down, and the Supervisor stops the add-on before a cold backup. A WAL left behind by a process
that ended without a clean close (os._exit, SIGKILL) makes the PaaS import refuse the backup,
although SQLite would read every committed frame. `mark` (cont-init.d) remembers where
logs/errors.log ends at start, so `run` reads only the warnings of this run.

Why these rules (Hermes 0.23.6, persistence/sqlite/_holder.py around lines 1280-1385, #45383,
#105670):
- Hermes itself only runs PASSIVE checkpoints; "TRUNCATE belongs only on a sole-opener/quiescent
  connection". Sole opener is proven from /proc/<pid>/fd: once as root (root's processes) and once
  as the hermes account (its processes: root in an add-on container has no CAP_SYS_PTRACE and
  cannot read them). A process neither pass can read, or any process holding state.db, -wal or
  -shm (also a deleted inode of them), means: skip, and say why.
- Hermes' quarantine (structural corruption, a replaced state.db, a deleted WAL generation) is a
  flag in the memory of the process that saw it. That process deliberately skips its checkpoint
  (a checkpoint then writes pages under wrong page numbers, #105670) and asks the operator to
  snapshot state.db, -wal and -shm before restarting and to run `hermes sessions recover`. What
  reaches the disk is its WARNING/ERROR line in logs/errors.log. So this script:
  1. checkpoints nothing when such a line was logged during this run, and keeps a copy of the
     three files in .woow-wal-rescue/held (never replaced or deleted by this script; while it is
     there, later stops do not checkpoint either);
  2. reads the database the way the checkpoint would write it (main file plus WAL) and requires
     PRAGMA quick_check to answer ok; that connection has SQLite's close-time checkpoint switched
     off (SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, as Hermes' own quarantine does), so a refusal leaves
     the files as found; a failure is held like 1.;
  3. copies state.db, -wal and -shm to .woow-wal-rescue/routine/latest before every checkpoint
     (only the last copy is kept), so the checkpoint is never the only copy of what was on disk.
- It never deletes -wal or -shm itself: after TRUNCATE, SQLite removes them on the final close.
  No VACUUM, no repair. Big files are left alone (they may not fit the time budget).

Exit codes: 0 written back or nothing to do, 3 skipped (reason logged), 4 error.
"""
import argparse
import errno
import fcntl
import hashlib
import json
import os
import pwd
import shutil
import sqlite3
import stat
import sys
import time

TAG = "[woow-state-checkpoint]"
DB = "/opt/data/state.db"
RESCUE = "/opt/data/.woow-wal-rescue"
LOGS = "/opt/data/logs"
MARK = "/run/woow-state-checkpoint/errors-log.json"
USER = "hermes"
# journal_size_limit in Hermes is 64 MiB; a larger WAL is unusual and left for the reader.
MAX_WAL = 128 * 1024 * 1024
# state.db + -wal + -shm copied before a checkpoint. Larger databases are not checkpointed here:
# the copy has to fit the 3.5 s the hook gets, and the slot must stay small.
RESCUE_MAX = 128 * 1024 * 1024
SPACE_MARGIN = 256 * 1024 * 1024
# A checkpoint is only started this early; later, a timeout could cut it (crash-safe in SQLite,
# but there is no reason to start one that may not finish).
DEADLINE = 2.0
# What Hermes logs when a handle is quarantined or its WAL generation is lost (errors.py,
# _holder.py, dbfile.py at 0.23.6). Matching is by substring; only the key is printed.
SIGNALS = (
    "Skipping the close-time WAL checkpoint",
    "Retaining the quarantined connection",
    "retired WAL generation",
    "FATAL: state.db",
    "FATAL: session storage",
    "hermes sessions recover",
)


def log(msg):
    print(f"{TAG} {msg}", flush=True)


def family(db):
    return (db, db + "-wal", db + "-shm")


# ---------------------------------------------------------------- open-file scan
def watched(db):
    """(dev, ino) of state.db and the sidecars that exist, the paths of all three, and the device of state.db.

    The paths are always the three fixed names, also for a sidecar that does not exist now: a
    process can still hold a deleted -shm (or -wal) after the file itself is gone, and the kernel
    then shows that descriptor as "<path> (deleted)"."""
    ids, dev = set(), None
    paths = {os.path.realpath(path) for path in family(db)}
    for path in family(db):
        try:
            st = os.stat(path)
        except FileNotFoundError:
            continue
        ids.add((st.st_dev, st.st_ino))
        if path == db:
            dev = st.st_dev
    return ids, paths, dev


def scan(proc, ids, paths, dev, skip):
    """One pass over proc/<pid>/fd with the current credentials: (holders, readable, unreadable) pids."""
    holders, readable, unreadable = set(), set(), set()
    for name in os.listdir(proc):
        if not name.isdigit() or int(name) in skip:
            continue
        pid = int(name)
        fd_dir = os.path.join(proc, name, "fd")
        try:
            fds = os.listdir(fd_dir)
        except OSError as exc:
            if exc.errno not in (errno.ENOENT, errno.ESRCH):
                unreadable.add(pid)
            continue
        ok = True
        for fd in fds:
            link = os.path.join(fd_dir, fd)
            try:
                target = os.readlink(link)
                st = os.stat(link)
            except OSError as exc:
                if exc.errno in (errno.ENOENT, errno.ESRCH):
                    continue  # closed meanwhile
                ok = False
                break
            deleted = target.endswith(" (deleted)") and target[:-len(" (deleted)")] in paths
            if (st.st_dev, st.st_ino) in ids or (deleted and st.st_dev == dev):
                holders.add(pid)
        (readable if ok else unreadable).add(pid)
    return holders, readable, unreadable


def alive(proc, pid):
    return os.path.exists(os.path.join(proc, str(pid)))


# ---------------------------------------------------------------- quarantine signal in errors.log
def mark(args):
    path = os.path.join(args.logs_dir, "errors.log")
    try:
        st = os.stat(path)
        value = {"dev": st.st_dev, "ino": st.st_ino, "size": st.st_size}
    except FileNotFoundError:
        value = {"missing": True}
    os.makedirs(os.path.dirname(args.mark_file), mode=0o700, exist_ok=True)
    tmp = args.mark_file + ".tmp"
    with open(tmp, "w") as stream:
        json.dump(value, stream)
    os.replace(tmp, args.mark_file)
    return 0


def read_from(path, offset):
    try:
        with open(path, "rb") as stream:
            stream.seek(offset)
            return stream.read()
    except FileNotFoundError:
        return b""


def load_mark(mark_file):
    """The mark `mark` wrote at start (root-only folder: read before dropping root), or None."""
    try:
        with open(mark_file) as stream:
            m = json.load(stream)
    except (OSError, ValueError):
        return None
    return m if isinstance(m, dict) else None


def log_text_since_start(logs_dir, m):
    """errors.log written during this run (rotated files included); all of it when the mark is missing."""
    current = os.path.join(logs_dir, "errors.log")
    older = [current + ".1", current + ".2"]
    if m is None:
        return b"".join(read_from(p, 0) for p in [current, *older])
    if m.get("missing"):
        return b"".join(read_from(p, 0) for p in [current, *older])
    chunks = []
    for path in [current, *older]:
        try:
            st = os.stat(path)
        except FileNotFoundError:
            continue
        if (st.st_dev, st.st_ino) == (m.get("dev"), m.get("ino")):
            chunks.append(read_from(path, m.get("size", 0) if st.st_size >= m.get("size", 0) else 0))
            break  # the file this run started in; anything older is from before
        chunks.append(read_from(path, 0))  # started (or rotated) during this run
    return b"".join(chunks)


def quarantine_signal(logs_dir, m):
    text = log_text_since_start(logs_dir, m).decode("utf-8", "replace")
    for key in SIGNALS:
        if key in text:
            return key
    return None


# ---------------------------------------------------------------- rescue copies
class Rescue:
    def __init__(self, root):
        self.root = root
        self.routine = os.path.join(root, "routine")
        self.latest = os.path.join(self.routine, "latest")
        self.held = os.path.join(root, "held")

    def prepare(self):
        for path in (self.root, self.routine):
            try:
                os.mkdir(path, 0o700)
            except FileExistsError:
                pass
            st = os.lstat(path)
            if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid():
                raise OSError(errno.EPERM, "rescue folder is not a plain folder of this account", path)
        # Leftovers of a run that was stopped in the middle: our own partial copies only.
        for name in os.listdir(self.routine):
            if name.startswith((".staging-", ".old-")):
                shutil.rmtree(os.path.join(self.routine, name), ignore_errors=True)

    def stage(self, db, version):
        staging = os.path.join(self.routine, f".staging-{os.getpid()}")
        os.mkdir(staging, 0o700)
        files = {}
        for src in family(db):
            name = os.path.basename(src)
            try:
                fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
            except FileNotFoundError:
                continue  # -shm may be absent
            try:
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode):
                    raise OSError(errno.EINVAL, "not a plain file", src)
                digest = hashlib.sha256()
                out = os.open(os.path.join(staging, name),
                              os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o400)
                try:
                    size = 0
                    while True:
                        block = os.read(fd, 1 << 20)
                        if not block:
                            break
                        digest.update(block)
                        os.write(out, block)
                        size += len(block)
                    os.fsync(out)
                finally:
                    os.close(out)
            finally:
                os.close(fd)
            files[name] = {"size": size, "sha256": digest.hexdigest()}
        manifest = {
            "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "addon_image": version,
            "source": db,
            "files": files,
            "note": "Copied before the add-on's stop-time checkpoint. Copy the folder elsewhere, rename "
                    "nothing, then run `hermes sessions recover --source <copy>/state.db --inspect-only`.",
        }
        path = os.path.join(staging, "MANIFEST.json")
        with open(path, "w") as stream:
            json.dump(manifest, stream, indent=1)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(path, 0o400)
        self._sync(staging)
        return staging, manifest

    def promote(self, staging):
        """staging becomes routine/latest; the previous latest goes."""
        old = None
        if os.path.lexists(self.latest):
            old = os.path.join(self.routine, f".old-{os.getpid()}")
            os.rename(self.latest, old)
        os.rename(staging, self.latest)
        self._sync(self.routine)
        if old:
            shutil.rmtree(old, ignore_errors=True)

    def hold(self, staging, reason):
        os.rename(staging, self.held)
        with open(os.path.join(self.held, "REASON.txt"), "w") as stream:
            stream.write(reason + "\n")
        self._sync(self.root)

    def discard(self, staging):
        shutil.rmtree(staging, ignore_errors=True)

    @staticmethod
    def _sync(path):
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


# ---------------------------------------------------------------- the run
def wal_mode_header(db):
    """True when the main file is SQLite with WAL (file format bytes 18 and 19 both 2), read without SQLite."""
    with open(db, "rb") as stream:
        head = stream.read(20)
    return len(head) == 20 and head.startswith(b"SQLite format 3\x00") and head[18] == 2 and head[19] == 2


def open_quiet(db):
    """A read-write connection whose close never checkpoints, or None when this Python cannot do that."""
    flag = getattr(sqlite3, "SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE", None)
    if flag is None or not hasattr(sqlite3.Connection, "setconfig"):  # Python < 3.12
        return None, None
    conn = sqlite3.connect(f"file:{db}?mode=rw", uri=True, timeout=1, isolation_level=None)
    conn.setconfig(flag, True)  # before the first statement: nothing has read the WAL yet
    return conn, flag


def checkpoint(args, start, holders, unreadable, started):
    db = args.db
    wal = db + "-wal"
    if unreadable:
        log(f"skipped: cannot inspect the open files of pid {sorted(unreadable)}")
        return 3
    if holders:
        log(f"skipped: still open by pid {sorted(holders)}")
        return 3
    rescue = Rescue(args.rescue_dir)
    rescue.prepare()
    if os.path.lexists(rescue.held):
        log(f"skipped: a held copy is waiting in {rescue.held}; see the add-on documentation")
        return 3
    sizes = {}
    for path in family(db):
        try:
            sizes[path] = os.lstat(path).st_size
        except FileNotFoundError:
            pass
    total = sum(sizes.values())
    if total > args.rescue_max:
        log(f"skipped: state.db with its WAL is {total} bytes, over {args.rescue_max} for a copy")
        return 3
    fs = os.statvfs(args.rescue_dir)
    if fs.f_bavail * fs.f_frsize < total + SPACE_MARGIN:
        log(f"skipped: not enough free space for a {total} byte copy")
        return 3
    version = os.environ.get("WOOW_IMAGE_VERSION", "unknown")
    signal = quarantine_signal(args.logs_dir, started)
    staging, _ = rescue.stage(db, version)
    if signal:
        rescue.hold(staging, f"Hermes logged '{signal}' during this run")
        log(f"skipped: Hermes logged '{signal}' during this run; state.db, -wal and -shm copied to {rescue.held}")
        return 3
    conn, flag = open_quiet(db)
    if conn is None:
        rescue.discard(staging)
        log("skipped: this Python cannot switch off SQLite's close-time checkpoint")
        return 3
    try:
        try:
            mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
            if mode != "wal":
                rescue.discard(staging)
                log(f"skipped: journal_mode={mode}")
                return 3
            check = [row[0] for row in conn.execute("PRAGMA quick_check").fetchall()]
        except sqlite3.DatabaseError as exc:  # e.g. "database disk image is malformed"
            check = [f"{exc.__class__.__name__}: {exc}"]
        if check != ["ok"]:
            rescue.hold(staging, "quick_check of state.db with its WAL: " + "; ".join(map(str, check[:5])))
            log(f"skipped: quick_check of state.db with its WAL failed ({len(check)} rows); "
                f"files left as found and copied to {rescue.held}")
            return 3
        rescue.promote(staging)
        if time.monotonic() - start > args.deadline:
            log(f"skipped: no time left for the checkpoint; copy in {rescue.latest}")
            return 3
        conn.execute("PRAGMA synchronous=FULL")
        busy, _log_frames, _done = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        if busy:
            log(f"incomplete: busy; copy in {rescue.latest}")
            return 3
        # The WAL is empty now: let the final close end the generation, so SQLite removes -wal/-shm.
        conn.setconfig(flag, False)
    finally:
        conn.close()
    left = os.path.getsize(wal) if os.path.exists(wal) else None
    shm = os.path.exists(db + "-shm")
    log(f"done: WAL {sizes.get(wal, 0)} bytes -> {'removed by SQLite' if left is None else f'{left} bytes'}"
        f"{', -shm left' if shm else ''}; copy in {rescue.latest}; {time.monotonic() - start:.2f} s")
    return 0


def drop_privileges(user):
    pw = pwd.getpwnam(user)
    os.setgroups([pw.pw_gid])
    os.setgid(pw.pw_gid)
    os.setuid(pw.pw_uid)
    if 0 in (os.getuid(), os.geteuid(), os.getgid(), os.getegid()):
        raise OSError(errno.EPERM, "could not drop root")
    os.umask(0o077)


def lock_quarantine(db):
    """Hold Hermes' cross-process quarantine lock (state.db.quarantine.lock) if it exists; never create it."""
    path = db + ".quarantine.lock"
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return None, True
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None, False
    return fd, True


def run(args):
    start = time.monotonic()
    db, wal = args.db, args.db + "-wal"
    try:
        info, winfo = os.lstat(db), os.lstat(wal)
    except FileNotFoundError:
        return 0
    if not all(stat.S_ISREG(i.st_mode) and i.st_nlink == 1 for i in (info, winfo)):
        log("skipped: state.db or its WAL is not a plain file with one link")
        return 3
    if os.path.lexists(db + "-shm") and not stat.S_ISREG(os.lstat(db + "-shm").st_mode):
        log("skipped: state.db-shm is not a plain file")
        return 3
    if winfo.st_size == 0:
        return 0
    if winfo.st_size > args.max_wal:
        log(f"skipped: WAL {winfo.st_size} bytes is over {args.max_wal}")
        return 3
    if not wal_mode_header(db):
        log("skipped: state.db is not a SQLite database in WAL mode")
        return 3
    lock_fd, got = lock_quarantine(db)
    if not got:
        log("skipped: Hermes' quarantine lock is held")
        return 3
    started = load_mark(args.mark_file)
    ids, paths, dev = watched(db)
    me = os.getpid()
    holders, readable, unreadable = scan(args.proc_root, ids, paths, dev, {me})
    if os.geteuid() != 0:
        return checkpoint(args, start, holders, {p for p in unreadable if alive(args.proc_root, p)}, started)
    # Root cannot read the hermes account's descriptors (no CAP_SYS_PTRACE in an add-on); a child
    # running as hermes reads those, and does all file and SQLite work as hermes.
    child = os.fork()
    if child == 0:
        code = 4
        try:
            drop_privileges(args.user)
            h2, r2, u2 = scan(args.proc_root, ids, paths, dev, {os.getpid(), me})
            seen = readable | r2
            left = {p for p in unreadable | u2 if p not in seen and alive(args.proc_root, p)}
            code = checkpoint(args, start, holders | h2, left, started)
        except sqlite3.Error as exc:
            log(f"error: {exc.__class__.__name__}: {exc}")
        except BaseException as exc:  # never let the child return into the parent's code
            log(f"error: {exc.__class__.__name__}: {exc}")
        finally:
            sys.stdout.flush()
            os._exit(code)
    _, status = os.waitpid(child, 0)
    if lock_fd is not None:
        os.close(lock_fd)
    code = os.waitstatus_to_exitcode(status)
    return code if code >= 0 else 4


def parse(argv):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("command", choices=("run", "mark"))
    p.add_argument("--db", default=DB)
    p.add_argument("--rescue-dir", default=RESCUE)
    p.add_argument("--logs-dir", default=LOGS)
    p.add_argument("--mark-file", default=MARK)
    p.add_argument("--user", default=USER)
    # Test seams; the add-on hooks use the defaults.
    p.add_argument("--proc-root", default="/proc")
    p.add_argument("--max-wal", type=int, default=MAX_WAL)
    p.add_argument("--rescue-max", type=int, default=RESCUE_MAX)
    p.add_argument("--deadline", type=float, default=DEADLINE)
    return p.parse_args(argv)


def main(argv):
    args = parse(argv)
    try:
        return mark(args) if args.command == "mark" else run(args)
    except (OSError, sqlite3.Error) as exc:
        log(f"error: {exc.__class__.__name__}: {exc}")
        return 4


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
