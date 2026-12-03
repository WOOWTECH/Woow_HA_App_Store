#!/usr/bin/env python3
"""LAB ONLY: compare an unencrypted Supervisor-style archive to stopped data.

Streams an unencrypted Supervisor backup and compares its app data and share
addons against the stopped source, without extracting it. Does not establish
storage fault-domain independence, coordinate writers or restore a backup.
Never run on customer data; see tools/README.md.
"""
import argparse
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tarfile
import urllib.error
import urllib.parse
import urllib.request

import pg17_cutover_candidate as cutover
import pg17_lab_quiesce as quiesce


class Refused(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class CountingReader:
    def __init__(self, stream):
        self.stream = stream
        self.count = 0

    def read(self, size=-1):
        chunk = self.stream.read(size)
        self.count += len(chunk)
        return chunk


def digest(stream):
    sha = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
        sha.update(chunk)
    return sha.hexdigest()


def clean_name(name):
    if not name or name.startswith('/') or '\x00' in name:
        raise Refused('backup has an unsafe archive path')
    parts = PurePosixPath(name).parts
    if '..' in parts:
        raise Refused('backup has an unsafe archive path')
    return '/'.join(parts) or '.'


def excluded(parts):
    # Mirrors the addon's **/cache, **/logs and **/sessions backup excludes.
    return any(part in ('cache', 'logs', 'sessions') for part in parts)


def snapshot(root, prefix, *, exclude=False):
    root = Path(root)
    if not root.exists() and not root.is_symlink():
        raise Refused('required source directory is missing')
    if root.is_symlink() or not root.is_dir():
        raise Refused('source directory is linked or invalid')
    entries = {}

    def visit(path, rel):
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            raise Refused('source contains a symbolic link; layout unsupported')
        if stat.S_ISDIR(info.st_mode):
            entries[rel] = ('dir', None, info.st_mode & 0o777)
            for child in sorted(path.iterdir()):
                child_rel = rel + '/' + child.name
                if prefix == 'data' and child_rel == 'data/postgres-upgrade-hold':
                    continue
                if exclude and excluded(PurePosixPath(child_rel).parts[1:]):
                    if PurePosixPath(child_rel).parts[1] == 'postgres':
                        raise Refused('backup exclusion intersects the PostgreSQL cluster')
                    continue
                visit(child, child_rel)
            after = path.lstat()
            if (info.st_dev, info.st_ino, info.st_mode, info.st_mtime_ns, info.st_ctime_ns) != (
                    after.st_dev, after.st_ino, after.st_mode, after.st_mtime_ns, after.st_ctime_ns):
                raise Refused('source changed while being checked')
        elif stat.S_ISREG(info.st_mode):
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as stream:
                opened = os.fstat(stream.fileno())
                if not stat.S_ISREG(opened.st_mode) or (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns) != (
                        opened.st_dev, opened.st_ino, opened.st_mode, opened.st_size, opened.st_mtime_ns, opened.st_ctime_ns):
                    raise Refused('source changed while being checked')
                value = digest(stream)
                after = os.fstat(stream.fileno())
            if (opened.st_dev, opened.st_ino, opened.st_mode, opened.st_size, opened.st_mtime_ns, opened.st_ctime_ns) != (
                    after.st_dev, after.st_ino, after.st_mode, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                raise Refused('source changed while being checked')
            entries[rel] = ('file', value, info.st_mode & 0o777)
        else:
            raise Refused('source contains an unsupported special file')

    visit(root, prefix)
    return entries


def verify_inner(member_file, name, expected, prefix, exclude):
    seen = set()
    root_seen = False
    compressed = name.endswith('.gz')
    reader = gzip.GzipFile(fileobj=member_file, mode='rb') if compressed else member_file
    with tarfile.open(fileobj=reader, mode='r|') as inner:
        for member in inner:
            path = clean_name(member.name)
            if path in seen:
                raise Refused('duplicate backup archive member')
            seen.add(path)
            if path != prefix and not path.startswith(prefix + '/'):
                continue
            if path == prefix:
                if not member.isdir():
                    raise Refused('backup component root is not a directory')
                root_seen = True
                continue
            if exclude and excluded(PurePosixPath(path).parts[1:]):
                continue
            wanted = expected.get(path)
            if wanted is None:
                raise Refused('backup contains unexpected application data')
            if member.isdir():
                actual = ('dir', None, member.mode & 0o777)
            elif member.isfile():
                source = inner.extractfile(member)
                if source is None:
                    raise Refused('backup file cannot be read')
                actual = ('file', digest(source), member.mode & 0o777)
            else:
                raise Refused('backup contains unsupported links or special files')
            if actual != wanted:
                raise Refused('backup content does not match the stopped source')
            del expected[path]
    # Consume the whole gzip stream to check its trailer/CRC, not only the
    # members tarfile needed. This also consumes the full bounded inner file.
    while reader.read(1024 * 1024):
        pass
    if compressed:
        reader.close()
    if expected or not root_seen:
        raise Refused('backup is missing application data')


def verify_archive(stream, size, app_slug, data_dir, share_dir, backup_slug):
    if not re.fullmatch(r'[a-zA-Z0-9_-]+', app_slug):
        raise Refused('invalid addon slug')
    if os.path.lexists(Path(data_dir) / 'postgres/postmaster.pid'):
        raise Refused('PG16 may still be running')
    data = snapshot(data_dir, 'data', exclude=True)
    version = data.get('data/postgres/PG_VERSION')
    if not version or version[:2] != ('file', hashlib.sha256(b'16\n').hexdigest()):
        raise Refused('source is not a PG16 data directory')
    if data.get('data/postgres/global/pg_control', (None,))[0] != 'file':
        raise Refused('source is missing PostgreSQL control data')
    share = snapshot(share_dir, 'odoo_addons')
    source_before = (data.copy(), share.copy())
    data.pop('data', None)
    share.pop('odoo_addons', None)
    reader = CountingReader(stream)
    components = set()
    names = set()
    metadata = None
    with tarfile.open(fileobj=reader, mode='r|') as outer:
        for member in outer:
            name = clean_name(member.name)
            if name in names:
                raise Refused('duplicate outer backup member')
            names.add(name)
            if name == 'backup.json':
                if not member.isfile() or member.size > 1024 * 1024:
                    raise Refused('invalid backup metadata')
                metadata = json.load(outer.extractfile(member))
            elif name in (app_slug + '.tar', app_slug + '.tar.gz', 'share.tar', 'share.tar.gz'):
                key = 'app' if name.startswith(app_slug + '.') else 'share'
                if key in components or not member.isfile():
                    raise Refused('invalid or duplicate backup component')
                components.add(key)
                inner_file = outer.extractfile(member)
                verify_inner(inner_file, name, data if key == 'app' else share,
                             'data' if key == 'app' else 'odoo_addons', key == 'app')
    while reader.read(1024 * 1024):
        pass
    if reader.count != size:
        raise Refused('backup download was incomplete')
    if components != {'app', 'share'} or not isinstance(metadata, dict):
        raise Refused('backup is missing addon, share or metadata')
    if metadata.get('protected') is not False:
        raise Refused('encrypted or unspecified backup protection is unsupported')
    if metadata.get('slug') != backup_slug:
        raise Refused('backup metadata slug does not match the requested backup')
    addons = metadata.get('addons')
    if not isinstance(addons, list) or not any(isinstance(a, dict) and a.get('slug') == app_slug for a in addons):
        raise Refused('backup metadata does not identify this addon')
    if not isinstance(metadata.get('folders'), list) or 'share' not in metadata['folders']:
        raise Refused('backup metadata does not include share')
    if snapshot(data_dir, 'data', exclude=True) != source_before[0] or snapshot(share_dir, 'odoo_addons') != source_before[1]:
        raise Refused('source changed while the backup was checked')
    return {'addon': app_slug, 'verified_files': sum(v[0] == 'file' for v in source_before[0].values())
            + sum(v[0] == 'file' for v in source_before[1].values())}


def get_json(opener, url, token):
    request = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + token})
    with opener.open(request, timeout=30) as response:
        raw = response.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        raise Refused('Supervisor response is too large')
    payload = json.loads(raw)
    if not isinstance(payload, dict) or payload.get('result') != 'ok' or not isinstance(payload.get('data'), dict):
        raise Refused('Supervisor returned an invalid response')
    return payload['data']


