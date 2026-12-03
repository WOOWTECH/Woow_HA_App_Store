"""Recovery tests for the experimental external Supervisor adapter."""
import importlib.util
from pathlib import Path

import pytest

path = Path(__file__).resolve().parents[1] / 'tools/pg17_supervisor_backup.py'
spec = importlib.util.spec_from_file_location('pg17_supervisor_backup_pi1', path)
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)


def test_lost_backup_reply_is_never_resubmitted(tmp_path):
    root = tmp_path / 'state'
    adapter.initialize(root, 'http://127.0.0.1', 'local_synthetic', True)

    class LostReply:
        posts = 0

        def call(self, method, path, body=None):
            if path.endswith('/info') and path.startswith('/addons/'):
                return {'slug': 'local_synthetic', 'state': 'stopped'}
            if path == '/jobs/info':
                return {'ignore_conditions': []}
            if method == 'POST' and path == '/backups/new/partial':
                self.posts += 1
                raise adapter.Refused('response lost after submission')
            raise AssertionError('unexpected call')

    api = LostReply()
    with adapter.State(root) as state:
        adapter.stop(state, api)
        with pytest.raises(adapter.Refused, match='response lost'):
            adapter.submit(state, api)
        with pytest.raises(adapter.Refused, match='already attempted'):
            adapter.submit(state, api)
        with pytest.raises(adapter.Refused, match='unknown submission'):
            adapter.reconcile_backup(state, api)
    assert api.posts == 1
    assert (root / 'backup-intent.json').is_file()
    assert not (root / 'backup-receipt.json').exists()


def test_failed_backup_child_is_not_accepted():
    job = {'uuid': 'a' * 32, 'name': 'backup_manager_partial_backup',
           'reference': 'b' * 8, 'done': True, 'progress': 100, 'errors': [],
           'child_jobs': [{'uuid': 'c' * 32, 'done': True, 'progress': 100,
                           'errors': ['failure'], 'child_jobs': []}]}
    with pytest.raises(adapter.Refused, match='incomplete or failed'):
        adapter.job_ok(job, 'a' * 32, 'b' * 8)


def test_remote_plaintext_supervisor_is_rejected():
    with pytest.raises(adapter.Refused, match='requires HTTPS'):
        adapter.endpoint('http://remote.example')
