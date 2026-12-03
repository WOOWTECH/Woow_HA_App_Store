"""Crash recovery tests exercise actual fsync and atomic directory renames."""
import importlib.util
import json
from argparse import Namespace
from pathlib import Path
import signal
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('cutover', ROOT / 'tools/pg17_cutover_candidate.py')
cutover = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cutover)


def make_cluster(path, major):
    (path / 'global').mkdir(parents=True)
    (path / 'base').mkdir()
    (path / 'pg_tblspc').mkdir()
    (path / 'pg_wal').mkdir()
    (path / 'PG_VERSION').write_text(f'{major}\n')
    (path / 'global/pg_control').write_text(f'control for {major}')
    (path / 'payload').write_text(f'preserve {major}')


@pytest.fixture
def setup_cutover(tmp_path):
    data = tmp_path / 'data'
    data.mkdir()
    cutover.create_hold(data)
    make_cluster(data / 'postgres', 16)
    make_cluster(data / 'postgres17-staging', 17)
    bins = {}
    for major in (16, 17):
        directory = tmp_path / f'pg{major}'
        directory.mkdir()
        tool = directory / 'pg_controldata'
        tool.write_text(f'#!/bin/sh\necho "Database system identifier: {major}12345"\necho "Database cluster state: shut down"\n')
        tool.chmod(0o755)
        bins[major] = str(directory)
    def args(action):
        return Namespace(data_dir=str(data), pg16_bin=bins[16], pg17_bin=bins[17],
                         action=action, confirm_backup=True, confirm_data=True, confirm_isolation=True)
    return data, args


def test_explicit_confirmations_are_required_before_any_mutation(setup_cutover):
    data, args = setup_cutover
    for field in ('confirm_backup', 'confirm_data', 'confirm_isolation'):
        value = args('begin')
        setattr(value, field, False)
        with pytest.raises(cutover.Refused):
            cutover.run(value)
        assert not (data / 'postgres-migration').exists()
        assert (data / 'postgres/payload').read_text() == 'preserve 16'


@pytest.mark.parametrize('kind', ['absent', 'symlink', 'writer'])
def test_cutover_requires_hold_and_no_unresolved_writer(setup_cutover, kind):
    data, args = setup_cutover
    hold = data / 'postgres-upgrade-hold'
    if kind != 'writer':
        (hold / 'identity').unlink()
        hold.rmdir()
    if kind == 'symlink':
        hold.symlink_to(data / 'postgres17-staging')
    if kind == 'writer':
        (data / 'postgres-lab-writer-active').mkdir()
    with pytest.raises(cutover.Refused):
        cutover.run(args('begin'))
    assert not (data / 'postgres-migration').exists()
    assert (data / 'postgres/payload').read_text() == 'preserve 16'
    assert (data / 'postgres17-staging/payload').read_text() == 'preserve 17'


@pytest.mark.parametrize('interrupt_after', [1, 2])
@pytest.mark.parametrize('recovery', ['resume', 'rollback'])
def test_interrupted_renames_can_resume_or_restore_without_deleting_data(setup_cutover, monkeypatch, interrupt_after, recovery):
    data, args = setup_cutover
    real = cutover.no_replace_rename
    calls = []
    def interrupted(source, target):
        real(source, target)
        calls.append(target)
        if len(calls) == interrupt_after:
            raise OSError('simulated power interruption')
    monkeypatch.setattr(cutover, 'no_replace_rename', interrupted)
    with pytest.raises(OSError):
        cutover.run(args('begin'))
    assert (data / 'postgres-migration/state.json').exists()
    monkeypatch.setattr(cutover, 'no_replace_rename', real)
    cutover.run(args(recovery))
    if recovery == 'resume':
        assert (data / 'postgres/payload').read_text() == 'preserve 17'
        assert (data / 'postgres16-preserved/payload').read_text() == 'preserve 16'
        assert (data / 'postgres-migration/state.json').exists()
        cutover.run(args('finish'))
        assert not (data / 'postgres-migration').exists()
    else:
        assert (data / 'postgres/payload').read_text() == 'preserve 16'
        assert (data / 'postgres17-staging/payload').read_text() == 'preserve 17'
        assert not (data / 'postgres-migration').exists()


