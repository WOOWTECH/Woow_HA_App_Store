"""Offline fault and policy tests; no HA, PostgreSQL or external adapters."""
import importlib.util
import multiprocessing
import os
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[1] / 'tools' / 'pg17_external_coordinator_draft.py'
spec = importlib.util.spec_from_file_location('external_draft', MODULE)
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)


def evidence(stage):
    return {
        'capacity': dict(current_and_dependencies_fit=True, minimums_preserved=True,
                         source_and_backup_reported=True, database_and_schedule_in_boundary=True),
        'fence': dict(epoch='epoch-1', all_writers_stopped=True, restart_and_scheduler_blocked=True),
        'backup_submit': dict(fence='epoch-1', continuous=True, backup_id='backup-1', accepted=True),
        'backup_verify': dict(fence='epoch-1', continuous=True, backup_id='backup-1', completed=True,
                              artifact_digest='a' * 64, independent_storage=True, scope_data=True,
                              scope_share=True, scope_app_config=True, scope_external=True,
                              restore_isolated=True, restored_artifact_digest='a' * 64, restored_pg16_odoo=True, rows_and_attachments=True,
                              restore_permissions=True),
        'convert': dict(fence='epoch-1', continuous=True, conversion_verified=True),
        'validate': dict(fence='epoch-1', continuous=True, destination_data=True, application=True),
        'expose': dict(fence='epoch-1', continuous=True, target_exposed=True),
        'postcheck': dict(fence='epoch-1', continuous=True, public_routes_mcp=True, permissions=True,
                          sole_writer_scheduler=True, backup_schedule=True),
    }[stage]


@pytest.fixture
def root(tmp_path):
    p = tmp_path / 'registry'
    c.initialize(p, synthetic_only=True)
    return p


def start(root):
    return c.start(root, c.status(root)['revision'], 'service-1', synthetic_only=True)


def pending(root):
    d = c.status(root)
    return c.begin(root, d['revision'], d['run']['stage'], synthetic_only=True)


def succeed(root):
    d = pending(root)
    r = d['run']
    return c.resolve(root, d['revision'], r['request'], 'success', evidence(r['stage']), synthetic_only=True)


def advance_to(root, stage):
    start(root)
    while c.status(root)['run']['stage'] != stage:
        succeed(root)


def test_complete_requires_each_proof_and_new_run_recalculates_capacity(root):
    start(root)
    for stage in c.STAGES:
        assert c.status(root)['run']['stage'] == stage
        succeed(root)
    d = c.status(root)
    assert d['run']['status'] == 'complete'
    assert d['run']['proofs']['backup_verify'] == evidence('backup_verify')
    d = c.start(root, d['revision'], 'service-2', synthetic_only=True)
    assert d['run']['stage'] == 'capacity'
    assert d['completed'][0]['proofs']['backup_verify']['artifact_digest'] == 'a' * 64


@pytest.mark.parametrize('key,bad', [
    ('completed', False), ('backup_id', 'other'), ('artifact_digest', 'bad'),
    ('independent_storage', False), ('scope_data', False), ('scope_share', False),
    ('scope_app_config', False), ('scope_external', False), ('restore_isolated', False),
    ('restored_artifact_digest', 'b' * 64), ('restored_pg16_odoo', False), ('rows_and_attachments', False),
    ('restore_permissions', False), ('fence', 'new-epoch'), ('continuous', False),
])
def test_backup_evidence_cannot_advance(root, key, bad):
    advance_to(root, 'backup_verify')
    d = pending(root)
    e = evidence('backup_verify')
    e[key] = bad
    with pytest.raises(c.Refused):
        c.resolve(root, d['revision'], d['run']['request'], 'success', e, synthetic_only=True)
    assert c.status(root) == d
    with pytest.raises(c.Refused):
        c.start(root, d['revision'], 'other', synthetic_only=True)


def test_missing_or_extra_evidence_is_refused(root):
    advance_to(root, 'backup_verify')
    d = pending(root)
    for e in ({}, {**evidence('backup_verify'), 'unexpected': True}):
        with pytest.raises(c.Refused):
            c.resolve(root, d['revision'], d['run']['request'], 'success', e, synthetic_only=True)
    assert c.status(root)['run']['status'] == 'pending'


