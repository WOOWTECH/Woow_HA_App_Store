"""Mock SQL/transaction contracts and tiny real snapshot files; no PostgreSQL.

SQL composables below record structure, not SQL execution or quoting behavior.
Real pg_trgm recreation and catalog equivalence remain in-image acceptance gates.
"""

from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / 'rootfs/usr/local/lib/postgres-extension-owners.py'
spec = importlib.util.spec_from_file_location('postgres_extension_owners', SCRIPT)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class SQLNode:
    """An inspectable composable, deliberately not a SQL renderer."""

    def __init__(self, kind, value, parts=()):
        self.kind, self.value, self.parts = kind, value, parts

    def format(self, *parts):
        return SQLNode(self.kind, self.value, parts)


@pytest.fixture
def driver(monkeypatch):
    sql = SimpleNamespace(**{
        name: Mock(side_effect=lambda value, kind=name: SQLNode(kind, value))
        for name in ('SQL', 'Identifier', 'Literal')
    })
    module = SimpleNamespace(connect=Mock(), sql=sql)
    monkeypatch.setitem(sys.modules, 'psycopg2', module)
    return module


def connection():
    conn, cursor = MagicMock(), MagicMock()
    conn.cursor.return_value.__enter__.return_value = cursor
    return conn, cursor


def args_for(path):
    return SimpleNamespace(socket='/private/pg', port=56417, major=17, snapshot=str(path))


def member():
    # Last field exercises the expanded function definition/config/properties.
    return ['function', 'public', 'similarity', 'public.similarity(text,text)',
            'postgres', None, None, None, 'pg_proc', None,
            ['CREATE FUNCTION public.similarity(text,text) RETURNS real',
             'i', 's', True, False, False, '1', '0', None]]


def index_row(**changes):
    fields = ['schema', 'name', 'owner', 'definition', 'comment', 'options',
              'tablespace', 'persistence', 'method', 'valid', 'ready', 'unique',
              'primary', 'exclusion', 'replica', 'clustered', 'table_kind',
              'table_schema', 'constraint']
    values = ['public', 'trgm_idx', 'odoo', 'CREATE INDEX current_definition',
              'index comment', ['fastupdate=off'], 0, 'p', 'gin', True, True,
              False, False, False, False, False, 'r', 'public', False]
    return tuple(changes.get(key, value) for key, value in zip(fields, values))


def extension(owner='odoo'):
    return {'name': 'pg_trgm', 'version': '1.6', 'owner': owner,
            'schema': 'public', 'relocatable': True, 'comment': 'extension comment',
            'members': [member()],
            'indexes': [{'schema': 'public', 'name': 'trgm_idx', 'owner': 'odoo',
                         'definition': 'CREATE INDEX current_definition',
                         'comment': 'index comment', 'options': ['fastupdate=off']}]}


def snapshot(path, names=('alpha',), mode=0o600):
    value = {'format': 1, 'databases': [
        {'name': name, 'extensions': [extension()]} for name in names]}
    path.write_text(json.dumps(value))
    path.chmod(mode)
    return value


def test_connect_checks_private_identity_and_bounds(driver):
    conn, cursor = connection()
    driver.connect.return_value = conn
    cursor.fetchone.return_value = ('postgres', None, 17)
    assert m.connect(args_for('unused'), 'odoo') is conn
    kwargs = driver.connect.call_args.kwargs
    assert kwargs['host'] == '/private/pg'
    assert kwargs['dbname'] == 'odoo'
    assert kwargs['user'] == 'postgres'
    assert 0 < kwargs['connect_timeout'] <= 10
    assert 'statement_timeout=300000' in kwargs['options']
    assert 'lock_timeout=5000' in kwargs['options']
    conn.rollback.assert_called_once()
    conn.close.assert_not_called()


@pytest.mark.parametrize('identity', [
    ('odoo', None, 17), ('postgres', '127.0.0.1', 17), ('postgres', None, 16),
])
def test_connect_rejection_closes_connection(driver, identity):
    conn, cursor = connection()
    driver.connect.return_value = conn
    cursor.fetchone.return_value = identity
    with pytest.raises(m.Refused, match='server identity'):
        m.connect(args_for('unused'), 'odoo')
    conn.close.assert_called_once()


