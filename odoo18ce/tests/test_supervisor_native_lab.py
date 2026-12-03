"""Synthetic API doubles only; no Supervisor, HAOS or network access."""
import importlib.util
import copy
import gzip
import io
import json
import os
from pathlib import Path
import tarfile

import pytest

ROOT = Path(__file__).parent / 'supervisor_native_lab'


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


prepare = load('prepare')
controller = load('controller')
registry = load('registry')
NONCE = 'a' * 32
JOB = 'b' * 32
SLUG = 'c' * 8
IMAGE = 'local.example/synthetic@sha256:' + 'd' * 64
IDENTITY = {'nonce': NONCE, 'supervisor_version': '2026.12.0', 'vm_label': prepare.VM}
OPTIONS = {'ack': 'DISPOSABLE_OFFLINE_VM_' + NONCE}
TARGET = 'local_pg17_cold_target_' + NONCE
CONTROL = 'local_pg17_cold_control_' + NONCE


class FakeAPI:
    def __init__(self):
        self.calls = []
        self.addons = [TARGET, CONTROL]
        self.mounts = []
        self.registries = {}
        self.repos = [{'slug': 'core'}, {'slug': 'local'}]
        self.ignored_conditions = []
        self.backups = []
        self.job = {'uuid': JOB, 'name': 'backup_manager_partial_backup', 'reference': SLUG,
                    'done': True, 'progress': 100, 'errors': [], 'child_jobs': []}
        self.timeout = False
        self.sent = False

    def call(self, method, path, body=None, **kwargs):
        self.calls.append((method, path, body))
        if method == 'POST':
            self.sent = True
            if self.timeout:
                raise TimeoutError('synthetic timeout')
            return {'slug': SLUG, 'job_id': JOB}
        if path == '/supervisor/info':
            return {'version': '2026.12.0'}
        if path == '/jobs/info':
            return {'ignore_conditions': self.ignored_conditions}
        if path == '/addons/self/info':
            return {'slug': CONTROL}
        if path == '/addons':
            return {'addons': [{'slug': slug} for slug in self.addons]}
        if path == '/backups':
            return {'backups': self.backups}
        if path == '/mounts':
            return {'mounts': self.mounts}
        if path == '/docker/registries':
            return {'registries': self.registries}
        if path == '/store/repositories':
            return self.repos
        if path == '/addons/' + TARGET + '/logs':
            return 'SYNTHETIC_START ' + NONCE + ' ' + '1' * 32 + '\n' + (
                'SYNTHETIC_START ' + NONCE + ' ' + '2' * 32 + '\n' if self.sent else '')
        if path in ('/addons/' + TARGET + '/info', '/addons/' + CONTROL + '/info'):
            target = TARGET in path
            return {'slug': TARGET if target else CONTROL,
                    'name': 'Synthetic Cold ' + ('Target' if target else 'Controller') + ' ' + NONCE,
                    'repository': 'local', 'version': '1.0.0', 'state': 'started',
                    'host_network': False, 'host_pid': False, 'full_access': False,
                    'privileged': [], 'docker_api': False, 'network': {}}
        if path == '/jobs/' + JOB:
            return self.job
        if path == '/backups/' + SLUG + '/info':
            return {'slug': SLUG, 'name': 'synthetic-cold-' + NONCE, 'type': 'partial',
                    'homeassistant': None, 'folders': [], 'repositories': [], 'location': None,
                    'addons': [{'slug': TARGET}]}
        raise AssertionError('unexpected path: ' + path)


