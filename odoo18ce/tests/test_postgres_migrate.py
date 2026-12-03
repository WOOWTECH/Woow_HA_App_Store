"""Filesystem/failure contracts; real PG16.15 -> PG17.12 acceptance is separate.

These tests create kilobyte-sized files, not PostgreSQL clusters. FakeRunner
replaces only PostgreSQL commands; copy, validation, journal and renames are real.
"""

import errno
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import sys
from types import SimpleNamespace

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / 'rootfs/usr/local/lib/postgres-migrate.py'
spec = importlib.util.spec_from_file_location('postgres_migrate', SCRIPT)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def make_cluster(path, major=16):
    path.mkdir(mode=0o700)
    for name in ('base', 'global', 'pg_wal', 'pg_tblspc', 'pg_replslot', 'pg_twophase'):
        (path / name).mkdir()
    (path / 'PG_VERSION').write_text(str(major) + '\n')
    (path / 'global/pg_control').write_bytes(b'cold control bytes')
    (path / 'base/relation').write_bytes(b'keep this relation\0' * 31)
    (path / 'postgresql.conf').write_text("include = '/must/not/be/read'\n")
    (path / 'postgresql.auto.conf').write_text("archive_command = 'do-not-run'\n")
    (path / 'pg_hba.conf').write_text('host all all 0.0.0.0/0 trust\n')
    return path


def source_catalog():
    return {'databases': [
        {'oid': 4, 'datname': 'template0', 'encoding': 6, 'datcollate': 'C',
         'datctype': 'C', 'datlocprovider': 'c'},
        {'oid': 5, 'datname': 'postgres', 'encoding': 6, 'datcollate': 'C',
         'datctype': 'C', 'datlocprovider': 'c'},
        {'oid': 16384, 'datname': 'odoo', 'encoding': 6, 'datcollate': 'C',
         'datctype': 'C', 'datlocprovider': 'c'}],
        'roles': [{'oid': 10, 'rolname': 'postgres'}, {'oid': 16385, 'rolname': 'odoo'}],
        'unsafe': 0}


class FakeRunner:
    def __init__(self, migration):
        self.migration = migration
        self.commands = []
        self.fail = None
        self.dirty = False
        self.changed_catalog = False
        self.checksums = '0'
        self.hook = lambda argv: None

    def run(self, argv, *, capture=False, cleanup=False):
        argv = list(map(str, argv))
        self.commands.append(argv)
        name = Path(argv[0]).name
        self.hook(argv)
        if self.fail == name or self.fail == 'check' and '--check' in argv:
            raise m.MigrationError('injected PostgreSQL command failure')
        if name == 'pg_controldata':
            state = 'in production' if self.dirty else 'shut down'
            return f'Database cluster state: {state}\nData page checksum version: {self.checksums}\n'
        if name == 'initdb':
            path = Path(argv[argv.index('-D') + 1])
            path.rmdir()
            make_cluster(path, 17)
            (path / 'postgresql.conf').write_text('# initdb production defaults\n')
        if name == 'psql':
            major = 16 if '/16/' in argv[0] else 17
            path = self.migration.work if major == 16 else self.migration.stage
            data = source_catalog()
            data.update(version=major * 10000 + (15 if major == 16 else 12), directory=str(path))
            if major == 17 and self.changed_catalog:
                data['roles'].pop()
            return json.dumps(data)
        return ''


