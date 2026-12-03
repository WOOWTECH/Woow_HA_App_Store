"""Local lightweight doubles only: no PostgreSQL, Odoo or network."""
from pathlib import Path
from types import SimpleNamespace

import pytest

import synthetic_odoo_migration as m
from synthetic_odoo_attachment import CONTENT, STORE_FNAME


def test_fixed_filestore_copy_and_no_overwrite(tmp_path):
    source, target = tmp_path / 'source', tmp_path / 'target'
    fixed = source / STORE_FNAME
    fixed.parent.mkdir(parents=True)
    fixed.write_bytes(CONTENT)
    m.copy_synthetic_filestore(source, target)
    assert (target / STORE_FNAME).read_bytes() == CONTENT
    with pytest.raises(m.FixtureError):
        m.copy_synthetic_filestore(source, target)
    assert fixed.read_bytes() == CONTENT


def test_filestore_copy_refuses_external_links_and_bad_bytes(tmp_path):
    source = tmp_path / 'source'
    fixed = source / STORE_FNAME
    fixed.parent.mkdir(parents=True)
    fixed.write_bytes(CONTENT)
    (source / 'evil').symlink_to(tmp_path / 'missing')
    with pytest.raises(m.FixtureError, match='unsupported'):
        m.copy_synthetic_filestore(source, tmp_path / 'out')
    (source / 'evil').unlink()
    fixed.write_bytes(b'bad')
    with pytest.raises(m.FixtureError):
        m.copy_synthetic_filestore(source, tmp_path / 'out')
    assert not (tmp_path / 'out').exists()


def test_runtime_requires_clean_pinned_checkout(tmp_path):
    root = tmp_path / 'odoo'; root.mkdir(); (root / 'odoo-bin').touch()
    python = tmp_path / 'python'; python.write_text(''); python.chmod(0o700)
    def clean(args, **_):
        return ((m.ODOO_COMMIT if 'rev-parse' in args else ''), '')
    assert m.check_runtime(root, python, {}, clean) == (root, python)
    def dirty(args, **_):
        return ((m.ODOO_COMMIT if 'rev-parse' in args else '?? unexpected'), '')
    with pytest.raises(m.FixtureError, match='clean pinned'):
        m.check_runtime(root, python, {}, dirty)


def test_fixture_calls_orm_and_restores_target_after_negative_checks(tmp_path):
    calls, statements, init_calls = [], [], []
    server = SimpleNamespace(sockdir=tmp_path / 'sock', number=12345)
    def sql(_pg, _server, _user, db, statement):
        statements.append((_user, db, statement))
        return '1' if statement.startswith('SELECT count(*) FROM pg_database') else ''
    fixture = None
    def invoke(argv, **options):
        if '-c' in argv and argv[argv.index('-c') + 1] == m.ORM_CHILD:
            mode, data, user = argv[-3], Path(argv[-6]), argv[-4]
            assert argv[-1] == server.number
            calls.append((mode, options['expected'], data, user))
            file = data / 'filestore' / m.DB / STORE_FNAME
            if mode == 'seed':
                file.parent.mkdir(parents=True); file.write_bytes(CONTENT)
                return 'ok', ''
            valid = file.exists() and file.read_bytes() == CONTENT
            assert valid == (options['expected'] == 0)
            return ('ok' if valid else 'error'), ''
        init_calls.append(argv)
        return '', ''
    fixture = m.OdooFixture(tmp_path, tmp_path / 'python', tmp_path, {}, invoke, sql, tmp_path)
    fixture.prepare(server)
    fixture.verify(server)
    assert (fixture.src_data / 'filestore' / m.DB / STORE_FNAME).read_bytes() == CONTENT
    assert (fixture.dst_data / 'filestore' / m.DB / STORE_FNAME).read_bytes() == CONTENT
    assert [expected for mode, expected, _, _ in calls if mode == 'read'] == [0, 0, 1, 1, 0]
    assert len(init_calls) == 1 and '--db_user=synthetic_odoo' in init_calls[0]
    assert '--db_user=postgres' not in init_calls[0]
    assert [(mode, user) for mode, _, _, user in calls if mode == 'seed'] == [('seed', 'synthetic_odoo')]
    assert all(user != 'postgres' for _, _, _, user in calls)
    commands = [statement for _, _, statement in statements]
    assert commands.index('CREATE ROLE synthetic_odoo LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION') < commands.index('CREATE DATABASE synthetic_app OWNER synthetic_odoo')
    assert 'GRANT CONNECT ON DATABASE synthetic_app TO synthetic_reader' in commands
    checks = [user for user, _, statement in statements if statement.startswith('SELECT count(*) FROM pg_database')]
    assert checks == ['postgres', 'ha_migration_lab']