def preflight(api, token, data_dir, share_dir):
    base = urllib.parse.urlsplit(api)
    if base.scheme not in ('http', 'https') or base.hostname not in ('supervisor', '127.0.0.1', 'localhost') or base.username or base.password or base.path not in ('', '/') or base.query or base.fragment:
        raise Refused('invalid Supervisor API endpoint')
    if not token:
        raise Refused('Supervisor token is unavailable')
    cluster = Path(data_dir) / 'postgres'
    if os.path.lexists(cluster / 'postmaster.pid'):
        raise Refused('PG16 may still be running')
    env = {k: v for k, v in os.environ.items() if not k.startswith('PG')}
    env['LC_ALL'] = 'C'
    result = subprocess.run(['/usr/lib/postgresql/16/bin/pg_controldata', str(cluster)],
                            env=env, text=True, capture_output=True, check=False)
    values = dict(line.split(':', 1) for line in result.stdout.splitlines() if ':' in line)
    if result.returncode or values.get('Database cluster state', '').strip() != 'shut down':
        raise Refused('PG16 is not known to be cleanly stopped')
    api = api.rstrip('/')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    app_slug = get_json(opener, api + '/addons/self/info', token).get('slug')
    backups = get_json(opener, api + '/backups/info', token).get('backups')
    if not isinstance(app_slug, str) or not isinstance(backups, list):
        raise Refused('Supervisor did not identify addon or backups')
    candidates = []
    for entry in backups:
        if not isinstance(entry, dict) or not isinstance(entry.get('content'), dict):
            continue
        content = entry['content']
        if (app_slug in content.get('addons', []) and 'share' in content.get('folders', [])
                and entry.get('protected') is False and isinstance(entry.get('date'), str)
                and isinstance(entry.get('slug'), str) and re.fullmatch(r'[a-zA-Z0-9_-]+', entry['slug'])):
            candidates.append(entry)
    if not candidates:
        raise Refused('no unencrypted Supervisor backup includes this addon and share')
    selected = max(candidates, key=lambda entry: entry['date'])
    request = urllib.request.Request(api + '/backups/' + selected['slug'] + '/download',
                                     headers={'Authorization': 'Bearer ' + token})
    with opener.open(request, timeout=30) as response:
        length = response.headers.get('Content-Length', '')
        if not length.isdigit() or int(length) <= 0:
            raise Refused('backup download has no valid content length')
        result = verify_archive(response, int(length), app_slug, data_dir, share_dir, selected['slug'])
    result['backup_slug'] = selected['slug']
    return result


