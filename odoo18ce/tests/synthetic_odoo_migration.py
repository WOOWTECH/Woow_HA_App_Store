"""Opt-in fixed Odoo fixture for the disposable offline PG migration harness.

No external database endpoints, customer files, addons or credentials accepted.
"""
import os
from pathlib import Path
import shutil
import stat

from synthetic_odoo_attachment import CONTENT, STORE_FNAME
from synthetic_odoo_runtime import BOOTSTRAP, ORM_CHILD

ODOO_COMMIT = '759e02af99868f9ed4bfa93d08ee7077173d92eb'
DB = 'synthetic_app'
ODOO_OWNER = 'synthetic_odoo'
PROBE = Path(__file__).resolve().parents[1] / 'tools/pg17_orm_probe.py'
FIXTURE = Path(__file__).with_name('synthetic_odoo_attachment.py')


class FixtureError(ValueError):
    pass


def check_runtime(root, python, env, invoke):
    root, python = Path(root), Path(python)
    if (not root.is_absolute() or root.is_symlink() or not root.is_dir()
            or not python.is_absolute() or not python.is_file() or not os.access(python, os.X_OK)
            or not (root / 'odoo-bin').is_file()):
        raise FixtureError('trusted synthetic Odoo runtime is missing')
    git = ['git', '-c', 'safe.directory=' + str(root), '-C', str(root)]
    rev, _ = invoke(git + ['rev-parse', 'HEAD'], env=env)
    dirty, _ = invoke(git + ['status', '--porcelain', '--untracked-files=all', '--ignored=matching'], env=env)
    if rev != ODOO_COMMIT or dirty:
        raise FixtureError('Odoo checkout does not match the clean pinned synthetic version')
    return root, python


def copy_synthetic_filestore(source, target):
    """Copy only the generated fixture, never follow links or accept special files."""
    source, target = Path(source), Path(target)
    expected = source / STORE_FNAME
    if source.is_symlink() or not source.is_dir() or expected.is_symlink() or not expected.is_file():
        raise FixtureError('source synthetic filestore is missing or linked')
    for current, dirs, files in os.walk(source, followlinks=False):
        for name in dirs + files:
            item = Path(current) / name
            mode = item.lstat().st_mode
            if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                raise FixtureError('source synthetic filestore contains an unsupported entry')
    if expected.read_bytes() != CONTENT or target.exists() or target.is_symlink():
        raise FixtureError('synthetic filestore bytes or destination are invalid')
    target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    shutil.copytree(source, target, symlinks=False)
    if (target / STORE_FNAME).read_bytes() != CONTENT:
        raise FixtureError('synthetic filestore copy differs')


class OdooFixture:
    def __init__(self, root, python, work, env, invoke, sql, pgclient):
        self.root, self.python, self.work = Path(root), Path(python), Path(work)
        self.env = {k: v for k, v in env.items() if not k.startswith('PYTHON')}
        self.env['PYTHONDONTWRITEBYTECODE'] = '1'
        self.invoke, self.sql, self.pgclient = invoke, sql, pgclient
        self.src_data, self.dst_data = self.work / 'odoo-source', self.work / 'odoo-target'
        self.src_data.mkdir(mode=0o700); self.dst_data.mkdir(mode=0o700)

    def _orm(self, server, data, user, mode, expected=0):
        out, _ = self.invoke([self.python, '-B', '-I', '-c', ORM_CHILD, PROBE,
                              self.root, server.sockdir, data, DB, user, mode, FIXTURE, server.number],
                             env=self.env, timeout=120, expected=expected)
        if out != ('ok' if expected == 0 else 'error'):
            raise FixtureError('synthetic Odoo ORM result mismatch')

    def _check_owner(self, server, admin):
        count = self.sql(self.pgclient, server, admin, 'postgres',
                         "SELECT count(*) FROM pg_database d JOIN pg_roles r ON r.oid=d.datdba "
                         "WHERE d.datname='synthetic_app' AND r.rolname='synthetic_odoo' "
                         "AND r.rolcanlogin AND NOT r.rolsuper AND NOT r.rolcreatedb "
                         "AND NOT r.rolcreaterole AND NOT r.rolreplication")
        if count != '1':
            raise FixtureError('synthetic Odoo database owner or privileges differ')

    def prepare(self, server, *, copy_target=True):
        self.sql(self.pgclient, server, 'postgres', 'postgres',
                 'CREATE ROLE synthetic_odoo LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION')
        self.sql(self.pgclient, server, 'postgres', 'postgres',
                 'CREATE DATABASE synthetic_app OWNER synthetic_odoo')
        self.sql(self.pgclient, server, 'postgres', 'postgres', 'CREATE ROLE synthetic_reader LOGIN')
        self.sql(self.pgclient, server, 'postgres', 'postgres',
                 'GRANT CONNECT ON DATABASE synthetic_app TO synthetic_reader')
        self._check_owner(server, 'postgres')
        opts = ['--config=/dev/null', '--no-http', '--max-cron-threads=0', '--workers=0', '--load=base',
                '--stop-after-init', '--without-demo=all', '--init=base', '-d', DB,
                '--db_host=' + str(server.sockdir), '--db_port=' + str(server.number), '--db_user=' + ODOO_OWNER,
                '--data-dir=' + str(self.src_data),
                '--addons-path=' + str(self.root / 'odoo/addons') + ',' + str(self.root / 'addons'),
                '--log-level=critical']
        self.invoke([self.python, '-B', '-I', '-c', BOOTSTRAP, PROBE, self.python, '-B',
                     self.root / 'odoo-bin', *opts], env=self.env, timeout=300)
        self._orm(server, self.src_data, ODOO_OWNER, 'seed')
        for statement in ('GRANT USAGE ON SCHEMA public TO synthetic_reader',
                          'GRANT SELECT ON ALL TABLES IN SCHEMA public TO synthetic_reader',
                          'GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO synthetic_reader'):
            self.sql(self.pgclient, server, 'postgres', DB, statement)
        self._orm(server, self.src_data, 'synthetic_reader', 'read')
        if copy_target:
            copy_synthetic_filestore(self.src_data / 'filestore' / DB, self.dst_data / 'filestore' / DB)

    def use_restored_source(self, restored_data):
        # Only the synthetic archive's restored Odoo data is accepted here.
        restored = Path(restored_data) / 'odoo'
        copy_synthetic_filestore(restored / 'filestore' / DB, self.dst_data / 'filestore' / DB)
        self.src_data = restored

    def verify(self, server):
        self._check_owner(server, 'ha_migration_lab')
        self._orm(server, self.dst_data, 'synthetic_reader', 'read')
        target = self.dst_data / 'filestore' / DB / STORE_FNAME
        source = self.src_data / 'filestore' / DB / STORE_FNAME
        if target.read_bytes() != CONTENT or source.read_bytes() != CONTENT:
            raise FixtureError('synthetic source or target attachment differs')
        try:
            target.unlink()
            self._orm(server, self.dst_data, 'synthetic_reader', 'read', expected=1)
            target.write_bytes(b'corrupt synthetic target attachment')
            self._orm(server, self.dst_data, 'synthetic_reader', 'read', expected=1)
        finally:
            target.write_bytes(CONTENT)
        self._orm(server, self.dst_data, 'synthetic_reader', 'read')
        if source.read_bytes() != CONTENT:
            raise FixtureError('source attachment changed during target failure injection')