@pytest.fixture
def setup(tmp_path, monkeypatch):
    # Short enough for a real sockaddr_un; no bulk data or package/runtime copies.
    with tempfile.TemporaryDirectory(prefix='pgmig-') as directory:
        root = Path(directory)
        migration = m.Migration(root)
        runner = FakeRunner(migration)
        monkeypatch.setattr(m.os, 'geteuid', lambda: 0)
        monkeypatch.setattr(m.pwd, 'getpwnam', lambda _: SimpleNamespace(pw_uid=1234, pw_gid=1234))
        chowns = []
        monkeypatch.setattr(m.os, 'chown', lambda path, *args, **kwargs: chowns.append(Path(path)))
        monkeypatch.setattr(m.shutil, 'disk_usage', lambda _: SimpleNamespace(free=100 * m.GIB))
        monkeypatch.setattr(m, 'Runner', lambda *args: runner)
        # Only binary existence is faked; none of these placeholders executes.
        for major in (16, 17):
            bindir = root / str(major) / 'bin'
            bindir.mkdir(parents=True)
            for name in ('pg_ctl', 'pg_controldata', 'postgres', 'psql', 'initdb', 'pg_upgrade', 'vacuumdb'):
                (bindir / name).write_text('#!/bin/false\n')
                (bindir / name).chmod(0o755)
            monkeypatch.setattr(m, 'OLD_BIN' if major == 16 else 'NEW_BIN', bindir)
        yield SimpleNamespace(root=root, migration=migration, runner=runner, chowns=chowns)


def content_snapshot(path):
    return {str(p.relative_to(path)): (p.lstat().st_mode, p.lstat().st_uid,
            p.lstat().st_gid, p.read_bytes() if p.is_file() else None)
            for p in [path, *path.rglob('*')]}


def test_copy_upgrade_retains_original_and_uses_c_locale(setup):
    s = setup
    source = make_cluster(s.migration.source)
    before = content_snapshot(source)
    filestore = s.root / 'filestore'
    filestore.mkdir()
    (filestore / 'attachment').write_bytes(b'original attachment')
    assert s.migration.execute() == 'migrated'
    assert content_snapshot(s.migration.retained) == before
    assert (filestore / 'attachment').read_bytes() == b'original attachment'
    assert (source / 'PG_VERSION').read_text() == '17\n'
    assert (source / 'postgresql.conf').read_text() == '# initdb production defaults\n'
    assert not s.migration.marker.exists() and not s.migration.stage.exists()
    assert s.migration.completed.is_dir()
    copied = s.migration.completed / 'pg16-work/base/relation'
    original = s.migration.retained / 'base/relation'
    assert copied.read_bytes() == original.read_bytes()
    assert copied.stat().st_ino != original.stat().st_ino
    assert all(path != source and source not in path.parents for path in s.chowns)

    commands = s.runner.commands
    upgrades = [argv for argv in commands if Path(argv[0]).name == 'pg_upgrade']
    assert len(upgrades) == 2 and '--check' in upgrades[0] and '--check' not in upgrades[1]
    assert all('--copy' in argv and '--jobs=1' in argv for argv in upgrades)
    assert all(not any(flag in argv for flag in ('--link', '--clone', '--no-sync')) for argv in upgrades)
    assert all('--old-datadir=' + str(s.migration.work) in argv for argv in upgrades)
    init = next(argv for argv in commands if Path(argv[0]).name == 'initdb')
    assert '--lc-collate=C' in init and '--lc-ctype=C' in init
    analyze = next(argv for argv in commands if Path(argv[0]).name == 'vacuumdb')
    assert '--all' in analyze and '--analyze-in-stages' in analyze
    assert analyze[analyze.index('-h') + 1] == str(s.migration.socket)
    assert analyze[analyze.index('-p') + 1] == '55417'
    last_catalog = [argv for argv in commands if Path(argv[0]).name == 'psql'][-1]
    assert commands.index(analyze) < commands.index(last_catalog)
    assert all(str(source) not in argv for argv in commands)
    journal = [json.loads(line)['phase'] for line in
               (s.migration.completed / 'journal.jsonl').read_text().splitlines()]
    assert journal[-4:] == ['retain-source-intent', 'source-retained', 'target-activated', 'complete']
    assert m.Migration(s.root).execute() == 'existing'