def test_generator_is_private_unique_and_does_not_map_shared_folders(tmp_path):
    os.chmod(tmp_path, 0o700)
    output = prepare.prepare(tmp_path, IMAGE, '2026.12.0', prepare.VM, nonce=NONCE)
    bundle = Path(output['bundle'])
    for kind in ('target', 'control'):
        directory = bundle / ('pg17_cold_' + kind + '_' + NONCE)
        config = json.loads((directory / 'config.json').read_text())
        assert 'map' not in config and not config.get('host_network') and config['boot'] == 'manual'
        assert json.loads((directory / 'identity.json').read_text()) == IDENTITY
    assert json.loads((bundle / ('pg17_cold_target_' + NONCE) / 'config.json').read_text())['backup'] == 'cold'
    assert json.loads((bundle / ('pg17_cold_control_' + NONCE) / 'config.json').read_text())['options']['ack'] == 'DISABLED'
    with pytest.raises(FileExistsError):
        prepare.prepare(tmp_path, IMAGE, '2026.12.0', prepare.VM, nonce=NONCE)
    with pytest.raises(ValueError):
        prepare.prepare(tmp_path, IMAGE, '2026.12.0', 'wrong-vm', nonce='e' * 32)


def test_exact_scope_and_cold_restart_evidence(tmp_path):
    api = FakeAPI()
    result = controller.run(api, IDENTITY, OPTIONS, tmp_path)
    posts = [x for x in api.calls if x[0] == 'POST']
    assert posts == [('POST', '/backups/new/partial', {
        'name': 'synthetic-cold-' + NONCE, 'filename': 'synthetic-cold-' + NONCE + '.tar',
        'location': '.local', 'addons': [TARGET], 'homeassistant': False, 'folders': [], 'background': False})]
    assert result['job_id'] == JOB and result['backup_slug'] == SLUG and result['cold_restart_observed']
    assert json.loads((tmp_path / 'backup-evidence.json').read_text()) == result
    assert (tmp_path / 'backup-intent.json').is_file()
    assert json.loads((tmp_path / 'backup-receipt.json').read_text())['job_id'] == JOB
    with pytest.raises(controller.Stop):
        controller.run(api, IDENTITY, OPTIONS, tmp_path)
    assert len([x for x in api.calls if x[0] == 'POST']) == 1


@pytest.mark.parametrize('change', ['customer-addon', 'backup', 'mount', 'registry', 'custom-repository', 'ignored-condition', 'wrong-ack', 'wrong-vm', 'missing-privileged', 'missing-network'])
def test_unknown_or_existing_state_refuses_before_post(tmp_path, change):
    api = FakeAPI()
    identity, options = dict(IDENTITY), dict(OPTIONS)
    if change == 'customer-addon': api.addons.append('existing')
    if change == 'backup': api.backups.append({'slug': 'existing'})
    if change == 'mount': api.mounts.append({'name': 'existing'})
    if change == 'registry': api.registries['existing'] = {}
    if change == 'custom-repository': api.repos.append({'slug': 'other'})
    if change == 'ignored-condition': api.ignored_conditions.append('internet_host')
    if change == 'wrong-ack': options['ack'] = 'DISABLED'
    if change == 'wrong-vm': identity['vm_label'] = 'other'
    original = api.call
    def call(method, path, body=None, **kwargs):
        result = original(method, path, body, **kwargs)
        if path == '/addons/' + TARGET + '/info' and change.startswith('missing-'):
            result.pop(change.removeprefix('missing-'))
        return result
    api.call = call
    with pytest.raises(controller.Stop):
        controller.run(api, identity, options, tmp_path)
    assert not any(method == 'POST' for method, _, _ in api.calls)
    assert not (tmp_path / 'backup-intent.json').exists()


def test_lost_backup_response_is_durable_unknown_no_resubmit(tmp_path):
    api = FakeAPI()
    api.timeout = True
    with pytest.raises(TimeoutError):
        controller.run(api, IDENTITY, OPTIONS, tmp_path)
    assert (tmp_path / 'backup-intent.json').is_file()
    assert not (tmp_path / 'backup-receipt.json').exists()
    assert not (tmp_path / 'backup-evidence.json').exists()
    with pytest.raises(controller.Stop):
        controller.run(api, IDENTITY, OPTIONS, tmp_path)
    assert len([x for x in api.calls if x[0] == 'POST']) == 1