@pytest.mark.parametrize('failure', ['execute', 'rollback'])
def test_connect_query_failure_closes_connection(driver, failure):
    conn, cursor = connection()
    driver.connect.return_value = conn
    cursor.fetchone.return_value = ('postgres', None, 17)
    target = cursor.execute if failure == 'execute' else conn.rollback
    target.side_effect = RuntimeError('injected failure')
    with pytest.raises(RuntimeError, match='injected'):
        m.connect(args_for('unused'), 'odoo')
    conn.close.assert_called_once()


@pytest.mark.parametrize('acl', ['p.proacl', 't.typacl'])
def test_member_projection_distinguishes_default_and_empty_acl(acl):
    """SQL projection contract: unnest(NULL) alone erases default ACL meaning.

    This checks the query, not live PostgreSQL ACL semantics. Either preserving
    nullness or expanding NULL to acldefault is an acceptable representation.
    """
    cursor = MagicMock()
    cursor.fetchall.return_value = [member()]
    m.member_state(cursor, 123)
    query = ' '.join(cursor.execute.call_args.args[0].lower().split())
    preserves_null = re.search(re.escape(acl) + r'\s+is\s+null', query)
    expands_defaults = re.search(
        r'coalesce\(\s*' + re.escape(acl) + r'\s*,\s*(?:pg_catalog\.)?acldefault\(', query)
    assert preserves_null or expands_defaults, 'NULL/default ACL and explicit empty ACL must differ'


def test_member_state_preserves_expanded_properties():
    cursor = MagicMock()
    row = member()
    row[-1][-1] = ['search_path=pg_catalog', 'work_mem=64kB']
    cursor.fetchall.return_value = [tuple(row)]
    assert m.member_state(cursor, 123) == [row]
    assert cursor.execute.call_args.args[1] == (123,)


@pytest.mark.parametrize('rows', [[], [member()] * 1000,
    [member()[:4] + [None] + member()[5:]],
    [member()[:8] + ['pg_class'] + member()[9:]],
])
def test_member_inventory_rejects_unsupported_or_unbounded(rows):
    cursor = MagicMock()
    cursor.fetchall.return_value = rows
    with pytest.raises(m.Refused):
        m.member_state(cursor, 123)


@pytest.mark.parametrize('dependency', [
    ('pg_rewrite', 123, 0, None), ('pg_proc', 123, 0, None),
    ('pg_class', 123, 1, 'i'), ('pg_class', 123, 0, 'I'),
    ('pg_class', 123, 0, 'r'),
])
def test_unknown_dependencies_refused_before_index_ddl(dependency):
    cursor = MagicMock()
    cursor.fetchall.return_value = [dependency]
    with pytest.raises(m.Refused, match='unsupported extension dependency'):
        m.dependent_indexes(cursor, 321)
    assert cursor.execute.call_count == 1


@pytest.mark.parametrize('changes', [
    {'schema': 'private'}, {'table_schema': 'private'}, {'tablespace': 55},
    {'persistence': 'u'}, {'method': 'btree'}, {'valid': False}, {'ready': False},
    {'unique': True}, {'primary': True}, {'exclusion': True}, {'replica': True},
    {'clustered': True}, {'table_kind': 'p'}, {'constraint': True},
])
def test_unsupported_dependent_index_refused(changes):
    cursor = MagicMock()
    cursor.fetchall.return_value = [('pg_class', 123, 0, 'i')]
    cursor.fetchone.return_value = index_row(**changes)
    with pytest.raises(m.Refused, match='unsupported dependent index'):
        m.dependent_indexes(cursor, 321)


def test_indexes_are_sorted_and_keep_settings():
    cursor = MagicMock()
    cursor.fetchall.return_value = [('pg_class', 2, 0, 'i'), ('pg_class', 1, 0, 'i')]
    cursor.fetchone.side_effect = [index_row(name='z'), index_row(name='a', method='gist')]
    result = m.dependent_indexes(cursor, 321)
    assert [item['name'] for item in result] == ['a', 'z']
    assert result[0]['options'] == ['fastupdate=off']
    assert result[0]['comment'] == 'index comment'
    assert result[0]['owner'] == 'odoo'