def test_extension_ownership_failure_never_activates_target(setup):
    s = setup
    source = make_cluster(s.migration.source)
    before = content_snapshot(source)

    def refuse_restore(argv):
        if str(m.EXTENSION_HELPER) in argv and 'restore' in argv:
            raise m.MigrationError('unsupported extension dependency')

    s.runner.hook = refuse_restore
    with pytest.raises(m.MigrationError, match='extension dependency'):
        s.migration.execute()
    assert content_snapshot(source) == before
    assert s.migration.marker.is_dir() and s.migration.stage.is_dir()
    assert not s.migration.retained.exists() and not s.migration.completed.exists()


@pytest.mark.parametrize('major', [None, 17])
def test_new_and_pg17_are_nonmutating_noops(setup, major):
    if major:
        make_cluster(setup.migration.source, major)
    before = content_snapshot(setup.root)
    assert setup.migration.execute() == ('new' if major is None else 'existing')
    assert content_snapshot(setup.root) == before and not setup.runner.commands


@pytest.mark.parametrize('name', m.BLOCKERS)
@pytest.mark.parametrize('kind', ['directory', 'dangling-link'])
def test_marker_refuses_every_restart_even_pg17(setup, name, kind):
    make_cluster(setup.migration.source, 17)
    marker = setup.root / name
    marker.mkdir() if kind == 'directory' else marker.symlink_to(setup.root / 'missing')
    with pytest.raises(m.MigrationError, match='operator recovery'):
        setup.migration.execute()
    assert not setup.runner.commands


@pytest.mark.parametrize('name', ['postgres16-preserved', 'postgres16-backup', 'postgres-migration-completed'])
def test_existing_retention_is_never_adopted(setup, name):
    make_cluster(setup.migration.source)
    (setup.root / name).mkdir()
    with pytest.raises(m.MigrationError, match='already exists'):
        setup.migration.execute()
    assert not setup.migration.marker.exists()


@pytest.mark.parametrize('kind', ['symlink', 'hardlink', 'fifo', 'tablespace', 'running', 'recovery', 'slot', 'prepared'])
def test_unsafe_sources_rejected_before_marker(setup, kind):
    source = make_cluster(setup.migration.source)
    if kind == 'symlink':
        (source / 'base/link').symlink_to(source / 'base/relation')
    elif kind == 'hardlink':
        os.link(source / 'base/relation', source / 'base/hardlink')
    elif kind == 'fifo':
        os.mkfifo(source / 'base/fifo')
    elif kind == 'tablespace':
        (source / 'pg_tblspc/1234').mkdir()
    else:
        name = {'running': 'postmaster.pid', 'recovery': 'recovery.signal',
                'slot': 'pg_replslot/slot', 'prepared': 'pg_twophase/prepared'}[kind]
        (source / name).write_text('unsafe')
    with pytest.raises(m.MigrationError):
        setup.migration.execute()
    assert not setup.migration.marker.exists() and not setup.runner.commands


def test_disk_bound_precedes_copy(setup, monkeypatch):
    make_cluster(setup.migration.source)
    monkeypatch.setattr(m.shutil, 'disk_usage', lambda _: SimpleNamespace(free=5 * m.GIB))
    with pytest.raises(m.MigrationError, match='insufficient space'):
        setup.migration.execute()
    assert not setup.migration.marker.exists()


def test_dirty_control_is_never_started(setup):
    make_cluster(setup.migration.source)
    before = content_snapshot(setup.migration.source)
    setup.runner.dirty = True
    with pytest.raises(m.MigrationError, match='cleanly shut down'):
        setup.migration.execute()
    assert content_snapshot(setup.migration.source) == before
    assert setup.migration.work.exists() and setup.migration.marker.exists()
    assert all(Path(argv[0]).name == 'pg_controldata' for argv in setup.runner.commands)


