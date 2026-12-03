#!/usr/bin/env python3
"""Synthetic-only durable PG16->17 coordination model; no migration is run.

Never use for customer data. No action in this program contacts Supervisor,
starts a process, touches addon files, or authorizes a real upgrade.
"""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys
from urllib.parse import quote


STAGES = ('source_quiescence', 'cold_backup_submission', 'cold_backup_completion_and_restore',
          'logical_conversion', 'application_validation', 'cutover')
FAILURES = ('verification_failed', 'operation_failed', 'outcome_unknown')
INITIAL = (0, 'initial', STAGES[0], 'ready', '')
SCHEMA = ('CREATE TABLE events (revision INTEGER PRIMARY KEY, action TEXT NOT NULL, '
          'stage TEXT NOT NULL, status TEXT NOT NULL, code TEXT NOT NULL)')


class Refused(Exception):
    pass


def _sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _directory(path):
    path = Path(path)
    if not path.is_absolute() or path.is_symlink() or path.resolve() != path:
        raise Refused('state directory must be absolute and unlinked')
    st = path.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o077:
        raise Refused('state directory must be private and owned by this user')
    return path


def _database(directory):
    directory = _directory(directory)
    path = directory / 'synthetic-coordinator.sqlite3'
    st = path.lstat()
    if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid() or
            st.st_mode & 0o077 or st.st_nlink != 1):
        raise Refused('invalid coordinator state file')
    return path


def _connect(path):
    # mode=rw refuses to create a missing database. DELETE journal and FULL
    # synchronous are local SQLite crash-safety measures, not a distributed lock.
    conn = sqlite3.connect('file:' + quote(str(path), safe='/') + '?mode=rw',
                           uri=True, isolation_level=None, timeout=2)
    try:
        if conn.execute('PRAGMA journal_mode').fetchone() != ('delete',):
            raise Refused('unsupported journal mode')
        conn.execute('PRAGMA synchronous=FULL')
        return conn
    except BaseException:
        conn.close()
        raise


def _next(current, action, stage, code):
    _, _, active, status, _ = current
    if stage != active or status in ('failed', 'synthetic_complete'):
        raise Refused('stage or state does not permit this action')
    if action == 'start' and status == 'ready' and code == '':
        return stage, 'in_progress'
    if action == 'simulate_success' and status == 'in_progress' and code == '':
        index = STAGES.index(stage)
        return (STAGES[index + 1], 'ready') if index + 1 < len(STAGES) else (stage, 'synthetic_complete')
    if action == 'fail' and status == 'in_progress' and code in FAILURES:
        return stage, 'failed'
    raise Refused('invalid transition or failure code')


def _history(conn):
    # A trigger or a modified table can change an apparently valid insert, so
    # validate the entire expected schema, not just table and column names.
    schema = conn.execute('SELECT type, name, tbl_name, sql FROM sqlite_master').fetchall()
    if schema != [('table', 'events', 'events', SCHEMA)]:
        raise Refused('unexpected coordinator schema')
    rows = conn.execute('SELECT revision, action, stage, status, code FROM events ORDER BY revision LIMIT ?',
                        (2 + 2 * len(STAGES),)).fetchall()
    if not rows or rows[0] != INITIAL or len(rows) > 1 + 2 * len(STAGES):
        raise Refused('invalid coordinator history')
    current = rows[0]
    for row in rows[1:]:
        revision, action, stage, status, code = row
        if type(revision) is not int or revision != current[0] + 1:
            raise Refused('invalid coordinator history')
        # An event records the stage it acted on, including the success event
        # that advanced to the next stage. Reconstruct the state from history.
        next_stage, next_status = _next(current, action, stage, code)
        if status != next_status:
            raise Refused('invalid coordinator history')
        current = (revision, action, next_stage, status, code)
    return current


def _view(current):
    return {'revision': current[0], 'stage': current[2], 'status': current[3],
            'failure_code': current[4] if current[3] == 'failed' else None,
            'mode': 'synthetic_only', 'real_execution': 'disabled',
            'real_supervisor_backup_and_restore': 'not_verified',
            'real_all_writer_quiescence': 'not_verified',
            'backup_scope': {'addon_data': 'not_verified', '/share': 'not_verified',
                             '/app_config': 'not_verified'},
            'external_worker': 'not_implemented'}


def initialize(directory, *, synthetic_only=False):
    if synthetic_only is not True:
        raise Refused('real execution is disabled; synthetic opt-in is required')
    directory = Path(directory)
    if not directory.is_absolute() or directory.parent.resolve() != directory.parent:
        raise Refused('state directory must have an absolute, unlinked parent')
    os.mkdir(directory, 0o700)  # never adopt or delete an existing directory
    _sync_dir(directory.parent)
    path = directory / 'synthetic-coordinator.sqlite3'
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    _sync_dir(directory)
    conn = _connect(_database(directory))
    try:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute(SCHEMA)
        conn.execute('INSERT INTO events VALUES (?, ?, ?, ?, ?)', INITIAL)
        current = _history(conn)
        conn.execute('COMMIT')
        _sync_dir(directory)
        return _view(current)
    finally:
        conn.close()


def status(directory):
    conn = _connect(_database(directory))
    try:
        # Schema and history must be read from the same SQLite snapshot.
        conn.execute('BEGIN')
        current = _history(conn)
        conn.execute('COMMIT')
        return _view(current)
    finally:
        conn.close()


def transition(directory, action, stage, revision, *, code='', synthetic_only=False):
    if synthetic_only is not True:
        raise Refused('real execution is disabled; synthetic opt-in is required')
    if type(revision) is not int or revision < 0:
        raise Refused('invalid revision')
    conn = _connect(_database(directory))
    try:
        conn.execute('BEGIN IMMEDIATE')
        current = _history(conn)
        if current[0] != revision:
            raise Refused('stale revision')
        next_stage, next_status = _next(current, action, stage, code)
        conn.execute('INSERT INTO events VALUES (?, ?, ?, ?, ?)',
                     (revision + 1, action, stage, next_status, code))
        expected = (revision + 1, action, next_stage, next_status, code)
        if _history(conn) != expected:
            raise Refused('unexpected coordinator history after transition')
        conn.execute('COMMIT')
        return _view(expected)
    finally:
        # sqlite rolls back an uncommitted transaction on close, including errors.
        conn.close()


class SafeParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default includes the invalid value, which may be a secret.
        self.exit(2, 'synthetic coordinator: invalid arguments\n')


def main(argv=None):
    parser = SafeParser(description=__doc__)
    parser.add_argument('action', choices=('init', 'status', 'start', 'simulate_success', 'fail'))
    parser.add_argument('--state-dir', required=True)
    parser.add_argument('--synthetic-only', action='store_true')
    parser.add_argument('--stage', choices=STAGES)
    parser.add_argument('--revision', type=int)
    parser.add_argument('--failure-code', choices=FAILURES, default='')
    args = parser.parse_args(argv)
    try:
        if args.action in ('init', 'status'):
            if args.stage is not None or args.revision is not None or args.failure_code:
                raise Refused('unexpected transition arguments')
            result = (initialize(args.state_dir, synthetic_only=args.synthetic_only)
                      if args.action == 'init' else status(args.state_dir))
        else:
            result = transition(args.state_dir, args.action, args.stage, args.revision,
                                code=args.failure_code, synthetic_only=args.synthetic_only)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (Refused, OSError, sqlite3.Error, ValueError):
        # Never echo paths, input, database content or secrets on failure.
        print('synthetic coordinator refused or state is unavailable; preserve it for investigation', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