@pytest.mark.parametrize('change', ['job-error', 'child-error', 'not-done', 'no-restart', 'extra-folder'])
def test_post_failure_is_not_reported_success(tmp_path, change):
    api = FakeAPI()
    if change == 'job-error': api.job['errors'] = [{'type': 'error'}]
    if change == 'child-error': api.job['child_jobs'] = [{'uuid': 'e' * 32, 'done': True, 'progress': 100, 'errors': [{'type': 'error'}], 'child_jobs': []}]
    if change == 'not-done': api.job['done'] = False
    original = api.call
    def call(method, path, body=None, **kwargs):
        result = original(method, path, body, **kwargs)
        if change == 'no-restart' and path.endswith('/logs'):
            return 'SYNTHETIC_START ' + NONCE + ' ' + '1' * 32 + '\n'
        if change == 'extra-folder' and path == '/backups/' + SLUG + '/info':
            result['folders'] = ['share']
        return result
    api.call = call
    with pytest.raises(controller.Stop):
        controller.run(api, IDENTITY, OPTIONS, tmp_path)
    assert (tmp_path / 'backup-intent.json').is_file()
    assert json.loads((tmp_path / 'backup-receipt.json').read_text())['job_id'] == JOB
    assert not (tmp_path / 'backup-evidence.json').exists()


def job_tree():
    child = {'uuid': 'e' * 32, 'done': True, 'progress': 100, 'errors': [], 'child_jobs': []}
    root = copy.deepcopy(FakeAPI().job)
    root['child_jobs'] = [child]
    return root


def test_job_completion_checks_all_levels_and_identity():
    tree = job_tree()
    tree['child_jobs'][0]['child_jobs'].append(
        {'uuid': 'f' * 32, 'done': True, 'progress': 100, 'errors': [], 'child_jobs': []})
    controller.job_ok(tree, JOB, SLUG)


@pytest.mark.parametrize('change', [
    'wrong-job', 'wrong-name', 'wrong-reference', 'invalid-expected-job', 'invalid-expected-slug',
    'missing-progress', 'partial-progress', 'bool-progress', 'child-pending', 'child-errors',
    'child-missing-errors', 'child-missing-list', 'child-invalid-uuid', 'duplicate-uuid',
    'nondict-child', 'child-cycle', 'oversize', 'too-deep',
])
def test_job_completion_refuses_uncertain_or_malformed_trees(change):
    tree = job_tree()
    expected_job, expected_slug = JOB, SLUG
    child = tree['child_jobs'][0]
    if change == 'wrong-job': tree['uuid'] = '0' * 32
    if change == 'wrong-name': tree['name'] = 'other'
    if change == 'wrong-reference': tree['reference'] = '0' * 8
    if change == 'invalid-expected-job': expected_job = 'not-a-job'
    if change == 'invalid-expected-slug': expected_slug = 'not-a-slug'
    if change == 'missing-progress': tree.pop('progress')
    if change == 'partial-progress': tree['progress'] = 99
    if change == 'bool-progress': tree['progress'] = True
    if change == 'child-pending': child['done'] = False
    if change == 'child-errors': child['errors'] = ['error']
    if change == 'child-missing-errors': child.pop('errors')
    if change == 'child-missing-list': child.pop('child_jobs')
    if change == 'child-invalid-uuid': child['uuid'] = 'not-a-uuid'
    if change == 'duplicate-uuid': child['uuid'] = JOB
    if change == 'nondict-child': tree['child_jobs'] = [None]
    if change == 'child-cycle': child['child_jobs'] = [tree]
    if change == 'oversize': tree['child_jobs'] = [None] * 1024
    if change == 'too-deep':
        for n in range(33):
            next_child = {'uuid': f'{n:032x}', 'done': True, 'progress': 100,
                          'errors': [], 'child_jobs': []}
            child['child_jobs'] = [next_child]
            child = next_child
    with pytest.raises(controller.Stop):
        controller.job_ok(tree, expected_job, expected_slug)


