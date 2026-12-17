"""Probe safety tests: no customer data or network is used."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import select
import sys
import time
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'tools/pg17_orm_probe.py'
spec = importlib.util.spec_from_file_location('orm_probe', SCRIPT)
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


def config(tmp_path):
    return {'databases': ['sensitive_synthetic_name'], 'socket_dir': str(tmp_path), 'port': 55432,
            'db_user': 'synthetic', 'db_password': 'synthetic_secret', 'addons_path': str(tmp_path),
            'data_dir': str(tmp_path), 'timeout_seconds': 2}


def test_host_with_network_interfaces_refuses_without_leaking_input(tmp_path):
    if set(line.split(':', 1)[0].strip() for line in Path('/proc/net/dev').read_text().splitlines()[2:] if ':' in line) == {'lo'}:
        pytest.skip('host is already network isolated')
    result = subprocess.run([sys.executable, str(SCRIPT)], input=json.dumps(config(tmp_path)),
                            capture_output=True, text=True, timeout=5)
    assert result.returncode != 0
    assert json.loads(result.stdout) == {'status': 'refused', 'reason': 'isolation'}
    assert 'sensitive_synthetic_name' not in result.stdout + result.stderr
    assert 'synthetic_secret' not in result.stdout + result.stderr


def test_non_unix_network_and_listeners_are_blocked_by_kernel_filter():
    script = '''
import importlib.util, socket, sys
spec = importlib.util.spec_from_file_location('probe', sys.argv[1])
p = importlib.util.module_from_spec(spec); spec.loader.exec_module(p)
p.restrict_sockets()
try: socket.socket(socket.AF_INET, socket.SOCK_STREAM)
except PermissionError: pass
else: raise SystemExit(2)
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
try: s.bind('\\0synthetic-test')
except PermissionError: pass
else: raise SystemExit(3)
'''
    result = subprocess.run([sys.executable, '-c', script, str(SCRIPT)], capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr.decode()


def test_invalid_inputs_are_only_reported_as_categories(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(probe, 'require_isolation', lambda: None)
    invalid = config(tmp_path)
    invalid['databases'] = ['sensitive_synthetic_name', 'sensitive_synthetic_name']
    monkeypatch.setattr(sys, 'stdin', open_input(json.dumps(invalid)))
    assert probe.main() == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {'status': 'refused', 'reason': 'input'}
    assert 'sensitive_synthetic_name' not in captured.out + captured.err


@pytest.mark.parametrize('name', ['postgresql://other/secret', 'host=/tmp dbname=secret', 'bad\nname'])
def test_database_uri_and_connection_strings_are_rejected(tmp_path, name):
    value = config(tmp_path)
    value['databases'] = [name]
    with pytest.raises(probe.Refused):
        probe.validate(value)


def open_input(value):
    import io
    return io.TextIOWrapper(io.BytesIO(value.encode()))


def test_aggregate_exposes_only_counts_not_per_database(tmp_path, monkeypatch, capsys):
    value = config(tmp_path)
    value['databases'].append('another_private_name')
    monkeypatch.setattr(probe, 'require_isolation', lambda: None)
    monkeypatch.setattr(probe, 'run_one', lambda cfg, name: 'ok' if name == value['databases'][0] else 'registry')
    monkeypatch.setattr(sys, 'stdin', open_input(json.dumps(value)))
    assert probe.main() == 1
    output = capsys.readouterr().out
    result = json.loads(output)
    assert result['databases_checked'] == 2 and result['categories']['ok'] == 1 and result['categories']['registry'] == 1
    assert all(secret not in output for secret in ('sensitive_synthetic_name', 'another_private_name', 'synthetic_secret'))


def test_total_budget_marks_unstarted_databases_timed_out(tmp_path, monkeypatch, capsys):
    value = config(tmp_path)
    value['databases'].append('another_private_name')
    ticks = iter([0, 0, 5])
    monkeypatch.setattr(probe.time, 'monotonic', lambda: next(ticks))
    monkeypatch.setattr(probe, 'require_isolation', lambda: None)
    monkeypatch.setattr(probe, 'run_one', lambda cfg, name: 'ok')
    monkeypatch.setattr(probe, 'read_input', lambda: json.dumps(value).encode())
    assert probe.main() == 1
    result = json.loads(capsys.readouterr().out)
    assert result['databases_checked'] == 1 and result['databases_requested'] == 2
    assert result['categories']['ok'] == 1 and result['categories']['timeout'] == 1


def test_timeout_kills_worker_process_group_and_discards_logs(tmp_path, monkeypatch, capsys):
    worker = tmp_path / 'fake_worker.py'
    marker = tmp_path / 'child-survived'
    worker.write_text('import os,time\nprint("sensitive_synthetic_name", flush=True)\n'
                      'if os.fork() == 0:\n'
                      f' time.sleep(2); open({str(marker)!r}, "w").write("bad"); os._exit(0)\n'
                      'time.sleep(20)\n')
    value = config(tmp_path)
    value['timeout_seconds'] = 1
    monkeypatch.setattr(probe, '__file__', str(worker))
    assert probe.run_one(value, value['databases'][0]) == 'timeout'
    time.sleep(1.2)
    assert not marker.exists()
    output = capsys.readouterr()
    assert 'sensitive_synthetic_name' not in output.out + output.err


def _worker_exited(stat):
    # Linux can reap the worker before open (ENOENT) or during read (ESRCH).
    try:
        state = stat.read_text().split()[2]
    except (FileNotFoundError, ProcessLookupError):
        return True
    return state == 'Z'


@pytest.mark.parametrize('error', [FileNotFoundError, ProcessLookupError])
def test_worker_disappears_during_stat_read(error):
    stat = Mock(spec=Path)
    stat.read_text.side_effect = error
    assert _worker_exited(stat)


def test_worker_state_does_not_hide_live_workers_or_unexpected_errors():
    stat = Mock(spec=Path)
    stat.read_text.return_value = '123 (python) S 1'
    assert not _worker_exited(stat)
    stat.read_text.return_value = '123 (python) Z 1'
    assert _worker_exited(stat)
    stat.read_text.side_effect = PermissionError
    with pytest.raises(PermissionError):
        _worker_exited(stat)


def test_worker_dies_when_launcher_is_killed(tmp_path):
    launcher = '''
import json, os, subprocess, sys, time
payload = sys.stdin.read().encode()
r, w = os.pipe()
trampoline = """
import importlib.util, os, sys
s=importlib.util.spec_from_file_location('probe',sys.argv[1]); m=importlib.util.module_from_spec(s); s.loader.exec_module(m)
m.require_isolation=lambda: None
m.probe_orm=lambda c,d: 'ok'
sys.argv=[sys.argv[1],'--worker',sys.argv[2],str(os.getppid())]
m.worker()
"""
child=subprocess.Popen([sys.executable,'-c',trampoline,sys.argv[1],str(w)], stdin=subprocess.PIPE,
 stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,pass_fds=(w,),start_new_session=True)
os.close(w); child.stdin.write(payload); child.stdin.close()
if os.read(r,32) != b'ok': raise SystemExit(2)
print(child.pid,flush=True)
time.sleep(30)
'''
    value = config(tmp_path)
    value['databases'] = ['synthetic']
    payload = json.dumps({'config': value, 'db': 'synthetic'})
    process = subprocess.Popen([sys.executable, '-c', launcher, str(SCRIPT)], stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        process.stdin.write(payload)
        process.stdin.close()
        assert select.select([process.stdout], [], [], 10)[0], 'synthetic launcher timed out'
        pid = int(process.stdout.readline().strip())
        process.kill()
        process.wait(timeout=5)
        for _ in range(50):
            stat = Path(f'/proc/{pid}/stat')
            if _worker_exited(stat):
                break
            time.sleep(.1)
        else:
            pytest.fail('synthetic worker survived its launcher')
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)


def test_orm_gate_refuses_without_opening_db_or_importing_odoo(monkeypatch):
    import builtins
    original_import = builtins.__import__
    def guarded_import(name, *args, **kwargs):
        if name in ('odoo', 'psycopg2'):
            raise AssertionError('disabled gate attempted runtime import')
        return original_import(name, *args, **kwargs)
    monkeypatch.setattr(builtins, '__import__', guarded_import)
    assert probe.probe_orm({}, 'synthetic') == 'safety'


def test_filtered_worker_returns_safety_without_database_or_odoo(tmp_path, monkeypatch):
    import test_pg17_orm_real as integration
    monkeypatch.setattr(integration, 'ODOOPY', sys.executable)
    value = config(tmp_path)
    # There is no PostgreSQL socket or Odoo runtime in this directory.
    assert integration.actual_worker(value, value['databases'][0]) == 'safety'
