#!/usr/bin/env python3
"""Experimental external Supervisor backup adapter; not a migration or fence."""
import argparse
import fcntl
import http.client
import json
import os
from pathlib import Path
import re
import stat
import sys
from urllib.parse import urlsplit
from uuid import uuid4


class Refused(Exception):
    pass


def require(ok, message):
    if not ok:
        raise Refused(message)


def endpoint(url):
    p = urlsplit(url)
    require(p.scheme in ('http', 'https') and p.hostname and not p.username and not p.password
            and p.path in ('', '/') and not p.query and not p.fragment, 'invalid API origin')
    require(p.scheme == 'https' or p.hostname in ('127.0.0.1', 'localhost', 'supervisor', '::1'),
            'remote Supervisor requires HTTPS')
    try:
        port = p.port or (443 if p.scheme == 'https' else 80)
    except ValueError:
        raise Refused('invalid API port') from None
    return p.scheme, p.hostname, port


class API:
    def __init__(self, url, token, timeout=30):
        self.scheme, self.host, self.port = endpoint(url)
        require(isinstance(token, str) and re.fullmatch(r'[A-Za-z0-9._~-]+', token) is not None,
                'missing or invalid Supervisor token')
        require(isinstance(timeout, (int, float)) and 0 < timeout <= 300, 'invalid timeout')
        self.token, self.timeout = token, timeout

    def call(self, method, path, body=None):
        cls = http.client.HTTPSConnection if self.scheme == 'https' else http.client.HTTPConnection
        conn = cls(self.host, self.port, timeout=self.timeout)
        try:
            headers = {'Authorization': 'Bearer ' + self.token}
            data = None
            if body is not None:
                data = json.dumps(body).encode()
                headers['Content-Type'] = 'application/json'
            conn.request(method, path, body=data, headers=headers)
            response = conn.getresponse()
            payload = response.read(2 * 1024 * 1024 + 1)
            require(response.status == 200 and len(payload) <= 2 * 1024 * 1024,
                    'Supervisor response rejected; outcome may be unknown')
            result = json.loads(payload)
            require(type(result) is dict and result.get('result') == 'ok'
                    and type(result.get('data')) is dict, 'invalid Supervisor response; outcome may be unknown')
            return result['data']
        except (OSError, http.client.HTTPException, ValueError):
            raise Refused('Supervisor request failed; outcome may be unknown') from None
        finally:
            conn.close()


def sync_dir(root):
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def persist(root, name, value):
    fd = os.open(root / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as f:
        json.dump(value, f, sort_keys=True)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())
    sync_dir(root)


def read(root, name):
    fd = os.open(root / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'r') as f:
        s = os.fstat(f.fileno())
        require(stat.S_ISREG(s.st_mode) and s.st_uid == os.geteuid() and not s.st_mode & 0o077
                and s.st_nlink == 1 and s.st_size <= 65536, 'invalid state file')
        value = json.load(f)
        # A prior writer may have returned an fsync error after creating a
        # complete-looking file. Synchronize again before trusting its data.
        os.fsync(f.fileno())
    sync_dir(root)
    require(type(value) is dict, 'invalid state document')
    return value


def exists(root, name):
    return os.path.lexists(root / name)


def initialize(root, url, addon, include_entire_share):
    endpoint(url)
    require(re.fullmatch(r'[a-zA-Z0-9_-]{1,128}', addon) is not None, 'invalid addon slug')
    require(include_entire_share is True, 'must explicitly acknowledge the entire share folder')
    require(root.is_absolute() and root.parent.resolve() == root.parent, 'state path must be absolute and unlinked')
    os.mkdir(root, 0o700)
    sync_dir(root.parent)
    persist(root, 'config.json', {'url': url.rstrip('/'), 'addon': addon,
                                  'name': 'pg17-cold-' + uuid4().hex})
    persist(root, 'lock', {})


