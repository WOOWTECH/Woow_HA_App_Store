"""Opt-in tests: real synthetic PG clusters, private sockets, no Supervisor."""
import os
import io
import json
from pathlib import Path
import signal
import subprocess
import sys
import tarfile
import tempfile
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
QUIESCE = ROOT / 'tools/pg17_lab_quiesce.py'
CUTOVER = ROOT / 'tools/pg17_cutover_candidate.py'
GATE = ROOT / 'rootfs/usr/local/lib/postgres-layout.sh'
PG16 = os.environ.get('SYNTHETIC_PG16_BIN')
PG17 = os.environ.get('SYNTHETIC_PG17_BIN')
PG17_SHARE = os.environ.get('SYNTHETIC_PG17_SHARE')
pytestmark = pytest.mark.skipif(not all((PG16, PG17, PG17_SHARE)), reason='synthetic PG16/17 binaries not configured')


def command(*args, check=True, timeout=60):
    result = subprocess.run([str(x) for x in args], capture_output=True, text=True, timeout=timeout)
    if check and result.returncode:
        raise AssertionError(f'{args[0]} failed ({result.returncode}): {result.stderr}')
    return result


def lab_cli(lab, action, check=True):
    return command(sys.executable, QUIESCE, action, '--synthetic-only', '--lab-dir', lab,
                   '--pg16-bin', PG16, check=check)


def cutover_cli(lab, action, check=True):
    args = [sys.executable, CUTOVER, action, '--data-dir', lab / 'data', '--pg16-bin', PG16,
            '--pg17-bin', PG17, '--confirm-backup', '--confirm-data', '--confirm-isolation']
    return command(*args, check=check)


def ready(bin_dir, socket):
    return command(Path(bin_dir) / 'pg_isready', '-h', socket, '-p', '55432', '-q', check=False).returncode == 0


def wait_ready(process, lab):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if ready(PG16, lab / 'socket'):
            return
        if process.poll() is not None:
            break
        time.sleep(.1)
    pytest.fail('synthetic PG16 did not start: ' + (lab / 'postgres-lab.log').read_text())


@pytest.fixture
def lab():
    with tempfile.TemporaryDirectory(prefix='pg17-lab-') as directory:
        lab = Path(directory) / 'lab'
        lab_cli(lab, 'init')
        command(Path(PG16) / 'initdb', '-D', lab / 'data/postgres', '-U', 'postgres',
                '--auth=trust', '--locale=C', '--encoding=UTF8')
        yield lab
        # Only this newly-created synthetic cluster is targeted during cleanup.
        pg = lab / 'data/postgres'
        if (pg / 'postmaster.pid').exists():
            command(Path(PG16) / 'pg_ctl', '-D', pg, 'stop', '-m', 'immediate', '-w', check=False)


