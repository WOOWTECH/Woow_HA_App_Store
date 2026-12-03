"""Lightweight checks of the fixed synthetic attachment consistency invariant."""
import pytest

from synthetic_odoo_attachment import CONTENT, NAME, SHA1, STORE_FNAME, attachment_matches


@pytest.fixture
def record():
    return {'name': NAME, 'res_model': 'res.partner', 'res_id': 17,
            'file_size': len(CONTENT), 'checksum': SHA1,
            'store_fname': STORE_FNAME, 'raw': CONTENT}


def test_exact_orm_record_and_filestore_match(record):
    assert attachment_matches(record, 17, CONTENT)


@pytest.mark.parametrize('field,value', [
    ('name', 'other synthetic attachment'),
    ('res_model', 'res.company'),
    ('res_id', 18),
    ('file_size', 0),
    ('checksum', '0' * 40),
    ('store_fname', '../other'),
    ('raw', b''),
    ('raw', b'corrupted synthetic bytes'),
])
def test_mismatched_metadata_link_or_orm_content_fails(record, field, value):
    record[field] = value
    assert not attachment_matches(record, 17, CONTENT)


@pytest.mark.parametrize('disk', [None, b'', b'corrupted synthetic bytes', CONTENT + b'extra'])
def test_missing_or_mismatched_filestore_fails(record, disk):
    assert not attachment_matches(record, 17, disk)


def test_missing_record_field_and_invalid_partner_fail(record):
    del record['checksum']
    assert not attachment_matches(record, 17, CONTENT)
    assert not attachment_matches(record, 0, CONTENT)


def test_embedded_synthetic_orm_program_compiles_and_gate_stays_closed():
    import test_pg17_odoo_application_synthetic as app
    compile(app.ORM_CHILD, '<synthetic-orm>', 'exec')
    assert app._filter.probe_orm({}, 'synthetic_app') == 'safety'


def test_synthetic_orm_program_wiring_with_fake_runtime(tmp_path, monkeypatch, capsys):
    """Exercise the embedded program without starting PG or importing real Odoo."""
    import sys
    import types
    import test_pg17_odoo_application_synthetic as app

    disk = tmp_path / 'filestore' / 'synthetic_app' / STORE_FNAME

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def execute(self, _): pass
        def fetchone(self): return ('synthetic_reader', 'on')
        def commit(self): pass
        def rollback(self): pass

    class Partner:
        id = 17
        def __len__(self): return 1
        def read(self, _): return [{'name': app.MARKER}]

    class Partners:
        def create(self, values):
            assert values['name'] == app.MARKER
            return Partner()
        def search(self, _): return Partner()

    class Attachment:
        name, res_model, res_id = NAME, 'res.partner', 17
        file_size, checksum, store_fname = len(CONTENT), SHA1, STORE_FNAME
        def __len__(self): return 1
        @property
        def raw(self): return disk.read_bytes() if disk.exists() else b''

    class Attachments:
        def create(self, values):
            assert values['name'] == NAME and values['raw'] == CONTENT
            assert values['res_model'] == 'res.partner' and values['res_id'] == 17
            disk.parent.mkdir(parents=True, exist_ok=True)
            disk.write_bytes(values['raw'])
        def search(self, _): return Attachment()

    class Env:
        def __getitem__(self, model):
            return {'res.partner': Partners(), 'ir.attachment': Attachments()}[model]

    odoo = types.ModuleType('odoo')
    odoo.SUPERUSER_ID = 1
    odoo.api = types.SimpleNamespace(Environment=lambda *_: Env())
    odoo.tools = types.SimpleNamespace(config=types.SimpleNamespace(parse_config=lambda _: None))
    modules = types.ModuleType('odoo.modules')
    registry = types.ModuleType('odoo.modules.registry')
    registry.Registry = lambda _: types.SimpleNamespace(cursor=lambda: Cursor())
    monkeypatch.setitem(sys.modules, 'odoo', odoo)
    monkeypatch.setitem(sys.modules, 'odoo.modules', modules)
    monkeypatch.setitem(sys.modules, 'odoo.modules.registry', registry)
    monkeypatch.setattr(sys, 'path', list(sys.path))
    code = app.ORM_CHILD.replace('m.restrict_sockets()', 'pass', 1)

    def run(mode):
        monkeypatch.setattr(sys, 'argv', ['synthetic', str(app.PROBE), str(tmp_path), str(tmp_path), str(tmp_path),
                                          'synthetic_app', 'synthetic_reader', mode,
                                          str(app.Path(app.__file__).with_name('synthetic_odoo_attachment.py')), '55434'])
        try:
            exec(compile(code, '<fake-orm>', 'exec'), {})
            return 0, capsys.readouterr().out
        except SystemExit as exc:
            return exc.code, capsys.readouterr().out

    assert run('seed') == (0, 'ok\n')
    assert run('read') == (0, 'ok\n')
    disk.unlink()
    assert run('read') == (1, 'error\n')
    disk.write_bytes(b'corrupt')
    assert run('read') == (1, 'error\n')
    disk.write_bytes(CONTENT)
    assert run('read') == (0, 'ok\n')
