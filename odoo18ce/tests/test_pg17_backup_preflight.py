"""Supervisor archive preflight, using only synthetic files and a local stub."""
import importlib.util
import fcntl
import io
import json
import os
from pathlib import Path
import socket
import shutil
import subprocess
import sys
import tarfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT / 'tools'), *sys.path]):
    import pg17_cutover_candidate as cutover
    import pg17_lab_quiesce as quiesce

    spec = importlib.util.spec_from_file_location('backup_preflight', ROOT / 'tools/pg17_backup_preflight.py')
    backup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(backup)


@pytest.fixture
def source(tmp_path):
    lab = tmp_path / 'synthetic-lab-root'
    quiesce.init_lab(lab)
    data = lab / 'data'
    (data / 'postgres/global').mkdir(parents=True)
    (data / 'postgres/PG_VERSION').write_text('16\n')
    (data / 'postgres/global/pg_control').write_bytes(b'control')
    (data / 'odoo/filestore/synthetic').mkdir(parents=True)
    (data / 'odoo/filestore/synthetic/a').write_bytes(b'attachment')
    (data / 'addons/my_module').mkdir(parents=True)
    (data / 'addons/my_module/__manifest__.py').write_text('{}')
    share = lab / 'share/odoo_addons'
    share.mkdir(parents=True)
    (share / 'module.py').write_text('synthetic')
    return data, share


def add_bytes(tar, name, value):
    info = tarfile.TarInfo(name)
    info.size = len(value)
    tar.addfile(info, io.BytesIO(value))


def archive(source, *, metadata=None, include_share=True, duplicate=False, traversal=False):
    data, share = source
    app = io.BytesIO()
    with tarfile.open(fileobj=app, mode='w:gz') as inner:
        inner.add(data, arcname='data')
        if duplicate:
            add_bytes(inner, 'data/postgres/PG_VERSION', b'16\n')
        if traversal:
            add_bytes(inner, '../escape', b'danger')
    shared = io.BytesIO()
    with tarfile.open(fileobj=shared, mode='w:gz') as inner:
        inner.add(share, arcname='odoo_addons')
    outer = io.BytesIO()
    with tarfile.open(fileobj=outer, mode='w') as tar:
        add_bytes(tar, './abc_odoo18ce.tar.gz', app.getvalue())
        if include_share:
            add_bytes(tar, './share.tar.gz', shared.getvalue())
        if metadata is None:
            metadata = {'slug': 'b1', 'protected': False, 'addons': [{'slug': 'abc_odoo18ce'}], 'folders': ['share']}
        add_bytes(tar, './backup.json', json.dumps(metadata).encode())
    return outer.getvalue()


def verify(raw, source, size=None):
    return backup.verify_archive(io.BytesIO(raw), len(raw) if size is None else size,
                                 'abc_odoo18ce', *source, 'b1')


def test_complete_supervisor_style_backup_matches_source(source):
    result = verify(archive(source), source)
    assert result['addon'] == 'abc_odoo18ce'
    assert result['verified_files'] == 5


@pytest.mark.parametrize('change', ['postgres', 'attachment', 'module', 'missing', 'extra'])
def test_stale_or_incomplete_backup_is_refused(source, change):
    raw = archive(source)
    data, share = source
    if change == 'postgres':
        (data / 'postgres/global/pg_control').write_bytes(b'changed')
    elif change == 'attachment':
        (data / 'odoo/filestore/synthetic/a').write_bytes(b'changed')
    elif change == 'module':
        (share / 'module.py').write_text('changed')
    elif change == 'missing':
        (data / 'addons/my_module/__manifest__.py').unlink()
    else:
        (data / 'extra').write_text('new data')
    with pytest.raises(backup.Refused):
        verify(raw, source)


@pytest.mark.parametrize('raw', ['no_share', 'encrypted', 'wrong_addon', 'duplicate', 'traversal', 'truncated'])
def test_unsafe_or_incomplete_backup_is_refused(source, raw):
    if raw == 'no_share':
        payload = archive(source, include_share=False)
    elif raw == 'encrypted':
        payload = archive(source, metadata={'slug': 'b1', 'protected': True, 'addons': [{'slug': 'abc_odoo18ce'}], 'folders': ['share']})
    elif raw == 'wrong_addon':
        payload = archive(source, metadata={'slug': 'b1', 'protected': False, 'addons': [{'slug': 'other'}], 'folders': ['share']})
    elif raw == 'duplicate':
        payload = archive(source, duplicate=True)
    elif raw == 'traversal':
        payload = archive(source, traversal=True)
    else:
        payload = archive(source)[:-5000]
    with pytest.raises((backup.Refused, tarfile.TarError, EOFError, OSError)):
        verify(payload, source, len(payload) + (5000 if raw == 'truncated' else 0))