class State:
    def __init__(self, root):
        self.root = root

    def __enter__(self):
        root = self.root
        require(root.is_absolute() and root.resolve() == root, 'state path must be absolute and unlinked')
        s = root.lstat()
        require(stat.S_ISDIR(s.st_mode) and s.st_uid == os.geteuid() and not s.st_mode & 0o077,
                'state directory must be private and owned')
        self.fd = os.open(root / 'lock', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            s = os.fstat(self.fd)
            require(stat.S_ISREG(s.st_mode) and s.st_uid == os.geteuid() and not s.st_mode & 0o077
                    and s.st_nlink == 1, 'invalid state lock')
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.config = read(root, 'config.json')
            c = self.config
            require(set(c) == {'url', 'addon', 'name'} and type(c['url']) is str
                    and type(c['addon']) is str and re.fullmatch(r'[a-zA-Z0-9_-]{1,128}', c['addon'])
                    and type(c['name']) is str and re.fullmatch(r'pg17-cold-[0-9a-f]{32}', c['name']), 'invalid config')
            endpoint(c['url'])
            return self
        except BaseException:
            os.close(self.fd)
            raise

    def __exit__(self, *args):
        os.close(self.fd)


def stopped(api, addon):
    info = api.call('GET', '/addons/' + addon + '/info')
    require(info.get('slug') == addon and info.get('state') == 'stopped', 'addon is not confirmed stopped')


def stop(state, api):
    root, addon = state.root, state.config['addon']
    require(not exists(root, 'stop-intent.json') and not exists(root, 'stop-confirmed.json')
            and not exists(root, 'backup-intent.json'), 'stop already attempted; reconcile, do not retry')
    info = api.call('GET', '/addons/' + addon + '/info')
    require(info.get('slug') == addon and info.get('state') in ('started', 'stopped'), 'unknown addon state')
    if info['state'] == 'started':
        persist(root, 'stop-intent.json', {'addon': addon})
        api.call('POST', '/addons/' + addon + '/stop')
    stopped(api, addon)
    persist(root, 'stop-confirmed.json', {'addon': addon})
    return {'state': 'stopped'}


def reconcile_stop(state, api):
    root, addon = state.root, state.config['addon']
    require(exists(root, 'stop-intent.json') and not exists(root, 'stop-confirmed.json')
            and not exists(root, 'backup-intent.json') and read(root, 'stop-intent.json') == {'addon': addon},
            'no unresolved stop intent')
    stopped(api, addon)
    persist(root, 'stop-confirmed.json', {'addon': addon})
    return {'state': 'stopped', 'reconciled': True}


def submit(state, api):
    root, c = state.root, state.config
    require(not exists(root, 'backup-intent.json') and not exists(root, 'backup-receipt.json')
            and not exists(root, 'backup-evidence.json'), 'backup already attempted; reconcile, do not retry')
    require(read(root, 'stop-confirmed.json') == {'addon': c['addon']}, 'stop not confirmed')
    stopped(api, c['addon'])
    jobs = api.call('GET', '/jobs/info')
    require(jobs.get('ignore_conditions') == [], 'Supervisor job conditions are ignored or unknown')
    body = {'name': c['name'], 'filename': c['name'] + '.tar', 'location': '.local',
            'addons': [c['addon']], 'homeassistant': False, 'folders': ['share'], 'background': True}
    persist(root, 'backup-intent.json', body)
    response = api.call('POST', '/backups/new/partial', body)
    job = response.get('job_id')
    slug = response.get('slug')
    require(type(job) is str and re.fullmatch(r'[0-9a-f]{32}', job)
            and (slug is None or type(slug) is str and re.fullmatch(r'[0-9a-f]{8}', slug)),
            'invalid backup receipt; outcome unknown')
    persist(root, 'backup-receipt.json', {'job_id': job, 'slug': slug})
    return {'state': 'submitted', 'job_id': job}


def job_ok(job, job_id, slug):
    require(type(job) is dict and job.get('uuid') == job_id
            and job.get('name') == 'backup_manager_partial_backup' and job.get('reference') == slug,
            'backup job identity mismatch')
    stack, seen = [(job, 0)], set()
    while stack:
        node, depth = stack.pop()
        require(len(seen) < 1024 and depth <= 32 and type(node) is dict, 'invalid job tree')
        uid = node.get('uuid')
        require(type(uid) is str and re.fullmatch(r'[0-9a-f]{32}', uid) and uid not in seen
                and node.get('done') is True and type(node.get('progress')) is int and node['progress'] == 100
                and type(node.get('errors')) is list and node['errors'] == []
                and type(node.get('child_jobs')) is list, 'incomplete or failed job tree')
        seen.add(uid)
        require(len(stack) + len(node['child_jobs']) + len(seen) <= 1024, 'job tree too large')
        stack.extend((child, depth + 1) for child in node['child_jobs'])


def reconcile_backup(state, api):
    root, c = state.root, state.config
    require(not exists(root, 'backup-evidence.json'), 'backup evidence already recorded')
    expected = {'name': c['name'], 'filename': c['name'] + '.tar', 'location': '.local',
                'addons': [c['addon']], 'homeassistant': False, 'folders': ['share'], 'background': True}
    require(read(root, 'backup-intent.json') == expected, 'invalid backup intent')
    require(exists(root, 'backup-receipt.json'), 'unknown submission: no durable job ID; investigate read-only, never resubmit')
    receipt = read(root, 'backup-receipt.json')
    require(set(receipt) == {'job_id', 'slug'}, 'invalid receipt')
    job_id, recorded_slug = receipt['job_id'], receipt['slug']
    require(type(job_id) is str and re.fullmatch(r'[0-9a-f]{32}', job_id)
            and (recorded_slug is None or type(recorded_slug) is str and re.fullmatch(r'[0-9a-f]{8}', recorded_slug)), 'invalid receipt')
    stopped(api, c['addon'])
    job = api.call('GET', '/jobs/' + job_id)
    slug = job.get('reference')
    require(type(slug) is str and re.fullmatch(r'[0-9a-f]{8}', slug)
            and (recorded_slug is None or recorded_slug == slug), 'backup slug unknown or mismatched')
    job_ok(job, job_id, slug)
    info = api.call('GET', '/backups/' + slug + '/info')
    addons = info.get('addons')
    require(info.get('slug') == slug and info.get('name') == c['name'] and info.get('type') == 'partial'
            and 'homeassistant' in info and info['homeassistant'] is None
            and info.get('folders') == ['share'] and info.get('location') in (None, '.local')
            and 'location' in info and type(addons) is list and len(addons) == 1
            and type(addons[0]) is dict and addons[0].get('slug') == c['addon'], 'backup scope mismatch')
    stopped(api, c['addon'])
    evidence = {'job_id': job_id, 'slug': slug, 'addon': c['addon'], 'name': c['name'],
                'result': 'job_and_scope_observed', 'restore_verified': False, 'fence_verified': False}
    persist(root, 'backup-evidence.json', evidence)
    return evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['init', 'stop', 'reconcile-stop', 'submit', 'reconcile-backup'])
    parser.add_argument('--state', required=True, type=Path)
    parser.add_argument('--url')
    parser.add_argument('--addon')
    parser.add_argument('--include-entire-share', action='store_true')
    parser.add_argument('--timeout', type=float, default=30)
    args = parser.parse_args()
    try:
        if args.command == 'init':
            require(args.url is not None and args.addon is not None, 'init requires URL and addon')
            initialize(args.state, args.url, args.addon, args.include_entire_share)
            result = {'state': 'initialized'}
        else:
            require(args.url is None and args.addon is None and not args.include_entire_share, 'configuration is immutable')
            with State(args.state) as state:
                api = API(state.config['url'], os.environ.get('SUPERVISOR_TOKEN'), args.timeout)
                result = {'stop': stop, 'reconcile-stop': reconcile_stop, 'submit': submit,
                          'reconcile-backup': reconcile_backup}[args.command](state, api)
        print(json.dumps(result, sort_keys=True))
    except (Refused, OSError, ValueError, json.JSONDecodeError) as exc:
        print('STOP: ' + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
