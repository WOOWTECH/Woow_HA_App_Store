"""Small synthetic restore experiment; SQLite is NOT a PostgreSQL replacement.

All paths and archives are generated under pytest's disposable tmp_path. The
extractor below is deliberately test-only and must not process real backups.
"""
import ast
import errno
import hashlib
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
import tarfile
import tempfile

import pytest

from test_pg17_backup_preflight import archive, backup, source  # noqa: F401


class RestoreFailure(Exception):
    pass


def seed_synthetic_application(data, share):
    """A tiny SQL/filestore/dependency fixture; no PostgreSQL server is run."""
    attachment = b'synthetic attachment contents\n'
    digest = hashlib.sha1(attachment).hexdigest()
    path = data / 'odoo/filestore/synthetic' / digest[:2] / digest
    path.parent.mkdir(parents=True)
    path.write_bytes(attachment)
    db = data / 'postgres/synthetic.sqlite'
    with sqlite3.connect(db) as conn:
        conn.executescript('''
            CREATE TABLE partner (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
            CREATE TABLE attachment (id INTEGER PRIMARY KEY, store_fname TEXT NOT NULL,
                                     checksum TEXT NOT NULL, size INTEGER NOT NULL);
            INSERT INTO partner VALUES (1, 'synthetic one'), (2, 'synthetic two');
        ''')
        conn.execute('INSERT INTO attachment VALUES (1, ?, ?, ?)',
                     (digest[:2] + '/' + digest, digest, len(attachment)))
    (data / 'addons/my_module/__manifest__.py').write_text("{'depends': ['base', 'shared_dep']}\n")
    (share / 'shared_dep').mkdir()
    (share / 'shared_dep/__manifest__.py').write_text("{'depends': ['base']}\n")


def check_restored_tree(root):
    data, share = root / 'data', root / 'share/odoo_addons'
    db = data / 'postgres/synthetic.sqlite'
    try:
        conn = sqlite3.connect(db.as_uri() + '?mode=ro&immutable=1', uri=True)
        try:
            if conn.execute('PRAGMA integrity_check').fetchone() != ('ok',):
                raise RestoreFailure('invalid_database')
            rows = conn.execute('SELECT id, name FROM partner ORDER BY id').fetchall()
            attachments = conn.execute('SELECT store_fname, checksum, size FROM attachment').fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        raise RestoreFailure('invalid_database') from None
    if rows != [(1, 'synthetic one'), (2, 'synthetic two')] or len(attachments) != 1:
        raise RestoreFailure('missing_application_records')
    for name, expected, size in attachments:
        # The fixture contract permits only Odoo's two-level SHA1 filename.
        if (len(expected) != 40 or any(c not in '0123456789abcdef' for c in expected)
                or name != expected[:2] + '/' + expected):
            raise RestoreFailure('invalid_attachment_reference')
        path = data / 'odoo/filestore/synthetic' / name
        if not path.is_file() or path.is_symlink():
            raise RestoreFailure('missing_attachment')
        payload = path.read_bytes()
        if len(payload) != size or hashlib.sha1(payload).hexdigest() != expected:
            raise RestoreFailure('corrupt_attachment')
    try:
        manifest = ast.literal_eval((data / 'addons/my_module/__manifest__.py').read_text())
        dependency = ast.literal_eval((share / 'shared_dep/__manifest__.py').read_text())
    except (OSError, SyntaxError, ValueError):
        raise RestoreFailure('missing_addon_dependency') from None
    if manifest != {'depends': ['base', 'shared_dep']} or dependency != {'depends': ['base']}:
        raise RestoreFailure('missing_addon_dependency')


def restore_synthetic_and_check(archive_path, scratch_parent, *, fail_after=None, fail_errno=errno.EIO):
    """Restore generated fixtures only; automatically remove partial scratch data."""
    with tempfile.TemporaryDirectory(prefix='synthetic-restore-', dir=scratch_parent) as tmp:
        root = Path(tmp)
        files_written = 0
        with tarfile.open(archive_path, 'r:') as outer:
            for member_name, prefix, dest in (
                    ('./abc_odoo18ce.tar.gz', 'data', root),
                    ('./share.tar.gz', 'odoo_addons', root / 'share')):
                dest.mkdir(exist_ok=True)
                with tarfile.open(fileobj=outer.extractfile(member_name), mode='r:gz') as inner:
                    seen = set()
                    for member in inner:
                        path = PurePosixPath(member.name)
                        if (path.is_absolute() or '..' in path.parts or not path.parts
                                or path.parts[0] != prefix or str(path) in seen
                                or not (member.isdir() or member.isfile())):
                            raise RestoreFailure('unsafe_synthetic_archive')
                        seen.add(str(path))
                        output = dest.joinpath(*path.parts)
                        if member.isdir():
                            output.mkdir(parents=True, exist_ok=True)
                        else:
                            if fail_after is not None and files_written == fail_after:
                                raise OSError(fail_errno, 'injected synthetic restore write failure')
                            output.parent.mkdir(parents=True, exist_ok=True)
                            with inner.extractfile(member) as inp, output.open('xb') as out:
                                shutil.copyfileobj(inp, out, length=8192)
                            files_written += 1
        check_restored_tree(root)


