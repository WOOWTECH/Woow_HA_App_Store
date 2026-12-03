#!/usr/bin/env python3
"""Disposable synthetic PG16 cold-backup lab. Never use with real data.

No input paths are accepted: all state is created afresh under a private /tmp
directory. The copied pg17_backup_preflight.py is used only via verify_archive.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import pwd
import re
import select
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile

BIN = Path('/usr/lib/postgresql/16/bin')
PREFLIGHT = Path('/tmp/pg17_backup_preflight.py')
ACK = 'synthetic-pg16-cold-restore-only'
SLUG = 'synthetic_odoo18ce'
BACKUP = 'synthetic_backup'
PAYLOAD = b'synthetic attachment for restore test\n'
ATTACHMENT = hashlib.sha1(PAYLOAD).hexdigest()
MAX_RESTORE_BYTES = 384 * 1024 * 1024
MAX_MEMBERS = 12000
MAX_ARCHIVE_BYTES = 128 * 1024 * 1024


class LabFailure(Exception):
    pass


class CommandFailure(LabFailure):
    def __init__(self, program, returncode):
        self.program = program
        self.returncode = returncode
        super().__init__('synthetic command %s exited %d' % (program, returncode))


def stage(name):
    print('synthetic stage: ' + name, flush=True)


def require_isolation():
    if os.environ.get('PG16_SYNTHETIC_LAB') != ACK or len(sys.argv) != 1:
        raise LabFailure('explicit synthetic-lab acknowledgement required; no arguments accepted')
    if not (Path('/.dockerenv').is_file() or Path('/run/.containerenv').is_file()):
        raise LabFailure('container marker required')
    try:
        if os.geteuid() == 0 or os.geteuid() != pwd.getpwnam('postgres').pw_uid:
            raise LabFailure('run as the container postgres user')
        if set(os.listdir('/sys/class/net')) != {'lo'}:
            raise LabFailure('network namespace must contain loopback only')
        mounts = Path('/proc/self/mountinfo').read_text().splitlines()
        if not any(line.split(' - ', 1)[0].split()[4] == '/tmp'
                   and line.split(' - ', 1)[1].split()[0] == 'tmpfs' for line in mounts if ' - ' in line):
            raise LabFailure('/tmp must be a separate tmpfs')
    except (KeyError, OSError, IndexError):
        raise LabFailure('cannot establish isolation prerequisites') from None
    for name in ('postgres', 'initdb', 'pg_ctl', 'psql', 'pg_controldata'):
        if not (BIN / name).is_file():
            raise LabFailure('PG16 binaries unavailable')
    info = PREFLIGHT.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise LabFailure('local preflight module must be a regular file')


def run(args, *, sql=None, timeout=90):
    # Never inherit PGHOST, PGSERVICEFILE, passwords, proxy settings or HOME.
    env = {'PATH': '/usr/bin:/bin', 'HOME': '/tmp', 'LC_ALL': 'C'}
    result = subprocess.run([str(arg) for arg in args], input=sql, text=True,
                            capture_output=True, timeout=timeout, env=env, cwd='/tmp')
    if result.returncode:
        raise CommandFailure(Path(str(args[0])).name, result.returncode)
    return result.stdout.strip()


def ctl(cluster, socket_dir, action):
    args = [BIN / 'pg_ctl', '-D', cluster, '-w', '-t', '40']
    if action == 'start':
        args += ['-l', socket_dir / 'postgres.log', '-o',
                 "-c listen_addresses='' -c unix_socket_directories=" + str(socket_dir) +
                 ' -c port=55432 -c shared_buffers=16MB -c max_connections=8', 'start']
    elif action == 'stop':
        args += ['-m', 'fast', 'stop']
    else:
        raise LabFailure('invalid action')
    run(args, timeout=60)


def psql(socket_dir, database, sql):
    return run([BIN / 'psql', '-X', '-A', '-t', '-q', '-w', '-v', 'ON_ERROR_STOP=1',
                '-h', socket_dir, '-p', '55432', '-U', 'postgres', '-d', database], sql=sql)


def assert_cold(cluster):
    if (cluster / 'postmaster.pid').exists():
        raise LabFailure('cluster still has a postmaster PID')
    output = run([BIN / 'pg_controldata', cluster])
    if not any(line.split(':', 1)[-1].strip() == 'shut down'
               for line in output.splitlines() if line.startswith('Database cluster state:')):
        raise LabFailure('PG16 did not shut down cleanly')


def make_archive(data, share, root):
    app, shared, outer = root / 'app.tar.gz', root / 'share.tar.gz', root / 'backup.tar'
    with tarfile.open(app, 'w:gz', compresslevel=1) as archive:
        archive.add(data, arcname='data')
    with tarfile.open(shared, 'w:gz', compresslevel=1) as archive:
        archive.add(share, arcname='odoo_addons')
    metadata = root / 'backup.json'
    metadata.write_text(json.dumps({'slug': BACKUP, 'protected': False,
                                    'addons': [{'slug': SLUG}], 'folders': ['share']}))
    with tarfile.open(outer, 'w') as archive:
        archive.add(app, arcname=SLUG + '.tar.gz')
        archive.add(shared, arcname='share.tar.gz')
        archive.add(metadata, arcname='backup.json')
    outer.chmod(0o600)
    return outer


def extract_generated(backup_stream, destination):
    """Test-only extractor for archives generated by make_archive, not a restore API."""
    count = size = 0
    with tarfile.open(fileobj=backup_stream, mode='r:') as outer:
        for name, prefix, target in ((SLUG + '.tar.gz', 'data', destination),
                                     ('share.tar.gz', 'odoo_addons', destination / 'share')):
            target.mkdir(parents=True, exist_ok=True)
            member = outer.getmember(name)
            if not member.isfile():
                raise LabFailure('invalid synthetic component')
            with tarfile.open(fileobj=outer.extractfile(member), mode='r:gz') as inner:
                seen = set()
                for item in inner:
                    path = PurePosixPath(item.name)
                    if (path.is_absolute() or not path.parts or path.parts[0] != prefix
                            or '..' in path.parts or str(path) in seen
                            or not (item.isdir() or item.isfile())):
                        raise LabFailure('unsafe synthetic archive')
                    seen.add(str(path))
                    count += 1
                    size += item.size
                    if count > MAX_MEMBERS or size > MAX_RESTORE_BYTES:
                        raise LabFailure('synthetic restore limit exceeded')
                    out = target.joinpath(*path.parts)
                    if item.isdir():
                        out.mkdir(parents=True, exist_ok=True)
                        out.chmod(item.mode & 0o700)
                    else:
                        out.parent.mkdir(parents=True, exist_ok=True)
                        with inner.extractfile(item) as source, out.open('xb') as dest:
                            shutil.copyfileobj(source, dest, length=65536)
                        out.chmod(item.mode & 0o600)


def load_preflight():
    # Exact copied module is reported, never its state or credentials.
    digest = hashlib.sha256(PREFLIGHT.read_bytes()).hexdigest()
    spec = importlib.util.spec_from_file_location('pg17_lab_preflight', PREFLIGHT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    print('preflight_sha256=' + digest, flush=True)
    return module, digest


def file_digest(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(65536), b''):
            digest.update(block)
    return digest.hexdigest()


class SyntheticArchive:
    """Bind the lab preflight and both extractions to one private regular file.

    This is a synthetic test invariant, not a signed attestation or a fence
    against a malicious same-UID process or a concurrently changing filesystem.
    """
    def __init__(self, path):
        self.path = path
        self.stream = None
        self.verified = False

    def __enter__(self):
        fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        self.stream = os.fdopen(fd, 'rb', buffering=0)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or info.st_nlink != 1 or info.st_mode & 0o077
                    or not 0 < info.st_size <= MAX_ARCHIVE_BYTES):
                raise LabFailure('synthetic archive is not private and bounded')
            self.identity = self._identity(info)
            self.size = info.st_size
            self.sha256 = self._digest()
            self.check_unchanged()
        except BaseException:
            self.stream.close()
            self.stream = None
            raise
        return self

    def __exit__(self, *_args):
        self.stream.close()
        self.stream = None

    @staticmethod
    def _identity(info):
        return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_nlink,
                info.st_size, info.st_mtime_ns, info.st_ctime_ns)

    def _digest(self):
        digest = hashlib.sha256()
        offset = 0
        while offset < self.size:
            block = os.pread(self.stream.fileno(), min(65536, self.size - offset), offset)
            if not block:
                raise LabFailure('synthetic archive read incomplete')
            digest.update(block)
            offset += len(block)
        return digest.hexdigest()

    def check_unchanged(self):
        try:
            if (self._identity(os.fstat(self.stream.fileno())) != self.identity
                    or self._identity(os.lstat(self.path)) != self.identity
                    or self._digest() != self.sha256
                    or self._identity(os.fstat(self.stream.fileno())) != self.identity
                    or self._identity(os.lstat(self.path)) != self.identity):
                raise LabFailure('synthetic archive changed')
        except OSError:
            raise LabFailure('synthetic archive inaccessible') from None

    def preflight(self, module, data, share):
        self.verified = False
        self.check_unchanged()
        self.stream.seek(0)
        result = module.verify_archive(self.stream, self.size, SLUG, data, share, BACKUP)
        self.check_unchanged()
        if (not isinstance(result, dict) or type(result.get('verified_files')) is not int
                or result['verified_files'] < 1 or result.get('addon') != SLUG):
            raise LabFailure('synthetic preflight returned invalid result')
        self.verified = True
        return result['verified_files']

    def extract(self, destination):
        if not self.verified:
            raise LabFailure('synthetic preflight required before extraction')
        self.check_unchanged()
        self.stream.seek(0)
        extract_generated(self.stream, destination)
        self.check_unchanged()


def process_status(pid):
    """A zombie/exited process cannot still be serving the synthetic cluster."""
    try:
        with open('/proc/%d/stat' % pid, 'rb') as stream:
            raw = stream.read(4097)
        if len(raw) > 4096 or b')' not in raw:
            return 'unknown'
        fields = raw.rsplit(b')', 1)[1].split()
        if not fields or len(fields[0]) != 1:
            return 'unknown'
        state = fields[0]
        if state in (b'Z', b'X', b'x'):
            return 'stale'
        if state in (b'R', b'S', b'D', b'T', b't', b'I', b'W', b'P'):
            return 'present'
        return 'unknown'
    except FileNotFoundError:
        return 'stale'
    except OSError:
        return 'unknown'


def pid_status(cluster):
    """Classify only this synthetic cluster's PID file; never signal a PID here."""
    try:
        fd = os.open(cluster / 'postmaster.pid', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return 'absent', None
    except OSError:
        return 'unknown', None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_size > 4096:
            return 'unknown', None
        raw = os.read(fd, 4097)
        lines = raw.decode('utf-8').splitlines()
        if len(lines) < 2 or not lines[0].isascii() or not lines[0].isdigit():
            return 'unknown', None
        pid = int(lines[0])
        if pid <= 1 or lines[1] != str(cluster):
            return 'unknown', None
    except (OSError, UnicodeError, ValueError):
        return 'unknown', None
    finally:
        os.close(fd)
    state = process_status(pid)
    return state, pid if state == 'present' else None


def stop_verified_process(cluster, pid):
    """Signal only a proven same-UID postgres in this data directory via pidfd.

    A pidfd prevents a recycled PID from receiving the signal. On missing kernel
    support, unreadable process identity, or timeout, preserve the container.
    """
    if not hasattr(os, 'pidfd_open') or not hasattr(signal, 'pidfd_send_signal'):
        return False
    try:
        fd = os.pidfd_open(pid, 0)
    except ProcessLookupError:
        return pid_status(cluster)[0] in ('absent', 'stale')
    except OSError:
        return False
    try:
        proc = '/proc/%d' % pid
        owner = os.stat(proc)
        executable = os.stat(proc + '/exe')
        postgres = os.stat(BIN / 'postgres')
        cwd = os.stat(proc + '/cwd')
        data = os.stat(cluster)
        if (owner.st_uid != os.geteuid()
                or (executable.st_dev, executable.st_ino) != (postgres.st_dev, postgres.st_ino)
                or (cwd.st_dev, cwd.st_ino) != (data.st_dev, data.st_ino)):
            return False
        signal.pidfd_send_signal(fd, signal.SIGINT, None, 0)  # PostgreSQL fast shutdown
        ready, _, _ = select.select([fd], [], [], 30)
        return bool(ready) and pid_status(cluster)[0] in ('absent', 'stale')
    except (OSError, ValueError):
        return False
    finally:
        os.close(fd)


def cleanup_clusters(root):
    clean = True
    for label, cluster in (
            ('source', root / 'source/data/postgres'),
            ('source-offline', root / 'source-offline/data/postgres'),
            ('bad-restore', root / 'bad-restore/data/postgres'),
            ('restored', root / 'restored/data/postgres')):
        state, pid = pid_status(cluster)
        if state == 'stale':
            print('synthetic cleanup: ' + label + ' stale PID; no process signalled', flush=True)
        elif state == 'present':
            if stop_verified_process(cluster, pid):
                print('synthetic cleanup: ' + label + ' verified postgres stopped', flush=True)
            else:
                print('synthetic cleanup: ' + label + ' process not safely stopped; preserve container', file=sys.stderr)
                clean = False
        elif state == 'unknown':
            print('synthetic cleanup: ' + label + ' PID state unknown; preserve container', file=sys.stderr)
            clean = False
    return clean


def check_damaged_cluster(bad_cluster, sock):
    stage('damaged-control-inspection')
    try:
        run([BIN / 'pg_controldata', bad_cluster])
    except CommandFailure:
        pass
    else:
        raise LabFailure('damaged PG16 control was not rejected')
    log = sock / 'postgres.log'
    log.unlink(missing_ok=True)
    stage('damaged-cluster-start')
    try:
        ctl(bad_cluster, sock, 'start')
    except CommandFailure as exc:
        if log.is_file():
            with log.open('rb') as stream:
                log_matches = b'pg_control' in stream.read(65536)
        else:
            log_matches = False
        print('synthetic damaged start: pg_ctl_exit=%d pg_control_log=%s' %
              (exc.returncode, str(bool(log_matches)).lower()), flush=True)
        if not log_matches:
            raise LabFailure('damaged cluster failed for an unconfirmed reason') from None
    else:
        raise LabFailure('damaged PG16 cluster started')
    state, _ = pid_status(bad_cluster)
    print('synthetic damaged start: pid_state=' + state, flush=True)
    if state not in ('absent', 'stale'):
        raise LabFailure('damaged cluster process state not safely resolved')


def exercise(root):
    source = root / 'source'
    data, share = source / 'data', source / 'share/odoo_addons'
    data.mkdir(parents=True)
    share.mkdir(parents=True)
    (share / 'synthetic_module').mkdir()
    (share / 'synthetic_module/__manifest__.py').write_text("{'depends': ['base']}\n")
    filestore = data / 'odoo/filestore/synthetic' / ATTACHMENT[:2]
    filestore.mkdir(parents=True)
    (filestore / ATTACHMENT).write_bytes(PAYLOAD)
    sock = root / 'socket'; sock.mkdir(mode=0o700)
    cluster = data / 'postgres'
    stage('initialize-source')
    version = re.match(r'^postgres \(PostgreSQL\) (16(?:\.[0-9]+)?)\b', run([BIN / 'postgres', '--version']))
    if not version:
        raise LabFailure('synthetic lab requires PostgreSQL 16')
    postgres_digest = file_digest(BIN / 'postgres')
    script_digest = file_digest(Path(__file__).resolve())
    run([BIN / 'initdb', '-D', cluster, '-U', 'postgres', '--locale=C', '--encoding=UTF8',
         '--auth-local=trust', '--auth-host=reject'])
    ctl(cluster, sock, 'start')
    psql(sock, 'postgres', 'CREATE DATABASE synthetic_restore;')
    psql(sock, 'synthetic_restore', '''
        CREATE TABLE marker (id integer PRIMARY KEY, value text NOT NULL);
        INSERT INTO marker VALUES (1, 'synthetic alpha'), (2, 'synthetic beta');
        CREATE SEQUENCE synthetic_seq START 50;
        SELECT nextval('synthetic_seq');
        CREATE TABLE attachment (name text NOT NULL, digest text NOT NULL, size integer NOT NULL);
        INSERT INTO attachment VALUES ('%s/%s', '%s', %d);
    ''' % (ATTACHMENT[:2], ATTACHMENT, ATTACHMENT, len(PAYLOAD)))
    ctl(cluster, sock, 'stop')
    assert_cold(cluster)
    stage('cold-backup-preflight')
    backup_path = make_archive(data, share, root)
    preflight, preflight_digest = load_preflight()
    with SyntheticArchive(backup_path) as archive:
        try:
            verified_files = archive.preflight(preflight, data, share)
        except Exception as exc:
            raise LabFailure('preflight failed (' + type(exc).__name__ + ')') from None
        print('cold backup matched source preflight: PASS', flush=True)

        offline = root / 'source-offline'
        source.rename(offline)
        if source.exists():
            raise LabFailure('source path unexpectedly present')
        stage('extract-damaged-copy')
        bad = root / 'bad-restore'; bad.mkdir(mode=0o700)
        archive.extract(bad)
        bad_cluster = bad / 'data/postgres'
        (bad_cluster / 'global/pg_control').write_bytes(b'invalid synthetic control')
        check_damaged_cluster(bad_cluster, sock)
        shutil.rmtree(bad)
        archive.check_unchanged()
        assert_cold(offline / 'data/postgres')
        print('damaged control rejected; source and backup retained: PASS', flush=True)
        stage('extract-valid-copy')
        restored = root / 'restored'; restored.mkdir(mode=0o700)
        archive.extract(restored)
        restored_cluster = restored / 'data/postgres'
        assert_cold(restored_cluster)
        stage('start-valid-copy')
        ctl(restored_cluster, sock, 'start')
        if psql(sock, 'synthetic_restore', 'SELECT id, value FROM marker ORDER BY id;') != '1|synthetic alpha\n2|synthetic beta':
            raise LabFailure('restored rows mismatch')
        if psql(sock, 'synthetic_restore', 'SELECT last_value, is_called FROM synthetic_seq;') != '50|t':
            raise LabFailure('restored sequence mismatch')
        expected = ATTACHMENT[:2] + '/' + ATTACHMENT + '|' + ATTACHMENT + '|' + str(len(PAYLOAD))
        if psql(sock, 'synthetic_restore', 'SELECT name, digest, size FROM attachment;') != expected:
            raise LabFailure('restored attachment metadata mismatch')
        if (restored / 'data/odoo/filestore/synthetic' / ATTACHMENT[:2] / ATTACHMENT).read_bytes() != PAYLOAD:
            raise LabFailure('restored attachment content mismatch')
        if (restored / 'share/odoo_addons/synthetic_module/__manifest__.py').read_text() != "{'depends': ['base']}\n":
            raise LabFailure('restored addon content mismatch')
        ctl(restored_cluster, sock, 'stop')
        assert_cold(restored_cluster)
        archive.check_unchanged()
        print('restored PG16 startup, rows, sequence, attachment and addon: PASS', flush=True)
        return {'schema': 'synthetic-pg16-cold-restore-v1', 'scope': 'synthetic-lab-only',
                'authorizes_migration': False, 'archive_sha256': archive.sha256,
                'archive_bytes': archive.size, 'preflight_sha256': preflight_digest,
                'postgres_version': version.group(1), 'postgres_sha256': postgres_digest,
                'lab_script_sha256': script_digest, 'preflight_files': verified_files,
                'checks': ['cold_source', 'preflight', 'damaged_control_rejected',
                           'restored_pg16_started', 'rows', 'sequence', 'attachment',
                           'addon', 'restored_pg16_stopped']}


def main():
    require_isolation()
    root = Path(tempfile.mkdtemp(prefix='pg16-synthetic-', dir='/tmp'))
    os.chmod(root, 0o700)
    try:
        evidence = exercise(root)
    finally:
        clean = cleanup_clusters(root)
        if clean:
            shutil.rmtree(root)
            print('synthetic scratch removed: PASS', flush=True)
        else:
            print('synthetic cleanup incomplete; remove the isolated container', file=sys.stderr)
    if not clean:
        raise LabFailure('cleanup incomplete')
    print('SYNTHETIC_LAB_EVIDENCE ' + json.dumps(evidence, sort_keys=True, separators=(',', ':')), flush=True)


if __name__ == '__main__':
    def interrupted(_signum, _frame):
        raise KeyboardInterrupt()
    signal.signal(signal.SIGTERM, interrupted)
    try:
        main()
    except (LabFailure, OSError, ValueError, tarfile.TarError, subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
        reason = str(exc) if isinstance(exc, LabFailure) else type(exc).__name__
        print('synthetic PG16 lab failed: ' + reason, file=sys.stderr)
        sys.exit(1)