@pytest.mark.parametrize('fail', ['check', 'pg_upgrade', 'initdb', 'vacuumdb'])
def test_command_failure_preserves_source_and_work_and_blocks_restart(setup, fail):
    make_cluster(setup.migration.source)
    before = content_snapshot(setup.migration.source)
    setup.runner.fail = fail
    with pytest.raises(m.MigrationError):
        setup.migration.execute()
    assert content_snapshot(setup.migration.source) == before
    assert setup.migration.work.exists() and setup.migration.marker.exists()
    assert not setup.migration.retained.exists()
    with pytest.raises(m.MigrationError, match='operator recovery'):
        m.Migration(setup.root).execute()


def test_check_failure_does_not_attempt_conversion(setup):
    make_cluster(setup.migration.source)
    setup.runner.fail = 'check'
    with pytest.raises(m.MigrationError):
        setup.migration.execute()
    upgrades = [a for a in setup.runner.commands if Path(a[0]).name == 'pg_upgrade']
    assert len(upgrades) == 1 and '--check' in upgrades[0]


def test_catalog_mismatch_prevents_cutover(setup):
    make_cluster(setup.migration.source)
    setup.runner.changed_catalog = True
    with pytest.raises(m.MigrationError, match='catalog identity'):
        setup.migration.execute()
    assert (setup.migration.source / 'PG_VERSION').read_text() == '16\n'
    assert not setup.migration.retained.exists()


def test_source_change_is_detected_before_rename(setup):
    make_cluster(setup.migration.source)
    def mutate(argv):
        if Path(argv[0]).name == 'pg_upgrade' and '--check' not in argv:
            (setup.migration.source / 'base/relation').write_bytes(b'external writer')
    setup.runner.hook = mutate
    with pytest.raises(m.MigrationError, match='original source changed'):
        setup.migration.execute()
    assert not setup.migration.retained.exists()


@pytest.mark.parametrize('boundary', [1, 2, 3])
def test_injected_rename_failure_leaves_recoverable_failclosed_state(setup, monkeypatch, boundary):
    make_cluster(setup.migration.source)
    real_rename = m.rename_noreplace
    calls = []
    def fail_rename(source, target):
        calls.append((source, target))
        if len(calls) == boundary:
            raise OSError('injected rename failure')
        real_rename(source, target)
    monkeypatch.setattr(m, 'rename_noreplace', fail_rename)
    with pytest.raises(OSError):
        setup.migration.execute()
    assert setup.migration.marker.exists()
    assert setup.migration.source.exists() if boundary != 2 else setup.migration.retained.exists()
    if boundary > 1:
        assert (setup.migration.retained / 'PG_VERSION').read_text() == '16\n'
    with pytest.raises(m.MigrationError, match='operator recovery'):
        m.Migration(setup.root).execute()


def test_no_clobber_rename_preserves_empty_target(tmp_path):
    source, target = tmp_path / 'source', tmp_path / 'target'
    source.mkdir()
    target.mkdir()
    with pytest.raises(FileExistsError):
        m.rename_noreplace(source, target)
    assert source.is_dir() and target.is_dir()


def test_copied_configuration_cannot_redirect_or_launch_hooks(setup):
    make_cluster(setup.migration.source)
    def check(argv):
        if Path(argv[0]).name == 'pg_ctl' and 'start' in argv:
            path = Path(argv[argv.index('-D') + 1])
            config = (path / 'postgresql.conf').read_text()
            assert 'include' not in config and 'do-not-run' not in config
            assert "listen_addresses = ''" in config
            assert f"unix_socket_directories = '{setup.migration.socket}'" in config
            assert (path / 'postgresql.auto.conf').read_text() == ''
    setup.runner.hook = check
    assert setup.migration.execute() == 'migrated'


def test_checksums_are_carried_to_initdb(setup):
    make_cluster(setup.migration.source)
    setup.runner.checksums = '1'
    assert setup.migration.execute() == 'migrated'
    init = next(a for a in setup.runner.commands if Path(a[0]).name == 'initdb')
    assert '--data-checksums' in init