def test_changed_control_file_forbids_rollback_and_finish(setup_cutover):
    data, args = setup_cutover
    cutover.run(args('begin'))
    (data / 'postgres/global/pg_control').write_text('changed after potential startup')
    for action in ('rollback', 'resume', 'finish'):
        with pytest.raises(cutover.Refused):
            cutover.run(args(action))
    assert (data / 'postgres-migration/state.json').exists()
    assert (data / 'postgres16-preserved/payload').read_text() == 'preserve 16'
    assert (data / 'postgres/payload').read_text() == 'preserve 17'


@pytest.mark.parametrize('cluster', ['postgres', 'postgres16-preserved'])
@pytest.mark.parametrize('change', ['modify', 'add', 'delete', 'mode'])
def test_changed_non_control_files_block_all_recovery(setup_cutover, cluster, change):
    data, args = setup_cutover
    cutover.run(args('begin'))
    payload = data / cluster / 'payload'
    if change == 'modify':
        payload.write_text('changed')
    elif change == 'add':
        (data / cluster / 'extra').write_text('new')
    elif change == 'delete':
        payload.unlink()
    else:
        payload.chmod(0o600)
    for action in ('rollback', 'resume', 'finish'):
        with pytest.raises(cutover.Refused, match='contents changed'):
            cutover.run(args(action))
    assert (data / 'postgres-migration/state.json').exists()
    assert (data / 'postgres').is_dir()
    assert (data / 'postgres16-preserved').is_dir()


@pytest.mark.parametrize('kind', ['directory', 'dangling-link'])
@pytest.mark.parametrize('action', ['begin', 'resume', 'rollback', 'finish'])
def test_interrupted_initialization_blocks_all_cutover_actions(setup_cutover, kind, action):
    data, args = setup_cutover
    if action != 'begin':
        cutover.run(args('begin'))
    marker = data / 'postgres-init-in-progress'
    marker.mkdir() if kind == 'directory' else marker.symlink_to(data / 'missing')
    with pytest.raises(cutover.Refused, match='interrupted initialization'):
        cutover.run(args(action))
    assert (data / ('postgres' if action == 'begin' else 'postgres16-preserved') / 'payload').read_text() == 'preserve 16'
    if action != 'begin':
        assert (data / 'postgres-migration/state.json').exists()


def test_cluster_links_are_rejected_before_journal_creation(setup_cutover):
    data, args = setup_cutover
    (data / 'postgres/base/link').symlink_to('/tmp')
    with pytest.raises(cutover.Refused, match='link or unsupported'):
        cutover.run(args('begin'))
    assert not (data / 'postgres-migration').exists()


def test_change_after_first_rename_stops_before_second_move(setup_cutover, monkeypatch):
    data, args = setup_cutover
    real = cutover.no_replace_rename
    def mutate_after_rename(source, target):
        real(source, target)
        (target / 'payload').write_text('unexpected write')
    monkeypatch.setattr(cutover, 'no_replace_rename', mutate_after_rename)
    with pytest.raises(cutover.Refused, match='contents changed'):
        cutover.run(args('begin'))
    assert not (data / 'postgres').exists()
    assert (data / 'postgres16-preserved/payload').read_text() == 'unexpected write'
    assert (data / 'postgres17-staging/payload').read_text() == 'preserve 17'
    assert (data / 'postgres-migration/state.json').exists()


