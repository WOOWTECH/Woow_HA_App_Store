#!/usr/bin/env python3
"""Disposable PG16 -> PG17 logical + cutover test. Run ONLY in a no-network container.

No customer data, pre-existing cluster, host mounts, HA or Kubernetes.
Optional Odoo mode uses only the pinned synthetic fixture.
The container runtime must enforce --network none and resource limits.
"""
import argparse
import json
import os
from pathlib import Path
import signal
import shlex
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / 'tools'
HELPER = TOOLS / 'pg16_to_pg17_logical.py'
CUTOVER = TOOLS / 'pg17_cutover_candidate.py'
GATE = ROOT / 'rootfs/usr/local/lib/postgres-layout.sh'


class Refused(Exception):
    pass


def preflight():
    if os.geteuid() == 0:
        raise Refused('run as an unprivileged user')
    if not (Path('/.dockerenv').exists() or Path('/run/.containerenv').exists()):
        raise Refused('container marker absent; do not run on a host')
    if sorted(os.listdir('/sys/class/net')) != ['lo']:
        raise Refused('container must have loopback only; require --network none')
    if not Path('/tmp').is_dir() or not os.access('/tmp', os.W_OK):
        raise Refused('a writable private container /tmp is required')
    mounts = Path('/proc/self/mountinfo').read_text().splitlines()
    tmpfs = [line for line in mounts if ' - tmpfs ' in line and line.split()[4] == '/tmp']
    if not tmpfs or os.statvfs('/tmp').f_flag & os.ST_NOEXEC:
        raise Refused('a private executable tmpfs at /tmp is required')


def invoke(args, *, env, timeout=45, expected=0):
    process = subprocess.Popen([str(a) for a in args], env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, start_new_session=True)
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        # This process group contains only this test command and its children.
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.communicate(timeout=5)
        raise Refused(f'{Path(str(args[0])).name} timed out; test command group stopped') from None
    if process.returncode != expected:
        # Only synthetic SQL/data are generated. Do not print environment or dumps.
        raise Refused(f'{Path(str(args[0])).name} exit {process.returncode}, expected {expected}: '
                      + stderr[-1000:])
    return stdout.strip(), stderr.strip()


def port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def check_bins(bindir, major, env):
    if not bindir.is_absolute() or not bindir.is_dir():
        raise Refused('binary path must be an absolute directory')
    for name in ('postgres', 'initdb', 'pg_ctl', 'pg_isready', 'pg_controldata', 'psql', 'pg_dumpall', 'pg_dump'):
        tool = bindir / name
        if not tool.is_file() or not os.access(tool, os.X_OK):
            raise Refused(f'missing executable: {name}')
    out, _ = invoke([bindir / 'postgres', '--version'], env=env)
    if not out.startswith(f'postgres (PostgreSQL) {major}.'):
        raise Refused(f'unexpected PostgreSQL major: {major}')


