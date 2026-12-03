"""Run real init/traps and /proc checks with tiny, owned PostgreSQL stand-ins.

No PostgreSQL server or cluster is created. Each test records its child PIDs
under tmp_path and terminates only those children during teardown.
"""
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
INIT = ROOT / "rootfs/etc/cont-init.d/00-postgres-init.sh"
GATE = ROOT / "rootfs/usr/local/lib/postgres-layout.sh"

SERVER = r'''
import os, pathlib, signal, sys, time
data = pathlib.Path(sys.argv[sys.argv.index('-D') + 1])
pidfile = data / 'postmaster.pid'
pidfile.write_text(str(os.getpid()) + '\n' + str(data) + '\n')
def stop(signum, frame):
    pidfile.unlink(missing_ok=True)
    sys.exit(0)
signal.signal(signal.SIGINT, stop)
signal.signal(signal.SIGQUIT, stop)
while True:
    time.sleep(0.1)
'''

CTL = r'''
import json, os, pathlib, shlex, signal, subprocess, sys, time
data = pathlib.Path(sys.argv[sys.argv.index('-D') + 1])
pidfile = data / 'postmaster.pid'
events = pathlib.Path(os.environ['INIT_TEST_EVENTS'])
def event(value):
    with events.open('a') as stream:
        stream.write(value + '\n')
assert (data.parent / 'postgres-init-in-progress').is_dir()
if 'start' in sys.argv:
    event('start')
    if pidfile.exists() or os.environ.get('INIT_TEST_START') == 'no-server':
        sys.exit(71)
    options = shlex.split(sys.argv[sys.argv.index('-o') + 1])
    if os.environ.get('INIT_TEST_START') == 'wrong-token':
        options = ['-c', 'cluster_name=unrelated']
    child = subprocess.Popen([str(pathlib.Path(__file__).with_name('postgres')), '-c',
                              os.environ['INIT_TEST_SERVER'], '-D', str(data), *options],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
    with pathlib.Path(os.environ['INIT_TEST_PIDS']).open('a') as stream:
        stream.write(json.dumps(child.pid) + '\n')
    for _ in range(200):
        if pidfile.exists():
            break
        time.sleep(0.01)
    else:
        raise RuntimeError('stand-in failed to start')
    if os.environ.get('INIT_TEST_START') == 'TERM':
        os.kill(os.getppid(), signal.SIGTERM)
    if os.environ.get('INIT_TEST_START') in ('failed', 'wrong-token'):
        sys.exit(71)
else:
    mode = sys.argv[sys.argv.index('-m') + 1]
    event('stop-' + mode)
    failure = os.environ.get('INIT_TEST_STOP')
    if failure == 'replace-fast' and mode == 'fast':
        pidfile.write_text(pidfile.read_text().splitlines()[0] + '\n/unrelated\n')
        sys.exit(72)
    if failure == 'all' or failure == mode:
        sys.exit(72)
    pid = int(pidfile.read_text().splitlines()[0])
    os.kill(pid, signal.SIGINT if mode == 'fast' else signal.SIGQUIT)
    for _ in range(200):
        if not pidfile.exists():
            sys.exit(0)
        time.sleep(0.01)
    sys.exit(73)
'''

PSQL = r'''
import os, pathlib, signal, sys
sys.stdin.read()
with pathlib.Path(os.environ['INIT_TEST_EVENTS']).open('a') as stream:
    stream.write('role-sync\n')
action = os.environ.get('INIT_TEST_ROLE', 'ok')
if action in ('TERM', 'INT'):
    os.kill(os.getppid(), getattr(signal, 'SIG' + action))
elif action == 'fail':
    sys.exit(74)
elif action == 'wrong-path':
    pidfile = pathlib.Path(os.environ['INIT_TEST_DATA']) / 'postmaster.pid'
    lines = pidfile.read_text().splitlines()
    pidfile.write_text(lines[0] + '\n/unrelated\n')
    sys.exit(74)
elif action == 'symlink':
    pidfile = pathlib.Path(os.environ['INIT_TEST_DATA']) / 'postmaster.pid'
    saved = pidfile.with_name('saved.pid')
    pidfile.rename(saved)
    pidfile.symlink_to(saved)
    sys.exit(74)
elif action == 'wrong-executable':
    executable = pathlib.Path(os.environ['INIT_TEST_PGBIN']) / 'postgres'
    executable.unlink()
    executable.symlink_to('/usr/bin/false')
    sys.exit(74)
'''


