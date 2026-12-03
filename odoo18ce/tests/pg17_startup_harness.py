#!/usr/bin/env python3
"""Opt-in disposable-container startup experiment; NEVER use with real data.

Every startup runs one real stage. Pending or failed work blocks restart. This
is a test-only controller, not an addon startup hook or a production fence.
"""
import argparse
import fcntl
import os
import signal
from pathlib import Path
import sqlite3
import sys
import tempfile

import pg17_offline_e2e as lab
import synthetic_cold_bridge as bridge

STAGES = ('seed', 'backup_restore', 'convert', 'switch', 'expose')


class Blocked(Exception):
    pass


class Ledger:
    """Local process-crash journal, scoped to a freshly created test root."""
    def __init__(self, root):
        self.db = sqlite3.connect(root / 'startup.sqlite', timeout=5, isolation_level=None)
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('CREATE TABLE IF NOT EXISTS stages (number INTEGER PRIMARY KEY, name TEXT NOT NULL, state TEXT NOT NULL)')

    def close(self):
        self.db.close()

    def start(self):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            rows = self.db.execute('SELECT number,name,state FROM stages ORDER BY number').fetchall()
            for i, row in enumerate(rows):
                if row != (i, STAGES[i] if i < len(STAGES) else None, 'done'):
                    raise Blocked('pending, failed or invalid startup state; manual investigation required')
            if len(rows) == len(STAGES):
                self.db.execute('COMMIT')
                return None
            index = len(rows)
            self.db.execute('INSERT INTO stages VALUES (?,?,?)', (index, STAGES[index], 'pending'))
            self.db.execute('COMMIT')
            return STAGES[index]
        except BaseException:
            if self.db.in_transaction:
                self.db.execute('ROLLBACK')
            raise

    def finish(self, stage, state):
        if state not in ('done', 'failed'):
            raise ValueError('invalid result')
        self.db.execute('BEGIN IMMEDIATE')
        try:
            updated = self.db.execute("UPDATE stages SET state=? WHERE name=? AND state='pending'", (state, stage)).rowcount
            if updated != 1:
                raise Blocked('startup intent changed')
            self.db.execute('COMMIT')
        except BaseException:
            if self.db.in_transaction:
                self.db.execute('ROLLBACK')
            raise