@pytest.mark.parametrize('change', ['remove-hold', 'writer-appears'])
def test_lost_barrier_after_first_rename_stops_next_move(setup_cutover, monkeypatch, change):
    data, args = setup_cutover
    real = cutover.no_replace_rename
    def interrupted_barrier(source, target):
        real(source, target)
        if change == 'remove-hold':
            (data / 'postgres-upgrade-hold/identity').unlink()
            (data / 'postgres-upgrade-hold').rmdir()
        else:
            (data / 'postgres-lab-writer-active').mkdir()
    monkeypatch.setattr(cutover, 'no_replace_rename', interrupted_barrier)
    with pytest.raises(cutover.Refused):
        cutover.run(args('begin'))
    assert not (data / 'postgres').exists()
    assert (data / 'postgres16-preserved/payload').read_text() == 'preserve 16'
    assert (data / 'postgres17-staging/payload').read_text() == 'preserve 17'
    assert (data / 'postgres-migration/state.json').is_file()


def test_old_journal_format_is_preserved_and_refused(setup_cutover):
    data, args = setup_cutover
    cutover.run(args('begin'))
    journal = data / 'postgres-migration/state.json'
    state = json.loads(journal.read_text())
    state['format'] = 1
    for item in ('source', 'target'):
        del state[item]['tree_sha256']
    journal.write_text(json.dumps(state))
    for action in ('resume', 'rollback', 'finish'):
        with pytest.raises(cutover.Refused, match='invalid migration journal'):
            cutover.run(args(action))
    assert journal.exists()
    assert (data / 'postgres16-preserved/payload').read_text() == 'preserve 16'
    assert (data / 'postgres/payload').read_text() == 'preserve 17'


@pytest.mark.parametrize('mutation', ['replace-hold', 'replace-token'])
def test_hold_epoch_change_during_switch_stops_next_move(setup_cutover, monkeypatch, mutation):
    data, args = setup_cutover
    real = cutover.no_replace_rename
    def interrupt(source, target):
        real(source, target)
        hold = data / 'postgres-upgrade-hold'
        if mutation == 'replace-hold':
            # Independent, non-cooperating process races the held directory lock.
            script = '''
import importlib.util, pathlib, sys
spec = importlib.util.spec_from_file_location('cutover', sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
data = pathlib.Path(sys.argv[2])
(data / 'postgres-upgrade-hold').rename(data / 'former-hold')
m.create_hold(data)
'''
            subprocess.run([sys.executable, '-c', script, str(ROOT / 'tools/pg17_cutover_candidate.py'),
                            str(data)], check=True)
        else:
            (hold / 'identity').write_text('a' * 64 + '\n')
    monkeypatch.setattr(cutover, 'no_replace_rename', interrupt)
    with pytest.raises(cutover.Refused, match='hold identity changed'):
        cutover.run(args('begin'))
    assert not (data / 'postgres').exists()
    assert (data / 'postgres16-preserved/payload').read_text() == 'preserve 16'
    assert (data / 'postgres17-staging/payload').read_text() == 'preserve 17'
    assert (data / 'postgres-migration/state.json').exists()


@pytest.mark.parametrize('action', ['resume', 'rollback', 'finish'])
def test_replaced_hold_after_crash_never_authorizes_recovery(setup_cutover, action):
    data, args = setup_cutover
    opts = args('begin')
    script = '''
import importlib.util, os, signal, sys
from argparse import Namespace
spec = importlib.util.spec_from_file_location('cutover', sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
rename = m.no_replace_rename
def crash(source, target):
    rename(source, target)
    os.kill(os.getpid(), signal.SIGKILL)
m.no_replace_rename = crash
m.run(Namespace(data_dir=sys.argv[2], pg16_bin=sys.argv[3], pg17_bin=sys.argv[4],
    action='begin', confirm_backup=True, confirm_data=True, confirm_isolation=True))
'''
    proc = subprocess.run([sys.executable, '-c', script, str(ROOT / 'tools/pg17_cutover_candidate.py'),
                           str(data), opts.pg16_bin, opts.pg17_bin])
    assert proc.returncode == -signal.SIGKILL
    (data / 'postgres-upgrade-hold').rename(data / 'former-hold')
    cutover.create_hold(data)
    with pytest.raises(cutover.Refused, match='hold identity changed'):
        cutover.run(args(action))
    assert (data / 'postgres-migration/state.json').is_file()
    assert (data / 'postgres16-preserved/payload').read_text() == 'preserve 16'
    assert (data / 'postgres17-staging/payload').read_text() == 'preserve 17'
    assert not (data / 'postgres').exists()


