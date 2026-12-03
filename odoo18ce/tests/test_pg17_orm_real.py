"""Opt-in real Odoo/PG synthetic test; production namespace guard stays enabled."""
import json
import ctypes
import ctypes.util
import errno
import os
from pathlib import Path
import selectors
import signal
import socket
import subprocess
import sys
import tempfile
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / 'tools/pg17_orm_probe.py'
PG = os.environ.get('SYNTHETIC_PG17_BIN')
PGLIB = os.environ.get('SYNTHETIC_PG17_LIB')
ODOO = os.environ.get('SYNTHETIC_ODOO_ROOT')
ODOOPY = os.environ.get('SYNTHETIC_ODOO_PYTHON')
pytestmark = pytest.mark.skipif(not all((PG, PGLIB, ODOO, ODOOPY)), reason='synthetic Odoo/PG runtime not configured')


def restrict_synthetic_pg_network():
    # This test-only filter allows PostgreSQL's private Unix socket listener,
    # while denying network address families even before PostgreSQL starts.
    class Compare(ctypes.Structure):
        _fields_ = [('arg', ctypes.c_uint), ('op', ctypes.c_int),
                    ('datum_a', ctypes.c_uint64), ('datum_b', ctypes.c_uint64)]
    lib = ctypes.CDLL(ctypes.util.find_library('seccomp'), use_errno=True)
    lib.seccomp_init.argtypes = [ctypes.c_uint32]
    lib.seccomp_init.restype = ctypes.c_void_p
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_syscall_resolve_name.restype = ctypes.c_int
    lib.seccomp_rule_add_array.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int,
                                          ctypes.c_uint, ctypes.POINTER(Compare)]
    lib.seccomp_load.argtypes = [ctypes.c_void_p]
    lib.seccomp_release.argtypes = [ctypes.c_void_p]
    ctx = lib.seccomp_init(0x7fff0000)
    if not ctx:
        raise RuntimeError('seccomp unavailable')
    try:
        deny = 0x00050000 | errno.EPERM
        for name in ('socket', 'socketpair'):
            number = lib.seccomp_syscall_resolve_name(name.encode())
            cmp = Compare(0, 1, socket.AF_UNIX, 0)
            if number < 0 or lib.seccomp_rule_add_array(ctx, deny, number, 1, ctypes.byref(cmp)):
                raise RuntimeError('seccomp rule failed')
        for name in ('setns', 'unshare', 'io_uring_setup', 'io_uring_enter', 'io_uring_register'):
            number = lib.seccomp_syscall_resolve_name(name.encode())
            if number >= 0 and lib.seccomp_rule_add_array(ctx, deny, number, 0, None):
                raise RuntimeError('seccomp rule failed')
        if lib.seccomp_load(ctx):
            raise RuntimeError('seccomp load failed')
    finally:
        lib.seccomp_release(ctx)