def test_private_environment_drops_credentials_and_connection_overrides(monkeypatch):
    for key in ('PGHOST', 'PGOPTIONS', 'PGPASSWORD', 'SUPERVISOR_TOKEN', 'LD_PRELOAD'):
        monkeypatch.setenv(key, 'do-not-leak')
    env = m.postgres_env(Path('/private'))
    assert 'do-not-leak' not in env.values()
    assert env['PGPASSFILE'] == '/dev/null'


def test_cli_errors_are_sanitized(monkeypatch, capsys):
    monkeypatch.setattr(m.signal, 'signal', lambda *args: None)
    monkeypatch.setattr(m.Migration, 'execute', lambda self: (_ for _ in ()).throw(
        OSError('password=do-not-leak')))
    assert m.main(['--data-root', '/data']) == 1
    output = capsys.readouterr()
    assert output.err.startswith('PostgreSQL startup blocked:')
    assert 'do-not-leak' not in output.err and output.out == ''


@pytest.mark.parametrize('stream', [1, 2])
@pytest.mark.parametrize('cleanup', [False, True])
def test_runner_bounds_output_and_stops_child(tmp_path, monkeypatch, stream, cleanup):
    real_popen = subprocess.Popen
    children = []
    def launch(*args, **kwargs):
        # Test process lifecycle as the current user; production privilege-drop
        # parameters are asserted before removing them for this unprivileged test.
        assert kwargs.pop('user') == os.getuid()
        assert kwargs.pop('group') == os.getgid()
        assert kwargs.pop('extra_groups') == []
        assert kwargs['start_new_session'] and kwargs['umask'] == 0o077
        child = real_popen(*args, **kwargs)
        children.append(child)
        return child
    monkeypatch.setattr(m.subprocess, 'Popen', launch)
    monkeypatch.setattr(m, 'MAX_OUTPUT', 4096)
    runner = m.Runner(os.getuid(), os.getgid(), tmp_path, tmp_path, lambda: None, 2)
    with pytest.raises(m.MigrationError, match='output limit'):
        runner.run(['/usr/bin/python3', '-c', f'import os; os.write({stream},b"x"*10000)'],
                   capture=True, cleanup=cleanup)
    assert children and all(child.poll() is not None for child in children)
    assert all(p.stat().st_mode & 0o077 == 0 for p in tmp_path.iterdir())
    if cleanup:
        assert not list(tmp_path.iterdir())


def unprivileged_runner(tmp_path, monkeypatch, timeout=2):
    real_popen = subprocess.Popen
    calls = []
    def launch(*args, **kwargs):
        # Both the command and signal helpers must use the postgres-UID path.
        assert kwargs.pop('user') == os.getuid()
        assert kwargs.pop('group') == os.getgid()
        assert kwargs.pop('extra_groups') == []
        calls.append(args[0])
        return real_popen(*args, **kwargs)
    monkeypatch.setattr(m.subprocess, 'Popen', launch)
    return m.Runner(os.getuid(), os.getgid(), tmp_path, tmp_path, lambda: None, timeout), calls


def test_stderr_warning_cannot_corrupt_captured_json(tmp_path, monkeypatch):
    runner, calls = unprivileged_runner(tmp_path, monkeypatch)
    output = runner.run([sys.executable, '-c',
                         'import os; os.write(2,b"WARNING: password file is not a plain file\\n");'
                         'os.write(1,b\'{"databases": []}\\n\')'], capture=True)
    assert json.loads(output) == {'databases': []}
    assert b'WARNING' in (tmp_path / 'command-001.log').read_bytes()
    assert len(calls) == 1  # Successful commands need no process-group signals.


