#!/usr/bin/env python3
"""LAB ONLY: disabled Odoo ORM probe; workers unconditionally refuse.

Configuration, including database names, is read from stdin, never arguments.
See ORM_PROBE.md. This is not PaaS acceptance or a production startup path.
"""
import ctypes
import ctypes.util
import errno
import json
import math
import os
from pathlib import Path
import re
import selectors
import select
import signal
import socket
import subprocess
import sys
import time


CATEGORIES = {'ok', 'registry', 'read', 'safety', 'timeout', 'worker', 'isolation'}
MAX_INPUT = 128 * 1024


class Refused(Exception):
    pass


def require_isolation():
    # Fail closed in a normal host namespace. A separate container/mount
    # boundary must also prevent access to external Unix socket proxies.
    if os.geteuid() == 0:
        raise Refused('isolation')
    status = Path('/proc/self/status').read_text().splitlines()
    capabilities = [line.split(':', 1)[1].strip() for line in status if line.startswith('CapEff:')]
    if len(capabilities) != 1 or int(capabilities[0], 16) != 0:
        raise Refused('isolation')
    interfaces = set()
    for line in Path('/proc/net/dev').read_text().splitlines()[2:]:
        if ':' in line:
            interfaces.add(line.split(':', 1)[0].strip())
    if interfaces != {'lo'}:
        raise Refused('isolation')
    routes = Path('/proc/net/route').read_text().splitlines()[1:]
    if any(line.split() and line.split()[0] != 'lo' for line in routes):
        raise Refused('isolation')


class ArgCmp(ctypes.Structure):
    _fields_ = [('arg', ctypes.c_uint), ('op', ctypes.c_int),
                ('datum_a', ctypes.c_uint64), ('datum_b', ctypes.c_uint64)]


def restrict_sockets():
    """Deny non-Unix sockets, inbound listeners, namespace and io_uring escape."""
    name = ctypes.util.find_library('seccomp')
    if not name:
        raise Refused('isolation')
    lib = ctypes.CDLL(name, use_errno=True)
    lib.seccomp_init.argtypes = [ctypes.c_uint32]
    lib.seccomp_init.restype = ctypes.c_void_p
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_syscall_resolve_name.restype = ctypes.c_int
    lib.seccomp_rule_add_array.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int,
                                          ctypes.c_uint, ctypes.POINTER(ArgCmp)]
    lib.seccomp_load.argtypes = [ctypes.c_void_p]
    lib.seccomp_release.argtypes = [ctypes.c_void_p]
    ctx = lib.seccomp_init(0x7fff0000)  # SCMP_ACT_ALLOW
    if not ctx:
        raise Refused('isolation')
    try:
        deny = 0x00050000 | errno.EPERM
        for syscall in ('bind', 'listen', 'setns', 'unshare', 'setsid', 'setpgid',
                        'ptrace', 'io_uring_setup', 'io_uring_enter', 'io_uring_register'):
            number = lib.seccomp_syscall_resolve_name(syscall.encode())
            if number >= 0 and lib.seccomp_rule_add_array(ctx, deny, number, 0, None):
                raise Refused('isolation')
        for syscall in ('socket', 'socketpair'):
            number = lib.seccomp_syscall_resolve_name(syscall.encode())
            # SCMP_CMP_NE; only AF_UNIX is needed for the private PG socket.
            cmp = ArgCmp(0, 1, socket.AF_UNIX, 0)
            if number < 0 or lib.seccomp_rule_add_array(ctx, deny, number, 1, ctypes.byref(cmp)):
                raise Refused('isolation')
        if lib.seccomp_load(ctx):
            raise Refused('isolation')
    finally:
        lib.seccomp_release(ctx)
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    except PermissionError:
        return
    else:
        probe.close()
        raise Refused('isolation')


