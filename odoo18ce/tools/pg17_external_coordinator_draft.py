#!/usr/bin/env python3
"""Offline simulation of a fail-closed external upgrade coordinator.

No real adapters, CLI, service calls, migration, or production authorization.
All evidence is synthetic and supplied by the test; it is not an attestation.
"""
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from urllib.parse import quote
from uuid import uuid4


STAGES = ('capacity', 'fence', 'backup_submit', 'backup_verify', 'convert',
          'validate', 'expose', 'postcheck')
SCHEMA = "CREATE TABLE state (id INTEGER PRIMARY KEY CHECK(id=1), document TEXT NOT NULL)"
TOKEN = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}\Z')
DIGEST = re.compile(r'[0-9a-f]{64}\Z')


class Refused(Exception):
    pass


def _token(value):
    return isinstance(value, str) and TOKEN.fullmatch(value) is not None


def _exact(value, keys):
    return type(value) is dict and set(value) == set(keys)


def _yes(value):
    return value is True


def _db(root):
    p = Path(root)
    if not p.is_absolute() or p.resolve() != p:
        raise Refused('registry path must be absolute and unlinked')
    s = p.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid != os.geteuid() or s.st_mode & 0o077:
        raise Refused('registry must be private and owned')
    db = p / 'registry.sqlite3'
    s = db.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_uid != os.geteuid() or s.st_mode & 0o077 or s.st_nlink != 1:
        raise Refused('invalid registry file')
    return db


def _connect(root):
    db = _db(root)
    conn = sqlite3.connect('file:' + quote(str(db), safe='/') + '?mode=rw',
                           uri=True, timeout=5, isolation_level=None)
    try:
        if conn.execute('PRAGMA journal_mode').fetchone() != ('delete',):
            raise Refused('unsupported journal mode')
        conn.execute('PRAGMA synchronous=FULL')
        if conn.execute('SELECT type,name,tbl_name,sql FROM sqlite_master').fetchall() != [
                ('table', 'state', 'state', SCHEMA)]:
            raise Refused('unexpected schema')
        return conn
    except BaseException:
        conn.close()
        raise


