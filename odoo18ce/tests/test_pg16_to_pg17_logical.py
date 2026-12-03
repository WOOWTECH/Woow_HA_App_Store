"""Safety gates for the experimental offline PostgreSQL migration helper."""
import importlib.util
import os
from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parents[1] / 'tools/pg16_to_pg17_logical.py'
spec = importlib.util.spec_from_file_location('pg16_to_pg17_logical', PATH)
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


def source():
    return dict(version=160015, superuser=True, clients=0,
                roles=['odoo', 'postgres'], databases=['odoo', 'postgres', 'template1'],
                encoding='UTF8', collate='C', ctype='C', provider='c',
                tablespaces=0, prepared_transactions=0, replication_slots=0,
                subscriptions=0, blocked_databases=0,
                user_objects=7, user_functions=0, extensions=1)


def target():
    return dict(version=170012, superuser=True, clients=0,
                roles=['ha_migration_test'], databases=['postgres', 'template1'],
                encoding='UTF8', collate='C', ctype='C', provider='c',
                user_objects=0, user_functions=0, extensions=0,
                tablespaces=0, prepared_transactions=0, replication_slots=0,
                subscriptions=0, blocked_databases=0)


def test_valid_source_and_empty_target_are_accepted():
    migration.check_source(source(), 'ha_migration_test')
    migration.check_target(target(), 'ha_migration_test', source())


@pytest.mark.parametrize('key,value', [('clients', 1), ('version', 170012), ('superuser', False),
                                       ('roles', ['ha_migration_test', 'postgres']), ('tablespaces', 1),
                                       ('prepared_transactions', 1), ('replication_slots', 1),
                                       ('subscriptions', 1), ('blocked_databases', 1)])
def test_source_unsafe_states_are_rejected(key, value):
    state = source()
    state[key] = value
    with pytest.raises(migration.MigrationError):
        migration.check_source(state, 'ha_migration_test')


@pytest.mark.parametrize('key,value', [('clients', 1), ('version', 160015), ('superuser', False),
                                       ('roles', ['ha_migration_test', 'odoo']),
                                       ('databases', ['existing', 'postgres', 'template1']),
                                       ('user_objects', 1), ('user_functions', 1),
                                       ('extensions', 1), ('collate', 'C.UTF-8'),
                                       ('tablespaces', 1), ('prepared_transactions', 1),
                                       ('replication_slots', 1), ('subscriptions', 1),
                                       ('blocked_databases', 1)])
def test_target_existing_data_or_incompatible_state_is_rejected(key, value):
    state = target()
    state[key] = value
    with pytest.raises(migration.MigrationError):
        migration.check_target(state, 'ha_migration_test', source())


def test_pg_environment_cannot_redirect_connections(monkeypatch):
    monkeypatch.setenv('PGHOST', 'remote.example')
    monkeypatch.setenv('PGSERVICE', 'other')
    monkeypatch.setenv('PGOPTIONS', '-c search_path=evil')
    monkeypatch.setenv('PGPASSWORD', 'secret')
    env = migration.postgres_env(Path('/usr/lib/postgresql/17/bin'))
    assert {k: v for k, v in env.items() if k.startswith('PG')} == {'PGPASSFILE': '/dev/null'}
    assert env['PATH'].split(os.pathsep)[0] == '/usr/lib/postgresql/17/bin'


def test_identifier_quoting_handles_sql_metacharacters():
    assert migration.quote_identifier('test"; DROP DATABASE postgres;--') == '"test""; DROP DATABASE postgres;--"'
    with pytest.raises(migration.MigrationError):
        migration.quote_identifier('bad\x00name')


def test_postgres_stderr_is_discarded_instead_of_buffered(monkeypatch):
    observed = {}
    def fake_run(argv, **kwargs):
        observed.update(kwargs)
        return type('Result', (), {'returncode': 0, 'stdout': '{}'})()
    monkeypatch.setattr(migration.subprocess, 'run', fake_run)
    assert migration.run(['psql'], capture=True) == '{}'
    assert observed['stderr'] == migration.subprocess.DEVNULL
