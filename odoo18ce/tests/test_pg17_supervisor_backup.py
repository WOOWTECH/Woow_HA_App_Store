"""Loopback HTTP only: no real Supervisor, HAOS, Docker or customer data."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

TOOL = Path(__file__).resolve().parents[1] / 'tools' / 'pg17_supervisor_backup.py'
spec = importlib.util.spec_from_file_location('supervisor_backup', TOOL)
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)
ADDON = 'abc_odoo18ce'
JOB = 'a' * 32
SLUG = 'b' * 8


@pytest.fixture
def supervisor(tmp_path):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.handle_request()

        def do_POST(self):
            self.handle_request()

        def handle_request(self):
            server = self.server
            length = int(self.headers.get('Content-Length', '0'))
            body = json.loads(self.rfile.read(length)) if length else None
            server.calls.append((self.command, self.path, body, self.headers.get('Authorization')))
            if self.path == '/addons/' + ADDON + '/info':
                data = {'slug': ADDON, 'state': server.state}
            elif self.path == '/addons/' + ADDON + '/stop':
                server.state = 'stopped'
                data = {}
            elif self.path == '/jobs/info':
                data = {'ignore_conditions': server.ignored}
            elif self.path == '/backups/new/partial':
                server.body = body
                data = copy.deepcopy(server.receipt)
            elif self.path == '/jobs/' + JOB:
                data = copy.deepcopy(server.job)
            elif self.path == '/backups/' + SLUG + '/info':
                data = {'slug': SLUG, 'name': server.body['name'], 'type': 'partial',
                        'homeassistant': None, 'folders': ['share'], 'location': None,
                        'addons': [{'slug': ADDON}], 'repositories': ['repo']}
                data.update(server.info_changes)
                for key in server.info_missing:
                    data.pop(key, None)
                if server.start_during_info:
                    server.state = 'started'
            else:
                self.send_error(404)
                return
            if self.path == server.timeout_path:
                time.sleep(.18)
            raw = json.dumps({'result': 'ok', 'data': data}).encode()
            self.send_response(200)
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            try:
                self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError):
                pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.daemon_threads = True
    server.calls, server.state, server.body, server.ignored = [], 'started', None, []
    server.timeout_path, server.start_during_info = None, False
    server.receipt = {'job_id': JOB}
    server.job = {'uuid': JOB, 'name': 'backup_manager_partial_backup', 'reference': SLUG,
                  'done': True, 'progress': 100, 'errors': [], 'child_jobs': [
                      {'uuid': 'c' * 32, 'done': True, 'progress': 100, 'errors': [], 'child_jobs': []}]}
    server.info_changes, server.info_missing = {}, []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    server.url = 'http://127.0.0.1:' + str(server.server_port)
    server.root = tmp_path / 'state'
    yield server
    server.shutdown()
    server.server_close()
    thread.join()


def cli(server, command, *extra):
    env = os.environ.copy()
    env['SUPERVISOR_TOKEN'] = 'mock-token'
    return subprocess.run([sys.executable, str(TOOL), command, '--state', str(server.root), *extra],
                          env=env, text=True, capture_output=True, timeout=5)


def init(server):
    p = cli(server, 'init', '--url', server.url, '--addon', ADDON, '--include-entire-share')
    assert p.returncode == 0, p.stderr


def ready(server):
    init(server)
    p = cli(server, 'stop')
    assert p.returncode == 0, p.stderr
    p = cli(server, 'submit')
    assert p.returncode == 0, p.stderr


def test_http_end_to_end_stops_scopes_and_never_restarts(supervisor):
    s = supervisor
    ready(s)
    result = cli(s, 'reconcile-backup')
    assert result.returncode == 0, result.stderr
    evidence = json.loads(result.stdout)
    assert evidence['slug'] == SLUG and evidence['restore_verified'] is False
    assert s.state == 'stopped'
    posts = [(path, body) for method, path, body, _ in s.calls if method == 'POST']
    assert [x[0] for x in posts] == ['/addons/' + ADDON + '/stop', '/backups/new/partial']
    assert posts[1][1] == {'name': s.body['name'], 'filename': s.body['name'] + '.tar',
                           'location': '.local', 'addons': [ADDON], 'homeassistant': False,
                           'folders': ['share'], 'background': True}
    assert all(auth == 'Bearer mock-token' for *_, auth in s.calls)
    assert cli(s, 'submit').returncode != 0
    assert cli(s, 'reconcile-backup').returncode != 0


def test_timeout_after_post_is_unknown_and_cannot_resubmit(supervisor):
    s = supervisor
    init(s)
    assert cli(s, 'stop').returncode == 0
    s.timeout_path = '/backups/new/partial'
    p = cli(s, 'submit', '--timeout', '.04')
    assert p.returncode != 0 and 'unknown' in p.stderr
    assert (s.root / 'backup-intent.json').exists()
    assert not (s.root / 'backup-receipt.json').exists()
    assert cli(s, 'submit').returncode != 0
    p = cli(s, 'reconcile-backup')
    assert p.returncode != 0 and 'no durable job ID' in p.stderr
    assert sum(path == '/backups/new/partial' for _, path, _, _ in s.calls) == 1


def test_lost_stop_response_can_only_reconcile_stopped_observation(supervisor):
    s = supervisor
    init(s)
    s.timeout_path = '/addons/' + ADDON + '/stop'
    assert cli(s, 'stop', '--timeout', '.04').returncode != 0
    assert cli(s, 'stop').returncode != 0
    assert cli(s, 'submit').returncode != 0
    assert cli(s, 'reconcile-stop').returncode == 0
    assert cli(s, 'submit').returncode == 0
    assert sum(path.endswith('/stop') for _, path, _, _ in s.calls) == 1


def test_receipt_survives_restart_and_incomplete_job_can_be_reconciled(supervisor):
    s = supervisor
    ready(s)
    s.job['done'] = False
    assert cli(s, 'reconcile-backup').returncode != 0
    assert not (s.root / 'backup-evidence.json').exists()
    s.job['done'] = True
    assert cli(s, 'reconcile-backup').returncode == 0
    assert sum(path == '/backups/new/partial' for _, path, _, _ in s.calls) == 1


@pytest.mark.parametrize('change', ['child-error', 'child-missing', 'duplicate', 'wrong-job', 'wrong-slug',
                                    'boolean-progress', 'extra-folder', 'extra-addon', 'missing-location', 'restart'])
def test_incomplete_wrong_or_unsafe_evidence_refuses(supervisor, change):
    s = supervisor
    ready(s)
    if change == 'child-error': s.job['child_jobs'][0]['errors'] = ['failure']
    if change == 'child-missing': del s.job['child_jobs'][0]['child_jobs']
    if change == 'duplicate': s.job['child_jobs'][0]['uuid'] = JOB
    if change == 'wrong-job': s.job['uuid'] = 'd' * 32
    if change == 'wrong-slug': s.receipt['slug'] = 'd' * 8; (s.root / 'backup-receipt.json').write_text(json.dumps(s.receipt))
    if change == 'boolean-progress': s.job['child_jobs'][0]['progress'] = True
    if change == 'extra-folder': s.info_changes['folders'] = ['share', 'ssl']
    if change == 'extra-addon': s.info_changes['addons'] = [{'slug': ADDON}, {'slug': 'other'}]
    if change == 'missing-location': s.info_missing = ['location']
    if change == 'restart': s.start_during_info = True
    assert cli(s, 'reconcile-backup').returncode != 0
    assert not (s.root / 'backup-evidence.json').exists()


def test_no_mutation_if_addon_restarted_or_conditions_ignored(supervisor):
    s = supervisor
    init(s)
    assert cli(s, 'stop').returncode == 0
    s.state = 'started'
    assert cli(s, 'submit').returncode != 0
    s.state = 'stopped'
    s.ignored = ['healthy']
    assert cli(s, 'submit').returncode != 0
    assert not (s.root / 'backup-intent.json').exists()
    assert sum(path == '/backups/new/partial' for _, path, _, _ in s.calls) == 0


def test_initialization_and_endpoint_guards(supervisor):
    s = supervisor
    assert cli(s, 'init', '--url', s.url, '--addon', ADDON).returncode != 0
    assert cli(s, 'init', '--url', 'http://example.com', '--addon', ADDON, '--include-entire-share').returncode != 0
    init(s)
    assert cli(s, 'init', '--url', s.url, '--addon', ADDON, '--include-entire-share').returncode != 0
    assert cli(s, 'stop', '--url', s.url).returncode != 0


def test_tree_bounds_and_nested_failures():
    root = {'uuid': JOB, 'name': 'backup_manager_partial_backup', 'reference': SLUG,
            'done': True, 'progress': 100, 'errors': [], 'child_jobs': []}
    child = root
    for i in range(33):
        next_child = {'uuid': f'{i+1:032x}', 'done': True, 'progress': 100, 'errors': [], 'child_jobs': []}
        child['child_jobs'].append(next_child)
        child = next_child
    with pytest.raises(adapter.Refused):
        adapter.job_ok(root, JOB, SLUG)


def test_already_stopped_does_not_send_stop(supervisor):
    s = supervisor
    s.state = 'stopped'
    init(s)
    assert cli(s, 'stop').returncode == 0
    assert not any(path.endswith('/stop') for _, path, _, _ in s.calls)
    assert cli(s, 'submit').returncode == 0


def test_receipt_fsync_error_requires_later_successful_sync(supervisor, monkeypatch):
    s = supervisor
    init(s)
    assert cli(s, 'stop').returncode == 0
    api = adapter.API(s.url, 'mock-token')
    original = adapter.persist

    def broken_persist(root, name, value):
        if name == 'backup-receipt.json':
            # Simulate data written but fsync reporting an error.
            (root / name).write_text(json.dumps(value))
            os.chmod(root / name, 0o600)
            raise OSError('synthetic fsync failure')
        original(root, name, value)

    with adapter.State(s.root) as state:
        monkeypatch.setattr(adapter, 'persist', broken_persist)
        with pytest.raises(OSError):
            adapter.submit(state, api)
    monkeypatch.setattr(adapter, 'persist', original)
    assert cli(s, 'submit').returncode != 0
    real_fsync = adapter.os.fsync
    monkeypatch.setattr(adapter.os, 'fsync', lambda fd: (_ for _ in ()).throw(OSError('fsync failed')))
    with pytest.raises(OSError):
        with adapter.State(s.root):
            pass
    monkeypatch.setattr(adapter.os, 'fsync', real_fsync)
    assert cli(s, 'reconcile-backup').returncode == 0
    assert sum(path == '/backups/new/partial' for _, path, _, _ in s.calls) == 1