def validate(config):
    if not isinstance(config, dict) or set(config) - {'databases', 'socket_dir', 'port', 'db_user',
            'db_password', 'addons_path', 'data_dir', 'python_path', 'timeout_seconds'}:
        raise Refused('input')
    dbs = config.get('databases')
    if (not isinstance(dbs, list) or not 1 <= len(dbs) <= 100 or
        any(not isinstance(d, str) or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.\-$]{0,62}', d) for d in dbs) or len(set(dbs)) != len(dbs)):
        raise Refused('input')
    for key in ('socket_dir', 'data_dir', 'addons_path'):
        if not isinstance(config.get(key), str) or not config[key].startswith('/') or '\x00' in config[key] or len(config[key]) > 4096:
            raise Refused('input')
    if not Path(config['socket_dir']).is_dir() or not Path(config['data_dir']).is_dir():
        raise Refused('input')
    if Path(config['socket_dir']).is_symlink() or Path(config['data_dir']).is_symlink():
        raise Refused('input')
    if not isinstance(config.get('db_user'), str) or not config['db_user'] or '\x00' in config['db_user'] or len(config['db_user']) > 256:
        raise Refused('input')
    if not isinstance(config.get('db_password', ''), str) or '\x00' in config.get('db_password', '') or len(config.get('db_password', '')) > 4096:
        raise Refused('input')
    if not isinstance(config.get('python_path', ''), str) or '\x00' in config.get('python_path', '') or len(config.get('python_path', '')) > 4096:
        raise Refused('input')
    if config.get('python_path') and (not config['python_path'].startswith('/') or not Path(config['python_path']).is_dir()):
        raise Refused('input')
    if type(config.get('port')) is not int or not 1 <= config['port'] <= 65535:
        raise Refused('input')
    if type(config.get('timeout_seconds')) is not int or not 1 <= config['timeout_seconds'] <= 600:
        raise Refused('input')
    return config


def role_preflight(cursor):
    """Conservative indicators only; a passing row never authorizes ORM execution."""
    cursor.execute("""
        SELECT current_setting('server_version_num')::int / 10000 = 17,
          NOT (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls),
          NOT EXISTS (SELECT 1 FROM pg_auth_members m WHERE m.member=r.oid),
          NOT pg_has_role(current_user, d.datdba, 'USAGE'),
          NOT has_database_privilege(current_user, d.oid, 'CREATE'),
          NOT EXISTS (SELECT 1 FROM pg_namespace n
            WHERE has_schema_privilege(current_user, n.oid, 'CREATE')),
          NOT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
              AND ((c.relkind IN ('r','p','v','m','f') AND
                (has_any_column_privilege(current_user,c.oid,'INSERT') OR
                 has_any_column_privilege(current_user,c.oid,'UPDATE') OR
                 has_table_privilege(current_user,c.oid,'DELETE') OR
                 has_table_privilege(current_user,c.oid,'TRUNCATE'))) OR
               (c.relkind='S' AND (has_sequence_privilege(current_user,c.oid,'USAGE') OR
                                  has_sequence_privilege(current_user,c.oid,'UPDATE'))))),
          NOT EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
            WHERE n.nspname <> 'pg_catalog'
              AND (p.prosecdef OR p.provolatile = 'v')
              AND has_function_privilege(current_user,p.oid,'EXECUTE'))
        FROM pg_roles r JOIN pg_database d ON d.datname=current_database()
        WHERE r.rolname=current_user
    """)
    return cursor.fetchone()


def probe_orm(config, db):
    # Deliberate unconditional gate: flags and ACL checks cannot prove that
    # addon/native code or database functions are harmless. Do not connect,
    # import Odoo, inspect input data, or offer a runtime bypass. The isolated
    # role_preflight is exercised against disposable synthetic PG in tests.
    return 'safety'


def worker():
    result_fd = int(sys.argv[2])
    try:
        expected_parent = int(sys.argv[3])
        libc = ctypes.CDLL(None, use_errno=True)
        # If the launcher dies, kill this worker even before Odoo imports.
        if os.getppid() != expected_parent or libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0 or os.getppid() != expected_parent:
            raise Refused('isolation')
        require_isolation()
        payload = json.load(sys.stdin)
        config = validate(payload['config'])
        db = payload['db']
        if db not in config['databases']:
            raise Refused('input')
        restrict_sockets()
        status = probe_orm(config, db)
    except BaseException as exc:
        status = 'isolation' if isinstance(exc, Refused) and str(exc) == 'isolation' else 'worker'
    try:
        os.write(result_fd, status.encode('ascii'))
    finally:
        os.close(result_fd)
    # Parent terminates the whole process group while its leader is alive.
    while True:
        signal.pause()


def run_one(config, db):
    rfd, wfd = os.pipe()
    env = {'PATH': '/usr/bin:/bin', 'HOME': config['data_dir'], 'LANG': 'C.UTF-8',
           'PGOPTIONS': '-c default_transaction_read_only=on -c statement_timeout=60000'}
    child = None
    try:
        child = subprocess.Popen([sys.executable, '-I', str(Path(__file__).resolve()), '--worker', str(wfd), str(os.getpid())],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            close_fds=True, pass_fds=(wfd,), start_new_session=True, env=env)
        os.close(wfd)
        wfd = -1
        payload = json.dumps({'config': {**config, 'databases': [db]}, 'db': db}).encode()
        os.set_blocking(child.stdin.fileno(), False)
        deadline = time.monotonic() + config['timeout_seconds']
        with selectors.DefaultSelector() as selector:
            selector.register(rfd, selectors.EVENT_READ)
            selector.register(child.stdin, selectors.EVENT_WRITE)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return 'timeout'
                for key, _ in selector.select(remaining):
                    if key.fd == rfd:
                        category = os.read(rfd, 32).decode('ascii', errors='ignore')
                        return category if category in CATEGORIES else 'worker'
                    sent = os.write(child.stdin.fileno(), payload)
                    payload = payload[sent:]
                    if not payload:
                        selector.unregister(child.stdin)
                        child.stdin.close()
    except (OSError, ValueError, subprocess.SubprocessError):
        return 'worker'
    finally:
        cleanup_failed = False
        if child is not None:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cleanup_failed = True
        os.close(rfd)
        if wfd >= 0:
            os.close(wfd)
        if cleanup_failed:
            return 'worker'


def read_input():
    try:
        fd = sys.stdin.fileno()
    except (OSError, ValueError):
        return sys.stdin.buffer.read(MAX_INPUT + 1)
    deadline = time.monotonic() + 10
    chunks = bytearray()
    while len(chunks) <= MAX_INPUT:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
            raise Refused('input')
        part = os.read(fd, min(8192, MAX_INPUT + 1 - len(chunks)))
        if not part:
            break
        chunks.extend(part)
    return bytes(chunks)


def main():
    try:
        raw = read_input()
        if len(raw) > MAX_INPUT:
            raise Refused('input')
        config = validate(json.loads(raw))
        require_isolation()
        counts = {category: 0 for category in sorted(CATEGORIES)}
        deadline = time.monotonic() + min(600, config['timeout_seconds'] * len(config['databases']))
        started = 0
        for db in config['databases']:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                counts['timeout'] += len(config['databases']) - started
                break
            started += 1
            per_db = min(config['timeout_seconds'], math.ceil(remaining))
            counts[run_one({**config, 'timeout_seconds': per_db}, db)] += 1
        print(json.dumps({'status': 'ok' if counts['ok'] == len(config['databases']) else 'failed',
                          'databases_requested': len(config['databases']),
                          'databases_checked': started, 'categories': counts}))
        return 0 if counts['ok'] == len(config['databases']) else 1
    except BaseException as exc:
        reason = str(exc) if isinstance(exc, Refused) and str(exc) in ('input', 'isolation') else 'worker'
        print(json.dumps({'status': 'refused', 'reason': reason}))
        return 1


if __name__ == '__main__':
    if len(sys.argv) == 4 and sys.argv[1] == '--worker':
        worker()
    else:
        sys.exit(main())
