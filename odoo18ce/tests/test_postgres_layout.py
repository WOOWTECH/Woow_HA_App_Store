"""Exercise the actual read-only startup gate against interrupted layouts."""
import os
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / 'rootfs/usr/local/lib/postgres-layout.sh'


def run(data, mode='init'):
    return subprocess.run(['bash', str(GATE), str(data), mode], text=True, capture_output=True)


def cluster(data, version='17'):
    pg = data / 'postgres'
    (pg / 'global').mkdir(parents=True)
    (pg / 'base').mkdir()
    (pg / 'pg_wal').mkdir()
    (pg / 'global/pg_control').write_bytes(b'control')
    (pg / 'PG_VERSION').write_text(version + '\n')
    return pg


def snapshot(data):
    return sorted((str(p.relative_to(data)), 'link:' + os.readlink(p) if p.is_symlink()
                   else p.read_bytes() if p.is_file() else 'dir') for p in data.rglob('*'))


def test_fresh_cluster_only_in_init_mode(tmp_path):
    assert run(tmp_path).stdout == 'new\n'
    assert run(tmp_path, 'run').returncode != 0
    assert not list(tmp_path.iterdir())


def test_pg17_restored_cluster_can_start_without_modification(tmp_path):
    cluster(tmp_path)
    before = snapshot(tmp_path)
    for mode in ('init', 'run'):
        result = run(tmp_path, mode)
        assert (result.returncode, result.stdout) == (0, 'existing\n')
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize('version', ['15', '18', '17.0', '', 'unexpected'])
def test_old_and_unknown_versions_preserved(tmp_path, version):
    cluster(tmp_path, version)
    before = snapshot(tmp_path)
    assert run(tmp_path).returncode != 0
    assert run(tmp_path, 'run').returncode != 0
    assert snapshot(tmp_path) == before


def test_pg16_is_dispatched_only_to_init_migration_without_mutation(tmp_path):
    cluster(tmp_path, '16')
    before = snapshot(tmp_path)
    assert run(tmp_path).stdout == 'pg16\n'
    assert run(tmp_path, 'run').returncode != 0
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize('migration_exit', [0, 73])
def test_pg16_init_never_continues_until_migration_produces_pg17(tmp_path, migration_exit):
    data = tmp_path / 'data'
    data.mkdir()
    cluster(data, '16')
    before = snapshot(data)
    called = tmp_path / 'migration-called'
    side_effect = tmp_path / 'normal-init-called'
    fakebin = tmp_path / 'bin'
    fakebin.mkdir()
    python = fakebin / 'python3'
    python.write_text('#!/bin/bash\n'
                      f'printf "%s\\n" "$@" > "{called}"\n'
                      f'exit {migration_exit}\n')
    python.chmod(0o755)
    envfile = tmp_path / 'bash_env'
    envfile.write_text(f'bashio::config() {{ touch "{side_effect}"; }}\n')
    source = (ROOT / 'rootfs/etc/cont-init.d/00-postgres-init.sh').read_text()
    source = source.replace('/data', str(data))
    source = source.replace('/usr/local/lib/postgres-layout.sh', str(GATE))
    script = tmp_path / 'init'
    script.write_text(source)
    env = {**os.environ, 'BASH_ENV':str(envfile),
           'PATH':str(fakebin)+os.pathsep+os.environ['PATH']}
    result = subprocess.run(['bash',str(script)],env=env,capture_output=True,text=True)
    assert result.returncode == (migration_exit or 1)
    assert called.read_text().splitlines() == ['/usr/local/lib/postgres-migrate.py', '--data-root', str(data)]
    assert not side_effect.exists()
    assert snapshot(data) == before


@pytest.mark.parametrize('missing', ['PG_VERSION', 'global/pg_control', 'base', 'pg_wal'])
def test_incomplete_cluster_is_not_initialized(tmp_path, missing):
    pg = cluster(tmp_path)
    path = pg / missing
    path.rmdir() if path.is_dir() else path.unlink()
    before = snapshot(tmp_path)
    assert run(tmp_path).returncode != 0
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize('name', ['postgres-migration', 'postgres17-staging', 'postgres-upgrade-hold', 'postgres-lab-writer-active'])
@pytest.mark.parametrize('existing', [False, True])
def test_interrupted_migration_blocks_both_init_and_start(tmp_path, name, existing):
    if existing:
        cluster(tmp_path)
    (tmp_path / name).mkdir()
    before = snapshot(tmp_path)
    assert run(tmp_path).returncode != 0
    assert run(tmp_path, 'run').returncode != 0
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize('name', ['postgres16-preserved', 'postgres16-backup'])
def test_missing_active_directory_with_preserved_data_is_not_new(tmp_path, name):
    (tmp_path / name).mkdir()
    assert run(tmp_path).returncode != 0
    assert not (tmp_path / 'postgres').exists()


