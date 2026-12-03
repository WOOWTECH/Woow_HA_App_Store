"""Opt-in, synthetic-only application test; never accepts an existing PG target.

Starts its own fresh PG cluster. It is not the disabled customer ORM probe.
"""
import importlib.util
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time

import pytest

from test_pg17_orm_real import restrict_synthetic_pg_network
from synthetic_odoo_attachment import CONTENT, STORE_FNAME
from synthetic_odoo_runtime import BOOTSTRAP, ORM_CHILD

PG = os.environ.get('SYNTHETIC_PG17_BIN')
PGLIB = os.environ.get('SYNTHETIC_PG17_LIB')
ODOO = os.environ.get('SYNTHETIC_ODOO_ROOT')
ODOOPY = os.environ.get('SYNTHETIC_ODOO_PYTHON')
pytestmark = pytest.mark.skipif(not all((PG, PGLIB, ODOO, ODOOPY)), reason='synthetic runtime not configured')

# The only Odoo addon source used by this test. No custom addon path is accepted.
ODOO_COMMIT = '759e02af99868f9ed4bfa93d08ee7077173d92eb'
PROBE = Path(__file__).resolve().parents[1] / 'tools/pg17_orm_probe.py'
MARKER = 'synthetic application fixture 824701'
_spec = importlib.util.spec_from_file_location('synthetic_probe_filter', PROBE)
_filter = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_filter)



def isolated_run(argv, env, timeout, filtered=True):
    """Kill the complete child process group on exit or timeout; discard stderr."""
    process = subprocess.Popen([str(arg) for arg in argv], env=env, cwd=env['HOME'],
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               start_new_session=True,
                               preexec_fn=_filter.restrict_sockets if filtered else None)
    try:
        try:
            output, _ = process.communicate(timeout=timeout)
            return process.returncode, output.decode('ascii', errors='replace')
        except subprocess.TimeoutExpired:
            return None, ''
    finally:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=10)


