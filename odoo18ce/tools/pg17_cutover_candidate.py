#!/usr/bin/env python3
"""LAB ONLY: journal a stopped PG16 -> PG17 directory switch, with recovery.

This does not migrate or validate data or verify backups. See tools/README.md.
Do not run against customer data. The addon's startup guard blocks while the
journal or staging directory exists, including during an interrupted switch.
"""
import argparse
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import subprocess
import sys


class Refused(Exception):
    pass


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def present(path):
    return os.path.lexists(path)


def real_dir(path):
    return path.is_dir() and not path.is_symlink()


def control_hash(path):
    control = path / 'global' / 'pg_control'
    if control.is_symlink() or not control.is_file():
        raise Refused('missing or linked pg_control')
    return hashlib.sha256(control.read_bytes()).hexdigest()


def tree_hash(root):
    """Fingerprint stopped cluster contents; concurrent writers remain forbidden."""
    result = hashlib.sha256()

    def add(value):
        result.update(len(value).to_bytes(8, 'big'))
        result.update(value)

    def stable(info):
        return (info.st_dev, info.st_ino, info.st_mode, info.st_size,
                info.st_mtime_ns, info.st_ctime_ns)

    def visit(path, relative):
        before = path.lstat()
        add(os.fsencode(relative))
        add(str(stat.S_IMODE(before.st_mode)).encode('ascii'))
        if stat.S_ISDIR(before.st_mode):
            add(b'directory')
            for child in sorted(path.iterdir(), key=lambda p: os.fsencode(p.name)):
                visit(child, relative / child.name)
            if stable(path.lstat()) != stable(before):
                raise Refused('cluster changed during content inspection')
        elif stat.S_ISREG(before.st_mode):
            add(b'file')
            add(str(before.st_size).encode('ascii'))
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as stream:
                if stable(os.fstat(stream.fileno())) != stable(before):
                    raise Refused('cluster changed during content inspection')
                digest = hashlib.sha256()
                for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                    digest.update(chunk)
                if stable(os.fstat(stream.fileno())) != stable(before):
                    raise Refused('cluster changed during content inspection')
            if stable(path.lstat()) != stable(before):
                raise Refused('cluster changed during content inspection')
            add(digest.digest())
        else:
            raise Refused('cluster contains a link or unsupported special file')

    visit(root, Path('.'))
    return result.hexdigest()


def fingerprint(path, major, bindir):
    if not real_dir(path):
        raise Refused(f'cluster is missing or linked: {path.name}')
    version = path / 'PG_VERSION'
    if version.is_symlink() or not version.is_file() or version.read_text() != f'{major}\n':
        raise Refused(f'wrong or missing cluster version: {path.name}')
    if present(path / 'postmaster.pid'):
        raise Refused(f'cluster may still be running: {path.name}')
    if any(not real_dir(path / name) for name in ('global', 'base', 'pg_wal', 'pg_tblspc')):
        raise Refused('external WAL or unsupported tablespace directory')
    if any((path / 'pg_tblspc').iterdir()):
        raise Refused('external tablespaces are unsupported')
    before = control_hash(path)
    env = {k: v for k, v in os.environ.items() if not k.startswith('PG')}
    env['LC_ALL'] = 'C'
    result = subprocess.run([str(bindir / 'pg_controldata'), str(path)], env=env,
                            capture_output=True, text=True, check=False)
    if result.returncode:
        raise Refused(f'pg_controldata failed for {path.name}')
    values = dict(line.split(':', 1) for line in result.stdout.splitlines() if ':' in line)
    state = values.get('Database cluster state', '').strip()
    identity = values.get('Database system identifier', '').strip()
    if state != 'shut down' or not identity.isdigit() or control_hash(path) != before:
        raise Refused(f'cluster is not cleanly stopped or changed during inspection: {path.name}')
    content = tree_hash(path)
    if present(path / 'postmaster.pid') or control_hash(path) != before:
        raise Refused(f'cluster changed during content inspection: {path.name}')
    return {'major': major, 'system_id': identity, 'control_sha256': before,
            'tree_sha256': content}


def no_replace_rename(source, target):
    # Linux renameat2 is required: os.rename can silently replace an existing
    # empty directory if another process creates the destination after a check.
    libc = ctypes.CDLL(None, use_errno=True)
    rename = getattr(libc, 'renameat2', None)
    if rename is None:
        raise Refused('renameat2 is unavailable; no directory was replaced')
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(-100, os.fsencode(source), -100, os.fsencode(target), 1) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(target))
    sync_dir(source.parent)