def save_backup(tmp_path, source):
    payload = archive(source)
    independent = tmp_path / 'separate-backup-copy'
    independent.mkdir()
    path = independent / 'synthetic-backup.tar'
    path.write_bytes(payload)
    # Actual preflight of the separate archive precedes the simulated restore.
    with path.open('rb') as stream:
        backup.verify_archive(stream, path.stat().st_size, 'abc_odoo18ce', *source, 'b1')
    return path


def test_separate_copy_restores_and_reads_after_source_paths_disappear(source, tmp_path):
    data, share = source
    seed_synthetic_application(data, share)
    path = save_backup(tmp_path, source)
    original = backup.snapshot(data, 'data', exclude=True), backup.snapshot(share, 'odoo_addons')
    # No access to either original pathname during restore. This is same-disk
    # separation, not proof of an independent storage fault domain.
    saved_data, saved_share = tmp_path / 'saved-source-data', tmp_path / 'saved-source-share'
    data.rename(saved_data)
    share.rename(saved_share)
    assert not data.exists() and not share.exists()
    scratch = tmp_path / 'scratch'; scratch.mkdir()
    restore_synthetic_and_check(path, scratch)
    assert list(scratch.iterdir()) == []
    assert original == (backup.snapshot(saved_data, 'data', exclude=True),
                        backup.snapshot(saved_share, 'odoo_addons'))
    assert path.is_file()


@pytest.mark.parametrize('failure,reason', [
    ('missing_attachment', 'missing_attachment'), ('bad_attachment', 'corrupt_attachment'),
    ('invalid_database', 'invalid_database'), ('missing_addon', 'missing_addon_dependency'),
    ('missing_record', 'missing_application_records'),
])
def test_matching_source_hashes_do_not_prove_semantic_restore(source, tmp_path, failure, reason):
    data, share = source
    seed_synthetic_application(data, share)
    attachment = next((data / 'odoo/filestore/synthetic').glob('*/*'))
    if failure == 'missing_attachment':
        attachment.unlink()
    elif failure == 'bad_attachment':
        attachment.write_bytes(b'bad synthetic contents')
    elif failure == 'invalid_database':
        (data / 'postgres/synthetic.sqlite').write_bytes(b'not a database')
    elif failure == 'missing_addon':
        shutil.rmtree(share / 'shared_dep')
    else:
        with sqlite3.connect(data / 'postgres/synthetic.sqlite') as conn:
            conn.execute('DELETE FROM partner WHERE id = 2')
    # Even an internally inconsistent source can produce a byte-matching backup.
    path = save_backup(tmp_path, source)
    scratch = tmp_path / 'scratch'; scratch.mkdir()
    with pytest.raises(RestoreFailure, match='^' + reason + '$'):
        restore_synthetic_and_check(path, scratch)
    assert list(scratch.iterdir()) == []
    assert path.is_file()


@pytest.mark.parametrize('fail_after', [0, 2, 5])
@pytest.mark.parametrize('failure_errno', [errno.EIO, errno.ENOSPC])
def test_interrupted_restore_keeps_source_backup_and_other_files(source, tmp_path, fail_after, failure_errno):
    data, share = source
    seed_synthetic_application(data, share)
    path = save_backup(tmp_path, source)
    before = backup.snapshot(data, 'data', exclude=True), backup.snapshot(share, 'odoo_addons')
    backup_bytes = path.read_bytes()
    scratch = tmp_path / 'scratch'; scratch.mkdir()
    sentinel = scratch / 'unrelated'; sentinel.write_bytes(b'unchanged synthetic sentinel')
    with pytest.raises(OSError, match='injected synthetic restore write failure') as caught:
        restore_synthetic_and_check(path, scratch, fail_after=fail_after, fail_errno=failure_errno)
    assert caught.value.errno == failure_errno
    assert list(scratch.iterdir()) == [sentinel]
    assert sentinel.read_bytes() == b'unchanged synthetic sentinel'
    assert path.read_bytes() == backup_bytes
    assert before == (backup.snapshot(data, 'data', exclude=True), backup.snapshot(share, 'odoo_addons'))


def test_truncated_independent_archive_is_refused_before_restore(source, tmp_path):
    seed_synthetic_application(*source)
    path = save_backup(tmp_path, source)
    raw = path.read_bytes()
    path.write_bytes(raw[:-6000])
    scratch = tmp_path / 'scratch'; scratch.mkdir()
    with pytest.raises((backup.Refused, tarfile.TarError, EOFError, OSError)):
        with path.open('rb') as stream:
            backup.verify_archive(stream, len(raw), 'abc_odoo18ce', *source, 'b1')
    assert list(scratch.iterdir()) == []


def test_backup_missing_after_preflight_does_not_touch_source_or_other_files(source, tmp_path):
    data, share = source
    seed_synthetic_application(data, share)
    path = save_backup(tmp_path, source)
    before = backup.snapshot(data, 'data', exclude=True), backup.snapshot(share, 'odoo_addons')
    path.unlink()
    scratch = tmp_path / 'scratch'; scratch.mkdir()
    sentinel = scratch / 'unrelated'; sentinel.write_bytes(b'unchanged synthetic sentinel')
    with pytest.raises(FileNotFoundError):
        restore_synthetic_and_check(path, scratch)
    assert list(scratch.iterdir()) == [sentinel]
    assert sentinel.read_bytes() == b'unchanged synthetic sentinel'
    assert before == (backup.snapshot(data, 'data', exclude=True), backup.snapshot(share, 'odoo_addons'))
