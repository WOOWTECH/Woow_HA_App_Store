#!/usr/bin/env python3
"""Cold, copy-only PG16 -> PG17 conversion. See POSTGRES_MIGRATION.md.

The caller must exclude writers and verify an independent backup. This program
never starts, repairs ownership on, or writes into the original PG16 cluster.
"""

import argparse
from contextlib import nullcontext
import ctypes
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import selectors
import shutil
import signal
import stat
import subprocess
import sys
import time


GIB = 1024 ** 3
OLD_BIN = Path('/usr/lib/postgresql/16/bin')
NEW_BIN = Path('/usr/lib/postgresql/17/bin')
EXTENSION_HELPER = Path(__file__).with_name('postgres-extension-owners.py')
PORTS = (55416, 55417)
BLOCKERS = ('postgres-init-in-progress', 'postgres-upgrade-hold',
            'postgres-lab-writer-active', 'postgres-migration', 'postgres17-staging')
MAX_OUTPUT = 16 * 1024 ** 2
MAX_ENTRIES = 2_000_000


class MigrationError(Exception):
    """Only fixed, non-sensitive messages may reach the startup log."""


def require(condition, message):
    if not condition:
        raise MigrationError(message)


def exists(path):
    return os.path.lexists(path)


def fsync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def read_regular(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NOATIME)
    with os.fdopen(fd, 'rb') as stream:
        require(stat.S_ISREG(os.fstat(stream.fileno()).st_mode), 'non-regular file')
        require(os.fstat(stream.fileno()).st_size <= MAX_OUTPUT, 'metadata file too large')
        return stream.read()


def write_file(path, content, *, exclusive=False):
    flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW
    flags |= os.O_EXCL if exclusive else os.O_TRUNC
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(content.encode() if isinstance(content, str) else content)
        stream.flush()
        os.fsync(stream.fileno())


def safe_path(path):
    path = Path(path)
    # pg_upgrade itself constructs shell commands: prohibit shell metacharacters.
    require(path.is_absolute() and '..' not in path.parts
            and re.fullmatch(r'/[A-Za-z0-9_./-]+', str(path)), 'unsafe data path')
    for parent in reversed((path, *path.parents)):
        require(stat.S_ISDIR(parent.lstat().st_mode), 'data path is not a real directory')
    return path


def rename_noreplace(source, target):
    """Atomic no-clobber rename, including when target is an empty directory."""
    libc = ctypes.CDLL(None, use_errno=True)
    rename = libc.renameat2
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p,
                       ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(-100, os.fsencode(source), -100, os.fsencode(target), 1):
        raise OSError(ctypes.get_errno(), 'no-clobber rename failed')


def reject_mounts(root):
    # st_dev alone misses bind mounts, including bind mounts on the same device.
    for line in Path('/proc/self/mountinfo').read_text().splitlines():
        raw = line.split()[4]
        mount = Path(re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), raw))
        require(mount != root and root not in mount.parents, 'nested cluster mount')


def inventory(root, tick=lambda: None):
    """Hash regular files without following links or changing source atimes."""
    reject_mounts(root)
    device = root.lstat().st_dev
    result = {}
    pending = [root]
    while pending:
        tick()
        path = pending.pop()
        meta = path.lstat()
        require(meta.st_dev == device, 'cluster crosses a filesystem')
        require(stat.S_ISDIR(meta.st_mode) or stat.S_ISREG(meta.st_mode),
                'cluster contains a link or special file')
        row = [meta.st_mode, meta.st_uid, meta.st_gid, meta.st_size,
               meta.st_mtime_ns, meta.st_ctime_ns, meta.st_dev, meta.st_ino]
        if stat.S_ISDIR(meta.st_mode):
            pending.extend(sorted(path.iterdir(), reverse=True))
        else:
            require(meta.st_nlink == 1, 'cluster contains hard-linked files')
            digest = hashlib.sha256()
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NOATIME)
            with os.fdopen(fd, 'rb') as stream:
                require(os.fstat(stream.fileno()) == meta, 'source changed during inspection')
                while block := stream.read(1024 ** 2):
                    tick()
                    digest.update(block)
                require(os.fstat(stream.fileno()) == meta, 'source changed during inspection')
            row.append(digest.hexdigest())
        result[str(path.relative_to(root))] = row
        require(len(result) <= MAX_ENTRIES, 'cluster has too many filesystem entries')
    return result