@pytest.mark.parametrize('name', ['postgres', 'postgres17-staging', 'postgres16-preserved', 'postgres-upgrade-hold'])
def test_dangling_links_do_not_bypass_guard(tmp_path, name):
    (tmp_path / name).symlink_to(tmp_path / 'missing')
    assert run(tmp_path).returncode != 0


def test_rewrite_catchup_stops_if_hold_appears_between_rounds(tmp_path):
    data = tmp_path / 'data'
    data.mkdir()
    cluster(data)
    marker = tmp_path / 'catchup-ran'
    round_script = tmp_path / 'round'
    round_script.write_text(f'#!/bin/bash\nmkdir "{data}/postgres-upgrade-hold"\n')
    round_script.chmod(0o755)
    catchup = tmp_path / 'catchup'
    catchup.write_text(f'#!/bin/bash\ntouch "{marker}"\n')
    catchup.chmod(0o755)
    envfile = tmp_path / 'env'
    envfile.write_text('bashio::log.info() { :; }\npg_isready() { return 0; }\n')
    service = (ROOT / 'rootfs/etc/services.d/rewrite-scan/run').read_text()
    service = service.replace('/usr/local/lib/postgres-layout.sh', str(GATE)).replace('/data run', f'{data} run')
    script = tmp_path / 'service'
    script.write_text(service)
    env = {**os.environ, 'BASH_ENV': str(envfile), 'WOOW_REWRITE_ROUND': str(round_script),
           'WOOW_CANONICAL_CATCHUP': str(catchup)}
    result = subprocess.run(['bash', str(script)], env=env, capture_output=True, text=True, timeout=10)
    assert result.returncode != 0 and 'PostgreSQL startup blocked:' in result.stderr
    assert not marker.exists()


def test_external_wal_or_linked_pg_version_is_rejected(tmp_path):
    pg = cluster(tmp_path)
    (pg / 'pg_wal').rmdir()
    (pg / 'pg_wal').symlink_to(tmp_path, target_is_directory=True)
    assert run(tmp_path).returncode != 0
    (pg / 'pg_wal').unlink()
    (pg / 'pg_wal').mkdir()
    (pg / 'PG_VERSION').unlink()
    (tmp_path / 'version').write_text('17\n')
    (pg / 'PG_VERSION').symlink_to(tmp_path / 'version')
    assert run(tmp_path).returncode != 0


