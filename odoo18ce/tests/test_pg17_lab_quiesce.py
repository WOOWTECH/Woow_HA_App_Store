"""Failure and contention tests use only throwaway synthetic directories."""
import fcntl
import os
from pathlib import Path
import signal
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / 'tools/pg17_lab_quiesce.py'


def cli(lab, action, pg_bin):
    return subprocess.run([sys.executable, str(TOOL), action, '--lab-dir', str(lab),
                           '--pg16-bin', str(pg_bin), '--synthetic-only'], capture_output=True, text=True)


def make_lab(tmp_path):
    lab = tmp_path / 'lab'
    bins = tmp_path / 'bin'
    bins.mkdir()
    result = cli(lab, 'init', bins)
    assert result.returncode == 0, result.stderr
    cluster = lab / 'data/postgres'
    for name in ('global', 'base', 'pg_wal', 'pg_tblspc'):
        (cluster / name).mkdir(parents=True)
    (cluster / 'PG_VERSION').write_text('16\n')
    (cluster / 'global/pg_control').write_bytes(b'synthetic control')
    tool = bins / 'pg_controldata'
    tool.write_text('#!/bin/sh\necho "Database system identifier: 16123"\necho "Database cluster state: shut down"\n')
    tool.chmod(0o755)
    return lab, bins


def test_init_never_adopts_or_overwrites_existing_directory(tmp_path):
    existing = tmp_path / 'existing'
    existing.mkdir()
    (existing / 'keep').write_text('untouched')
    assert cli(existing, 'init', tmp_path).returncode != 0
    assert (existing / 'keep').read_text() == 'untouched'
    assert list(existing.iterdir()) == [existing / 'keep']


def test_hold_refuses_live_pid_without_creating_marker(tmp_path):
    lab, bins = make_lab(tmp_path)
    (lab / 'data/postgres/postmaster.pid').write_text('123')
    assert cli(lab, 'hold', bins).returncode != 0
    assert not (lab / 'data/postgres-upgrade-hold').exists()
    assert (lab / 'data/postgres/global/pg_control').read_bytes() == b'synthetic control'


def test_directory_lock_excludes_hold_and_writer(tmp_path):
    lab, bins = make_lab(tmp_path)
    fd = os.open(lab / 'data', os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert cli(lab, 'hold', bins).returncode != 0
        assert cli(lab, 'serve', bins).returncode != 0
    finally:
        os.close(fd)
    assert not (lab / 'data/postgres-upgrade-hold').exists()
    assert not (lab / 'data/postgres-lab-writer-active').exists()


def test_failed_writer_exec_leaves_durable_blocking_marker(tmp_path):
    lab, bins = make_lab(tmp_path)
    assert cli(lab, 'serve', bins).returncode != 0  # no postgres executable
    assert (lab / 'data/postgres-lab-writer-active').is_dir()
    assert cli(lab, 'hold', bins).returncode != 0
    assert cli(lab, 'serve', bins).returncode != 0
    assert (lab / 'data/postgres/global/pg_control').read_bytes() == b'synthetic control'


def test_hold_is_persistent_and_refuses_new_writer(tmp_path):
    lab, bins = make_lab(tmp_path)
    assert cli(lab, 'hold', bins).returncode == 0
    assert cli(lab, 'hold', bins).returncode == 0
    assert cli(lab, 'serve', bins).returncode != 0
    assert (lab / 'data/postgres-upgrade-hold').is_dir()


def test_incomplete_hold_is_not_adopted_or_repaired(tmp_path):
    lab, bins = make_lab(tmp_path)
    marker = lab / 'data/postgres-upgrade-hold'
    marker.mkdir()
    assert cli(lab, 'hold', bins).returncode != 0
    assert list(marker.iterdir()) == []
    assert cli(lab, 'serve', bins).returncode != 0


def test_crash_while_creating_hold_leaves_startup_blocked(tmp_path):
    lab, bins = make_lab(tmp_path)
    script = '''
import os, pathlib, signal, sys
sys.path.insert(0, sys.argv[1])
import pg17_cutover_candidate as m
original = m.sync_dir
def crash_after_hold_directory(path):
    original(path)
    if pathlib.Path(path) == pathlib.Path(sys.argv[2]):
        os.kill(os.getpid(), signal.SIGKILL)
m.sync_dir = crash_after_hold_directory
m.create_hold(pathlib.Path(sys.argv[2]))
'''
    proc = subprocess.run([sys.executable, '-c', script, str(ROOT / 'tools'), str(lab / 'data')])
    assert proc.returncode == -signal.SIGKILL
    marker = lab / 'data/postgres-upgrade-hold'
    assert marker.is_dir() and not (marker / 'identity').exists()
    assert cli(lab, 'hold', bins).returncode != 0
    assert cli(lab, 'serve', bins).returncode != 0
    gate = ROOT / 'rootfs/usr/local/lib/postgres-layout.sh'
    for mode in ('init', 'run'):
        assert subprocess.run(['bash', str(gate), str(lab / 'data'), mode], capture_output=True).returncode != 0