@pytest.mark.parametrize('count,subid,accepted', [(1, 0, True), (0, 0, False), (1, 1, False)])
def test_only_verified_implicit_array_types_are_accepted(count, subid, accepted):
    cursor = MagicMock()
    cursor.fetchall.return_value = [('pg_type', 123, subid, None)]
    cursor.fetchone.return_value = (count,)
    if accepted:
        assert m.dependent_indexes(cursor, 321) == []
    else:
        with pytest.raises(m.Refused, match='unsupported dependent type'):
            m.dependent_indexes(cursor, 321)


@pytest.mark.parametrize('row', [
    (1, 'untrusted', '1', 'odoo', 'public', True, None),
    (1, 'pg_trgm', '1.5', 'odoo', 'public', True, None),
    (1, 'pg_trgm', '1.6', 'odoo', 'other', True, None),
    (1, 'pg_trgm', '1.6', 'odoo', 'public', False, None),
])
def test_unsupported_extension_rejected_before_member_capture(monkeypatch, row):
    cursor = MagicMock()
    cursor.fetchone.return_value = (0,)  # No enabled event triggers.
    cursor.fetchall.return_value = [row]
    members = Mock()
    monkeypatch.setattr(m, 'member_state', members)
    with pytest.raises(m.Refused):
        m.extension_state(cursor)
    cursor.fetchall.assert_called_once()
    members.assert_not_called()


@pytest.mark.parametrize('count', [1, 7])
def test_enabled_event_triggers_refused_before_extension_inventory(monkeypatch, count):
    cursor = MagicMock()
    cursor.fetchone.return_value = (count,)
    members, indexes = Mock(), Mock()
    monkeypatch.setattr(m, 'member_state', members)
    monkeypatch.setattr(m, 'dependent_indexes', indexes)
    with pytest.raises(m.Refused, match='enabled event triggers'):
        m.extension_state(cursor)
    assert cursor.execute.call_count == 1
    assert 'pg_event_trigger' in cursor.execute.call_args.args[0]
    cursor.fetchall.assert_not_called()
    members.assert_not_called()
    indexes.assert_not_called()


@pytest.mark.parametrize('include_trgm', [False, True])
def test_event_trigger_preflight_precedes_catalog_and_excludes_disabled_hooks(
        monkeypatch, include_trgm):
    """Mock count plus query contract; this does not execute event-trigger SQL."""
    cursor = MagicMock()
    cursor.fetchone.return_value = (0,)
    rows = [(2, 'plpgsql', '1.0', 'postgres', 'pg_catalog', False, None)]
    if include_trgm:
        rows.insert(0, (1, 'pg_trgm', '1.6', 'odoo', 'public', True, 'extension comment'))
    cursor.fetchall.return_value = rows
    monkeypatch.setattr(m, 'member_state', Mock(return_value=[member()]))
    monkeypatch.setattr(m, 'dependent_indexes', Mock(return_value=extension()['indexes']))
    result = m.extension_state(cursor)
    assert [entry['name'] for entry in result] == [row[1] for row in rows]
    queries = [call.args[0] for call in cursor.execute.call_args_list]
    assert len(queries) == 2
    assert 'pg_event_trigger' in queries[0]
    assert re.search(r"evtenabled\s*(?:<>|!=)\s*'D'", queries[0])
    assert 'FROM pg_extension' in queries[1]
    if include_trgm:
        assert result[0] == extension()


def test_capture_event_trigger_refusal_closes_without_creating_snapshot(monkeypatch, tmp_path):
    path = tmp_path / 'snapshot.json'
    conn, cursor = connection()
    cursor.fetchone.return_value = (1,)
    monkeypatch.setattr(m, 'databases', Mock(return_value=['alpha']))
    monkeypatch.setattr(m, 'connect', Mock(return_value=conn))
    args = args_for(path)
    args.major = 16
    with pytest.raises(m.Refused, match='enabled event triggers'):
        m.capture(args)
    assert not path.exists()
    conn.close.assert_called_once()
    cursor.fetchall.assert_not_called()
    queries = [call.args[0] for call in cursor.execute.call_args_list]
    assert queries[0] == 'SET TRANSACTION READ ONLY'
    assert len(queries) == 2 and 'pg_event_trigger' in queries[1]


