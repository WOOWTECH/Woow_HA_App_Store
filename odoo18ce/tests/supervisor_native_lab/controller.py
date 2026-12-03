#!/usr/bin/env python3
"""One-shot native cold backup for a disposable synthetic-only HAOS lab."""
import http.client
import json
import os
from pathlib import Path
import re
import sys


class Stop(Exception):
    pass


def require(condition):
    if not condition:
        raise Stop('guard failed; retain state and investigate')


class API:
    def __init__(self, token):
        require(isinstance(token, str) and bool(re.fullmatch(r'[A-Za-z0-9._~-]+', token)))
        self.token = token

    def call(self, method, path, body=None, *, raw=False):
        # Fixed Supervisor endpoint; no URL override, proxy or redirect handling.
        conn = http.client.HTTPConnection('supervisor', 80, timeout=900)
        try:
            data = None if body is None else json.dumps(body).encode()
            headers = {'Authorization': 'Bearer ' + self.token}
            if body is not None:
                headers['Content-Type'] = 'application/json'
            conn.request(method, path, data, headers)
            response = conn.getresponse()
            payload = response.read(1024 * 1024 + 1)
            require(response.status == 200 and len(payload) <= 1024 * 1024)
            if raw:
                return payload.decode('utf-8')
            obj = json.loads(payload)
            require(isinstance(obj, dict) and obj.get('result') == 'ok' and 'data' in obj)
            return obj['data']
        finally:
            conn.close()


def _sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def persist_new(root, filename, value):
    fd = os.open(root / filename, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, sort_keys=True)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    _sync_dir(root)


def job_ok(job, job_id, backup_slug):
    # This is a bounded, fail-closed check of a single observed job tree, not
    # proof that Supervisor returned every child or that the backup restores.
    require(isinstance(job_id, str) and re.fullmatch(r'[0-9a-f]{32}', job_id) is not None
            and isinstance(backup_slug, str) and re.fullmatch(r'[0-9a-f]{8}', backup_slug) is not None)
    require(isinstance(job, dict) and job.get('uuid') == job_id
            and job.get('name') == 'backup_manager_partial_backup'
            and job.get('reference') == backup_slug)
    stack = [(job, 0)]
    seen = set()
    while stack:
        item, depth = stack.pop()
        require(len(seen) < 1024 and depth <= 32)
        require(isinstance(item, dict) and item.get('done') is True
                and type(item.get('progress')) is int and item['progress'] == 100
                and type(item.get('errors')) is list and item['errors'] == []
                and type(item.get('child_jobs')) is list)
        uuid = item.get('uuid')
        require(isinstance(uuid, str) and re.fullmatch(r'[0-9a-f]{32}', uuid) is not None
                and uuid not in seen)
        seen.add(uuid)
        # Bound the work and allocation even if the response is malformed.
        require(len(stack) + len(item['child_jobs']) + len(seen) <= 1024)
        stack.extend((child, depth + 1) for child in item['child_jobs'])


def start_ids(logs, nonce):
    return set(re.findall(r'SYNTHETIC_START ' + nonce + r' ([0-9a-f]{32})(?![0-9a-f])', logs))