def _sync_dir(p):
    fd = os.open(p, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def initialize(root, *, synthetic_only=False):
    if synthetic_only is not True:
        raise Refused('synthetic opt-in required')
    p = Path(root)
    if not p.is_absolute() or p.parent.resolve() != p.parent:
        raise Refused('invalid registry path')
    os.mkdir(p, 0o700)  # never adopt an existing or partially initialized registry
    _sync_dir(p.parent)
    fd = os.open(p / 'registry.sqlite3', os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    _sync_dir(p)
    conn = sqlite3.connect(str(p / 'registry.sqlite3'), isolation_level=None)
    try:
        conn.execute('PRAGMA synchronous=FULL')
        conn.execute('BEGIN IMMEDIATE')
        conn.execute(SCHEMA)
        conn.execute('INSERT INTO state VALUES (1, ?)', (json.dumps({'revision': 0, 'run': None, 'completed': []}),))
        conn.execute('COMMIT')
        _sync_dir(p)
    finally:
        conn.close()


def _load(conn):
    rows = conn.execute('SELECT id, document FROM state').fetchall()
    if len(rows) != 1 or rows[0][0] != 1:
        raise Refused('invalid registry')
    try:
        d = json.loads(rows[0][1])
        if not _exact(d, ('revision', 'run', 'completed')) or type(d['revision']) is not int or d['revision'] < 0:
            raise ValueError()
        if type(d['completed']) is not list or any(type(x) is not dict or x.get('status') != 'complete' for x in d['completed']):
            raise ValueError()
        for r in d['completed'] + ([d['run']] if d['run'] is not None else []):
            if not _exact(r, ('id', 'service', 'stage', 'status', 'request', 'fence', 'backup', 'exposure_intent', 'proofs', 'intents')):
                raise ValueError()
            if (not _token(r['id']) or not _token(r['service']) or r['stage'] not in STAGES or
                r['status'] not in ('ready', 'pending', 'unknown', 'failed', 'complete', 'rolled_back') or
                (r['request'] is not None and not _token(r['request'])) or
                (r['fence'] is not None and not _token(r['fence'])) or
                (r['backup'] is not None and not _token(r['backup'])) or
                type(r['exposure_intent']) is not bool):
                raise ValueError()
            if type(r['proofs']) is not dict or any(k not in STAGES or type(v) is not dict for k, v in r['proofs'].items()):
                raise ValueError()
            if (r['status'] in ('pending', 'unknown', 'failed')) != (r['request'] is not None):
                raise ValueError()
            if r['status'] == 'complete' and (r['stage'] != 'postcheck' or not r['exposure_intent']):
                raise ValueError()
            if r['exposure_intent'] and r['stage'] not in ('expose', 'postcheck'):
                raise ValueError()
            if r['stage'] not in ('capacity', 'fence') and r['fence'] is None:
                raise ValueError()
            if r['stage'] in ('backup_verify', 'convert', 'validate', 'expose', 'postcheck') and r['backup'] is None:
                raise ValueError()
            index = STAGES.index(r['stage'])
            passed = STAGES[:index + (r['status'] == 'complete')]
            if set(r['proofs']) != set(passed):
                raise ValueError()
            expected_intents = set(passed) | ({r['stage']} if r['status'] in ('pending', 'unknown', 'failed') else set())
            if (type(r['intents']) is not dict or set(r['intents']) != expected_intents or
                    any(not _token(v) for v in r['intents'].values()) or
                    (r['request'] is not None and r['intents'][r['stage']] != r['request'])):
                raise ValueError()
            for stage in passed:
                context = dict(r, stage=stage)
                if not _valid_evidence(context, r['proofs'][stage]):
                    raise ValueError()
            if 'fence' in passed and r['proofs']['fence']['epoch'] != r['fence']:
                raise ValueError()
            if 'backup_submit' in passed and r['proofs']['backup_submit']['backup_id'] != r['backup']:
                raise ValueError()
            exposure_expected = (r['stage'] == 'postcheck' or
                                 (r['stage'] == 'expose' and r['status'] in ('pending', 'unknown', 'failed')))
            if r['exposure_intent'] != exposure_expected:
                raise ValueError()
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        raise Refused('invalid registry state') from None
    return d


def _transaction(root, change=None, revision=None):
    conn = _connect(root)
    try:
        conn.execute('BEGIN IMMEDIATE' if change else 'BEGIN')
        d = _load(conn)
        if change:
            if type(revision) is not int or revision != d['revision']:
                raise Refused('stale revision')
            change(d)
            d['revision'] += 1
            conn.execute('UPDATE state SET document=? WHERE id=1', (json.dumps(d, sort_keys=True),))
            if _load(conn) != d:
                raise Refused('invalid resulting state')
        conn.execute('COMMIT')
        return d
    finally:
        conn.close()


def status(root):
    return _transaction(root)


def start(root, revision, service, *, synthetic_only=False):
    if synthetic_only is not True or not _token(service):
        raise Refused('invalid simulation')
    def change(d):
        if d['run'] is not None and d['run']['status'] != 'complete':
            raise Refused('previous migration is unresolved')
        if d['run'] is not None:
            d['completed'].append(d['run'])
        d['run'] = dict(id=uuid4().hex, service=service, stage='capacity', status='ready',
                        request=None, fence=None, backup=None, exposure_intent=False, proofs={}, intents={})
    return _transaction(root, change, revision)


def begin(root, revision, stage, *, synthetic_only=False):
    if synthetic_only is not True:
        raise Refused('synthetic opt-in required')
    def change(d):
        r = d['run']
        if r is None or r['status'] != 'ready' or r['stage'] != stage:
            raise Refused('stage not ready')
        r['status'] = 'pending'
        r['request'] = uuid4().hex
        r['intents'][stage] = r['request']
        # Persist before any potential target-write exposure, even on lost reply.
        if stage == 'expose':
            r['exposure_intent'] = True
    return _transaction(root, change, revision)


def _valid_evidence(r, e):
    stage = r['stage']
    keys = {
        'capacity': ('current_and_dependencies_fit', 'minimums_preserved', 'source_and_backup_reported', 'database_and_schedule_in_boundary'),
        'fence': ('epoch', 'all_writers_stopped', 'restart_and_scheduler_blocked'),
        'backup_submit': ('fence', 'continuous', 'backup_id', 'accepted'),
        'backup_verify': ('fence', 'continuous', 'backup_id', 'completed', 'artifact_digest', 'independent_storage', 'scope_data', 'scope_share', 'scope_app_config', 'scope_external', 'restore_isolated', 'restored_artifact_digest', 'restored_pg16_odoo', 'rows_and_attachments', 'restore_permissions'),
        'convert': ('fence', 'continuous', 'conversion_verified'),
        'validate': ('fence', 'continuous', 'destination_data', 'application'),
        'expose': ('fence', 'continuous', 'target_exposed'),
        'postcheck': ('fence', 'continuous', 'public_routes_mcp', 'permissions', 'sole_writer_scheduler', 'backup_schedule'),
    }[stage]
    if not _exact(e, keys):
        return False
    if stage not in ('capacity', 'fence') and (e['fence'] != r['fence'] or not _yes(e['continuous'])):
        return False
    if stage == 'fence' and not _token(e['epoch']):
        return False
    if stage == 'backup_submit' and not _token(e['backup_id']):
        return False
    if stage == 'backup_verify' and (e['backup_id'] != r['backup'] or not isinstance(e['artifact_digest'], str) or not DIGEST.fullmatch(e['artifact_digest']) or e['restored_artifact_digest'] != e['artifact_digest']):
        return False
    non_boolean = {'epoch', 'fence', 'backup_id', 'artifact_digest', 'restored_artifact_digest'}
    return all(_yes(v) for k, v in e.items() if k not in non_boolean)


def resolve(root, revision, request, outcome, evidence=None, *, synthetic_only=False):
    if synthetic_only is not True or outcome not in ('success', 'failed', 'unknown'):
        raise Refused('invalid simulation')
    def change(d):
        r = d['run']
        if r is None or r['status'] != 'pending' or r['request'] != request or not _token(request):
            raise Refused('request does not match pending intent')
        if outcome == 'success' and not _valid_evidence(r, evidence):
            raise Refused('incomplete or mismatched synthetic evidence')
        if outcome != 'success':
            r['status'] = outcome
            return
        r['request'] = None
        r['proofs'][r['stage']] = evidence
        if r['stage'] == 'fence':
            r['fence'] = evidence['epoch']
        if r['stage'] == 'backup_submit':
            r['backup'] = evidence['backup_id']
        i = STAGES.index(r['stage'])
        if i == len(STAGES) - 1:
            r['status'] = 'complete'
        else:
            r['stage'], r['status'] = STAGES[i + 1], 'ready'
    return _transaction(root, change, revision)


def rollback(root, revision, fence, *, synthetic_only=False):
    """Record a simulated decision, never manipulate data or release fencing."""
    if synthetic_only is not True:
        raise Refused('synthetic opt-in required')
    def change(d):
        r = d['run']
        if (r is None or r['status'] != 'ready' or r['exposure_intent'] or
                r['stage'] not in ('convert', 'validate', 'expose') or
                not _token(fence) or fence != r['fence']):
            raise Refused('rollback unsafe or outcome unresolved')
        r['status'] = 'rolled_back'
    return _transaction(root, change, revision)