@pytest.mark.parametrize('action', ['resume', 'rollback', 'finish', 'mark-target-exposed'])
def test_replaced_hold_after_switch_never_authorizes_action(setup_cutover, action):
    data, args = setup_cutover
    cutover.run(args('begin'))
    (data / 'postgres-upgrade-hold').rename(data / 'former-hold')
    cutover.create_hold(data)
    with pytest.raises(cutover.Refused, match='hold identity changed'):
        cutover.run(args(action))
    assert (data / 'postgres-migration/state.json').is_file()
    assert (data / 'postgres16-preserved/payload').read_text() == 'preserve 16'
    assert (data / 'postgres/payload').read_text() == 'preserve 17'


def test_format_two_journal_is_not_silently_upgraded(setup_cutover):
    data, args = setup_cutover
    cutover.run(args('begin'))
    path = data / 'postgres-migration/state.json'
    state = json.loads(path.read_text())
    state['format'] = 2
    del state['hold']
    path.write_text(json.dumps(state))
    for action in ('resume', 'rollback', 'finish'):
        with pytest.raises(cutover.Refused, match='invalid migration journal'):
            cutover.run(args(action))
    assert path.is_file()
    assert (data / 'postgres16-preserved/payload').read_text() == 'preserve 16'


@pytest.mark.parametrize('kind', ['missing', 'truncated', 'symlink'])
def test_incomplete_hold_identity_blocks_cutover(setup_cutover, kind):
    data, args = setup_cutover
    identity = data / 'postgres-upgrade-hold/identity'
    identity.unlink()
    if kind == 'truncated':
        identity.write_text('partial')
    elif kind == 'symlink':
        identity.symlink_to(data / 'postgres/PG_VERSION')
    with pytest.raises(cutover.Refused):
        cutover.run(args('begin'))
    assert not (data / 'postgres-migration').exists()
    assert (data / 'postgres/payload').read_text() == 'preserve 16'


@pytest.mark.parametrize('interrupt_after', [1, 2])
def test_process_killed_after_rename_leaves_startup_blocked_and_can_roll_back(setup_cutover, interrupt_after):
    data, args = setup_cutover
    script = '''
import importlib.util, os, signal, sys
from argparse import Namespace
spec = importlib.util.spec_from_file_location('cutover', sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
real = module.no_replace_rename
count = 0
def kill_after_rename(source, target):
    global count
    real(source, target)
    count += 1
    if count == int(sys.argv[5]):
        os.kill(os.getpid(), signal.SIGKILL)
module.no_replace_rename = kill_after_rename
module.run(Namespace(data_dir=sys.argv[2], pg16_bin=sys.argv[3], pg17_bin=sys.argv[4],
    action='begin', confirm_backup=True, confirm_data=True, confirm_isolation=True))
'''
    opts = args('begin')
    proc = subprocess.run([sys.executable, '-c', script, str(ROOT / 'tools/pg17_cutover_candidate.py'),
                           str(data), opts.pg16_bin, opts.pg17_bin, str(interrupt_after)])
    assert proc.returncode == -signal.SIGKILL
    gate = ROOT / 'rootfs/usr/local/lib/postgres-layout.sh'
    for mode in ('init', 'run'):
        result = subprocess.run(['bash', str(gate), str(data), mode], capture_output=True)
        assert result.returncode != 0
        assert b'migration is incomplete' in result.stderr
    cutover.run(args('rollback'))
    assert (data / 'postgres/payload').read_text() == 'preserve 16'
    assert (data / 'postgres17-staging/payload').read_text() == 'preserve 17'
    assert subprocess.run(['bash', str(gate), str(data), 'run'], capture_output=True).returncode != 0