def test_incomplete_child_never_writes_backup_evidence(tmp_path):
    api = FakeAPI()
    api.job = job_tree()
    api.job['child_jobs'][0]['progress'] = 99
    with pytest.raises(controller.Stop):
        controller.run(api, IDENTITY, OPTIONS, tmp_path)
    assert (tmp_path / 'backup-intent.json').exists()
    assert (tmp_path / 'backup-receipt.json').exists()
    assert not (tmp_path / 'backup-evidence.json').exists()
    with pytest.raises(controller.Stop):
        controller.run(api, IDENTITY, OPTIONS, tmp_path)
    assert sum(method == 'POST' for method, _, _ in api.calls) == 1


def fake_save(path, env=None):
    config = json.dumps({'architecture': 'amd64', 'os': 'linux', 'config': {'Env': env or []}}).encode()
    manifest = json.dumps([{'Config': 'config.json', 'Layers': ['layer/layer.tar'], 'RepoTags': ['synthetic:1.0.0']}]).encode()
    with tarfile.open(path, 'w') as tar:
        for name, value in (('manifest.json', manifest), ('config.json', config), ('layer/layer.tar', b'synthetic layer')):
            info = tarfile.TarInfo(name)
            info.size = len(value)
            tar.addfile(info, io.BytesIO(value))


def test_registry_prepares_only_two_synthetic_images_and_refuses_token(tmp_path):
    target, control = tmp_path / 'target.tar', tmp_path / 'control.tar'
    fake_save(target)
    fake_save(control)
    state = tmp_path / 'registry'
    index = registry.prepare(state, target, control, NONCE)
    assert set(index) == {'pg17-target-' + NONCE, 'pg17-control-' + NONCE}
    for digest in index.values():
        manifest = json.loads((state / 'blobs' / digest[7:]).read_bytes())
        assert manifest['mediaType'] == registry.MANIFEST_TYPE
        layer = manifest['layers'][0]
        assert gzip.decompress((state / 'blobs' / layer['digest'][7:]).read_bytes()) == b'synthetic layer'
    with pytest.raises(FileExistsError):
        registry.prepare(state, target, control, NONCE)
    fake_save(control, ['SUPERVISOR_TOKEN=synthetic-do-not-copy'])
    with pytest.raises(ValueError, match='token'):
        registry.prepare(tmp_path / 'reject', target, control, NONCE)


def test_registry_binds_only_literal_loopback_and_exposes_only_own_blobs(tmp_path, monkeypatch):
    target, control = tmp_path / 'target.tar', tmp_path / 'control.tar'
    fake_save(target)
    fake_save(control)
    state = tmp_path / 'registry'
    index = registry.prepare(state, target, control, NONCE)
    observed = {}
    class Server:
        def __init__(self, address, handler):
            observed['address'], observed['handler'] = address, handler
        def serve_forever(self):
            pass
    monkeypatch.setattr(registry, 'HTTPServer', Server)
    registry.serve(state)
    assert observed['address'] == ('127.0.0.1', 51831)
    def request(path):
        handler = object.__new__(observed['handler'])
        handler.path = path
        handler.wfile = io.BytesIO()
        handler.send_response = lambda code: observed.update(code=code)
        handler.send_header = lambda *args: None
        handler.end_headers = lambda: None
        handler.send_error = lambda code: observed.update(code=code)
        handler.do_GET()
        return observed['code'], handler.wfile.getvalue()
    repo = 'pg17-target-' + NONCE
    code, payload = request('/v2/' + repo + '/manifests/1.0.0')
    assert code == 200 and json.loads(payload)['schemaVersion'] == 2
    assert request('/v2/' + repo + '/blobs/sha256:' + '0' * 64)[0] == 404
    assert request('/v2/unrelated/manifests/1.0.0')[0] == 404