class Server:
    def __init__(self, bindir, cluster, sockdir, number, log, env):
        self.bindir, self.cluster, self.sockdir = bindir, cluster, sockdir
        self.number, self.log, self.env = number, log, env
        self.child = None
        self.stream = None

    def start(self):
        self.stream = self.log.open('ab')
        self.child = subprocess.Popen([str(self.bindir / 'postgres'), '-D', str(self.cluster),
            '-c', 'listen_addresses=127.0.0.1', '-c', f'port={self.number}',
            '-c', f'unix_socket_directories={self.sockdir}', '-c', 'unix_socket_permissions=0700',
            '-c', 'shared_buffers=32MB', '-c', 'max_connections=12', '-c', 'work_mem=1MB',
            '-c', 'maintenance_work_mem=16MB', '-c', 'max_parallel_workers=0',
            '-c', 'autovacuum=off', '-c', 'logging_collector=off'], env=self.env,
            stdin=subprocess.DEVNULL, stdout=self.stream, stderr=self.stream)
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            if self.child.poll() is not None:
                raise Refused('owned PostgreSQL exited before readiness')
            result = subprocess.run([str(self.bindir / 'pg_isready'), '-q', '-h', str(self.sockdir),
                                     '-p', str(self.number)], env=self.env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
            if result.returncode == 0:
                return
            time.sleep(.1)
        raise Refused('owned PostgreSQL readiness timeout')

    def stop(self):
        if self.child is None:
            return
        try:
            if self.child.poll() is None:
                self.child.send_signal(signal.SIGINT)
            try:
                self.child.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait(timeout=5)
                raise Refused('owned PostgreSQL needed SIGKILL')
            if self.child.returncode:
                raise Refused(f'owned PostgreSQL exited {self.child.returncode}')
        finally:
            if self.stream:
                self.stream.close()
            self.child = None


def init(bindir, share, cluster, user, env):
    command = [bindir / 'initdb', '-D', cluster, '-U', user, '--auth=trust', '--locale=C', '--encoding=UTF8']
    if share:
        command.extend(['-L', share])
    invoke(command, env=env, timeout=60)


def sql(bindir, server, user, database, statement):
    output, _ = invoke([bindir / 'psql', '-X', '-w', '-A', '-t', '-v', 'ON_ERROR_STOP=1',
                        '-h', '127.0.0.1', '-p', server.number, '-U', user,
                        '-d', database, '-c', statement], env=server.env)
    return output


def assert_owned(psqlbin, server, user):
    actual = sql(psqlbin, server, user, 'postgres', 'SHOW data_directory')
    if actual != str(server.cluster):
        raise Refused('server identity mismatch; refusing all SQL writes')


def helper(bindir, source, target, private, env, expected=0):
    return invoke([sys.executable, HELPER, '--pg17-bin', bindir, '--source-port', source.number,
                   '--target-port', target.number, '--source-user', 'postgres',
                   '--bootstrap-user', 'ha_migration_lab', '--private-dir', private,
                   '--confirm-writers-stopped'], env=env, timeout=120, expected=expected)


def cutover(action, data, pg16, pg17, env, expected=0):
    return invoke([sys.executable, CUTOVER, action, '--data-dir', data, '--pg16-bin', pg16,
                   '--pg17-bin', pg17, '--confirm-backup', '--confirm-data', '--confirm-isolation'],
                  env=env, timeout=120, expected=expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pg16-bin', required=True, type=Path)
    parser.add_argument('--pg17-bin', required=True, type=Path)
    parser.add_argument('--pg16-share', type=Path)
    parser.add_argument('--pg17-share', type=Path)
    parser.add_argument('--synthetic-only', action='store_true', required=True)
    parser.add_argument('--with-odoo', action='store_true')
    parser.add_argument('--cold-restore', action='store_true',
                        help='synthetic archive restore before conversion; requires --with-odoo')
    parser.add_argument('--odoo-root', type=Path)
    parser.add_argument('--odoo-python', type=Path)
    args = parser.parse_args()
    preflight()
    if args.cold_restore and not args.with_odoo:
        raise Refused('synthetic cold restore requires --with-odoo')
    if args.with_odoo != bool(args.odoo_root and args.odoo_python):
        raise Refused('Odoo mode requires both trusted runtime paths')
    if not args.with_odoo and (args.odoo_root or args.odoo_python):
        raise Refused('Odoo runtime paths require explicit --with-odoo')
    env = {k: v for k, v in os.environ.items() if not k.startswith('PG')}
    env.update(LC_ALL='C', LANG='C', PGPASSFILE='/dev/null')
    if args.with_odoo:
        import synthetic_odoo_migration as synthetic_odoo
        synthetic_odoo.check_runtime(args.odoo_root, args.odoo_python, env, invoke)
    check_bins(args.pg16_bin, 16, env)
    check_bins(args.pg17_bin, 17, env)
    with tempfile.TemporaryDirectory(prefix='pg17-e2e-', dir='/tmp') as temp:
        root = Path(temp)
        os.chmod(root, 0o700)
        env.update(HOME=str(root), TMPDIR=str(root))
        data, sock = root / 'data', root / 'sock'
        data.mkdir(mode=0o700); sock.mkdir(mode=0o700)
        source_dir, target_dir, failed_dir = data / 'postgres', data / 'postgres17-staging', root / 'failed-target'
        source_port, target_port = port(), port()
        if source_port == target_port:
            raise Refused('ephemeral ports collided')
        init(args.pg16_bin, args.pg16_share, source_dir, 'postgres', env)
        init(args.pg17_bin, args.pg17_share, failed_dir, 'ha_migration_lab', env)
        source = Server(args.pg16_bin, source_dir, sock, source_port, root / 'pg16.log', env)
        failed = Server(args.pg17_bin, failed_dir, sock, target_port, root / 'pg17-failed.log', env)
        target = None
        fixture = None
        cold_result = None
        try:
            source.start(); assert_owned(args.pg17_bin, source, 'postgres')
            sql(args.pg17_bin, source, 'postgres', 'postgres', 'CREATE ROLE odoo_owner LOGIN')
            sql(args.pg17_bin, source, 'postgres', 'postgres', 'CREATE DATABASE odoo_synthetic OWNER odoo_owner')
            sql(args.pg17_bin, source, 'postgres', 'postgres', 'CREATE DATABASE odoo_aux OWNER odoo_owner')
            sql(args.pg17_bin, source, 'postgres', 'odoo_synthetic', '''CREATE TABLE public.synthetic_attachments
                (id integer GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, name text, payload bytea);
                ALTER TABLE public.synthetic_attachments OWNER TO odoo_owner;
                INSERT INTO public.synthetic_attachments(name,payload) VALUES ('synthetic-測試', decode('000102ff','hex'))''')
            sql(args.pg17_bin, source, 'postgres', 'odoo_aux', "CREATE TABLE marker (value text); INSERT INTO marker VALUES ('aux-only')")
            if args.with_odoo:
                fixture = synthetic_odoo.OdooFixture(args.odoo_root, args.odoo_python, root, env, invoke, sql, args.pg17_bin)
                fixture.prepare(source, copy_target=not args.cold_restore)
                if args.cold_restore:
                    # Freeze the original before generating the test-only archive.
                    source.stop()
                    import synthetic_cold_bridge as bridge
                    cold_result = bridge.make_restored_copy(root, data, fixture.src_data, args.pg16_bin)
                    data = cold_result['data']
                    fixture.use_restored_source(data)
                    source_dir = data / 'postgres'
                    target_dir = data / 'postgres17-staging'
                    source = Server(args.pg16_bin, source_dir, sock, source_port, root / 'pg16-restored.log', env)
                    source.start(); assert_owned(args.pg17_bin, source, 'postgres')
                    fixture._orm(source, fixture.src_data, 'synthetic_reader', 'read')
            failed.start(); assert_owned(args.pg17_bin, failed, 'ha_migration_lab')
            shim = root / 'shim'; shim.mkdir(mode=0o700)
            for name in ('pg_dump', 'pg_dumpall'):
                (shim / name).symlink_to(args.pg17_bin / name)
            # The actual helper invokes this shim for restore. Perform a small
            # synthetic target write and then lose the restore reply as failure.
            wrapper = shim / 'psql'
            real_psql = shlex.quote(str(args.pg17_bin / 'psql'))
            wrapper.write_text('#!/bin/sh\nfor arg do\n'
                '  if [ "$arg" = "-f" ]; then\n'
                f'    {real_psql} -X -w -v ON_ERROR_STOP=1 -h 127.0.0.1 -p {target_port} '
                "-U ha_migration_lab -d postgres -c 'CREATE TABLE injected_partial (n integer)' || exit 72\n"
                '    exit 71\n  fi\ndone\n'
                f'exec {real_psql} "$@"\n')
            wrapper.chmod(0o700)
            dump1 = root / 'dump-failure'; dump1.mkdir(mode=0o700)
            _, err = helper(shim, source, failed, dump1, env, expected=1)
            if 'psql failed' not in err or not (dump1 / 'cluster.sql').is_file():
                raise Refused('partial restore failure was not reported')
            if sql(args.pg17_bin, failed, 'ha_migration_lab', 'postgres',
                   "SELECT count(*) FROM pg_class WHERE relname='injected_partial'") != '1':
                raise Refused('injected target side effect is missing')
            dump2 = root / 'dump-dirty'; dump2.mkdir(mode=0o700)
            _, err = helper(args.pg17_bin, source, failed, dump2, env, expected=1)
            if 'target is not a fresh' not in err or (dump2 / 'cluster.sql').exists():
                raise Refused('dirty target was not refused before dump')
            if sql(args.pg17_bin, source, 'postgres', 'odoo_aux', 'SELECT value FROM marker') != 'aux-only':
                raise Refused('source changed during injected failure')
            failed.stop()
            init(args.pg17_bin, args.pg17_share, target_dir, 'ha_migration_lab', env)
            target = Server(args.pg17_bin, target_dir, sock, target_port, root / 'pg17-target.log', env)
            target.start(); assert_owned(args.pg17_bin, target, 'ha_migration_lab')
            dump3 = root / 'dump-success'; dump3.mkdir(mode=0o700)
            out, _ = helper(args.pg17_bin, source, target, dump3, env)
            result = json.loads(out)
            if result['cutover_performed'] is not False or result['target_major'] != 17:
                raise Refused('unexpected migration result')
            for server, user in ((source, 'postgres'), (target, 'ha_migration_lab')):
                if sql(args.pg17_bin, server, user, 'odoo_synthetic',
                       "SELECT id||':'||name||':'||encode(payload,'hex') FROM synthetic_attachments") != '1:synthetic-測試:000102ff':
                    raise Refused('synthetic attachment data mismatch')
                if sql(args.pg17_bin, server, user, 'odoo_aux', 'SELECT value FROM marker') != 'aux-only':
                    raise Refused('synthetic second database mismatch')
                if sql(args.pg17_bin, server, user, 'postgres',
                       "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname='odoo_synthetic'") != 'odoo_owner':
                    raise Refused('database owner mismatch')
                if sql(args.pg17_bin, server, user, 'odoo_synthetic',
                       "SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid='synthetic_attachments'::regclass") != 'odoo_owner':
                    raise Refused('table owner mismatch')
                if sql(args.pg17_bin, server, user, 'postgres',
                       "SELECT rolcanlogin FROM pg_roles WHERE rolname='odoo_owner'") != 't':
                    raise Refused('application role mismatch')
                if sql(args.pg17_bin, server, user, 'odoo_synthetic',
                       "SELECT last_value FROM synthetic_attachments_id_seq") != '1':
                    raise Refused('sequence mismatch')
            if fixture:
                fixture.verify(target)
            target.stop(); source.stop()
            sys.path.insert(0, str(TOOLS))
            import pg17_cutover_candidate as c
            c.create_hold(data)
            # Terminate the actual cutover after its first durable rename.
            injected = r'''import os,signal,sys
from argparse import Namespace
sys.path.insert(0,sys.argv[1]); import pg17_cutover_candidate as c
real=c.no_replace_rename
def interrupted(a,b):
    real(a,b); os.kill(os.getpid(),signal.SIGKILL)
c.no_replace_rename=interrupted
c.run(Namespace(action='begin',data_dir=sys.argv[2],pg16_bin=sys.argv[3],pg17_bin=sys.argv[4],confirm_backup=True,confirm_data=True,confirm_isolation=True))'''
            invoke([sys.executable, '-c', injected, TOOLS, data, args.pg16_bin, args.pg17_bin],
                   env=env, timeout=120, expected=-signal.SIGKILL)
            if not (data / 'postgres-migration/state.json').is_file():
                raise Refused('interruption did not retain the journal')
            cutover('rollback', data, args.pg16_bin, args.pg17_bin, env)
            cutover('begin', data, args.pg16_bin, args.pg17_bin, env)
            invoke(['bash', GATE, data, 'run'], env=env, expected=1)
            # Deliberate laboratory-only bypass of the addon gate to prove
            # that a real target write prevents rollback to stale PG16.
            target = Server(args.pg17_bin, source_dir, sock, target_port, root / 'pg17-after.log', env)
            target.start(); assert_owned(args.pg17_bin, target, 'ha_migration_lab')
            sql(args.pg17_bin, target, 'ha_migration_lab', 'odoo_synthetic',
                "INSERT INTO synthetic_attachments(name,payload) VALUES ('pg17-only', decode('ff','hex'))")
            target.stop()
            _, err = cutover('rollback', data, args.pg16_bin, args.pg17_bin, env, expected=1)
            if 'changed' not in err or not (data / 'postgres-migration/state.json').exists():
                raise Refused('post-write rollback was not safely refused')
            if not (data / 'postgres16-preserved/PG_VERSION').read_text().strip() == '16':
                raise Refused('PG16 copy missing')
            target.start(); assert_owned(args.pg17_bin, target, 'ha_migration_lab')
            if sql(args.pg17_bin, target, 'ha_migration_lab', 'odoo_synthetic',
                   "SELECT count(*) FROM synthetic_attachments WHERE name='pg17-only'") != '1':
                raise Refused('PG17 committed row was lost')
            if fixture:
                fixture._orm(target, fixture.dst_data, 'synthetic_reader', 'read')
                if (fixture.src_data / 'filestore' / synthetic_odoo.DB / synthetic_odoo.STORE_FNAME).read_bytes() != synthetic_odoo.CONTENT:
                    raise Refused('source synthetic attachment changed')
            target.stop()
            preserved = Server(args.pg16_bin, data / 'postgres16-preserved', sock, source_port,
                               root / 'pg16-preserved.log', env)
            try:
                preserved.start(); assert_owned(args.pg17_bin, preserved, 'postgres')
                if sql(args.pg17_bin, preserved, 'postgres', 'odoo_synthetic',
                       "SELECT count(*) FROM synthetic_attachments WHERE name='pg17-only'") != '0':
                    raise Refused('preserved PG16 was unexpectedly modified')
            finally:
                preserved.stop()
            if cold_result:
                bridge.assert_original_retained(cold_result, args.pg16_bin)
            print('PASS: helper failure + dirty target; migration data; interrupted cutover; PG17 write blocks rollback'
                  + ('; Odoo ORM and filestore synthetic checks' if fixture else '')
                  + ('; synthetic PG16 cold archive restored and original retained' if cold_result else ''))
        finally:
            for server in (target, failed, source):
                if server is not None:
                    server.stop()


if __name__ == '__main__':
    try:
        main()
    except (Refused, OSError, ValueError, subprocess.SubprocessError) as exc:
        print('REFUSED OR FAILED: ' + str(exc), file=sys.stderr)
        sys.exit(1)