def run_startup(root, perform, crash_after=None):
    # This lock protects cooperating startup processes within this single lab.
    with (root / 'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        ledger = Ledger(root)
        try:
            stage = ledger.start()
            if stage is None:
                return 'complete'
            try:
                perform(stage)
                if stage == crash_after:
                    os._exit(77)  # effect happened, acknowledgement lost
                ledger.finish(stage, 'done')
                return stage
            except Exception:
                ledger.finish(stage, 'failed')
                raise
        finally:
            ledger.close()


class Experiment:
    def __init__(self, root, args, dirty=False, crash_exposure=False, crash_rename=False):
        self.root, self.args, self.dirty = root, args, dirty
        self.crash_exposure = crash_exposure
        self.crash_rename = crash_rename
        self.data = root / 'data'
        self.sock = root / 'sock'
        self.env = {'PATH': '/usr/bin:/bin', 'HOME': str(root), 'TMPDIR': str(root),
                    'LANG': 'C', 'LC_ALL': 'C', 'PGPASSFILE': '/dev/null'}

    def server(self, version, cluster, port):
        return lab.Server(getattr(self.args, 'pg%d_bin' % version), cluster, self.sock,
                          port, self.root / ('pg%d-%s.log' % (version, cluster.parent.name)), self.env)

    def checked(self, server, user):
        server.start()
        lab.assert_owned(self.args.pg17_bin, server, user)

    def check_row(self, server, user):
        result = lab.sql(self.args.pg17_bin, server, user, 'odoo_synthetic',
                         "SELECT id||':'||body FROM synthetic_record")
        if result != '1:startup-fixture':
            raise Blocked('synthetic database content mismatch')
        extension = lab.sql(self.args.pg17_bin, server, user, 'odoo_synthetic',
                            "SELECT extversion || ':' || similarity('woowtech', 'woowtech')::text "
                            "FROM pg_extension WHERE extname = 'pg_trgm'")
        if extension != '1.6:1':
            raise Blocked('synthetic pg_trgm extension mismatch')

    def perform(self, stage):
        getattr(self, stage)()

    def seed(self):
        self.data.mkdir(mode=0o700); self.sock.mkdir(mode=0o700)
        lab.init(self.args.pg16_bin, self.args.pg16_share, self.data / 'postgres', 'postgres', self.env)
        source = self.server(16, self.data / 'postgres', lab.port())
        try:
            self.checked(source, 'postgres')
            lab.sql(self.args.pg17_bin, source, 'postgres', 'postgres', 'CREATE ROLE odoo_owner LOGIN')
            lab.sql(self.args.pg17_bin, source, 'postgres', 'postgres', 'CREATE DATABASE odoo_synthetic OWNER odoo_owner')
            lab.sql(self.args.pg17_bin, source, 'postgres', 'odoo_synthetic',
                    "CREATE EXTENSION pg_trgm; CREATE TABLE synthetic_record (id int PRIMARY KEY, body text); INSERT INTO synthetic_record VALUES (1, 'startup-fixture')")
            self.check_row(source, 'postgres')
        finally:
            source.stop()
        # Only this fixed generated filestore fixture is accepted by the bridge.
        source_odoo = self.root / 'fixture-odoo'
        attachment = source_odoo / 'filestore' / bridge.DB / bridge.STORE_FNAME
        attachment.parent.mkdir(parents=True, mode=0o700)
        attachment.write_bytes(bridge.CONTENT)

    def backup_restore(self):
        result = bridge.make_restored_copy(self.root, self.data, self.root / 'fixture-odoo', self.args.pg16_bin)
        restored = self.server(16, result['data'] / 'postgres', lab.port())
        try:
            self.checked(restored, 'postgres')
            self.check_row(restored, 'postgres')
        finally:
            restored.stop()
        bridge.assert_original_retained(result, self.args.pg16_bin)
        # Restore is a local synthetic copy on the same filesystem; no production
        # backup independence, scope, authenticity, or all-writer fence is implied.

    def convert(self):
        import pg17_cutover_candidate as cutover
        # Re-open and check the actual archive against the still-cold fixture;
        # a completed ledger row alone is not evidence that it remains intact.
        with bridge.cold.SyntheticArchive(self.root / 'cold-archive/backup.tar') as archive:
            archive.preflight(bridge.preflight, self.data, self.root / 'synthetic-share/odoo_addons')
            archive.check_unchanged()
        if (self.data / 'odoo/filestore' / bridge.DB / bridge.STORE_FNAME).read_bytes() != bridge.CONTENT:
            raise Blocked('synthetic filestore content changed')
        cutover.create_hold(self.data)
        source = self.server(16, self.data / 'postgres', lab.port())
        staging = self.data / 'postgres17-staging'
        lab.init(self.args.pg17_bin, self.args.pg17_share, staging, 'ha_migration_lab', self.env)
        target_port = lab.port()
        if source.number == target_port:
            raise Blocked('loopback ports collided')
        target = self.server(17, staging, target_port)
        try:
            self.checked(source, 'postgres'); self.checked(target, 'ha_migration_lab')
            if self.dirty:
                lab.sql(self.args.pg17_bin, target, 'ha_migration_lab', 'postgres', 'CREATE TABLE deliberately_dirty (n int)')
            dump = self.root / 'dump'; dump.mkdir(mode=0o700)
            lab.helper(self.args.pg17_bin, source, target, dump, self.env)
            self.check_row(target, 'ha_migration_lab')
        finally:
            try:
                target.stop()
            finally:
                source.stop()

    def switch(self):
        if self.crash_rename:
            code = '''import os, signal, sys
from argparse import Namespace
sys.path.insert(0, sys.argv[1])
import pg17_cutover_candidate as c
real = c.no_replace_rename
def interrupt(source, target):
    real(source, target)
    os.kill(os.getpid(), signal.SIGKILL)
c.no_replace_rename = interrupt
c.run(Namespace(action='begin', data_dir=sys.argv[2], pg16_bin=sys.argv[3],
                pg17_bin=sys.argv[4], confirm_backup=True, confirm_data=True, confirm_isolation=True))
'''
            lab.invoke([sys.executable, '-c', code, lab.TOOLS, self.data,
                        self.args.pg16_bin, self.args.pg17_bin], env=self.env, expected=-signal.SIGKILL)
            os._exit(79)
        lab.cutover('begin', self.data, self.args.pg16_bin, self.args.pg17_bin, self.env)
        lab.invoke(['bash', lab.GATE, self.data, 'run'], env=self.env, expected=1)

    def expose(self):
        lab.cutover('mark-target-exposed', self.data, self.args.pg16_bin, self.args.pg17_bin, self.env)
        if self.crash_exposure:
            os._exit(78)  # exposure intent persisted; no acknowledgement
        # The add-on gate still refuses. Only this disposable lab deliberately
        # starts the switched cluster after the helper's durable exposure intent.
        lab.invoke(['bash', lab.GATE, self.data, 'run'], env=self.env, expected=1)
        target = self.server(17, self.data / 'postgres', lab.port())
        try:
            self.checked(target, 'ha_migration_lab')
            self.check_row(target, 'ha_migration_lab')
            lab.sql(self.args.pg17_bin, target, 'ha_migration_lab', 'odoo_synthetic',
                    "INSERT INTO synthetic_record VALUES (2, 'pg17-only')")
        finally:
            target.stop()
        _, err = lab.cutover('rollback', self.data, self.args.pg16_bin, self.args.pg17_bin, self.env, expected=1)
        if 'exposure' not in err:
            raise Blocked('rollback did not refuse recorded exposure')
        source = self.server(16, self.data / 'postgres16-preserved', lab.port())
        try:
            self.checked(source, 'postgres')
            self.check_row(source, 'postgres')
        finally:
            source.stop()


def child_start(experiment, crash_after=None):
    pid = os.fork()
    if pid == 0:
        try:
            result = run_startup(experiment.root, experiment.perform, crash_after)
            print('startup: ' + result, flush=True)
            os._exit(0)
        except Exception as exc:
            print('startup blocked: ' + str(exc), file=sys.stderr, flush=True)
            os._exit(1)
    _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status)