@pytest.mark.parametrize('interrupt_after', [1, 2])
def test_interrupted_rollback_can_be_retried(setup_cutover, monkeypatch, interrupt_after):
    data, args = setup_cutover
    cutover.run(args('begin'))
    real = cutover.no_replace_rename
    calls = []
    def interrupted(source, target):
        real(source, target)
        calls.append(target)
        if len(calls) == interrupt_after:
            raise OSError('simulated interruption during rollback')
    monkeypatch.setattr(cutover, 'no_replace_rename', interrupted)
    with pytest.raises(OSError):
        cutover.run(args('rollback'))
    assert (data / 'postgres-migration/state.json').exists()
    monkeypatch.setattr(cutover, 'no_replace_rename', real)
    cutover.run(args('rollback'))
    assert (data / 'postgres/payload').read_text() == 'preserve 16'
    assert (data / 'postgres17-staging/payload').read_text() == 'preserve 17'


def test_missing_or_corrupt_journal_and_running_cluster_fail_closed(setup_cutover):
    data, args = setup_cutover
    (data / 'postgres/postmaster.pid').write_text('1')
    with pytest.raises(cutover.Refused):
        cutover.run(args('begin'))
    (data / 'postgres/postmaster.pid').unlink()
    (data / 'postgres-migration').mkdir()
    for action in ('resume', 'rollback', 'finish'):
        with pytest.raises(cutover.Refused):
            cutover.run(args(action))
    (data / 'postgres-migration/state.json').write_text('{invalid')
    with pytest.raises(cutover.Refused):
        cutover.run(args('resume'))
    assert (data / 'postgres/payload').read_text() == 'preserve 16'
    assert (data / 'postgres17-staging/payload').read_text() == 'preserve 17'


def test_existing_preserved_data_is_not_replaced(setup_cutover):
    data, args = setup_cutover
    (data / 'postgres16-preserved').mkdir()
    with pytest.raises(cutover.Refused):
        cutover.run(args('begin'))
    assert (data / 'postgres/payload').read_text() == 'preserve 16'
    assert (data / 'postgres17-staging/payload').read_text() == 'preserve 17'


def test_recorded_exposure_blocks_rollback_even_when_target_bytes_are_restored(setup_cutover):
    data, args = setup_cutover
    cutover.run(args('begin'))
    cutover.run(args('mark-target-exposed'))
    payload = data / 'postgres/payload'
    original = payload.read_bytes()
    payload.write_bytes(b'synthetic committed target write')
    payload.write_bytes(original)  # snapshot equality is not write-history evidence
    assert cutover.identify(data, cutover.journal_load(data / 'postgres-migration'),
                            {16: Path(args('begin').pg16_bin), 17: Path(args('begin').pg17_bin)}) == 'switched'
    for action in ('rollback', 'resume', 'finish', 'mark-target-exposed'):
        with pytest.raises(cutover.Refused, match='exposure'):
            cutover.run(args(action))
    assert (data / 'postgres/payload').read_bytes() == original
    assert (data / 'postgres16-preserved/payload').read_text() == 'preserve 16'
    assert (data / 'postgres-migration/target-exposure-intent').is_dir()