def executable(path, body):
    path.write_text(body)
    path.chmod(0o755)


@pytest.fixture
def startup(tmp_path):
    data = tmp_path / 'data'
    pg = data / 'postgres'
    for name in ('global', 'base', 'pg_wal'):
        (pg / name).mkdir(parents=True)
    (pg / 'PG_VERSION').write_text('17\n')
    (pg / 'global/pg_control').write_bytes(b'fixture')
    (pg / 'postgresql.conf').write_text('# fixture\n')
    pg.chmod(0o700)
    binaries = tmp_path / 'bin'
    binaries.mkdir()
    pg_bin = tmp_path / 'pgbin'
    pg_bin.mkdir()
    events, pids = tmp_path / 'events', tmp_path / 'processes.jsonl'
    executable(pg_bin / 'pg_ctl', '#!' + sys.executable + '\n' + CTL)
    (pg_bin / 'postgres').symlink_to(sys.executable)
    executable(binaries / 'psql', '#!' + sys.executable + '\n' + PSQL)
    executable(binaries / 's6-setuidgid', '#!/bin/bash\n'
               '[ "$1" = postgres ] || exit 90\nshift\nexec "$@"\n')
    # Ownership repair is outside this test; do not chown test files or require
    # a local postgres account. Actual identity checks still read same-UID /proc.
    for name in ('chown', 'find'):
        executable(binaries / name, '#!/bin/bash\nexit 0\n')
    executable(binaries / 'sync', '#!/bin/bash\necho sync >> "$INIT_TEST_EVENTS"\n'
               'if [ "${INIT_TEST_SYNC_FAIL:-}" = 2 ] && '
               '[ "$(grep -c "^sync$" "$INIT_TEST_EVENTS")" = 2 ]; then exit 75; fi\n')
    envfile = tmp_path / 'bash_env'
    envfile.write_text('bashio::config() { echo fixture; }\n'
                       'bashio::log.info() { :; }\n'
                       'bashio::log.error() { echo "$*" >&2; }\n')
    script = tmp_path / 'init'
    source = INIT.read_text().replace('/data', str(data))
    source = source.replace('/usr/lib/postgresql/17/bin', str(pg_bin))
    script.write_text(source.replace('/usr/local/lib/postgres-layout.sh', str(GATE)))
    env = {**os.environ, 'BASH_ENV': str(envfile),
           'PATH': str(binaries) + os.pathsep + os.environ['PATH'],
           'INIT_TEST_EVENTS': str(events), 'INIT_TEST_PIDS': str(pids),
           'INIT_TEST_DATA': str(pg), 'INIT_TEST_PGBIN': str(pg_bin), 'INIT_TEST_SERVER': SERVER}

    class Startup:
        marker = data / 'postgres-init-in-progress'
        pidfile = pg / 'postmaster.pid'

        def run(self, **options):
            result = subprocess.run(['bash', str(script)], env=env | options,
                                    capture_output=True, text=True, timeout=15, check=False)
            self.events = events.read_text().splitlines() if events.exists() else []
            return result

    try:
        yield Startup()
    finally:
        # Manifest belongs to this test. Check its unique data path in cmdline
        # before terminating a remaining stand-in; never signal unrelated PIDs.
        if pids.exists():
            for line in pids.read_text().splitlines():
                pid = json.loads(line)
                try:
                    args = Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
                    if os.fsencode(pg) in args:
                        os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                except FileNotFoundError:
                    pass


def test_role_sync_failure_stops_temporary_postgres_and_keeps_marker(startup):
    result = startup.run(INIT_TEST_ROLE='fail')
    assert result.returncode == 74
    assert startup.events == ['sync', 'start', 'role-sync', 'stop-fast']
    assert startup.marker.is_dir()
    assert not startup.pidfile.exists()


def test_success_stops_once_before_flush_and_marker_removal(startup):
    result = startup.run()
    assert result.returncode == 0, result.stderr
    assert startup.events == ['sync', 'start', 'role-sync', 'stop-fast', 'sync', 'sync']
    assert not startup.pidfile.exists()
    assert not startup.marker.exists()


def test_failed_start_with_own_detached_server_still_cleans_it(startup):
    result = startup.run(INIT_TEST_START='failed')
    assert result.returncode == 71
    assert startup.events == ['sync', 'start', 'stop-fast']
    assert startup.marker.is_dir()
    assert not startup.pidfile.exists()