def test_restore_event_trigger_refusal_rolls_back_before_ddl(monkeypatch, driver, tmp_path):
    path = tmp_path / 'snapshot.json'
    snapshot(path, ('alpha', 'beta'))
    before = path.read_bytes()
    conn, cursor = connection()
    cursor.fetchone.return_value = (1,)
    monkeypatch.setattr(m, 'databases', Mock(return_value=['alpha', 'beta']))
    connect = Mock(return_value=conn)
    monkeypatch.setattr(m, 'connect', connect)
    with pytest.raises(m.Refused, match='enabled event triggers'):
        m.restore(args_for(path))
    conn.rollback.assert_called_once()
    conn.commit.assert_not_called()
    conn.close.assert_called_once()
    assert connect.call_count == 1
    cursor.fetchall.assert_not_called()
    assert cursor.execute.call_count == 1
    assert 'pg_event_trigger' in cursor.execute.call_args.args[0]
    assert path.read_bytes() == before


@pytest.mark.parametrize('change', ['inventory', 'version', 'owner', 'members', 'config', 'index'])
def test_restore_preflight_mismatch_performs_no_ddl(monkeypatch, driver, change):
    expected, current = extension(), extension('postgres')
    states = [current]
    if change == 'inventory':
        states = []
    elif change in ('version', 'owner'):
        current[change] = 'unexpected'
    elif change == 'members':
        current['members'][0][5] = ['=X/postgres']
    elif change == 'config':
        current['members'][0][-1][-1] = ['search_path=public']
    else:
        current['indexes'][0]['options'] = ['fastupdate=on']
    monkeypatch.setattr(m, 'extension_state', Mock(return_value=states))
    conn, cursor = connection()
    with pytest.raises(m.Refused):
        m.restore_database(conn, [expected])
    cursor.execute.assert_not_called()


def test_unchanged_owner_still_verifies_member_state(monkeypatch, driver):
    expected, current = extension(), extension()
    current['members'][0][-1][1] = 'v'
    monkeypatch.setattr(m, 'extension_state', Mock(return_value=[current]))
    conn, cursor = connection()
    with pytest.raises(m.Refused):
        m.restore_database(conn, [expected])
    cursor.execute.assert_not_called()


@pytest.mark.parametrize('trusted', [None, (False,)])
def test_untrusted_recreate_refused_before_drop(monkeypatch, driver, trusted):
    monkeypatch.setattr(m, 'extension_state', Mock(return_value=[extension('postgres')]))
    conn, cursor = connection()
    cursor.fetchone.return_value = trusted
    with pytest.raises(m.Refused, match='extension not trusted'):
        m.restore_database(conn, [extension()])
    assert cursor.execute.call_count == 1
    assert cursor.execute.call_args.args[0].startswith('SELECT trusted')


def test_repair_uses_target_definitions_restrict_and_composables(monkeypatch, driver):
    expected, current = extension(), extension('postgres')
    role = 'owner"; SELECT unsafe; --'
    expected['owner'] = role
    expected['indexes'][0]['definition'] = 'CREATE INDEX old_deparser_definition'
    expected['comment'] = current['comment'] = "comment'); SELECT unsafe; --"
    actual = deepcopy(current)
    actual['owner'] = role
    monkeypatch.setattr(m, 'extension_state', Mock(side_effect=[[current], [actual]]))
    conn, cursor = connection()
    cursor.fetchone.return_value = (True,)
    m.restore_database(conn, [expected])
    queries = [call.args[0] for call in cursor.execute.call_args_list]
    assert 'DROP EXTENSION pg_trgm RESTRICT' in queries
    drop = next(q for q in queries if isinstance(q, SQLNode) and q.value.startswith('DROP INDEX'))
    assert drop.value == 'DROP INDEX {}.{} RESTRICT'
    assert [(p.kind, p.value) for p in drop.parts] == [('Identifier', 'public'), ('Identifier', 'trgm_idx')]
    assert current['indexes'][0]['definition'] in queries
    assert expected['indexes'][0]['definition'] not in queries
    driver.sql.Identifier.assert_any_call(role)
    driver.sql.Literal.assert_any_call(expected['comment'])
    conn.commit.assert_not_called()  # restore() owns the transaction boundary.