def journal_load(marker):
    state = marker / 'state.json'
    if not real_dir(marker) or state.is_symlink() or not state.is_file():
        raise Refused('migration journal is missing or incomplete; preserve all directories for manual investigation')
    try:
        obj = json.loads(state.read_text())
        if set(obj) != {'format', 'source', 'target', 'hold'} or obj['format'] != 3:
            raise ValueError()
        hold = obj['hold']
        if (set(hold) != {'device', 'inode', 'token'} or
                any(type(hold[key]) is not int or hold[key] < 0 for key in ('device', 'inode')) or
                not isinstance(hold['token'], str) or len(hold['token']) != 64 or
                any(c not in '0123456789abcdef' for c in hold['token'])):
            raise ValueError()
        for name, major in (('source', 16), ('target', 17)):
            item = obj[name]
            if set(item) != {'major', 'system_id', 'control_sha256', 'tree_sha256'} or item['major'] != major:
                raise ValueError()
            if not isinstance(item['system_id'], str) or not item['system_id'].isdigit():
                raise ValueError()
            for field in ('control_sha256', 'tree_sha256'):
                if not isinstance(item[field], str) or len(item[field]) != 64 or any(c not in '0123456789abcdef' for c in item[field]):
                    raise ValueError()
        return obj
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        raise Refused('invalid migration journal; preserve all directories for manual investigation')


def identify(data, state, bins):
    active, old, staging = (data / x for x in ('postgres', 'postgres16-preserved', 'postgres17-staging'))
    # Only three arrangements can result from these renames, even if a process
    # or host stops between a rename and its fsync. Anything else is ambiguous.
    layout = tuple(present(p) for p in (active, old, staging))
    layouts = {
        (True, False, True): ('initial', active, staging),
        (False, True, True): ('between', old, staging),
        (True, True, False): ('switched', old, active),
    }
    if layout not in layouts:
        raise Refused('ambiguous directory layout; no recovery attempted')
    phase, source, target = layouts[layout]
    if fingerprint(source, 16, bins[16]) != state['source'] or fingerprint(target, 17, bins[17]) != state['target']:
        raise Refused('cluster identity or contents changed; no recovery attempted')
    return phase


def remove_marker(marker):
    # A crash between these operations leaves a blocking incomplete marker.
    (marker / 'state.json').unlink()
    sync_dir(marker)
    marker.rmdir()
    sync_dir(marker.parent)