@pytest.mark.parametrize('stage,signum,status', [('ROLE', 'TERM', 143), ('ROLE', 'INT', 130),
                                              ('START', 'TERM', 143)])
def test_signal_traps_stop_only_started_server_and_preserve_failure(startup, stage, signum, status):
    result = startup.run(**{'INIT_TEST_' + stage: signum})
    assert result.returncode == status
    assert startup.events[-1] == 'stop-fast'
    assert startup.events.count('stop-fast') == 1
    assert startup.marker.is_dir()
    assert not startup.pidfile.exists()


@pytest.mark.parametrize('state', ['no-server', 'wrong-token'])
def test_unknown_failed_start_never_signals_unidentified_postmaster(startup, state):
    result = startup.run(INIT_TEST_START=state)
    assert result.returncode == 71
    assert startup.events == ['sync', 'start']
    assert startup.marker.is_dir()
    assert 'shutdown unconfirmed' in result.stderr
    assert startup.pidfile.exists() == (state == 'wrong-token')


@pytest.mark.parametrize('state', ['wrong-path', 'symlink', 'wrong-executable'])
def test_pidfile_or_executable_identity_mismatch_refuses_stop(startup, state):
    result = startup.run(INIT_TEST_ROLE=state)
    assert result.returncode == 74
    assert startup.events == ['sync', 'start', 'role-sync']
    assert startup.marker.is_dir()
    assert startup.pidfile.exists()
    assert 'shutdown unconfirmed' in result.stderr


@pytest.mark.parametrize('state', ['regular', 'dangling-link'])
def test_preexisting_pidfile_is_never_adopted_or_signalled(startup, state):
    if state == 'regular':
        startup.pidfile.write_text(f'{os.getpid()}\n{startup.pidfile.parent}\n')
    else:
        startup.pidfile.symlink_to(startup.pidfile.with_name('missing'))
    result = startup.run()
    assert result.returncode != 0
    assert startup.events == ['sync']
    assert startup.marker.is_dir()
    assert os.path.lexists(startup.pidfile)


def test_fast_shutdown_failure_uses_immediate_only_after_identity_recheck(startup):
    result = startup.run(INIT_TEST_ROLE='fail', INIT_TEST_STOP='fast')
    assert result.returncode == 74
    assert startup.events == ['sync', 'start', 'role-sync', 'stop-fast', 'stop-immediate']
    assert startup.marker.is_dir()
    assert not startup.pidfile.exists()


def test_cleanup_failure_retains_marker_and_original_failure_status(startup):
    result = startup.run(INIT_TEST_ROLE='fail', INIT_TEST_STOP='all')
    assert result.returncode == 74
    assert startup.events == ['sync', 'start', 'role-sync', 'stop-fast', 'stop-immediate']
    assert startup.marker.is_dir()
    assert startup.pidfile.exists()
    assert 'shutdown unconfirmed' in result.stderr


def test_failed_normal_stop_cannot_turn_cleanup_success_into_init_success(startup):
    result = startup.run(INIT_TEST_STOP='fast')
    assert result.returncode != 0
    assert startup.events == ['sync', 'start', 'role-sync', 'stop-fast', 'stop-fast', 'stop-immediate']
    assert startup.marker.is_dir()
    assert not startup.pidfile.exists()


def test_changed_identity_after_failed_fast_stop_prevents_immediate_signal(startup):
    result = startup.run(INIT_TEST_ROLE='fail', INIT_TEST_STOP='replace-fast')
    assert result.returncode == 74
    assert startup.events == ['sync', 'start', 'role-sync', 'stop-fast']
    assert startup.marker.is_dir()
    assert startup.pidfile.exists()
    assert 'shutdown unconfirmed' in result.stderr


def test_failed_flush_after_normal_stop_keeps_marker_without_second_cleanup(startup):
    result = startup.run(INIT_TEST_SYNC_FAIL='2')
    assert result.returncode == 75
    assert startup.events == ['sync', 'start', 'role-sync', 'stop-fast', 'sync']
    assert startup.marker.is_dir()
    assert not startup.pidfile.exists()


def test_existing_prewrite_guard_still_precedes_every_side_effect(startup):
    startup.marker.mkdir()
    result = startup.run()
    assert result.returncode != 0
    assert startup.events == []
    assert startup.marker.is_dir()
    assert not startup.pidfile.exists()