def start_writer(lab):
    process = subprocess.Popen([sys.executable, str(QUIESCE), 'serve', '--synthetic-only',
                                '--lab-dir', str(lab), '--pg16-bin', PG16],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    wait_ready(process, lab)
    return process


def psql(lab, sql):
    return command(Path(PG16) / 'psql', '-X', '-w', '-h', lab / 'socket', '-p', '55432',
                   '-U', 'postgres', '-d', 'postgres', '-v', 'ON_ERROR_STOP=1', '-Atc', sql).stdout.strip()


def verify_synthetic_backup(lab):
    data = lab / 'data'
    attachment = data / 'odoo/filestore/example/attachment'
    attachment.parent.mkdir(parents=True)
    attachment.write_bytes(b'synthetic attachment')
    share = lab / 'share/odoo_addons'
    share.mkdir(parents=True)
    (share / 'module.py').write_text('# synthetic addon\n')
    app_tar, share_tar, outer_tar = (lab / name for name in ('app.tar.gz', 'share.tar.gz', 'backup.tar'))
    with tarfile.open(app_tar, 'w:gz') as archive:
        archive.add(data, arcname='data', filter=lambda member: None
                    if member.name == 'data/postgres-upgrade-hold' else member)
    with tarfile.open(share_tar, 'w:gz') as archive:
        archive.add(share, arcname='odoo_addons')
    metadata = json.dumps({'slug': 'synthetic', 'protected': False,
                           'addons': [{'slug': 'lab_odoo'}], 'folders': ['share']}).encode()
    with tarfile.open(outer_tar, 'w') as archive:
        archive.add(app_tar, arcname='./lab_odoo.tar.gz')
        archive.add(share_tar, arcname='./share.tar.gz')
        info = tarfile.TarInfo('./backup.json')
        info.size = len(metadata)
        archive.addfile(info, io.BytesIO(metadata))
    result = command(sys.executable, ROOT / 'tools/pg17_backup_preflight.py',
                     '--archive', outer_tar, '--data-dir', data, '--share-dir', share,
                     '--addon-slug', 'lab_odoo', '--backup-slug', 'synthetic',
                     '--confirm-lab-writers-stopped')
    assert 'restore and migration remain unverified' in result.stdout


def prepare_migrated_target(lab, *, verify_backup=False):
    writer = start_writer(lab)
    try:
        psql(lab, 'CREATE TABLE synthetic (n integer PRIMARY KEY, body text); INSERT INTO synthetic VALUES (17, \'synthetic\')')
        # A concurrent hold attempt cannot pass the writer's directory lock.
        assert lab_cli(lab, 'hold', check=False).returncode != 0
        assert lab_cli(lab, 'serve', check=False).returncode != 0
        command(Path(PG16) / 'pg_dumpall', '-w', '-h', lab / 'socket', '-p', '55432',
                '-U', 'postgres', '-f', lab / 'synthetic.sql')
    finally:
        writer.send_signal(signal.SIGTERM)
        out, err = writer.communicate(timeout=30)
    assert writer.returncode == 0, out + err
    assert not (lab / 'data/postgres-lab-writer-active').exists()
    lab_cli(lab, 'hold')
    assert lab_cli(lab, 'serve', check=False).returncode != 0
    assert command('bash', GATE, lab / 'data', 'init', check=False).returncode != 0
    if verify_backup:
        verify_synthetic_backup(lab)
    target = lab / 'data/postgres17-staging'
    command(Path(PG17) / 'initdb', '-L', PG17_SHARE, '-D', target, '-U', 'ha_migration_lab',
            '--auth=trust', '--locale=C', '--encoding=UTF8')
    # This PG17 process is a test-owned staging server, not an add-on service.
    command(Path(PG17) / 'pg_ctl', '-D', target, '-l', lab / 'pg17.log', '-w', 'start',
            '-o', f'-c listen_addresses= -c unix_socket_directories={lab / "socket"} -c port=55432')
    try:
        command(Path(PG16) / 'psql', '-X', '-w', '-h', lab / 'socket', '-p', '55432',
                '-U', 'ha_migration_lab', '-d', 'postgres', '-v', 'ON_ERROR_STOP=1', '-f', lab / 'synthetic.sql')
        assert psql(lab, 'SELECT n, body FROM synthetic') == '17|synthetic'
    finally:
        command(Path(PG17) / 'pg_ctl', '-D', target, '-w', 'stop', '-m', 'fast')


def test_real_pg_successful_switch_rollback_and_finish_remain_blocked(lab):
    prepare_migrated_target(lab, verify_backup=True)
    cutover_cli(lab, 'begin')
    assert (lab / 'data/postgres/PG_VERSION').read_text() == '17\n'
    assert (lab / 'data/postgres16-preserved/PG_VERSION').read_text() == '16\n'
    cutover_cli(lab, 'rollback')
    assert (lab / 'data/postgres/PG_VERSION').read_text() == '16\n'
    cutover_cli(lab, 'begin')
    cutover_cli(lab, 'finish')
    assert (lab / 'data/postgres-upgrade-hold').is_dir()
    assert not (lab / 'data/postgres-migration').exists()
    assert command('bash', GATE, lab / 'data', 'run', check=False).returncode != 0
    assert (lab / 'data/odoo/filestore/example/attachment').read_bytes() == b'synthetic attachment'


@pytest.mark.parametrize('after', [1, 2])
def test_real_pg_killed_cutover_can_rollback_without_releasing_hold(lab, after):
    prepare_migrated_target(lab)
    script = '''
import os, signal, sys
sys.path.insert(0, sys.argv[1])
import pg17_cutover_candidate as c
from argparse import Namespace
real, count = c.no_replace_rename, 0
def kill(source, target):
    global count
    real(source, target)
    count += 1
    if count == int(sys.argv[5]): os.kill(os.getpid(), signal.SIGKILL)
c.no_replace_rename = kill
c.run(Namespace(action='begin', data_dir=sys.argv[2], pg16_bin=sys.argv[3], pg17_bin=sys.argv[4],
    confirm_backup=True, confirm_data=True, confirm_isolation=True))
'''
    result = command(sys.executable, '-c', script, ROOT / 'tools', lab / 'data', PG16, PG17, after, check=False)
    assert result.returncode == -signal.SIGKILL
    assert (lab / 'data/postgres-migration/state.json').is_file()
    assert command('bash', GATE, lab / 'data', 'run', check=False).returncode != 0
    cutover_cli(lab, 'rollback')
    assert (lab / 'data/postgres/PG_VERSION').read_text() == '16\n'
    assert (lab / 'data/postgres17-staging/PG_VERSION').read_text() == '17\n'
    assert (lab / 'data/postgres-upgrade-hold').is_dir()
    # Deliberately bypass the add-on gate only inside this disposable lab to
    # prove the preserved PG16 can read its original synthetic row.
    source = lab / 'data/postgres'
    command(Path(PG16) / 'pg_ctl', '-D', source, '-l', lab / 'verify16.log', '-w', 'start',
            '-o', f'-c listen_addresses= -c unix_socket_directories={lab / "socket"} -c port=55432')
    try:
        assert psql(lab, 'SELECT n, body FROM synthetic') == '17|synthetic'
    finally:
        command(Path(PG16) / 'pg_ctl', '-D', source, '-w', 'stop', '-m', 'fast')


def test_real_pg_killed_supervisor_leaves_writer_marker_and_cannot_hold(lab):
    writer = start_writer(lab)
    psql(lab, "CREATE TABLE synthetic (n int); INSERT INTO synthetic VALUES (42)")
    writer.kill()
    writer.communicate(timeout=10)
    assert (lab / 'data/postgres-lab-writer-active').is_dir()
    assert lab_cli(lab, 'hold', check=False).returncode != 0
    # Stop only the synthetic server; a stale marker is not automatically cleared.
    command(Path(PG16) / 'pg_ctl', '-D', lab / 'data/postgres', 'stop', '-m', 'fast', '-w')
    assert lab_cli(lab, 'hold', check=False).returncode != 0
    assert lab_cli(lab, 'serve', check=False).returncode != 0
    assert (lab / 'data/postgres-lab-writer-active').is_dir()


def test_real_pg_immediate_shutdown_leaves_unresolved_writer_marker(lab):
    writer = start_writer(lab)
    psql(lab, 'CREATE TABLE synthetic (n int); INSERT INTO synthetic VALUES (77)')
    command(Path(PG16) / 'pg_ctl', '-D', lab / 'data/postgres', 'stop', '-m', 'immediate', '-w')
    out, err = writer.communicate(timeout=30)
    assert writer.returncode != 0, out + err
    assert (lab / 'data/postgres-lab-writer-active').is_dir()
    assert lab_cli(lab, 'hold', check=False).returncode != 0
    assert lab_cli(lab, 'serve', check=False).returncode != 0
    assert (lab / 'data/postgres-lab-writer-active').is_dir()