@pytest.mark.parametrize('stage', c.STAGES)
@pytest.mark.parametrize('outcome', ['failed', 'unknown'])
def test_failure_or_unknown_is_terminal_for_batch(root, stage, outcome):
    advance_to(root, stage)
    d = pending(root)
    request = d['run']['request']
    d = c.resolve(root, d['revision'], request, outcome, synthetic_only=True)
    assert d['run']['status'] == outcome
    assert c.status(root)['run']['request'] == request
    assert d['run']['intents'][stage] == request
    for action in (lambda: c.start(root, d['revision'], 'other', synthetic_only=True),
                   lambda: c.begin(root, d['revision'], stage, synthetic_only=True),
                   lambda: c.rollback(root, d['revision'], 'epoch-1', synthetic_only=True)):
        with pytest.raises(c.Refused):
            action()


def test_exposure_intent_survives_unknown_and_prevents_rollback(root):
    advance_to(root, 'expose')
    d = pending(root)
    assert d['run']['exposure_intent'] is True
    with pytest.raises(c.Refused):
        c.rollback(root, d['revision'], 'epoch-1', synthetic_only=True)
    d = c.resolve(root, d['revision'], d['run']['request'], 'unknown', synthetic_only=True)
    assert c.status(root)['run']['exposure_intent'] is True
    with pytest.raises(c.Refused):
        c.rollback(root, d['revision'], 'epoch-1', synthetic_only=True)


def test_only_safe_pre_exposure_simulated_rollback(root):
    advance_to(root, 'validate')
    d = c.status(root)
    with pytest.raises(c.Refused):
        c.rollback(root, d['revision'], 'wrong', synthetic_only=True)
    d = c.rollback(root, d['revision'], 'epoch-1', synthetic_only=True)
    assert d['run']['status'] == 'rolled_back'
    assert d['run']['fence'] == 'epoch-1'
    with pytest.raises(c.Refused):
        c.start(root, d['revision'], 'other', synthetic_only=True)


def die_after_intent(root):
    pending(root)
    os._exit(7)


def test_worker_death_leaves_persistent_intent_and_blocks_retry(root):
    advance_to(root, 'backup_submit')
    p = multiprocessing.Process(target=die_after_intent, args=(root,))
    p.start()
    p.join(10)
    assert p.exitcode == 7
    d = c.status(root)
    assert d['run']['status'] == 'pending'
    assert d['run']['request']
    with pytest.raises(c.Refused):
        c.begin(root, d['revision'], 'backup_submit', synthetic_only=True)
    with pytest.raises(c.Refused):
        c.start(root, d['revision'], 'other', synthetic_only=True)


def race_start(root, gate, results):
    gate.wait()
    try:
        c.start(root, 0, 'service', synthetic_only=True)
        results.put('accepted')
    except c.Refused:
        results.put('refused')


def test_competing_workers_share_one_registry(root):
    gate = multiprocessing.Event()
    results = multiprocessing.Queue()
    processes = [multiprocessing.Process(target=race_start, args=(root, gate, results)) for _ in range(2)]
    for p in processes:
        p.start()
    gate.set()
    for p in processes:
        p.join(10)
        assert p.exitcode == 0
    assert sorted(results.get(timeout=2) for _ in processes) == ['accepted', 'refused']


def test_stale_revision_request_and_opt_in_refused(root):
    with pytest.raises(c.Refused):
        c.start(root, 0, 'service')
    d = start(root)
    with pytest.raises(c.Refused):
        c.begin(root, 0, 'capacity', synthetic_only=True)
    d = pending(root)
    with pytest.raises(c.Refused):
        c.resolve(root, d['revision'], 'wrong', 'success', evidence('capacity'), synthetic_only=True)
    assert c.status(root) == d


def test_corrupt_stored_backup_proof_blocks_status_and_progress(root):
    import json
    import sqlite3

    advance_to(root, 'convert')
    db = sqlite3.connect(root / 'registry.sqlite3')
    try:
        d = json.loads(db.execute('SELECT document FROM state').fetchone()[0])
        d['run']['proofs']['backup_verify']['restored_artifact_digest'] = 'b' * 64
        db.execute('UPDATE state SET document=?', (json.dumps(d),))
        db.commit()
    finally:
        db.close()
    with pytest.raises(c.Refused):
        c.status(root)
    with pytest.raises(c.Refused):
        c.begin(root, d['revision'], 'convert', synthetic_only=True)


def test_postcheck_must_prove_single_writer_before_next_service(root):
    advance_to(root, 'postcheck')
    d = pending(root)
    e = evidence('postcheck')
    e['sole_writer_scheduler'] = False
    with pytest.raises(c.Refused):
        c.resolve(root, d['revision'], d['run']['request'], 'success', e, synthetic_only=True)
    with pytest.raises(c.Refused):
        c.start(root, d['revision'], 'other', synthetic_only=True)