def inspection_barrier(data):
    try:
        identity = cutover.require_barrier(data)
    except cutover.Refused as exc:
        raise Refused(str(exc)) from None
    if any(os.path.lexists(data / name) for name in ('postgres-lab-writer-active',
           'postgres-init-in-progress', 'postgres-migration', 'postgres17-staging')):
        raise Refused('unresolved writer or migration state blocks backup inspection')
    return identity


def lab_paths(data_arg, share_arg, archive_arg):
    """Constrain CLI inputs to a private, explicitly initialized lab.

    The marker and path checks do not establish data provenance or resist a
    malicious same-UID process; callers must provide only synthetic contents.
    """
    data = Path(data_arg)
    lab = data.parent
    try:
        if quiesce.validate_lab(lab) != data:
            raise Refused('data must be the initialized laboratory data directory')
        share = Path(share_arg)
        if share != lab / 'share' / 'odoo_addons':
            raise Refused('share must be the laboratory share/odoo_addons directory')
        for part in (lab / 'share', share):
            if part.is_symlink() or not part.is_dir() or part.resolve() != part:
                raise Refused('laboratory share must be an unlinked directory')
        archive = Path(archive_arg)
        if archive.parent != lab or archive.name in ('', '.', '..'):
            raise Refused('archive must be directly inside the laboratory')
        return data, share, archive
    except quiesce.Refused as exc:
        raise Refused(str(exc)) from None


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--archive', required=True, help='local synthetic unencrypted backup')
    p.add_argument('--data-dir', required=True)
    p.add_argument('--share-dir', required=True, help='synthetic share/odoo_addons directory')
    p.add_argument('--addon-slug', required=True)
    p.add_argument('--backup-slug', required=True)
    p.add_argument('--confirm-lab-writers-stopped', action='store_true')
    args = p.parse_args()
    try:
        if not args.confirm_lab_writers_stopped:
            raise Refused('confirm all synthetic laboratory writers are stopped and isolated')
        data, share, archive_path = lab_paths(args.data_dir, args.share_dir, args.archive)
        data_fd = os.open(data, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(data_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            hold_id = inspection_barrier(data)
            fd = os.open(archive_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as archive:
                info = os.fstat(archive.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise Refused('backup archive must be a single-link regular file')
                result = verify_archive(archive, info.st_size, args.addon_slug, data,
                                        share, args.backup_slug)
                after = os.fstat(archive.fileno())
                if (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns) != (
                        after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                    raise Refused('archive changed while being checked')
            if inspection_barrier(data) != hold_id:
                raise Refused('laboratory upgrade hold changed while backup was checked')
        finally:
            os.close(data_fd)
        print('Laboratory archive content matched (' + str(result['verified_files']) +
              ' files); restore and migration remain unverified')
    except (Refused, OSError, ValueError, TypeError, KeyError, tarfile.TarError, EOFError) as exc:
        # Do not print HTTP error bodies, URLs, tokens or file contents.
        if isinstance(exc, Refused):
            print('PG17 backup preflight refused: ' + str(exc), file=sys.stderr)
        else:
            print('PG17 backup preflight could not verify the Supervisor backup', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
