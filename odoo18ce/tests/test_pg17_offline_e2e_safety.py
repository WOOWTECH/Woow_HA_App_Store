"""Lightweight host-side checks; never starts PostgreSQL."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

SCRIPT = Path(__file__).with_name('pg17_offline_e2e.py')
spec = importlib.util.spec_from_file_location('offline_e2e_safety', SCRIPT)
e2e = importlib.util.module_from_spec(spec)
spec.loader.exec_module(e2e)


def test_host_or_container_with_network_is_refused():
    with patch.object(e2e.os, 'geteuid', return_value=1000), \
         patch.object(Path, 'exists', return_value=False):
        with pytest.raises(e2e.Refused, match='container marker'):
            e2e.preflight()
    with patch.object(e2e.os, 'geteuid', return_value=1000), \
         patch.object(Path, 'exists', return_value=True), \
         patch.object(e2e.os, 'listdir', return_value=['lo', 'eth0']):
        with pytest.raises(e2e.Refused, match='loopback only'):
            e2e.preflight()


def test_root_refused_before_other_checks():
    with patch.object(e2e.os, 'geteuid', return_value=0):
        with pytest.raises(e2e.Refused, match='unprivileged'):
            e2e.preflight()


def test_tmp_must_be_private_exec_tmpfs():
    with patch.object(e2e.os, 'geteuid', return_value=1000), \
         patch.object(Path, 'exists', return_value=True), \
         patch.object(Path, 'is_dir', return_value=True), \
         patch.object(e2e.os, 'access', return_value=True), \
         patch.object(e2e.os, 'listdir', return_value=['lo']), \
         patch.object(Path, 'read_text', return_value='1 0 0:1 / /tmp rw - ext4 /dev/disk rw'):
        with pytest.raises(e2e.Refused, match='tmpfs'):
            e2e.preflight()
    with patch.object(e2e.os, 'geteuid', return_value=1000), \
         patch.object(Path, 'exists', return_value=True), \
         patch.object(Path, 'is_dir', return_value=True), \
         patch.object(e2e.os, 'access', return_value=True), \
         patch.object(e2e.os, 'listdir', return_value=['lo']), \
         patch.object(Path, 'read_text', return_value='1 0 0:1 / /tmp rw - tmpfs tmpfs rw'), \
         patch.object(e2e.os, 'statvfs', return_value=SimpleNamespace(f_flag=e2e.os.ST_NOEXEC)):
        with pytest.raises(e2e.Refused, match='executable tmpfs'):
            e2e.preflight()


def test_server_stop_only_signals_owned_child():
    child = SimpleNamespace(returncode=0)
    child.poll = lambda: None
    observed = []
    child.send_signal = lambda sig: observed.append(sig)
    child.wait = lambda timeout: 0
    server = e2e.Server(Path('/fake'), Path('/fresh'), Path('/sock'), 1111, Path('/log'), {})
    server.child = child
    server.stop()
    assert observed == [e2e.signal.SIGINT]
    assert server.child is None


def test_reject_nonzero_unless_exact_expected(tmp_path):
    script = tmp_path / 'fake'
    script.write_text('#!/bin/sh\nexit 71\n')
    script.chmod(0o700)
    assert e2e.invoke([script], env={}, expected=71) == ('', '')
    with pytest.raises(e2e.Refused, match='exit 71'):
        e2e.invoke([script], env={}, expected=0)


def test_timed_out_command_group_is_terminated(tmp_path):
    script = tmp_path / 'fake-long-running'
    script.write_text('#!/bin/sh\nsleep 20 &\nwait\n')
    script.chmod(0o700)
    with pytest.raises(e2e.Refused, match='timed out; test command group stopped'):
        e2e.invoke([script], env={'PATH': '/usr/bin:/bin'}, timeout=.1)


def test_missing_binaries_refuse_without_starting_server(tmp_path):
    with patch.object(e2e, 'invoke') as call:
        with pytest.raises(e2e.Refused, match='missing executable'):
            e2e.check_bins(tmp_path, 16, {})
        call.assert_not_called()


def test_odoo_mode_requires_both_paths_before_postgres(monkeypatch):
    import sys
    monkeypatch.setattr(e2e, 'preflight', lambda: None)
    def no_start(*_args, **_kwargs):
        raise AssertionError('PG preflight must not be reached')
    monkeypatch.setattr(e2e, 'check_bins', no_start)
    monkeypatch.setattr(sys, 'argv', ['e2e', '--pg16-bin', '/none', '--pg17-bin', '/none',
                                      '--synthetic-only', '--with-odoo', '--odoo-root', '/none'])
    with pytest.raises(e2e.Refused, match='requires both'):
        e2e.main()


def test_cold_restore_requires_odoo_before_postgres(monkeypatch):
    import sys
    monkeypatch.setattr(e2e, 'preflight', lambda: None)
    def no_start(*_args, **_kwargs):
        raise AssertionError('PG preflight must not be reached')
    monkeypatch.setattr(e2e, 'check_bins', no_start)
    monkeypatch.setattr(sys, 'argv', ['e2e', '--pg16-bin', '/none', '--pg17-bin', '/none',
                                    '--synthetic-only', '--cold-restore'])
    with pytest.raises(e2e.Refused, match='requires --with-odoo'):
        e2e.main()