def create_hold(data):
    """Create a durable laboratory epoch. Incomplete creation stays blocking."""
    marker = data / 'postgres-upgrade-hold'
    os.mkdir(marker, 0o700)
    sync_dir(data)
    fd = os.open(marker / 'identity', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as out:
        out.write(secrets.token_hex(32) + '\n')
        out.flush()
        os.fsync(out.fileno())
    sync_dir(marker)
    sync_dir(data)


def require_barrier(data, expected=None):
    marker = data / 'postgres-upgrade-hold'
    try:
        fd = os.open(marker, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            token_fd = os.open('identity', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            try:
                before = os.fstat(token_fd)
                raw = os.read(token_fd, 66)
                after = os.fstat(token_fd)
            finally:
                os.close(token_fd)
            current = os.stat(marker, follow_symlinks=False)
            token_current = os.stat('identity', dir_fd=fd, follow_symlinks=False)
            if (not stat.S_ISREG(before.st_mode) or before.st_size != 65 or
                    (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) !=
                    (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns) or
                    (before.st_dev, before.st_ino) != (token_current.st_dev, token_current.st_ino) or
                    not stat.S_ISDIR(current.st_mode) or (info.st_dev, info.st_ino) != (current.st_dev, current.st_ino)):
                raise Refused('upgrade hold identity changed')
            try:
                token = raw.decode('ascii')
            except UnicodeDecodeError:
                raise Refused('invalid upgrade hold identity') from None
            if len(token) != 65 or token[-1] != '\n' or any(c not in '0123456789abcdef' for c in token[:-1]):
                raise Refused('invalid upgrade hold identity')
            identity = {'device': info.st_dev, 'inode': info.st_ino, 'token': token[:-1]}
        finally:
            os.close(fd)
    except OSError:
        raise Refused('a complete, real persistent upgrade hold is required') from None
    if expected is not None and identity != expected:
        raise Refused('upgrade hold identity changed; preserve migration state')
    if present(data / 'postgres-lab-writer-active'):
        raise Refused('laboratory writer state is active or unresolved')
    if present(data / 'postgres-init-in-progress'):
        raise Refused('interrupted initialization requires manual investigation')
    return identity


def run(args):
    data = Path(args.data_dir)
    if not real_dir(data):
        raise Refused('data directory must be a real directory, not a symlink')
    active, old, staging, marker = (data / x for x in
        ('postgres', 'postgres16-preserved', 'postgres17-staging', 'postgres-migration'))
    bins = {16: Path(args.pg16_bin), 17: Path(args.pg17_bin)}
    fd = os.open(data, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        hold_id = require_barrier(data)
        if args.action == 'begin':
            if not (args.confirm_backup and args.confirm_data and args.confirm_isolation):
                raise Refused('begin requires all three explicit confirmations')
            if present(marker) or present(old) or present(data / 'postgres16-backup'):
                raise Refused('migration marker or preserved directory already exists')
            state = {'format': 3, 'hold': hold_id, 'source': fingerprint(active, 16, bins[16]),
                     'target': fingerprint(staging, 17, bins[17])}
            if state['source']['system_id'] == state['target']['system_id']:
                raise Refused('source and target identity unexpectedly match')
            require_barrier(data, hold_id)
            os.mkdir(marker, 0o700)
            sync_dir(data)
            journal = os.open(marker / 'state.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(journal, 'w') as out:
                json.dump(state, out, sort_keys=True)
                out.write('\n')
                out.flush()
                os.fsync(out.fileno())
            sync_dir(marker)
        else:
            state = journal_load(marker)
            require_barrier(data, state['hold'])
        # A durable pre-exposure intent is independent of current data bytes:
        # even an identical later snapshot cannot prove no target writes ran.
        # Any object at this path, including a symlink or an incomplete mkdir,
        # blocks all automatic recovery and completion.
        exposed = marker / 'target-exposure-intent'
        if present(exposed):
            raise Refused('target exposure is recorded or incomplete; preserve both clusters for manual reconciliation')
        phase = identify(data, state, bins)
        if args.action == 'mark-target-exposed':
            if phase != 'switched':
                raise Refused('target exposure requires the switched layout')
            require_barrier(data, state['hold'])
            # The caller must not permit target startup/writes until BOTH
            # fsyncs succeed. If interrupted, the marker blocks recovery.
            os.mkdir(exposed, 0o700)
            sync_dir(exposed)
            sync_dir(marker)
            print('Target exposure intent persisted; automatic recovery is disabled. This does not start PostgreSQL.')
            return
        if args.action in ('begin', 'resume'):
            if phase == 'initial':
                require_barrier(data, state['hold'])
                no_replace_rename(active, old)
                phase = identify(data, state, bins)
            if phase == 'between':
                require_barrier(data, state['hold'])
                no_replace_rename(staging, active)
                phase = identify(data, state, bins)
            if phase != 'switched':
                raise Refused('could not establish switched layout')
            require_barrier(data, state['hold'])
            print('PG17 is staged at postgres; journal still blocks startup. Validate before finish, or rollback.')
        elif args.action == 'rollback':
            if phase == 'switched':
                require_barrier(data, state['hold'])
                no_replace_rename(active, staging)
                phase = identify(data, state, bins)
            if phase == 'between':
                require_barrier(data, state['hold'])
                no_replace_rename(old, active)
                phase = identify(data, state, bins)
            if phase != 'initial':
                raise Refused('could not restore the source layout')
            require_barrier(data, state['hold'])
            remove_marker(marker)
            print('PG16 is restored at postgres; PG17 staging is retained and blocks this draft addon.')
        elif args.action == 'finish':
            if phase != 'switched' or not (args.confirm_backup and args.confirm_data and args.confirm_isolation):
                raise Refused('finish requires switched layout and all three explicit confirmations')
            require_barrier(data, state['hold'])
            remove_marker(marker)
            print('Journal removed; PG16 is preserved. Once PG17 accepts writes the old copy is stale.')
    finally:
        os.close(fd)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('begin', 'resume', 'rollback', 'finish', 'mark-target-exposed'))
    p.add_argument('--data-dir', required=True)
    p.add_argument('--pg16-bin', default='/usr/lib/postgresql/16/bin')
    p.add_argument('--pg17-bin', default='/usr/lib/postgresql/17/bin')
    p.add_argument('--confirm-backup', action='store_true', help='operator attests independent backup was verified')
    p.add_argument('--confirm-data', action='store_true', help='operator attests target and application data were verified')
    p.add_argument('--confirm-isolation', action='store_true', help='operator attests all writers remain stopped and isolated')
    try:
        run(p.parse_args())
    except (Refused, OSError, subprocess.SubprocessError) as exc:
        print(f'cutover refused or interrupted: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