@pytest.mark.parametrize('service', [
    'etc/cont-init.d/00-postgres-init.sh',
    'etc/cont-init.d/10-odoo-config.sh',
    'etc/services.d/postgres/run',
    'etc/services.d/odoo/run',
    'etc/services.d/rewrite-scan/run',
])
@pytest.mark.parametrize('interruption', ['partial-init', 'pg16', 'staging', 'journal', 'init-marker', 'hold', 'writer-marker'])
def test_interrupted_init_blocks_actual_start_scripts_before_side_effects(tmp_path, service, interruption):
    if service == 'etc/cont-init.d/00-postgres-init.sh' and interruption == 'pg16':
        pytest.skip('PG16 init dispatch is exercised separately; all run stages still refuse it')
    data = tmp_path / 'data'
    data.mkdir()
    if interruption == 'partial-init':
        (data / 'postgres').mkdir()
        (data / 'postgres/important').write_text('do not overwrite')
    else:
        cluster(data, '16' if interruption == 'pg16' else '17')
        if interruption in ('staging', 'journal', 'init-marker', 'hold', 'writer-marker'):
            name = {'staging': 'postgres17-staging', 'journal': 'postgres-migration',
                    'init-marker': 'postgres-init-in-progress', 'hold': 'postgres-upgrade-hold',
                    'writer-marker': 'postgres-lab-writer-active'}[interruption]
            (data / name).mkdir()
    before = snapshot(data)
    marker = tmp_path / 'executed'
    fakebin = tmp_path / 'bin'
    fakebin.mkdir()
    for command in ('s6-setuidgid', 'pg_isready'):
        stub = fakebin / command
        stub.write_text(f'#!/bin/bash\necho {command} >> "{marker}"\nexit 0\n')
        stub.chmod(0o755)
    envfile = tmp_path / 'bash_env'
    envfile.write_text(f'bashio::config() {{ echo config >> "{marker}"; }}\n'
                       f'bashio::log.info() {{ echo log >> "{marker}"; }}\n')
    source = (ROOT / 'rootfs' / service).read_text()
    source = source.replace('/data', str(data))
    source = source.replace('/usr/local/lib/postgres-layout.sh', str(GATE))
    script = tmp_path / 'script'
    script.write_text(source)
    env = {**os.environ, 'BASH_ENV': str(envfile), 'PATH': str(fakebin) + os.pathsep + os.environ['PATH']}
    result = subprocess.run(['bash', str(script)], env=env, text=True, capture_output=True)
    assert result.returncode != 0, result.stdout + result.stderr
    assert 'PostgreSQL startup blocked:' in result.stderr
    assert not marker.exists(), marker.read_text() if marker.exists() else ''
    assert snapshot(data) == before


@pytest.mark.parametrize('writes_control', [False, True])
def test_failed_initdb_leaves_directory_that_blocks_restart_and_services(tmp_path, writes_control):
    data = tmp_path / 'data'
    data.mkdir()
    fakebin = tmp_path / 'bin'
    fakebin.mkdir()
    pg_bin = tmp_path / 'pgbin'
    pg_bin.mkdir()
    for name, body in {
        'chown': 'exit 0',
        's6-setuidgid': 'shift; exec "$@"',
    }.items():
        tool = fakebin / name
        tool.write_text('#!/bin/bash\n' + body + '\n')
        tool.chmod(0o755)
    initdb = pg_bin / 'initdb'
    initdb.write_text('#!/bin/bash\n' + (
        f'mkdir -p "{data}/postgres/global" "{data}/postgres/base" "{data}/postgres/pg_wal"\n'
        f'echo 17 > "{data}/postgres/PG_VERSION"\n'
        f'touch "{data}/postgres/global/pg_control"\n' if writes_control else '') + 'exit 97\n')
    initdb.chmod(0o755)
    envfile = tmp_path / 'bash_env'
    envfile.write_text('bashio::config() { echo synthetic; }\nbashio::log.info() { :; }\n')
    env = {**os.environ, 'BASH_ENV': str(envfile), 'PATH': str(fakebin) + os.pathsep + os.environ['PATH']}
    source = (ROOT / 'rootfs/etc/cont-init.d/00-postgres-init.sh').read_text()
    source = source.replace('/data', str(data))
    source = source.replace('/usr/local/lib/postgres-layout.sh', str(GATE))
    source = source.replace('/usr/lib/postgresql/17/bin', str(pg_bin))
    script = tmp_path / 'init'
    script.write_text(source)
    first = subprocess.run(['bash', str(script)], env=env, text=True, capture_output=True)
    assert first.returncode == 97, first.stdout + first.stderr
    assert (data / 'postgres').is_dir()
    assert (data / 'postgres-init-in-progress').is_dir()
    assert (data / 'postgres/PG_VERSION').exists() == writes_control
    (data / 'postgres/important').write_text('preserved')
    before = snapshot(data)
    second = subprocess.run(['bash', str(script)], env=env, text=True, capture_output=True)
    assert second.returncode != 0 and 'PostgreSQL startup blocked:' in second.stderr
    for service in ('etc/services.d/postgres/run', 'etc/services.d/odoo/run'):
        text = (ROOT / 'rootfs' / service).read_text()
        text = text.replace('/usr/local/lib/postgres-layout.sh', str(GATE)).replace('/data run', f'{data} run')
        script.write_text(text)
        result = subprocess.run(['bash', str(script)], env=env, text=True, capture_output=True)
        assert result.returncode != 0 and 'PostgreSQL startup blocked:' in result.stderr
    assert snapshot(data) == before
