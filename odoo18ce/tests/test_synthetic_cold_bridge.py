"""Exercise the real archive/preflight/extractor with tiny synthetic files, no PG."""
from pathlib import Path
import os

import pytest

import synthetic_cold_bridge as bridge
import synthetic_odoo_migration as odoo


@pytest.fixture
def lab(tmp_path):
    data = tmp_path / 'data'
    cluster = data / 'postgres'
    for name in ('global', 'base', 'pg_wal', 'pg_tblspc'):
        (cluster / name).mkdir(parents=True, mode=0o700)
        # Shared build roots can have setgid, which mkdir inherits even with
        # mode=0700. Match actual initdb's private directory permissions.
        (cluster / name).chmod(0o700)
    cluster.chmod(0o700)
    (cluster / 'PG_VERSION').write_text('16\n')
    (cluster / 'global/pg_control').write_bytes(b'synthetic control')
    for path in (cluster / 'PG_VERSION', cluster / 'global/pg_control'):
        path.chmod(0o600)
    source = tmp_path / 'seed-odoo'
    attachment = source / 'filestore' / odoo.DB / odoo.STORE_FNAME
    attachment.parent.mkdir(parents=True)
    attachment.write_bytes(odoo.CONTENT)
    bindir = tmp_path / 'fake-pg-bin'
    bindir.mkdir()
    control = bindir / 'pg_controldata'
    control.write_text("#!/bin/sh\nprintf 'Database cluster state: shut down\\nDatabase system identifier: 12345\\n'\n")
    control.chmod(0o700)
    return tmp_path, data, source, bindir


def test_cold_archive_restores_independent_cluster_and_odoo_attachment(lab):
    root, data, source, bindir = lab
    result = bridge.make_restored_copy(root, data, source, bindir)
    restored = result['data']
    assert restored != data
    assert (restored / 'postgres/global/pg_control').read_bytes() == b'synthetic control'
    assert (restored / 'odoo/filestore' / odoo.DB / odoo.STORE_FNAME).read_bytes() == odoo.CONTENT
    fixture = odoo.OdooFixture(root, root, root, {}, None, None, root)
    fixture.use_restored_source(restored)
    assert fixture.src_data == restored / 'odoo'
    assert (fixture.dst_data / 'filestore' / odoo.DB / odoo.STORE_FNAME).read_bytes() == odoo.CONTENT
    bridge.assert_original_retained(result, bindir)
    (restored / 'postgres/global/pg_control').write_bytes(b'changed restored copy')
    bridge.assert_original_retained(result, bindir)


@pytest.mark.parametrize('changed', ['cluster', 'attachment', 'archive'])
def test_original_or_archive_modification_is_refused(lab, changed):
    root, data, source, bindir = lab
    result = bridge.make_restored_copy(root, data, source, bindir)
    paths = {'cluster': data / 'postgres/global/pg_control',
             'attachment': result['original_attachment'], 'archive': result['archive']}
    paths[changed].write_bytes(b'changed')
    with pytest.raises(bridge.BridgeError):
        bridge.assert_original_retained(result, bindir)


def test_archive_mismatch_refuses_before_extraction(lab, monkeypatch):
    root, data, source, bindir = lab
    make_archive = bridge.cold.make_archive
    def archive_then_mutate(*args):
        result = make_archive(*args)
        (data / 'postgres/global/pg_control').write_bytes(b'changed after archive')
        return result
    monkeypatch.setattr(bridge.cold, 'make_archive', archive_then_mutate)
    with pytest.raises(bridge.BridgeError, match='archive refused'):
        bridge.make_restored_copy(root, data, source, bindir)
    assert not (root / 'cold-restored').exists()


def test_preflight_and_extraction_use_same_open_stream(lab, monkeypatch):
    root, data, source, bindir = lab
    seen = []
    verify = bridge.preflight.verify_archive
    extract = bridge.cold.extract_generated
    def observed_verify(stream, *args):
        seen.append((stream, stream.fileno(), os.fstat(stream.fileno()).st_ino))
        return verify(stream, *args)
    def observed_extract(stream, *args):
        seen.append((stream, stream.fileno(), os.fstat(stream.fileno()).st_ino))
        return extract(stream, *args)
    monkeypatch.setattr(bridge.preflight, 'verify_archive', observed_verify)
    monkeypatch.setattr(bridge.cold, 'extract_generated', observed_extract)
    bridge.make_restored_copy(root, data, source, bindir)
    assert len(seen) == 2 and seen[0] == seen[1]
    assert seen[0][0].closed


@pytest.mark.parametrize('stage', ['preflight', 'extract'])
@pytest.mark.parametrize('change', ['replace', 'mutate'])
def test_archive_changed_during_preflight_or_extract_refuses(lab, monkeypatch, stage, change):
    root, data, source, bindir = lab
    archive_path = root / 'cold-archive/backup.tar'
    def alter():
        if change == 'replace':
            replacement = root / 'replacement.tar'
            replacement.write_bytes(archive_path.read_bytes())
            replacement.chmod(0o600)
            os.replace(replacement, archive_path)
        else:
            with archive_path.open('r+b') as stream:
                stream.seek(0)
                stream.write(b'changed')
    if stage == 'preflight':
        verify = bridge.preflight.verify_archive
        def altered_verify(*args):
            result = verify(*args)
            alter()
            return result
        monkeypatch.setattr(bridge.preflight, 'verify_archive', altered_verify)
    else:
        extract = bridge.cold.extract_generated
        def altered_extract(*args):
            extract(*args)
            alter()
        monkeypatch.setattr(bridge.cold, 'extract_generated', altered_extract)
    with pytest.raises(bridge.BridgeError, match='archive refused'):
        bridge.make_restored_copy(root, data, source, bindir)
    if stage == 'preflight':
        assert not (root / 'cold-restored').exists()


def test_retention_refuses_identical_bytes_with_replaced_inode(lab):
    root, data, source, bindir = lab
    result = bridge.make_restored_copy(root, data, source, bindir)
    replacement = root / 'replacement.tar'
    replacement.write_bytes(result['archive'].read_bytes())
    replacement.chmod(0o600)
    os.replace(replacement, result['archive'])
    with pytest.raises(bridge.BridgeError, match='archive changed'):
        bridge.assert_original_retained(result, bindir)


def test_retention_refuses_archive_symlink(lab):
    root, data, source, bindir = lab
    result = bridge.make_restored_copy(root, data, source, bindir)
    moved = root / 'moved.tar'
    result['archive'].rename(moved)
    result['archive'].symlink_to(moved)
    with pytest.raises(bridge.BridgeError, match='archive changed or inaccessible'):
        bridge.assert_original_retained(result, bindir)


def test_running_source_is_refused_before_archiving(lab):
    root, data, source, bindir = lab
    (data / 'postgres/postmaster.pid').write_text('123\n')
    with pytest.raises(bridge.BridgeError, match='running'):
        bridge.make_restored_copy(root, data, source, bindir)
    assert not (root / 'cold-archive').exists()


def test_restored_attachment_corruption_cannot_fall_back_to_original(lab):
    root, data, source, bindir = lab
    result = bridge.make_restored_copy(root, data, source, bindir)
    (result['data'] / 'odoo/filestore' / odoo.DB / odoo.STORE_FNAME).write_bytes(b'corrupt')
    fixture = odoo.OdooFixture(root, root, root, {}, None, None, root)
    with pytest.raises(odoo.FixtureError):
        fixture.use_restored_source(result['data'])
    assert (source / 'filestore' / odoo.DB / odoo.STORE_FNAME).read_bytes() == odoo.CONTENT
