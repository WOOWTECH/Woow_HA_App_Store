#!/usr/bin/env python3
"""LAB ONLY: coordinate one owned synthetic PG16 writer and a persistent hold.

This is not installed in the add-on. It cannot stop or fence external writers,
old add-on versions, or PostgreSQL started outside this laboratory wrapper.
Create a new disposable laboratory with init; never use customer data.
"""
import argparse
import fcntl
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys

import pg17_cutover_candidate as cutover


class Refused(Exception):
    pass


def init_lab(lab):
    # An existing directory is never adopted, emptied, or overwritten.
    lab = Path(lab)
    if not lab.is_absolute() or lab.parent.resolve() != lab.parent:
        raise Refused('lab must have an absolute, unlinked parent path')
    os.mkdir(lab, 0o700)
    os.mkdir(lab / 'data', 0o700)
    os.mkdir(lab / 'socket', 0o700)
    fd = os.open(lab / 'synthetic-lab', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.write(fd, b'disposable synthetic PostgreSQL laboratory\n')
        os.fsync(fd)
    finally:
        os.close(fd)
    cutover.sync_dir(lab / 'data')
    cutover.sync_dir(lab / 'socket')
    cutover.sync_dir(lab)
    cutover.sync_dir(lab.parent)


def validate_lab(lab):
    lab = Path(lab)
    if not lab.is_absolute() or lab.is_symlink() or not lab.is_dir() or lab.resolve() != lab:
        raise Refused('lab must be an absolute, unlinked directory')
    for path in (lab, lab / 'data', lab / 'socket'):
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise Refused('lab directories must be private and owned by the current user')
    flag = lab / 'synthetic-lab'
    if flag.is_symlink() or not flag.is_file() or flag.read_bytes() != b'disposable synthetic PostgreSQL laboratory\n':
        raise Refused('not a freshly initialized synthetic lab')
    return lab / 'data'


def lock_data(data):
    fd = os.open(data, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BaseException:
        os.close(fd)
        raise
    return fd


def no_marker(data, *names):
    if any(cutover.present(data / name) for name in names):
        raise Refused('writer, hold, or recovery state requires investigation')


def hold(lab, pg16_bin):
    data = validate_lab(lab)
    fd = lock_data(data)
    try:
        no_marker(data, 'postgres-lab-writer-active', 'postgres-init-in-progress')
        marker = data / 'postgres-upgrade-hold'
        if cutover.present(marker):
            cutover.require_barrier(data)
            return
        no_marker(data, 'postgres-migration', 'postgres16-preserved', 'postgres16-backup')
        # The operator must also keep all non-cooperating writers isolated.
        cutover.fingerprint(data / 'postgres', 16, Path(pg16_bin))
        cutover.create_hold(data)
    finally:
        os.close(fd)


def serve(lab, pg16_bin, port):
    data = validate_lab(lab)
    fd = lock_data(data)
    try:
        no_marker(data, 'postgres-lab-writer-active', 'postgres-upgrade-hold',
                  'postgres-init-in-progress', 'postgres-migration', 'postgres17-staging',
                  'postgres16-preserved', 'postgres16-backup')
        cluster = data / 'postgres'
        cutover.fingerprint(cluster, 16, Path(pg16_bin))
        marker = data / 'postgres-lab-writer-active'
        # Durable before Popen: a crash or failed exec leaves a startup barrier.
        os.mkdir(marker, 0o700)
        cutover.sync_dir(marker)
        cutover.sync_dir(data)
        env = {k: v for k, v in os.environ.items() if not k.startswith('PG')}
        logfd = os.open(Path(lab) / 'postgres-lab.log', os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        try:
            child = subprocess.Popen([str(Path(pg16_bin) / 'postgres'), '-D', str(cluster),
                                      '-c', "listen_addresses=", '-c', f'unix_socket_directories={Path(lab) / "socket"}',
                                      '-c', f'port={port}', '-c', 'logging_collector=off'],
                                     env=env, stdin=subprocess.DEVNULL, stdout=logfd, stderr=logfd,
                                     start_new_session=True)
        finally:
            os.close(logfd)

        # Signals apply only to the direct child we started, never to a PID
        # read from disk. An uncatchable death leaves the marker in place.
        def stop_child(signum, frame):
            if child.poll() is None:
                child.send_signal(signal.SIGINT)  # PostgreSQL fast shutdown
        old_handlers = {sig: signal.signal(sig, stop_child) for sig in (signal.SIGINT, signal.SIGTERM)}
        try:
            status = child.wait()
        finally:
            for sig, handler in old_handlers.items():
                signal.signal(sig, handler)
        if status != 0:
            raise Refused('laboratory PostgreSQL did not shut down cleanly; writer marker retained')
        cutover.fingerprint(cluster, 16, Path(pg16_bin))
        marker.rmdir()
        cutover.sync_dir(data)
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('init', 'serve', 'hold'))
    parser.add_argument('--lab-dir', required=True)
    parser.add_argument('--pg16-bin', default='/usr/lib/postgresql/16/bin')
    parser.add_argument('--port', type=int, default=55432)
    parser.add_argument('--synthetic-only', action='store_true', required=True)
    args = parser.parse_args()
    try:
        if not 1024 <= args.port <= 65535:
            raise Refused('invalid laboratory port')
        if args.action == 'init':
            init_lab(args.lab_dir)
        elif args.action == 'serve':
            serve(args.lab_dir, args.pg16_bin, args.port)
        else:
            hold(args.lab_dir, args.pg16_bin)
    except (Refused, cutover.Refused, OSError, subprocess.SubprocessError) as exc:
        print(f'laboratory operation refused or interrupted: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