@pytest.mark.parametrize('field', ['acl', 'function_config', 'operator_semantics', 'index'])
def test_recreate_metadata_loss_is_refused(monkeypatch, driver, field):
    current, actual = extension('postgres'), extension()
    if field == 'acl':
        actual['members'][0][5] = []
    elif field == 'function_config':
        actual['members'][0][-1][-1] = ['search_path=public']
    elif field == 'operator_semantics':
        op = ['operator', 'public', '%', 'public.%(text,text)', 'postgres', None,
              None, None, 'pg_operator', None, ['b', False, False, 'text', 'text', 'boolean', 'similarity_op']]
        current['members'].append(deepcopy(op))
        actual['members'].append(deepcopy(op))
        actual['members'][-1][-1][-1] = 'different_function'
    else:
        actual['indexes'][0]['options'] = None
    expected = deepcopy(current)
    expected['owner'] = 'odoo'
    monkeypatch.setattr(m, 'extension_state', Mock(side_effect=[[current], [actual]]))
    conn, cursor = connection()
    cursor.fetchone.return_value = (True,)
    with pytest.raises(m.Refused, match='extension recreate verification failed'):
        m.restore_database(conn, [expected])


@pytest.mark.parametrize('count', [0, 1, 100, 101])
def test_database_bounds_close_inventory_connection(monkeypatch, count):
    conn, cursor = connection()
    cursor.fetchall.return_value = [(f'db_{i:03d}',) for i in range(count)]
    monkeypatch.setattr(m, 'connect', Mock(return_value=conn))
    if 1 <= count <= 100:
        assert len(m.databases(args_for('unused'))) == count
    else:
        with pytest.raises(m.Refused, match='database bounds'):
            m.databases(args_for('unused'))
    conn.close.assert_called_once()


def test_capture_private_exclusive_readonly_snapshot(monkeypatch, tmp_path):
    path = tmp_path / 'snapshot.json'
    conn, cursor = connection()
    monkeypatch.setattr(m, 'databases', Mock(return_value=['alpha']))
    monkeypatch.setattr(m, 'connect', Mock(return_value=conn))
    monkeypatch.setattr(m, 'extension_state', Mock(return_value=[extension()]))
    sync = Mock(wraps=os.fsync)
    monkeypatch.setattr(m.os, 'fsync', sync)
    m.capture(args_for(path))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert json.loads(path.read_text())['databases'][0]['extensions'] == [extension()]
    cursor.execute.assert_called_once_with('SET TRANSACTION READ ONLY')
    conn.close.assert_called_once()
    sync.assert_called_once()
    before = path.read_bytes()
    with pytest.raises(FileExistsError):
        m.capture(args_for(path))
    assert path.read_bytes() == before


def test_capture_bound_fails_before_file_creation(monkeypatch, tmp_path):
    path = tmp_path / 'snapshot.json'
    conn, _ = connection()
    monkeypatch.setattr(m, 'databases', Mock(return_value=['alpha']))
    monkeypatch.setattr(m, 'connect', Mock(return_value=conn))
    monkeypatch.setattr(m, 'extension_state', Mock(return_value=[extension()]))
    monkeypatch.setattr(m, 'MAX_BYTES', 32)
    with pytest.raises(m.Refused, match='snapshot bound'):
        m.capture(args_for(path))
    assert not path.exists()
    conn.close.assert_called_once()


@pytest.mark.parametrize('unsafe', ['readable', 'owner', 'oversize', 'symlink'])
def test_restore_rejects_unsafe_snapshot_before_connect(monkeypatch, tmp_path, unsafe):
    path = tmp_path / 'snapshot.json'
    snapshot(path)
    if unsafe == 'readable':
        path.chmod(0o640)
    elif unsafe == 'owner':
        monkeypatch.setattr(m.os, 'geteuid', lambda: path.stat().st_uid + 1)
    elif unsafe == 'oversize':
        monkeypatch.setattr(m, 'MAX_BYTES', 16)
    else:
        link = tmp_path / 'link'
        link.symlink_to(path)
        path = link
    connect = Mock()
    monkeypatch.setattr(m, 'connect', connect)
    with pytest.raises((m.Refused, OSError)):
        m.restore(args_for(path))
    connect.assert_not_called()