def cluster_shape(path, major):
    require(stat.S_ISDIR(path.lstat().st_mode), 'cluster is not a real directory')
    require(read_regular(path / 'PG_VERSION').strip() == str(major).encode(),
            'unexpected PostgreSQL data version')
    for name in ('base', 'global', 'pg_wal', 'pg_tblspc'):
        require(stat.S_ISDIR((path / name).lstat().st_mode), 'incomplete cluster layout')
    require(stat.S_ISREG((path / 'global/pg_control').lstat().st_mode),
            'missing regular pg_control')
    require(not any((path / 'pg_tblspc').iterdir()), 'external tablespaces are unsupported')
    for name in ('postmaster.pid', 'standby.signal', 'recovery.signal', 'backup_label',
                 'tablespace_map'):
        require(not exists(path / name), 'cluster is running or requires recovery')
    for name in ('pg_replslot', 'pg_twophase'):
        if exists(path / name):
            require(stat.S_ISDIR((path / name).lstat().st_mode)
                    and not any((path / name).iterdir()),
                    'replication slots or prepared transactions are unsupported')


def copy_cluster(source, target, expected, tick):
    """Explicit read/write copy; no hardlinks, reflinks or copy_file_range."""
    target.mkdir(mode=0o700)
    for name, row in sorted(expected.items(), key=lambda item: (item[0].count('/'), item[0])):
        tick()
        if name == '.':
            continue
        src, dst = source / name, target / name
        if stat.S_ISDIR(row[0]):
            dst.mkdir(mode=0o700)
            continue
        digest = hashlib.sha256()
        infd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW | os.O_NOATIME)
        outfd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(infd, 'rb') as inp, os.fdopen(outfd, 'wb') as out:
            while block := inp.read(1024 ** 2):
                tick()
                digest.update(block)
                out.write(block)
            out.flush()
            os.fsync(out.fileno())
        require(digest.hexdigest() == row[-1], 'source changed while copying')
    require(inventory(source, tick) == expected, 'source changed while copying')


def own_tree(path, uid, gid, tick=lambda: None):
    # Called only for directories created by this attempt, never the source.
    for name, row in inventory(path, tick).items():
        entry = path / name
        os.chown(entry, uid, gid, follow_symlinks=False)
        os.chmod(entry, 0o700 if stat.S_ISDIR(row[0]) else 0o600, follow_symlinks=False)


def sync_tree(root, tick):
    pending = [root]
    directories = []
    while pending:
        tick()
        path = pending.pop()
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            directories.append(path)
            pending.extend(path.iterdir())
        else:
            require(stat.S_ISREG(mode), 'unexpected file in completed cluster')
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    for path in reversed(directories):
        fsync_dir(path)


def postgres_env(home):
    # No inherited PG*, credentials, loader variables, or Supervisor token.
    return {'PATH': '/usr/bin:/bin', 'HOME': str(home), 'LANG': 'C', 'LC_ALL': 'C',
            'PGPASSFILE': '/dev/null', 'PGCONNECT_TIMEOUT': '10'}