@pytest.fixture(scope='module')
def lab():
    import psycopg2
    root = Path(ODOO).resolve()
    assert subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip() == ODOO_COMMIT
    assert not subprocess.check_output(['git', '-C', str(root), 'status', '--porcelain', '--untracked-files=all', '--ignored=matching'], text=True).strip()
    with tempfile.TemporaryDirectory(prefix='odoo-application-synthetic-') as directory:
        temp = Path(directory)
        pg, sock, scratch = temp / 'pg', temp / 'socket', temp / 'scratch'
        sock.mkdir(mode=0o700)
        scratch.mkdir(mode=0o700)
        env = {'PATH': '/usr/bin:/bin', 'HOME': directory, 'LANG': 'C.UTF-8',
               'LD_LIBRARY_PATH': PGLIB, 'PYTHONDONTWRITEBYTECODE': '1'}
        rc, _ = isolated_run([Path(PG) / 'initdb', '-D', pg, '-U', 'synthetic_admin',
                              '--auth=trust', '--locale=C', '--encoding=UTF8'], env, 60)
        assert rc == 0, 'synthetic initdb failed'
        server = subprocess.Popen([str(Path(PG) / 'postgres'), '-D', str(pg), '-c', 'listen_addresses=',
            '-c', f'unix_socket_directories={sock}', '-c', 'unix_socket_permissions=0700', '-c', 'port=55434'],
            env=env, cwd=directory, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True, preexec_fn=restrict_synthetic_pg_network)
        try:
            for _ in range(150):
                try:
                    conn = psycopg2.connect(host=str(sock), port=55434, dbname='postgres', user='synthetic_admin')
                    break
                except psycopg2.OperationalError:
                    if server.poll() is not None:
                        pytest.fail('synthetic PostgreSQL exited')
                    time.sleep(.1)
            else:
                pytest.fail('synthetic PostgreSQL did not start')
            conn.autocommit = True
            with conn.cursor() as cur:
                cur.execute('CREATE DATABASE synthetic_app')
                cur.execute('CREATE ROLE synthetic_reader LOGIN')
            conn.close()
            options = ['--config=/dev/null', '--no-http', '--max-cron-threads=0', '--workers=0', '--load=base',
                       '--stop-after-init', '--without-demo=all', '--init=base', '-d', 'synthetic_app',
                       '--db_host=' + str(sock), '--db_port=55434', '--db_user=synthetic_admin',
                       '--data-dir=' + str(scratch), '--addons-path=' + str(root / 'odoo/addons') + ',' + str(root / 'addons'),
                       '--log-level=critical']
            rc, _ = isolated_run([ODOOPY, '-B', '-I', '-c', BOOTSTRAP, PROBE, ODOOPY, '-B',
                                  root / 'odoo-bin', *options], env, 240)
            assert rc == 0, 'synthetic Odoo initialization failed'
            state = {'root': root, 'sock': sock, 'scratch': scratch, 'env': env, 'server': server}
            assert orm(state, 'synthetic_app', 'synthetic_admin', 'seed') == (0, 'ok\n')
            conn = psycopg2.connect(host=str(sock), port=55434, dbname='synthetic_app', user='synthetic_admin')
            with conn:
                with conn.cursor() as cur:
                    cur.execute('GRANT USAGE ON SCHEMA public TO synthetic_reader')
                    cur.execute('GRANT SELECT ON ALL TABLES IN SCHEMA public TO synthetic_reader')
                    cur.execute('GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO synthetic_reader')
            conn.close()
            yield state
        finally:
            if server.poll() is None:
                server.send_signal(signal.SIGINT)
                try:
                    server.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    os.killpg(server.pid, signal.SIGKILL)
                    server.wait(timeout=10)
            # Also remove any PostgreSQL descendants if its leader already died.
            try:
                os.killpg(server.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def orm(lab, db, user, mode, timeout=90):
    return isolated_run([ODOOPY, '-B', '-I', '-c', ORM_CHILD, PROBE, lab['root'], lab['sock'],
                         lab['scratch'], db, user, mode, Path(__file__).with_name('synthetic_odoo_attachment.py'), '55434'],
                        lab['env'], timeout)


def test_application_starts_and_reads_synthetic_record(lab):
    root = lab['root']
    options = ['--config=/dev/null', '--no-http', '--max-cron-threads=0', '--workers=0', '--load=base',
               '--stop-after-init', '-d', 'synthetic_app', '--db_host=' + str(lab['sock']),
               '--db_port=55434', '--db_user=synthetic_reader', '--data-dir=' + str(lab['scratch']),
               '--addons-path=' + str(root / 'odoo/addons') + ',' + str(root / 'addons'), '--log-level=critical']
    rc, _ = isolated_run([ODOOPY, '-B', '-I', '-c', BOOTSTRAP, PROBE, ODOOPY, '-B',
                          root / 'odoo-bin', *options], lab['env'], 120)
    assert rc == 0, 'synthetic Odoo startup with reader failed'
    assert orm(lab, 'synthetic_app', 'synthetic_reader', 'read') == (0, 'ok\n')


def test_reader_write_is_denied(lab):
    import psycopg2
    conn = psycopg2.connect(host=str(lab['sock']), port=55434, dbname='synthetic_app', user='synthetic_reader')
    try:
        with conn.cursor() as cur:
            with pytest.raises(psycopg2.errors.InsufficientPrivilege):
                cur.execute("UPDATE res_partner SET name = 'unexpected' WHERE name = %s", (MARKER,))
        conn.rollback()
    finally:
        conn.close()
    assert orm(lab, 'synthetic_app', 'synthetic_reader', 'read') == (0, 'ok\n')


def test_revoked_read_fails_and_grant_restoration_recovers(lab):
    import psycopg2
    conn = psycopg2.connect(host=str(lab['sock']), port=55434, dbname='synthetic_app', user='synthetic_admin')
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute('REVOKE SELECT ON res_partner FROM synthetic_reader')
        assert orm(lab, 'synthetic_app', 'synthetic_reader', 'read') == (1, 'error\n')
    finally:
        with conn:
            with conn.cursor() as cur:
                cur.execute('GRANT SELECT ON res_partner TO synthetic_reader')
        conn.close()
    assert orm(lab, 'synthetic_app', 'synthetic_reader', 'read') == (0, 'ok\n')


@pytest.mark.parametrize('failure', ['missing', 'corrupt'])
def test_missing_or_corrupt_synthetic_attachment_fails_then_recovers(lab, failure):
    path = lab['scratch'] / 'filestore' / 'synthetic_app' / STORE_FNAME
    assert path.read_bytes() == CONTENT
    try:
        if failure == 'missing':
            path.unlink()
        else:
            path.write_bytes(b'corrupted synthetic attachment')
        assert orm(lab, 'synthetic_app', 'synthetic_reader', 'read') == (1, 'error\n')
    finally:
        path.write_bytes(CONTENT)
    assert orm(lab, 'synthetic_app', 'synthetic_reader', 'read') == (0, 'ok\n')


def test_missing_database_fails_without_leaking_details_and_healthy_db_still_reads(lab):
    assert orm(lab, 'synthetic_missing', 'synthetic_reader', 'read') == (1, 'error\n')
    assert orm(lab, 'synthetic_app', 'synthetic_reader', 'read') == (0, 'ok\n')


def test_timeout_kills_synthetic_worker_and_child(lab):
    marker = Path(lab['env']['HOME']) / 'survived'
    child = '''import os,sys,time
if os.fork() == 0:
 time.sleep(2); open(sys.argv[1], 'w').write('unexpected'); os._exit(0)
time.sleep(30)
'''
    assert isolated_run([ODOOPY, '-B', '-I', '-c', child, marker], lab['env'], 0.3) == (None, '')
    time.sleep(2.2)
    assert not marker.exists()


def test_postgres_shutdown_is_a_failure(lab):
    lab['server'].send_signal(signal.SIGINT)
    lab['server'].wait(timeout=30)
    assert orm(lab, 'synthetic_app', 'synthetic_reader', 'read', timeout=30) == (1, 'error\n')