def test_symbolic_links_are_refused(source):
    raw = archive(source)
    (source[0] / 'addons/link').symlink_to('/etc/passwd')
    with pytest.raises(backup.Refused):
        verify(raw, source)


def test_source_changed_during_download_is_refused(source):
    raw = archive(source)
    class ChangingStream(io.BytesIO):
        def read(self, size=-1):
            if not getattr(self, 'changed', False):
                self.changed = True
                (source[0] / 'odoo/filestore/synthetic/a').write_bytes(b'changed during inspection')
            return super().read(size)
    with pytest.raises(backup.Refused):
        backup.verify_archive(ChangingStream(raw), len(raw), 'abc_odoo18ce', *source, 'b1')


def test_missing_shared_directory_and_missing_control_are_refused(source):
    raw = archive(source)
    shutil.rmtree(source[1])
    with pytest.raises(backup.Refused, match='required source directory'):
        verify(raw, source)
    source[1].mkdir()
    (source[0] / 'postgres/global/pg_control').unlink()
    with pytest.raises(backup.Refused, match='control data'):
        verify(raw, source)


def test_exclusion_inside_cluster_is_not_treated_as_a_complete_backup(source):
    (source[0] / 'postgres/logs').mkdir()
    raw = archive(source)
    with pytest.raises(backup.Refused, match='exclusion intersects'):
        verify(raw, source)


def test_hold_created_after_backup_is_not_compared_as_source_data(source):
    raw = archive(source)
    (source[0] / 'postgres-upgrade-hold').mkdir()
    assert verify(raw, source)['verified_files'] == 5


def test_empty_share_without_odoo_addons_root_is_not_accepted(source):
    (source[1] / 'module.py').unlink()
    raw = archive(source)
    output = io.BytesIO()
    empty_share = io.BytesIO()
    with tarfile.open(fileobj=empty_share, mode='w:gz'):
        pass
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:') as original, \
            tarfile.open(fileobj=output, mode='w') as changed:
        for member in original:
            contents = original.extractfile(member).read()
            add_bytes(changed, member.name, empty_share.getvalue() if member.name == './share.tar.gz' else contents)
    with pytest.raises(backup.Refused, match='missing application data'):
        verify(output.getvalue(), source)


def test_cli_requires_explicit_stopped_confirmation_before_opening_archive(source, tmp_path):
    result = subprocess.run([sys.executable, str(ROOT / 'tools/pg17_backup_preflight.py'),
        '--archive', str(tmp_path / 'missing'), '--data-dir', str(source[0]),
        '--share-dir', str(source[1]), '--addon-slug', 'abc_odoo18ce', '--backup-slug', 'b1'],
        capture_output=True, text=True)
    assert result.returncode != 0
    assert 'confirm all synthetic laboratory writers' in result.stderr