def scenario(args, kind):
    with tempfile.TemporaryDirectory(prefix='pg17-startup-', dir='/tmp') as tmp:
        root = Path(tmp)
        experiment = Experiment(root, args, dirty=(kind == 'dirty'),
                                crash_exposure=(kind == 'lost-exposure-reply'),
                                crash_rename=(kind == 'interrupted-rename'))
        sys.path.insert(0, str(lab.TOOLS))
        for stage in STAGES:
            if kind == 'dirty' and stage == 'convert':
                if child_start(experiment) != 1 or child_start(experiment) != 1:
                    raise Blocked('dirty target failure did not block restart')
                if (root / 'data/postgres-migration').exists():
                    raise Blocked('cutover attempted after conversion failure')
                return
            if kind == 'interrupted-rename' and stage == 'switch':
                if child_start(experiment) != 79 or child_start(experiment) != 1:
                    raise Blocked('interrupted cutover did not block restart')
                if not ((experiment.data / 'postgres16-preserved/PG_VERSION').is_file()
                        and (experiment.data / 'postgres17-staging/PG_VERSION').is_file()
                        and (experiment.data / 'postgres-migration/state.json').is_file()
                        and not (experiment.data / 'postgres').exists()):
                    raise Blocked('interrupted cutover layout unexpected')
                lab.invoke(['bash', lab.GATE, experiment.data, 'run'], env=experiment.env, expected=1)
                return
            if kind == 'lost-exposure-reply' and stage == 'expose':
                if child_start(experiment) != 78 or child_start(experiment) != 1:
                    raise Blocked('pending exposure did not block restart')
                _, err = lab.cutover('rollback', experiment.data, args.pg16_bin, args.pg17_bin, experiment.env, expected=1)
                if 'exposure' not in err:
                    raise Blocked('exposure intent did not block rollback')
                lab.invoke(['bash', lab.GATE, experiment.data, 'run'], env=experiment.env, expected=1)
                return
            crash = stage if kind == 'lost-switch-reply' and stage == 'switch' else None
            expected = 77 if crash else 0
            if child_start(experiment, crash) != expected:
                raise Blocked('unexpected startup result at ' + stage)
            if crash:
                if child_start(experiment) != 1:
                    raise Blocked('pending switch did not block restart')
                if not (root / 'data/postgres-migration/state.json').is_file():
                    raise Blocked('cutover journal missing after lost reply')
                lab.invoke(['bash', lab.GATE, experiment.data, 'run'], env=experiment.env, expected=1)
                return
        if child_start(experiment) != 0:
            raise Blocked('completed startup was not idempotent')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--synthetic-only', action='store_true', required=True)
    p.add_argument('--pg16-bin', type=Path, required=True)
    p.add_argument('--pg17-bin', type=Path, required=True)
    p.add_argument('--pg16-share', type=Path)
    p.add_argument('--pg17-share', type=Path)
    args = p.parse_args()
    lab.preflight()
    env = {'PATH': '/usr/bin:/bin', 'HOME': '/tmp', 'LANG': 'C', 'LC_ALL': 'C'}
    lab.check_bins(args.pg16_bin, 16, env); lab.check_bins(args.pg17_bin, 17, env)
    for kind in ('success', 'dirty', 'interrupted-rename', 'lost-switch-reply', 'lost-exposure-reply'):
        print('scenario: ' + kind, flush=True)
        scenario(args, kind)
    print('PASS: disposable startup orchestration, restart, dirty target and lost cutover reply')


if __name__ == '__main__':
    try:
        main()
    except (Blocked, lab.Refused, OSError, ValueError) as exc:
        print('REFUSED OR FAILED: ' + str(exc), file=sys.stderr)
        sys.exit(1)