def run(api, identity, options, root):
    require(all(not os.path.lexists(root / name) for name in
                ('backup-intent.json', 'backup-receipt.json', 'backup-evidence.json')))
    nonce = identity.get('nonce')
    require(isinstance(nonce, str) and re.fullmatch(r'[0-9a-f]{32}', nonce) is not None)
    require(identity.get('vm_label') == 'dev-haos-pg17-lab-31c4b9/haos-pg17-offline')
    target = 'local_pg17_cold_target_' + nonce
    controller = 'local_pg17_cold_control_' + nonce
    require(options.get('ack') == 'DISPOSABLE_OFFLINE_VM_' + nonce)
    version = identity.get('supervisor_version')
    require(isinstance(version, str) and re.fullmatch(r'[0-9]{4}\.[0-9]{1,2}\.[0-9]+', version) is not None)
    require(api.call('GET', '/supervisor/info').get('version') == version)
    require(api.call('GET', '/jobs/info').get('ignore_conditions') == [])
    own = api.call('GET', '/addons/self/info')
    require(own.get('slug') == controller)
    apps = api.call('GET', '/addons').get('addons')
    require(isinstance(apps, list) and len(apps) == 2 and
            {item.get('slug') for item in apps if isinstance(item, dict)} == {target, controller})
    require(api.call('GET', '/backups').get('backups') == [])
    require(api.call('GET', '/mounts').get('mounts') == [])
    require(api.call('GET', '/docker/registries').get('registries') == {})
    repos = api.call('GET', '/store/repositories')
    require(isinstance(repos, list) and all(isinstance(x, dict) and x.get('slug') in ('core', 'local') for x in repos))
    for slug, label in ((target, 'Target'), (controller, 'Controller')):
        info = api.call('GET', '/addons/' + slug + '/info')
        require(info.get('slug') == slug and info.get('name') == 'Synthetic Cold ' + label + ' ' + nonce
                and info.get('version') == '1.0.0' and info.get('repository') == 'local'
                and info.get('state') == 'started')
        require(info.get('host_network') is False and info.get('host_pid') is False
                and info.get('full_access') is False and info.get('privileged') == []
                and info.get('docker_api') is False and 'network' in info
                and info['network'] in (None, {}))
    before = start_ids(api.call('GET', '/addons/' + target + '/logs', raw=True), nonce)
    require(len(before) == 1)
    name = 'synthetic-cold-' + nonce
    intent = {'nonce': nonce, 'target': target, 'name': name, 'version': version}
    # This durable no-retry marker precedes the only mutating API call. A lost
    # response is unknown; a restarted controller refuses to submit again.
    persist_new(root, 'backup-intent.json', intent)
    response = api.call('POST', '/backups/new/partial', {
        'name': name, 'filename': name + '.tar', 'location': '.local',
        'addons': [target], 'homeassistant': False, 'folders': [], 'background': False})
    require(isinstance(response, dict))
    slug, job_id = response.get('slug'), response.get('job_id')
    require(isinstance(slug, str) and re.fullmatch(r'[0-9a-f]{8}', slug) is not None)
    require(isinstance(job_id, str) and re.fullmatch(r'[0-9a-f]{32}', job_id) is not None)
    persist_new(root, 'backup-receipt.json', intent | {'backup_slug': slug, 'job_id': job_id})
    job_ok(api.call('GET', '/jobs/' + job_id), job_id, slug)
    info = api.call('GET', '/backups/' + slug + '/info')
    require(info.get('slug') == slug and info.get('name') == name and info.get('type') == 'partial'
            and info.get('homeassistant') is None and info.get('folders') == []
            and info.get('repositories') == [] and info.get('location') in (None, '.local')
            and isinstance(info.get('addons'), list) and len(info['addons']) == 1
            and info['addons'][0].get('slug') == target)
    after = start_ids(api.call('GET', '/addons/' + target + '/logs', raw=True), nonce)
    require(before < after and api.call('GET', '/addons/' + target + '/info').get('state') == 'started')
    evidence = intent | {'backup_slug': slug, 'job_id': job_id, 'cold_restart_observed': True}
    persist_new(root, 'backup-evidence.json', evidence)
    return evidence


def main():
    try:
        identity = json.loads(Path('/identity.json').read_text())
        options = json.loads(Path('/data/options.json').read_text())
        result = run(API(os.environ.get('SUPERVISOR_TOKEN')), identity, options, Path('/data'))
        print('SYNTHETIC_BACKUP_JOB_OK ' + json.dumps(result, sort_keys=True), flush=True)
        return 0
    except Exception:
        # No response bodies, environment values, options or tokens in logs.
        print('STOP: verification failed or outcome unknown; no retry or cleanup', file=sys.stderr, flush=True)
        return 1


if __name__ == '__main__':
    sys.exit(main())