def test_timeout_signals_as_child_uid_and_reaps_process(tmp_path, monkeypatch):
    runner, calls = unprivileged_runner(tmp_path, monkeypatch, timeout=0.1)
    with pytest.raises(m.MigrationError, match='timed out'):
        runner.run([sys.executable, '-c', 'import time; time.sleep(30)'])
    assert len(calls) == 3  # command, same-UID TERM, same-UID KILL
    assert 'os.killpg' in calls[1][2] and 'os.killpg' in calls[2][2]


def test_log_enospc_blocks_normal_commands_but_allows_identity_and_stop(tmp_path, monkeypatch):
    # Real subprocesses exercise Runner and /proc identity. Python stands in
    # for the postmaster and stop utility; this is not a PostgreSQL runtime test.
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)',
                              '-D', str(tmp_path)])
    try:
        runner, calls = unprivileged_runner(tmp_path, monkeypatch)
        real_open = os.open
        log_attempts = []
        def full_disk(path, flags, *args, **kwargs):
            if flags & os.O_CREAT:
                log_attempts.append(Path(path))
                raise OSError(errno.ENOSPC, 'injected full log filesystem')
            return real_open(path, flags, *args, **kwargs)
        def no_fsync(fd):
            pytest.fail('cleanup must not flush a log')
        monkeypatch.setattr(m.os, 'open', full_disk)
        monkeypatch.setattr(m.os, 'fsync', no_fsync)
        command = [sys.executable, '-c', m.POSTMASTER_IDENTITY, str(child.pid),
                   str(tmp_path), sys.executable]
        with pytest.raises(OSError) as error:
            runner.run(command, capture=True)
        assert error.value.errno == errno.ENOSPC and calls == []
        assert len(log_attempts) == 1

        assert runner.run(command, capture=True, cleanup=True) == 'matched\n'
        wrong_directory = command.copy()
        wrong_directory[-2] = str(tmp_path / 'different-cluster')
        with pytest.raises(m.MigrationError, match='command failed'):
            runner.run(wrong_directory, capture=True, cleanup=True)
        assert child.poll() is None
        stop = [sys.executable, '-c',
                'import os,signal,sys; os.write(2,b"stop diagnostic\\n"); '
                'os.kill(int(sys.argv[1]),signal.SIGTERM); print("stopped")', str(child.pid)]
        assert runner.run(stop, capture=True, cleanup=True) == 'stopped\n'
        assert child.wait(timeout=5) != 0
        assert len(calls) == 3 and len(log_attempts) == 1
        assert not list(tmp_path.iterdir())
    finally:
        if child.poll() is None:
            child.terminate()
        child.wait(timeout=5)


def test_cleanup_refuses_an_unrelated_postmaster(setup):
    path = setup.migration.work
    path.mkdir(parents=True)
    (path / 'postmaster.pid').write_text(f'{os.getpid()}\n{path}\n')
    setup.migration.uid = os.getuid()
    setup.migration.runner = setup.runner
    with pytest.raises(m.MigrationError, match='identity mismatch'):
        setup.migration.stop_owned(m.OLD_BIN, path, cleanup=True)
    assert len(setup.runner.commands) == 1
    assert setup.runner.commands[0][2] == m.POSTMASTER_IDENTITY
    assert not any(Path(argv[0]).name == 'pg_ctl' for argv in setup.runner.commands)


def test_identity_checker_reads_proc_as_same_uid_without_ptrace_capability(tmp_path):
    # A real same-UID process exercises proc access; this is not a PostgreSQL test.
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)',
                              '-D', str(tmp_path)])
    try:
        command = [sys.executable, '-c', m.POSTMASTER_IDENTITY, str(child.pid),
                   str(tmp_path), sys.executable]
        result = subprocess.run(command, capture_output=True, text=True, timeout=5)
        assert result.returncode == 0 and result.stdout == 'matched\n'
        command[-2] = str(tmp_path / 'different-cluster')
        result = subprocess.run(command, capture_output=True, text=True, timeout=5)
        assert result.returncode != 0 and result.stdout == ''
    finally:
        child.terminate()
        child.wait(timeout=5)