def test_cli_compares_synthetic_archive_without_changing_source(source, tmp_path):
    backup_path = source[0].parent / 'backup.tar'
    backup_path.write_bytes(archive(source))
    cutover.create_hold(source[0])
    result = subprocess.run([sys.executable, str(ROOT / 'tools/pg17_backup_preflight.py'),
        '--archive', str(backup_path), '--data-dir', str(source[0]), '--share-dir', str(source[1]),
        '--addon-slug', 'abc_odoo18ce', '--backup-slug', 'b1', '--confirm-lab-writers-stopped'],
        capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'restore and migration remain unverified' in result.stdout
    assert (source[0] / 'postgres/global/pg_control').read_bytes() == b'control'
    assert (source[0] / 'postgres-upgrade-hold').is_dir()


def test_cli_comparison_requires_no_network(source, monkeypatch, capsys):
    data, share = source
    path = data.parent / 'backup.tar'
    path.write_bytes(archive(source))
    cutover.create_hold(data)
    def no_socket(*args, **kwargs):
        raise AssertionError('local lab CLI must not create a network socket')
    monkeypatch.setattr(socket, 'socket', no_socket)
    monkeypatch.setattr(sys, 'argv', ['preflight', '--archive', str(path), '--data-dir', str(data),
        '--share-dir', str(share), '--addon-slug', 'abc_odoo18ce', '--backup-slug', 'b1',
        '--confirm-lab-writers-stopped'])
    assert backup.main() == 0
    assert 'restore and migration remain unverified' in capsys.readouterr().out


@pytest.mark.parametrize('condition', ['no-hold', 'writer', 'migration', 'lock'])
def test_cli_backup_inspection_requires_quiescent_held_state(source, tmp_path, condition):
    backup_path = source[0].parent / 'backup.tar'
    backup_path.write_bytes(archive(source))
    data = source[0]
    if condition != 'no-hold':
        cutover.create_hold(data)
    if condition in ('writer', 'migration'):
        (data / ('postgres-lab-writer-active' if condition == 'writer' else 'postgres-migration')).mkdir()
    fd = os.open(data, os.O_RDONLY | os.O_DIRECTORY)
    try:
        if condition == 'lock':
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = subprocess.run([sys.executable, str(ROOT / 'tools/pg17_backup_preflight.py'),
            '--archive', str(backup_path), '--data-dir', str(data), '--share-dir', str(source[1]),
            '--addon-slug', 'abc_odoo18ce', '--backup-slug', 'b1', '--confirm-lab-writers-stopped'],
            capture_output=True, text=True)
    finally:
        os.close(fd)
    assert result.returncode != 0
    assert (data / 'postgres/global/pg_control').read_bytes() == b'control'


@pytest.mark.parametrize('condition', ['no-lab-marker', 'outside-archive', 'outside-share',
                                      'linked-share', 'linked-archive', 'hardlinked-archive', 'legacy-hold'])
def test_cli_rejects_ambiguous_lab_boundary_and_hold(source, tmp_path, condition):
    data, share = source
    lab = data.parent
    backup_path = lab / 'backup.tar'
    backup_path.write_bytes(archive(source))
    if condition == 'legacy-hold':
        (data / 'postgres-upgrade-hold').mkdir()
    else:
        cutover.create_hold(data)
    if condition == 'no-lab-marker':
        (lab / 'synthetic-lab').unlink()
    elif condition == 'outside-archive':
        backup_path = tmp_path / 'outside.tar'
        backup_path.write_bytes(b'outside sentinel')
    elif condition == 'outside-share':
        share = tmp_path / 'outside-share'
        share.mkdir()
    elif condition == 'linked-share':
        share.rename(tmp_path / 'outside-share')
        share.symlink_to(tmp_path / 'outside-share', target_is_directory=True)
    elif condition == 'linked-archive':
        backup_path.unlink()
        backup_path.symlink_to(tmp_path / 'outside.tar')
    elif condition == 'hardlinked-archive':
        os.link(backup_path, tmp_path / 'outside.tar')
    result = subprocess.run([sys.executable, str(ROOT / 'tools/pg17_backup_preflight.py'),
        '--archive', str(backup_path), '--data-dir', str(data), '--share-dir', str(share),
        '--addon-slug', 'abc_odoo18ce', '--backup-slug', 'b1', '--confirm-lab-writers-stopped'],
        capture_output=True, text=True)
    assert result.returncode != 0
    assert 'content matched' not in result.stdout
    assert (data / 'postgres/global/pg_control').read_bytes() == b'control'


@pytest.mark.parametrize('mutation', ['epoch', 'directory'])
def test_cli_rejects_hold_changed_by_another_process_during_comparison(source, monkeypatch, capsys, mutation):
    data, share = source
    path = data.parent / 'backup.tar'
    path.write_bytes(archive(source))
    cutover.create_hold(data)
    original = backup.verify_archive
    def compare_then_replace(*args, **kwargs):
        result = original(*args, **kwargs)
        script = '''
import os, pathlib, sys
hold = pathlib.Path(sys.argv[1]) / 'postgres-upgrade-hold'
if sys.argv[2] == 'epoch':
    (hold / 'identity').write_text('a' * 64 + '\\n')
else:
    hold.rename(hold.parent / 'previous-hold')
    hold.mkdir()
    (hold / 'identity').write_text('b' * 64 + '\\n')
'''
        subprocess.run([sys.executable, '-c', script, str(data), mutation], check=True)
        return result
    monkeypatch.setattr(backup, 'verify_archive', compare_then_replace)
    monkeypatch.setattr(sys, 'argv', ['preflight', '--archive', str(path), '--data-dir', str(data),
        '--share-dir', str(share), '--addon-slug', 'abc_odoo18ce', '--backup-slug', 'b1',
        '--confirm-lab-writers-stopped'])
    assert backup.main() == 1
    output = capsys.readouterr()
    assert 'hold changed' in output.err
    assert 'content matched' not in output.out
    assert path.is_file()
    assert (data / 'postgres/global/pg_control').read_bytes() == b'control'


def test_synthetic_archive_matches_then_restores_into_fresh_directory(source, tmp_path):
    raw = archive(source)
    assert verify(raw, source)['verified_files'] == 5
    restored = tmp_path / 'disposable-restore'
    restored.mkdir()
    # The archives in this test are generated above from synthetic fixtures.
    # This is a local restore simulation, not Supervisor's restore engine.
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:') as outer:
        for name, dest in (('abc_odoo18ce.tar.gz', restored), ('share.tar.gz', restored / 'share')):
            dest.mkdir(exist_ok=True)
            with tarfile.open(fileobj=outer.extractfile('./' + name), mode='r:gz') as inner:
                for member in inner:
                    assert member.isdir() or member.isfile()
                    assert not member.name.startswith('/') and '..' not in Path(member.name).parts
                inner.extractall(dest, filter='data')
    assert (restored / 'data/postgres/global/pg_control').read_bytes() == b'control'
    assert (restored / 'data/odoo/filestore/synthetic/a').read_bytes() == b'attachment'
    assert (restored / 'share/odoo_addons/module.py').read_text() == 'synthetic'
    # The data filter may intentionally strip write bits; Supervisor's restore
    # permissions are a separate integration test, not established here.
    def content(entries):
        return {name: value[:2] for name, value in entries.items()}
    assert content(backup.snapshot(source[0], 'data', exclude=True)) == content(backup.snapshot(restored / 'data', 'data', exclude=True))
    assert content(backup.snapshot(source[1], 'odoo_addons')) == content(backup.snapshot(restored / 'share/odoo_addons', 'odoo_addons'))
    gate = ROOT / 'rootfs/usr/local/lib/postgres-layout.sh'
    result = subprocess.run(['bash', str(gate), str(restored / 'data'), 'run'], capture_output=True, text=True)
    assert result.returncode != 0 and 'incomplete or unsupported cluster layout' in result.stderr


@pytest.fixture
def supervisor_stub(source, monkeypatch):
    monkeypatch.setattr(backup.subprocess, 'run', lambda *a, **k: type('R', (), {
        'returncode': 0, 'stdout': 'Database cluster state: shut down\n'})())
    state = {'payload': archive(source), 'deny': False, 'redirect': False, 'calls': []}
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            state['calls'].append((self.path, self.headers.get('Authorization')))
            if self.path == '/addons/self/info':
                body = json.dumps({'result': 'ok', 'data': {'slug': 'abc_odoo18ce'}}).encode()
            elif self.path == '/backups/info':
                body = json.dumps({'result': 'ok', 'data': {'backups': [{
                    'slug': 'b1', 'date': '2026-12-01T00:00:00Z', 'protected': False,
                    'content': {'addons': ['abc_odoo18ce'], 'folders': ['share']}}]}}).encode()
            elif self.path == '/backups/b1/download':
                if state['deny']:
                    self.send_error(403)
                    return
                if state['redirect']:
                    self.send_response(302)
                    self.send_header('Location', '/leak')
                    self.end_headers()
                    return
                body = state['payload']
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{server.server_port}', state
    server.shutdown()
    thread.join()
    server.server_close()


def test_stub_supervisor_download_verifies_content(source, supervisor_stub):
    url, state = supervisor_stub
    result = backup.preflight(url, 'test-token', *source)
    assert result['backup_slug'] == 'b1'
    assert state['calls'][-1] == ('/backups/b1/download', 'Bearer test-token')


@pytest.mark.parametrize('failure', ['deny', 'redirect'])
def test_supervisor_access_failure_or_redirect_fails_closed(source, supervisor_stub, failure):
    url, state = supervisor_stub
    state[failure] = True
    with pytest.raises(backup.urllib.error.HTTPError):
        backup.preflight(url, 'test-token', *source)
    assert not any(path == '/leak' for path, _ in state['calls'])


def test_running_cluster_never_accesses_supervisor(source, supervisor_stub):
    url, state = supervisor_stub
    (source[0] / 'postgres/postmaster.pid').write_text('123')
    with pytest.raises(backup.Refused):
        backup.preflight(url, 'test-token', *source)
    assert not state['calls']