@pytest.mark.parametrize('inventory', [[], ['other'], ['alpha', 'extra']])
def test_restore_requires_exact_database_inventory(monkeypatch, tmp_path, inventory):
    path = tmp_path / 'snapshot.json'
    snapshot(path)
    monkeypatch.setattr(m, 'databases', Mock(return_value=inventory))
    connect = Mock()
    monkeypatch.setattr(m, 'connect', connect)
    with pytest.raises(m.Refused, match='database inventory changed'):
        m.restore(args_for(path))
    connect.assert_not_called()


@pytest.mark.parametrize('failure', [None, RuntimeError('DDL refused'), KeyboardInterrupt()])
def test_restore_commits_only_success_and_always_closes(monkeypatch, tmp_path, failure):
    path = tmp_path / 'snapshot.json'
    snapshot(path, ('alpha', 'beta'))
    monkeypatch.setattr(m, 'databases', Mock(return_value=['alpha', 'beta']))
    first, _ = connection()
    second, _ = connection()
    connect = Mock(side_effect=[first, second])
    monkeypatch.setattr(m, 'connect', connect)
    repair = Mock(side_effect=failure)
    monkeypatch.setattr(m, 'restore_database', repair)
    if failure is None:
        m.restore(args_for(path))
        for conn in (first, second):
            conn.commit.assert_called_once()
            conn.rollback.assert_not_called()
            conn.close.assert_called_once()
    else:
        with pytest.raises(type(failure)):
            m.restore(args_for(path))
        first.rollback.assert_called_once()
        first.commit.assert_not_called()
        first.close.assert_called_once()
        assert connect.call_count == 1
        second.close.assert_not_called()


def test_capture_query_failure_closes_and_leaves_no_snapshot(monkeypatch, tmp_path):
    path = tmp_path / 'snapshot.json'
    conn, _ = connection()
    monkeypatch.setattr(m, 'databases', Mock(return_value=['alpha']))
    monkeypatch.setattr(m, 'connect', Mock(return_value=conn))
    monkeypatch.setattr(m, 'extension_state', Mock(side_effect=m.Refused('unsupported')))
    with pytest.raises(m.Refused):
        m.capture(args_for(path))
    conn.close.assert_called_once()
    assert not path.exists()


@pytest.mark.parametrize('failure_step', [
    'DROP INDEX', 'DROP EXTENSION', 'CREATE EXTENSION',
    'CREATE INDEX', 'COMMENT ON INDEX', 'verification', 'commit',
])
def test_failure_during_real_repair_flow_rolls_back_and_stops(
        monkeypatch, driver, tmp_path, failure_step):
    """Execute the helper's control flow; SQL and the connection remain mocks."""
    path = tmp_path / 'snapshot.json'
    snapshot(path, ('alpha', 'beta'))
    original_bytes = path.read_bytes()
    monkeypatch.setattr(m, 'databases', Mock(return_value=['alpha', 'beta']))
    conn, cursor = connection()
    connect = Mock(return_value=conn)
    monkeypatch.setattr(m, 'connect', connect)
    current, actual = extension('postgres'), extension()
    if failure_step == 'verification':
        actual['members'][0][-1][-1] = ['search_path=public']
    monkeypatch.setattr(m, 'extension_state', Mock(side_effect=[[current], [actual]]))
    cursor.fetchone.return_value = (True,)

    def execute(query, *params):
        template = query.value if isinstance(query, SQLNode) else query
        if template.startswith(failure_step):
            raise RuntimeError('injected DDL failure')

    cursor.execute.side_effect = execute
    if failure_step == 'commit':
        conn.commit.side_effect = RuntimeError('injected commit failure')
    with pytest.raises((m.Refused, RuntimeError)):
        m.restore(args_for(path))
    conn.rollback.assert_called_once()
    conn.close.assert_called_once()
    assert connect.call_count == 1  # No later database after a failed transaction.
    if failure_step != 'commit':
        conn.commit.assert_not_called()
    assert path.read_bytes() == original_bytes