class Runner:
    """Bounded child execution as postgres; never echo child output to startup logs."""

    def __init__(self, uid, gid, cwd, logs, tick, timeout):
        self.uid, self.gid, self.cwd, self.logs = uid, gid, cwd, logs
        self.tick, self.timeout = tick, timeout
        self.sequence = 0

    def signal_group(self, pgid, signum):
        # Root in the addon need not have CAP_KILL. Signal as the child UID.
        script = ('import os,sys\n'
                  'try: os.killpg(int(sys.argv[1]), int(sys.argv[2]))\n'
                  'except ProcessLookupError: pass\n')
        result = subprocess.run(
            [sys.executable, '-c', script, str(pgid), str(signum)],
            cwd=self.cwd, env=postgres_env(self.cwd), user=self.uid, group=self.gid,
            extra_groups=[], umask=0o077, start_new_session=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=5, check=False)
        require(result.returncode == 0, 'could not stop migration command process group')

    def run(self, argv, *, capture=False, cleanup=False):
        self.sequence += 1
        limit = 40 if cleanup else self.timeout
        deadline = time.monotonic() + limit
        output = bytearray()
        # Shutdown must remain possible when the evidence filesystem is full.
        # Ordinary commands still require a private log before starting a child.
        log_context = nullcontext(None)
        if not cleanup:
            path = self.logs / f'command-{self.sequence:03d}.log'
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            log_context = os.fdopen(fd, 'wb')
        with log_context as log:
            child = subprocess.Popen(
                [str(arg) for arg in argv], cwd=self.cwd, env=postgres_env(self.cwd),
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                user=self.uid, group=self.gid, extra_groups=[], umask=0o077,
                start_new_session=True)
            size = 0
            try:
                with selectors.DefaultSelector() as selector:
                    selector.register(child.stdout, selectors.EVENT_READ, 'stdout')
                    selector.register(child.stderr, selectors.EVENT_READ, 'stderr')
                    while selector.get_map():
                        if not cleanup:
                            self.tick()
                        require(time.monotonic() < deadline, 'PostgreSQL command timed out')
                        for key, _ in selector.select(0.2):
                            chunk = os.read(key.fd, 65536)
                            if not chunk:
                                selector.unregister(key.fileobj)
                                continue
                            size += len(chunk)
                            require(size <= MAX_OUTPUT, 'PostgreSQL command output limit reached')
                            if log is not None:
                                log.write(chunk)
                            if capture and key.data == 'stdout':
                                output.extend(chunk)
                    child.wait(timeout=max(0.01, deadline - time.monotonic()))
                require(child.returncode == 0, 'PostgreSQL command failed; inspect private evidence')
            finally:
                # pg_ctl may detach a server; Migration.stop_owned handles that separately.
                if child.returncode is None:
                    # Keep the leader unreaped until group cleanup, preventing its
                    # PID/process-group ID from being reused for an unrelated job.
                    self.signal_group(child.pid, signal.SIGTERM)
                    time.sleep(0.2)
                    self.signal_group(child.pid, signal.SIGKILL)
                    child.wait(timeout=5)
                child.stdout.close()
                child.stderr.close()
                if log is not None:
                    log.flush()
                    os.fsync(log.fileno())
        return output.decode('utf-8', errors='strict') if capture else ''


CATALOG_SQL = """
SELECT json_build_object(
 'version', current_setting('server_version_num')::int,
 'directory', current_setting('data_directory'),
 'databases', (SELECT json_agg(x ORDER BY oid) FROM
   (SELECT oid, datname, datdba, encoding, datcollate, datctype, datlocprovider,
           datistemplate, datallowconn, datconnlimit FROM pg_database) x),
 'roles', (SELECT json_agg(x ORDER BY oid) FROM
   (SELECT oid, rolname, rolsuper, rolinherit, rolcreaterole, rolcreatedb,
           rolcanlogin, rolreplication, rolbypassrls, rolconnlimit
    FROM pg_roles WHERE oid >= 16384 OR rolname = 'postgres') x),
 'unsafe', (SELECT count(*) FROM pg_tablespace WHERE spcname NOT IN ('pg_default','pg_global'))
          + (SELECT count(*) FROM pg_prepared_xacts)
          + (SELECT count(*) FROM pg_replication_slots)
          + (SELECT count(*) FROM pg_subscription)
);
"""

# Default Docker root cannot necessarily read another UID's /proc/PID/exe.
# Execute this check through Runner as postgres, like pg_ctl itself. Only a
# fixed success word is returned, never process arguments or environment.
POSTMASTER_IDENTITY = """
import os, pathlib, sys
try:
    pid, directory, executable = sys.argv[1:]
    proc = pathlib.Path('/proc') / pid
    argv = (proc / 'cmdline').read_bytes().split(b'\\0')
    index = argv.index(b'-D')
    matched = (proc.stat().st_uid == os.geteuid()
               and (proc / 'exe').resolve(strict=True) == pathlib.Path(executable).resolve(strict=True)
               and argv[index + 1] == os.fsencode(directory))
except (OSError, ValueError, IndexError):
    matched = False
if not matched:
    sys.exit(1)
print('matched')
"""