def cmd(args, env, timeout=120):
    result = subprocess.run([str(a) for a in args], env=env, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise AssertionError('synthetic setup failed: ' + result.stderr[-2000:])
    return result.stdout


@pytest.fixture(scope='module')
def synthetic():
    with tempfile.TemporaryDirectory(prefix='orm-pg17-') as directory:
        root = Path(directory)
        data, sock, scratch = root / 'pg', root / 'socket', root / 'scratch'
        sock.mkdir(mode=0o700)
        scratch.mkdir(mode=0o700)
        env = {'PATH': '/usr/bin:/bin', 'HOME': str(root), 'LANG': 'C.UTF-8',
               'LD_LIBRARY_PATH': PGLIB}
        cmd([Path(PG) / 'initdb', '-D', data, '-U', 'synthetic', '--auth=trust', '--locale=C', '--encoding=UTF8'], env)
        with (root / 'postgres.log').open('wb') as log:
            server = subprocess.Popen([str(Path(PG) / 'postgres'), '-D', str(data), '-c', 'listen_addresses=',
                '-c', f'unix_socket_directories={sock}', '-c', 'unix_socket_permissions=0700', '-c', 'port=55432'],
                env=env, stdout=log, stderr=log, stdin=subprocess.DEVNULL, preexec_fn=restrict_synthetic_pg_network)
            try:
                for _ in range(150):
                    result = subprocess.run([str(Path(PG) / 'pg_isready'), '-q', '-h', str(sock), '-p', '55432'], env=env)
                    if result.returncode == 0:
                        break
                    if server.poll() is not None:
                        raise AssertionError('synthetic PostgreSQL exited')
                    time.sleep(.1)
                else:
                    raise AssertionError('synthetic PostgreSQL timeout')
                common = ['-h', sock, '-p', '55432', '-U', 'synthetic']
                cmd([Path(PG) / 'createdb', *common, 'lab_a'], env)
                addons = str(Path(ODOO) / 'odoo/addons') + ',' + str(Path(ODOO) / 'addons')
                # Bootstrap only synthetic data, with the same kernel socket
                # restriction used by the probe; HTTP/cron are disabled.
                bootstrap = '''
import importlib.util, os, sys
spec = importlib.util.spec_from_file_location('probe', sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
m.restrict_sockets()
os.execv(sys.argv[2], sys.argv[2:])
'''
                odoo_env = {**env, 'PYTHONPATH': ODOO}
                cmd([ODOOPY, '-c', bootstrap, PROBE, ODOOPY, Path(ODOO) / 'odoo-bin',
                     '--no-http', '--max-cron-threads=0', '--workers=0', '--stop-after-init',
                     '--without-demo=all', '--init=base', '-d', 'lab_a', '--db_host=' + str(sock),
                     '--db_port=55432', '--db_user=synthetic', '--data-dir=' + str(scratch),
                     '--addons-path=' + addons, '--log-level=critical'], odoo_env, timeout=240)
                cmd([Path(PG) / 'createdb', *common, '-T', 'lab_a', 'lab_b'], env)
                cmd([Path(PG) / 'createdb', *common, 'lab_invalid'], env)
                cmd([Path(PG) / 'psql', *common, '-d', 'postgres', '-v', 'ON_ERROR_STOP=1', '-c',
                     'CREATE ROLE lab_reader LOGIN;'], env)
                for db in ('lab_a', 'lab_b'):
                    cmd([Path(PG) / 'psql', *common, '-d', db, '-v', 'ON_ERROR_STOP=1', '-c',
                         'GRANT USAGE ON SCHEMA public TO lab_reader; '
                         'GRANT SELECT ON ALL TABLES IN SCHEMA public TO lab_reader; '
                         'GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO lab_reader;'], env)
                yield {'databases': ['lab_a', 'lab_b', 'lab_invalid'], 'socket_dir': str(sock), 'port': 55432,
                       'db_user': 'lab_reader', 'db_password': '', 'addons_path': addons,
                       'data_dir': str(scratch), 'python_path': ODOO, 'timeout_seconds': 60}
            finally:
                if server.poll() is None:
                    server.send_signal(signal.SIGINT)
                    try:
                        server.wait(timeout=30)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        server.wait(timeout=10)


def actual_worker(config, db):
    # The host does not allow a new network namespace. This test-only harness
    # bypasses only that guard, and still installs the real seccomp policy
    # before importing Odoo. The shipped CLI has no such bypass.
    trampoline = '''
import importlib.util, os, sys
spec = importlib.util.spec_from_file_location('probe', sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
m.require_isolation = lambda: None
sys.argv = [sys.argv[1], '--worker', sys.argv[2], str(os.getppid())]
m.worker()
'''
    read_fd, write_fd = os.pipe()
    env = {'PATH': '/usr/bin:/bin', 'HOME': config['data_dir'], 'LANG': 'C.UTF-8',
           'PGOPTIONS': '-c default_transaction_read_only=on -c statement_timeout=60000'}
    process = subprocess.Popen([ODOOPY, '-I', '-c', trampoline, str(PROBE), str(write_fd)],
        env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        pass_fds=(write_fd,), start_new_session=True)
    os.close(write_fd)
    try:
        process.stdin.write(json.dumps({'config': config, 'db': db}).encode())
        process.stdin.close()
        with selectors.DefaultSelector() as selector:
            selector.register(read_fd, selectors.EVENT_READ)
            assert selector.select(90), 'synthetic ORM worker timed out'
        return os.read(read_fd, 32).decode()
    finally:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()
        os.close(read_fd)


def test_real_multi_database_orm_execution_is_disabled(synthetic):
    assert actual_worker(synthetic, 'lab_a') == 'safety'
    assert actual_worker(synthetic, 'lab_b') == 'safety'
    assert actual_worker(synthetic, 'lab_invalid') == 'safety'
    assert actual_worker({**synthetic, 'db_user': 'synthetic'}, 'lab_a') == 'safety'