@pytest.mark.parametrize('interrupt_at', ['intent-dir', 'journal-dir'])
def test_exposure_fsync_failure_preserves_blocking_marker(setup_cutover, monkeypatch, interrupt_at):
    data, args = setup_cutover
    cutover.run(args('begin'))
    marker = data / 'postgres-migration'
    real_sync = cutover.sync_dir
    def fail_sync(path):
        if path == (marker / 'target-exposure-intent' if interrupt_at == 'intent-dir' else marker):
            raise OSError('synthetic fsync failure')
        real_sync(path)
    monkeypatch.setattr(cutover, 'sync_dir', fail_sync)
    with pytest.raises(OSError, match='fsync failure'):
        cutover.run(args('mark-target-exposed'))
    monkeypatch.setattr(cutover, 'sync_dir', real_sync)
    for action in ('rollback', 'resume', 'finish'):
        with pytest.raises(cutover.Refused, match='exposure'):
            cutover.run(args(action))
    assert (marker / 'state.json').exists()
    assert (marker / 'target-exposure-intent').is_dir()
    assert (data / 'postgres16-preserved/payload').read_text() == 'preserve 16'


@pytest.mark.parametrize('shape', ['file', 'dangling-symlink', 'directory'])
def test_unexpected_or_incomplete_exposure_marker_fails_closed(setup_cutover, shape):
    data, args = setup_cutover
    cutover.run(args('begin'))
    intent = data / 'postgres-migration/target-exposure-intent'
    if shape == 'file':
        intent.write_text('unknown')
    elif shape == 'dangling-symlink':
        intent.symlink_to(data / 'missing')
    else:
        intent.mkdir()
    for action in ('rollback', 'resume', 'finish', 'mark-target-exposed'):
        with pytest.raises(cutover.Refused, match='exposure'):
            cutover.run(args(action))
    assert (data / 'postgres16-preserved/payload').read_text() == 'preserve 16'
    assert (data / 'postgres/payload').read_text() == 'preserve 17'


def test_exposure_intent_requires_switched_layout(setup_cutover, monkeypatch):
    data, args = setup_cutover
    real = cutover.no_replace_rename
    def interrupt(source, target):
        real(source, target)
        raise OSError('interrupted after first rename')
    monkeypatch.setattr(cutover, 'no_replace_rename', interrupt)
    with pytest.raises(OSError):
        cutover.run(args('begin'))
    with pytest.raises(cutover.Refused, match='switched layout'):
        cutover.run(args('mark-target-exposed'))
    assert not (data / 'postgres-migration/target-exposure-intent').exists()
    assert (data / 'postgres16-preserved/payload').read_text() == 'preserve 16'
    assert (data / 'postgres17-staging/payload').read_text() == 'preserve 17'


@pytest.mark.parametrize('after', ['intent-dir', 'journal-dir'])
def test_process_dies_during_exposure_without_allowing_rollback(setup_cutover, after):
    data, args = setup_cutover
    cutover.run(args('begin'))
    script = r'''
import importlib.util, os, sys
from argparse import Namespace
spec = importlib.util.spec_from_file_location('cutover', sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
real = module.sync_dir
def terminate(path):
    real(path)
    expected = 'target-exposure-intent' if sys.argv[5] == 'intent-dir' else 'postgres-migration'
    if path.name == expected:
        os._exit(73)
module.sync_dir = terminate
module.run(Namespace(data_dir=sys.argv[2], pg16_bin=sys.argv[3], pg17_bin=sys.argv[4],
    action='mark-target-exposed', confirm_backup=True, confirm_data=True, confirm_isolation=True))
'''
    opts = args('begin')
    proc = subprocess.run([sys.executable, '-c', script, str(ROOT / 'tools/pg17_cutover_candidate.py'),
                           str(data), opts.pg16_bin, opts.pg17_bin, after], timeout=10)
    assert proc.returncode == 73
    for action in ('rollback', 'resume', 'finish'):
        with pytest.raises(cutover.Refused, match='exposure'):
            cutover.run(args(action))
    assert (data / 'postgres-migration/target-exposure-intent').is_dir()
    assert (data / 'postgres16-preserved/payload').read_text() == 'preserve 16'
    assert (data / 'postgres/payload').read_text() == 'preserve 17'