class Migration:
    def __init__(self, data_root, *, timeout=1800, total_timeout=7200, reserve=GIB):
        self.root = Path(data_root)
        self.source = self.root / 'postgres'
        self.marker = self.root / 'postgres-migration'
        self.completed = self.root / 'postgres-migration-completed'
        self.retained = self.root / 'postgres16-preserved'
        self.work = self.marker / 'pg16-work'
        self.stage = self.root / 'postgres17-staging'
        self.socket = self.marker / 'socket'
        self.cwd = self.marker / 'run'
        self.timeout, self.reserve = timeout, reserve
        self.deadline = time.monotonic() + total_timeout
        self.runner = None
        self.owned = []

    def tick(self):
        require(time.monotonic() < self.deadline, 'migration deadline reached')
        require(shutil.disk_usage(self.root).free >= self.reserve, 'free-space reserve reached')

    def record(self, phase, **details):
        content = json.dumps({'phase': phase, **details}, sort_keys=True) + '\n'
        fd = os.open(self.marker / 'journal.jsonl',
                     os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'a') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        fsync_dir(self.marker)

    def configure(self, path):
        # Discard copied includes, ALTER SYSTEM settings, archive hooks and preloads.
        config = f"""data_directory = '{path}'
listen_addresses = ''
unix_socket_directories = '{self.socket}'
unix_socket_permissions = 0700
logging_collector = off
archive_mode = off
archive_command = ''
restore_command = ''
shared_preload_libraries = ''
session_preload_libraries = ''
local_preload_libraries = ''
max_worker_processes = 0
max_wal_senders = 0
max_logical_replication_workers = 0
autovacuum = off
max_wal_size = '256MB'
min_wal_size = '80MB'
"""
        for name, content in [('postgresql.conf', config), ('postgresql.auto.conf', ''),
                              ('pg_hba.conf', 'local all postgres peer\n'), ('pg_ident.conf', '')]:
            write_file(path / name, content)
            os.chown(path / name, self.uid, self.gid, follow_symlinks=False)

    def control(self, bindir, path):
        output = self.runner.run([bindir / 'pg_controldata', path], capture=True)
        fields = dict(line.split(':', 1) for line in output.splitlines() if ':' in line)
        fields = {key.strip(): value.strip() for key, value in fields.items()}
        require(fields.get('Database cluster state') == 'shut down',
                'PostgreSQL cluster was not cleanly shut down')
        require(fields.get('Data page checksum version') in ('0', '1'),
                'unsupported data checksum format')
        return fields['Data page checksum version']

    def start_probe(self, bindir, path, port):
        self.runner.run([bindir / 'pg_ctl', '-D', path, '-w', '-t', '30',
                         '-l', self.cwd / f'server-{port}.log', '-o', f'-p {port}', 'start'])

    def catalog(self, bindir, path, port, major):
        text = self.runner.run([bindir / 'psql', '-X', '-A', '-t', '-w',
                                '-h', self.socket, '-p', str(port), '-U', 'postgres',
                                '-d', 'postgres', '-v', 'ON_ERROR_STOP=1', '-c', CATALOG_SQL],
                               capture=True)
        data = json.loads(text)
        require(data['version'] // 10000 == major and data['directory'] == str(path),
                'unexpected PostgreSQL server identity')
        require(data['unsafe'] == 0, 'unsupported tablespaces, replication or prepared transactions')
        return data

    def stop_owned(self, bindir, path, *, cleanup=False):
        pidfile = path / 'postmaster.pid'
        if not exists(pidfile):
            return
        lines = read_regular(pidfile).decode().splitlines()
        require(len(lines) >= 2 and lines[0].isdigit() and lines[1] == str(path),
                'cannot identify migration postmaster')
        try:
            identity = self.runner.run(
                [sys.executable, '-c', POSTMASTER_IDENTITY, lines[0], path, bindir / 'postgres'],
                capture=True, cleanup=cleanup)
        except MigrationError:
            raise MigrationError('migration postmaster identity mismatch') from None
        require(identity.strip() == 'matched', 'migration postmaster identity mismatch')
        for mode in ('fast', 'immediate'):
            try:
                self.runner.run([bindir / 'pg_ctl', '-D', path, '-w', '-t', '30',
                                 '-m', mode, 'stop'], cleanup=cleanup)
                require(not exists(pidfile), 'migration postmaster did not stop')
                return
            except (MigrationError, subprocess.TimeoutExpired):
                if mode == 'immediate':
                    raise

    def execute(self):
        require(os.geteuid() == 0, 'migration must be invoked by root')
        self.root = safe_path(self.root)
        require(len(str(self.socket)) + 20 < 108, 'migration socket path is too long')
        for name in BLOCKERS:
            require(not exists(self.root / name), 'unfinished migration or startup hold; operator recovery required')
        if not exists(self.source):
            require(not any(exists(self.root / name) for name in
                            ('postgres16-preserved', 'postgres16-backup', 'postgres-migration-completed')),
                    'active cluster missing with retained data')
            return 'new'
        require(stat.S_ISDIR(self.source.lstat().st_mode), 'cluster is not a real directory')
        version = read_regular(self.source / 'PG_VERSION').strip()
        if version == b'17':
            return 'existing'
        require(version == b'16', 'unsupported PostgreSQL data version')
        for path in (self.retained, self.completed, self.root / 'postgres16-backup'):
            require(not exists(path), 'retained migration data already exists')
        cluster_shape(self.source, 16)
        original = inventory(self.source, self.tick)
        # Round apparent lengths up: holes must become independent physical copies.
        size = sum(((row[3] + 4095) // 4096) * 4096 if stat.S_ISREG(row[0]) else 4096
                   for row in original.values())
        required = 4 * size + 4 * GIB + self.reserve
        require(shutil.disk_usage(self.root).free >= required, 'insufficient space for independent work and target copies')
        account = pwd.getpwnam('postgres')
        self.uid, self.gid = account.pw_uid, account.pw_gid
        require(self.uid != 0, 'postgres account must be unprivileged')
        for bindir, names in [(OLD_BIN, ('pg_ctl', 'pg_controldata', 'postgres', 'psql')),
                              (NEW_BIN, ('pg_ctl', 'pg_controldata', 'postgres', 'psql', 'initdb', 'pg_upgrade', 'vacuumdb'))]:
            for name in names:
                require((bindir / name).is_file() and os.access(bindir / name, os.X_OK),
                        'required PostgreSQL binaries are unavailable')
        require(EXTENSION_HELPER.is_file(), 'extension ownership helper is unavailable')
        self.marker.mkdir(mode=0o711)  # Atomic ownership of this attempt; never adopt a marker.
        os.chmod(self.marker, 0o711)
        fsync_dir(self.root)
        self.record('prepared', source_bytes=size, required_free_bytes=required)
        try:
            for path in (self.cwd, self.socket):
                path.mkdir(mode=0o700)
                os.chown(path, self.uid, self.gid)
            self.runner = Runner(self.uid, self.gid, self.cwd, self.marker, self.tick, self.timeout)
            copy_cluster(self.source, self.work, original, self.tick)
            own_tree(self.work, self.uid, self.gid, self.tick)
            self.owned.append((OLD_BIN, self.work))
            checksums = self.control(OLD_BIN, self.work)
            self.record('copied-clean-source')
            self.configure(self.work)
            self.start_probe(OLD_BIN, self.work, PORTS[0])
            old_catalog = self.catalog(OLD_BIN, self.work, PORTS[0], 16)
            extension_snapshot = self.cwd / 'extension-owners.json'
            self.runner.run([sys.executable, EXTENSION_HELPER, 'capture',
                             '--socket', self.socket, '--port', str(PORTS[0]),
                             '--snapshot', extension_snapshot])
            self.stop_owned(OLD_BIN, self.work)
            template = next(db for db in old_catalog['databases'] if db['datname'] == 'template0')
            require(template['datlocprovider'] == 'c' and template['encoding'] == 6,
                    'only libc UTF8 source clusters are supported')
            # C is the existing HA Odoo template locale; preserve other libc locales too.
            self.stage.mkdir(mode=0o700)
            os.chown(self.stage, self.uid, self.gid)
            self.owned.append((NEW_BIN, self.stage))
            self.runner.run([NEW_BIN / 'initdb', '-D', self.stage, '-U', 'postgres',
                             '--auth-local=peer', '--auth-host=scram-sha-256', '--encoding=UTF8',
                             '--locale-provider=libc', '--lc-collate=' + template['datcollate'],
                             '--lc-ctype=' + template['datctype']]
                            + (['--data-checksums'] if checksums == '1' else []))
            final_config = read_regular(self.stage / 'postgresql.conf')
            self.configure(self.stage)
            upgrade = [NEW_BIN / 'pg_upgrade', '--old-bindir=' + str(OLD_BIN),
                       '--new-bindir=' + str(NEW_BIN), '--old-datadir=' + str(self.work),
                       '--new-datadir=' + str(self.stage), '--old-port=' + str(PORTS[0]),
                       '--new-port=' + str(PORTS[1]), '--socketdir=' + str(self.socket),
                       '--username=postgres', '--jobs=1', '--copy', '--retain']
            self.runner.run(upgrade + ['--check'])
            self.control(OLD_BIN, self.work)
            self.control(NEW_BIN, self.stage)
            self.record('upgrade-check-passed')
            self.runner.run(upgrade)
            self.record('upgrade-finished')
            cluster_shape(self.stage, 17)
            require(self.control(NEW_BIN, self.stage) == checksums, 'target checksums differ')
            self.start_probe(NEW_BIN, self.stage, PORTS[1])
            # pg_upgrade changes extension owners to its restoring user.
            # Repair only supported pg_trgm/index dependencies transactionally,
            # on staging, before any data directory can become active.
            self.runner.run([sys.executable, EXTENSION_HELPER, 'restore',
                             '--socket', self.socket, '--port', str(PORTS[1]),
                             '--snapshot', extension_snapshot])
            self.record('extension-ownership-verified')
            self.runner.run([NEW_BIN / 'vacuumdb', '--all', '--analyze-in-stages',
                             '--jobs=1', '-w', '-h', self.socket, '-p', str(PORTS[1]),
                             '-U', 'postgres'])
            new_catalog = self.catalog(NEW_BIN, self.stage, PORTS[1], 17)
            self.stop_owned(NEW_BIN, self.stage)
            for key in ('databases', 'roles'):
                require(old_catalog[key] == new_catalog[key], 'upgraded catalog identity mismatch')
            self.control(NEW_BIN, self.stage)
            self.control(OLD_BIN, self.work)
            # Production startup gets initdb's defaults, not migration socket/data paths.
            write_file(self.stage / 'postgresql.conf', final_config)
            os.chown(self.stage / 'postgresql.conf', self.uid, self.gid)
            inventory(self.stage, self.tick)
            sync_tree(self.stage, self.tick)
            require(inventory(self.source, self.tick) == original, 'original source changed during migration')
            cluster_shape(self.source, 16)
            write_file(self.marker / 'source-inventory.json', json.dumps(original), exclusive=True)
            self.record('validated')
            self.tick()
            self.record('retain-source-intent')
            rename_noreplace(self.source, self.retained)
            fsync_dir(self.root)
            self.record('source-retained')
            rename_noreplace(self.stage, self.source)
            fsync_dir(self.root)
            self.record('target-activated')
            # No temporary server may survive into normal init or the evidence archive.
            require(all(not exists(path / 'postmaster.pid') for _, path in self.owned),
                    'temporary PostgreSQL process still present')
            self.record('complete')
            rename_noreplace(self.marker, self.completed)
            fsync_dir(self.root)
            return 'migrated'
        finally:
            # Keep every byte of failure evidence. No automatic retry, deletion or rollback.
            failed_cleanup = False
            if self.runner:
                for bindir, path in reversed(self.owned):
                    try:
                        if exists(path):
                            self.stop_owned(bindir, path, cleanup=True)
                    except Exception:
                        failed_cleanup = True
            if failed_cleanup:
                raise MigrationError('temporary PostgreSQL cleanup failed; operator recovery required')


def interrupted(signum, frame):
    raise MigrationError('migration interrupted; operator recovery required')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-root', type=Path, default=Path('/data'))
    args = parser.parse_args(argv)
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    try:
        result = Migration(args.data_root).execute()
        print('PostgreSQL migration: ' + result)
        return 0
    except MigrationError as error:
        print('PostgreSQL startup blocked: ' + str(error), file=sys.stderr)
    except Exception:
        # Neither command output, arbitrary paths, catalog names nor options are public.
        print('PostgreSQL startup blocked: migration failed; preserve evidence for operator recovery',
              file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
