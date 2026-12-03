"""Only temporary SQLite state and synthetic events; never starts PG or Odoo."""
import importlib.util
import json
import os
from pathlib import Path
import signal
import socket
import sqlite3
import subprocess
import sys

import pytest

TOOL = Path(__file__).resolve().parents[1] / 'tools/pg17_synthetic_coordinator.py'
spec = importlib.util.spec_from_file_location('synthetic_coordinator', TOOL)
coordinator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(coordinator)


def create(tmp_path):
    directory = tmp_path / 'synthetic-state'
    state = coordinator.initialize(directory, synthetic_only=True)
    return directory, state


def move(directory, action, state, *, code=''):
    return coordinator.transition(directory, action, state['stage'], state['revision'],
                                  code=code, synthetic_only=True)


def test_default_disabled_and_existing_directories_are_never_adopted(tmp_path):
    directory = tmp_path / 'not-created'
    with pytest.raises(coordinator.Refused):
        coordinator.initialize(directory)
    assert not directory.exists()
    directory.mkdir()
    (directory / 'keep').write_text('synthetic sentinel')
    with pytest.raises(FileExistsError):
        coordinator.initialize(directory, synthetic_only=True)
    assert (directory / 'keep').read_text() == 'synthetic sentinel'


def test_synthetic_path_requires_order_and_never_claims_real_verification(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('external process or socket is forbidden')
    monkeypatch.setattr(socket, 'socket', forbidden)
    monkeypatch.setattr(subprocess, 'Popen', forbidden)
    directory, state = create(tmp_path)
    for stage in coordinator.STAGES:
        assert state['stage'] == stage and state['status'] == 'ready'
        with pytest.raises(coordinator.Refused):
            move(directory, 'simulate_success', state)
        state = move(directory, 'start', state)
        assert coordinator.status(directory) == state
        assert state['status'] == 'in_progress'
        state = move(directory, 'simulate_success', state)
        assert state['real_supervisor_backup_and_restore'] == 'not_verified'
        assert state['real_all_writer_quiescence'] == 'not_verified'
        assert state['real_execution'] == 'disabled'
    assert state['status'] == 'synthetic_complete' and state['revision'] == 2 * len(coordinator.STAGES)
    assert state['backup_scope'] == {'addon_data': 'not_verified', '/share': 'not_verified', '/app_config': 'not_verified'}
    assert state['external_worker'] == 'not_implemented'
    with pytest.raises(coordinator.Refused):
        move(directory, 'start', state)
    assert (directory.stat().st_mode & 0o777) == 0o700
    assert ((directory / 'synthetic-coordinator.sqlite3').stat().st_mode & 0o777) == 0o600


def test_no_real_attestation_or_password_storage_and_failures_are_terminal(tmp_path):
    directory, state = create(tmp_path)
    with pytest.raises(coordinator.Refused):
        coordinator.transition(directory, 'start', state['stage'], 0)
    with pytest.raises(coordinator.Refused):
        coordinator.transition(directory, 'real_backup_verified', state['stage'], 0, synthetic_only=True)
    state = move(directory, 'start', state)
    secret = 'password=synthetic-secret-must-not-be-stored'
    with pytest.raises(coordinator.Refused):
        move(directory, 'fail', state, code=secret)
    state = move(directory, 'fail', state, code='outcome_unknown')
    assert coordinator.status(directory) == state
    assert state['status'] == 'failed' and state['failure_code'] == 'outcome_unknown'
    for action in ('start', 'simulate_success', 'fail'):
        with pytest.raises(coordinator.Refused):
            move(directory, action, state)
    assert secret.encode() not in (directory / 'synthetic-coordinator.sqlite3').read_bytes()


def test_stale_revision_and_wrong_stage_never_advance(tmp_path):
    directory, original = create(tmp_path)
    state = move(directory, 'start', original)
    with pytest.raises(coordinator.Refused, match='stale'):
        move(directory, 'start', original)
    with pytest.raises(coordinator.Refused):
        coordinator.transition(directory, 'simulate_success', coordinator.STAGES[1], state['revision'],
                               synthetic_only=True)
    assert coordinator.status(directory) == state


def test_concurrent_claims_only_one_commits(tmp_path):
    directory, original = create(tmp_path)
    command = [sys.executable, str(TOOL), 'start', '--state-dir', str(directory),
               '--synthetic-only', '--stage', original['stage'], '--revision', '0']
    processes = [subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for _ in range(2)]
    output = [process.communicate(timeout=10) for process in processes]
    assert sorted(process.returncode for process in processes) == [0, 1], output
    state = coordinator.status(directory)
    assert state['revision'] == 1 and state['status'] == 'in_progress'


def test_process_killed_before_commit_rolls_back(tmp_path):
    directory, original = create(tmp_path)
    script = '''
import importlib.util, os, signal, sys
spec = importlib.util.spec_from_file_location('coord', sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
c = m._connect(m._database(sys.argv[2])); c.execute('BEGIN IMMEDIATE')
c.execute('INSERT INTO events VALUES (1, ?, ?, ?, ?)', ('start', m.STAGES[0], 'in_progress', ''))
os.kill(os.getpid(), signal.SIGKILL)
'''
    child = subprocess.run([sys.executable, '-c', script, str(TOOL), str(directory)], timeout=10)
    assert child.returncode == -signal.SIGKILL
    assert coordinator.status(directory) == original
    assert move(directory, 'start', original)['status'] == 'in_progress'


def test_process_killed_after_commit_preserves_unknown_in_progress(tmp_path):
    directory, original = create(tmp_path)
    script = '''
import importlib.util, os, signal, sys
spec = importlib.util.spec_from_file_location('coord', sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
m.transition(sys.argv[2], 'start', m.STAGES[0], 0, synthetic_only=True)
os.kill(os.getpid(), signal.SIGKILL)
'''
    child = subprocess.run([sys.executable, '-c', script, str(TOOL), str(directory)], timeout=10)
    assert child.returncode == -signal.SIGKILL
    state = coordinator.status(directory)
    assert state['revision'] == 1 and state['status'] == 'in_progress'
    with pytest.raises(coordinator.Refused):
        move(directory, 'start', state)
    failed = move(directory, 'fail', state, code='outcome_unknown')
    assert coordinator.status(directory) == failed


def test_cold_backup_submission_and_completion_are_distinct_after_restart(tmp_path):
    directory, state = create(tmp_path)
    state = move(directory, 'start', state)
    state = move(directory, 'simulate_success', state)
    assert state['stage'] == 'cold_backup_submission'
    state = move(directory, 'start', state)
    # No implicit progression or retry when a new process reads persisted state.
    result = subprocess.run([sys.executable, str(TOOL), 'status', '--state-dir', str(directory)],
                            capture_output=True, text=True, check=True, timeout=10)
    assert json.loads(result.stdout) == state
    assert state['status'] == 'in_progress'
    with pytest.raises(coordinator.Refused):
        coordinator.transition(directory, 'start', 'cold_backup_completion_and_restore',
                               state['revision'], synthetic_only=True)
    failed = move(directory, 'fail', state, code='outcome_unknown')
    assert failed['status'] == 'failed'
    assert failed['real_supervisor_backup_and_restore'] == 'not_verified'
    assert failed['backup_scope']['/share'] == failed['backup_scope']['/app_config'] == 'not_verified'


def test_corrupt_history_and_linked_state_refuse_without_repair(tmp_path):
    directory, _ = create(tmp_path)
    db = directory / 'synthetic-coordinator.sqlite3'
    with sqlite3.connect(db) as conn:
        conn.execute('INSERT INTO events VALUES (2, ?, ?, ?, ?)',
                     ('simulate_success', coordinator.STAGES[0], 'ready', ''))
    before = db.read_bytes()
    with pytest.raises(coordinator.Refused):
        coordinator.status(directory)
    with pytest.raises(coordinator.Refused):
        coordinator.transition(directory, 'start', coordinator.STAGES[0], 0, synthetic_only=True)
    assert db.read_bytes() == before
    linked = tmp_path / 'linked'
    linked.symlink_to(directory, target_is_directory=True)
    with pytest.raises(coordinator.Refused):
        coordinator.status(linked)


@pytest.mark.parametrize('extra_schema', [
    "CREATE TRIGGER tamper AFTER INSERT ON events BEGIN DELETE FROM events WHERE revision = NEW.revision; END",
    'CREATE VIEW extra AS SELECT * FROM events',
    'CREATE INDEX extra ON events (stage)',
])
def test_unexpected_schema_is_refused_before_transition(tmp_path, extra_schema):
    directory, original = create(tmp_path)
    db = directory / 'synthetic-coordinator.sqlite3'
    with sqlite3.connect(db) as conn:
        conn.execute(extra_schema)
    before = db.read_bytes()
    with pytest.raises(coordinator.Refused, match='schema'):
        coordinator.status(directory)
    with pytest.raises(coordinator.Refused, match='schema'):
        move(directory, 'start', original)
    assert db.read_bytes() == before


def test_modified_table_definition_is_refused(tmp_path):
    directory, original = create(tmp_path)
    db = directory / 'synthetic-coordinator.sqlite3'
    with sqlite3.connect(db) as conn:
        conn.execute('ALTER TABLE events RENAME TO previous_events')
        conn.execute('CREATE TABLE events (revision INTEGER, action TEXT, stage TEXT, status TEXT, code TEXT)')
        conn.execute('INSERT INTO events SELECT * FROM previous_events')
        conn.execute('DROP TABLE previous_events')
    before = db.read_bytes()
    with pytest.raises(coordinator.Refused, match='schema'):
        move(directory, 'start', original)
    assert db.read_bytes() == before


def test_unexpected_post_insert_history_rolls_back(tmp_path, monkeypatch):
    directory, original = create(tmp_path)
    read_history = coordinator._history
    calls = 0

    def simulate_unexpected_change(conn):
        nonlocal calls
        calls += 1
        if calls == 2:
            conn.execute('DELETE FROM events WHERE revision = 1')
        return read_history(conn)

    with monkeypatch.context() as patch:
        patch.setattr(coordinator, '_history', simulate_unexpected_change)
        with pytest.raises(coordinator.Refused, match='after transition'):
            move(directory, 'start', original)
    assert coordinator.status(directory) == original


def test_cli_never_accepts_real_verification_or_prints_secrets(tmp_path):
    secret = 'password=synthetic-secret'
    result = subprocess.run([sys.executable, str(TOOL), 'init', '--state-dir', str(tmp_path / 'x'),
                             '--failure-code', secret], capture_output=True, text=True)
    assert result.returncode != 0
    assert secret not in result.stdout + result.stderr
    assert not (tmp_path / 'x').exists()
