"""Opt-in PG17 ACL tests; creates only disposable synthetic data and roles."""
import importlib.util
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time

import pytest

from test_pg17_orm_real import restrict_synthetic_pg_network

PG = os.environ.get('SYNTHETIC_PG17_BIN')
PGLIB = os.environ.get('SYNTHETIC_PG17_LIB')
pytestmark = pytest.mark.skipif(not PG or not PGLIB, reason='synthetic PG17 runtime not configured')
psycopg2 = pytest.importorskip('psycopg2')
spec = importlib.util.spec_from_file_location('role_probe', Path(__file__).resolve().parents[1] / 'tools/pg17_orm_probe.py')
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


@pytest.fixture(scope='module')
def db():
    with tempfile.TemporaryDirectory(prefix='orm-acl-pg17-') as tmp:
        root = Path(tmp)
        data, sock = root / 'pg', root / 'socket'
        sock.mkdir(mode=0o700)
        env = {'PATH': '/usr/bin:/bin', 'HOME': tmp, 'LANG': 'C.UTF-8', 'LD_LIBRARY_PATH': PGLIB}
        subprocess.run([str(Path(PG) / 'initdb'), '-D', str(data), '-U', 'synthetic_admin',
                        '--auth=trust', '--locale=C', '--encoding=UTF8'], env=env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True, timeout=60)
        with (root / 'server.log').open('wb') as log:
            server = subprocess.Popen([str(Path(PG) / 'postgres'), '-D', str(data), '-c', 'listen_addresses=',
                '-c', f'unix_socket_directories={sock}', '-c', 'unix_socket_permissions=0700', '-c', 'port=55433'],
                env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, preexec_fn=restrict_synthetic_pg_network)
            try:
                for _ in range(150):
                    try:
                        connection = psycopg2.connect(host=str(sock), port=55433, dbname='postgres', user='synthetic_admin')
                        connection.close()
                        break
                    except psycopg2.OperationalError:
                        pass
                    if server.poll() is not None:
                        raise AssertionError('synthetic PostgreSQL exited')
                    time.sleep(.1)
                else:
                    raise AssertionError('synthetic PostgreSQL startup timed out')
                conn_args = dict(host=str(sock), port=55433, dbname='postgres')
                with psycopg2.connect(**conn_args, user='synthetic_admin') as conn:
                    with conn.cursor() as cur:
                        cur.execute('CREATE ROLE synthetic_reader LOGIN')
                yield conn_args
            finally:
                if server.poll() is None:
                    server.send_signal(signal.SIGINT)
                    try:
                        server.wait(timeout=30)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        server.wait(timeout=10)


def sql(db, query):
    with psycopg2.connect(**db, user='synthetic_admin') as conn:
        with conn.cursor() as cur:
            cur.execute(query)


def checks(db):
    with psycopg2.connect(**db, user='synthetic_reader') as conn:
        with conn.cursor() as cur:
            return probe.role_preflight(cur)


def test_baseline_unprivileged_role(db):
    result = checks(db)
    assert all(result), repr(result)


def test_schema_like_wildcard_cannot_hide_create(db):
    sql(db, 'CREATE SCHEMA pgdata; GRANT CREATE ON SCHEMA pgdata TO synthetic_reader')
    try:
        result = checks(db)
        assert not result[5] and result[6] and result[7]
    finally:
        sql(db, 'DROP SCHEMA pgdata CASCADE')


@pytest.mark.parametrize('privilege', ['INSERT', 'UPDATE'])
def test_column_only_writes_in_pg_prefix_schema_are_detected(db, privilege):
    sql(db, f'CREATE SCHEMA pgdata; CREATE TABLE pgdata.t (id integer, value text); '
            f'GRANT USAGE ON SCHEMA pgdata TO synthetic_reader; '
            f'GRANT {privilege} (value) ON pgdata.t TO synthetic_reader')
    try:
        with psycopg2.connect(**db, user='synthetic_reader') as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT has_table_privilege(current_user,'pgdata.t',%s), "
                            "has_any_column_privilege(current_user,'pgdata.t',%s)", (privilege, privilege))
                assert cur.fetchone() == (False, True)
        result = checks(db)
        assert result[5] and not result[6] and result[7]
    finally:
        sql(db, 'DROP SCHEMA pgdata CASCADE')


@pytest.mark.parametrize('definition', [
    'IMMUTABLE SECURITY DEFINER',
    'VOLATILE SECURITY INVOKER',
])
def test_callable_security_definer_or_volatile_refused(db, definition):
    sql(db, f'CREATE FUNCTION public.synthetic_f() RETURNS integer LANGUAGE sql {definition} AS $$ SELECT 1 $$')
    try:
        assert not checks(db)[7]  # PUBLIC EXECUTE is granted by default
        sql(db, 'REVOKE EXECUTE ON FUNCTION public.synthetic_f() FROM PUBLIC')
        assert checks(db)[7]
        sql(db, 'GRANT EXECUTE ON FUNCTION public.synthetic_f() TO synthetic_reader')
        assert not checks(db)[7]
    finally:
        sql(db, 'DROP FUNCTION public.synthetic_f()')


def test_mislabeled_immutable_function_demonstrates_why_gate_stays_closed(db):
    # PostgreSQL trusts the declared volatility; this function causes a
    # session-level side effect even from a read-only transaction.
    sql(db, '''CREATE FUNCTION public.synthetic_mislabeled() RETURNS integer
               LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER AS $$
               BEGIN PERFORM pg_advisory_lock(231987); RETURN 1; END $$''')
    try:
        assert checks(db)[7]  # declaration alone looks harmless
        with psycopg2.connect(**db, user='synthetic_reader') as reader:
            with reader.cursor() as cur:
                cur.execute('SET TRANSACTION READ ONLY')
                cur.execute('SELECT public.synthetic_mislabeled()')
                assert cur.fetchone() == (1,)
                with psycopg2.connect(**db, user='synthetic_admin') as observer:
                    with observer.cursor() as other:
                        other.execute('SELECT pg_try_advisory_lock(231987)')
                        assert other.fetchone() == (False,)
                cur.execute('SELECT pg_advisory_unlock(231987)')
                assert cur.fetchone() == (True,)
        assert probe.probe_orm({}, 'synthetic') == 'safety'
    finally:
        sql(db, 'DROP FUNCTION public.synthetic_mislabeled()')


def test_table_writes_in_pg_prefix_schema_are_detected(db):
    sql(db, 'CREATE SCHEMA pgdata; CREATE TABLE pgdata.t (value integer); '
            'GRANT USAGE ON SCHEMA pgdata TO synthetic_reader; '
            'GRANT DELETE ON pgdata.t TO synthetic_reader')
    try:
        result = checks(db)
        assert result[5] and not result[6] and result[7]
    finally:
        sql(db, 'DROP SCHEMA pgdata CASCADE')


@pytest.mark.parametrize('privilege', ['INSERT', 'UPDATE'])
def test_column_write_in_public_schema_is_detected(db, privilege):
    sql(db, f'CREATE TABLE public.synthetic_columns (id integer, value text); '
            f'GRANT {privilege} (value) ON public.synthetic_columns TO synthetic_reader')
    try:
        assert not checks(db)[6]
    finally:
        sql(db, 'DROP TABLE public.synthetic_columns')


def test_table_insert_without_columns_is_detected(db):
    sql(db, 'CREATE TABLE public.synthetic_empty (); '
            'GRANT INSERT ON public.synthetic_empty TO synthetic_reader')
    try:
        assert not checks(db)[6]
    finally:
        sql(db, 'DROP TABLE public.synthetic_empty')
