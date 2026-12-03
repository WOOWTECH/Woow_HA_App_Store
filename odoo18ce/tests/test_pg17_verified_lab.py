"""Artifact-verification boundaries; optional tests use a saved public bundle."""
import gzip
import importlib.util
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'tools/pg17_verified_lab.py'
spec = importlib.util.spec_from_file_location('verified_lab', SCRIPT)
lab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lab)


def test_existing_output_is_never_adopted_or_modified(tmp_path):
    out = tmp_path / 'existing'
    out.mkdir()
    (out / 'keep').write_text('untouched')
    result = subprocess.run([sys.executable, str(SCRIPT), '--suite', 'noble-pgdg', '--output', str(out)],
                            text=True, capture_output=True)
    assert result.returncode != 0
    assert (out / 'keep').read_text() == 'untouched'
    assert list(out.iterdir()) == [out / 'keep']


def test_index_requires_exact_pinned_package_and_hash():
    expected = [('p', '1', 'pkg/p.deb', 'a' * 64)]
    def index(digest):
        return gzip.compress(('Package: p\nVersion: 1\nArchitecture: amd64\n'
                              'Filename: pool/main/p/pkg/p.deb\nSHA256: ' + digest + '\n\n').encode())
    lab.verify_index(index('a' * 64), expected)
    with pytest.raises(lab.Refused):
        lab.verify_index(index('b' * 64), expected)


def test_signed_release_suite_and_freshness_are_checked():
    base = ('Suite: noble-pgdg\nCodename: noble-pgdg\nDate: Thu, 01 Jan 1970 00:00:00 UTC\n'
            'SHA256:\n ' + 'a' * 64 + ' 123 main/binary-amd64/Packages.gz\n')
    with pytest.raises(lab.Refused, match='stale'):
        lab.release_index_digest(base, 'noble-pgdg')
    assert lab.release_index_digest(base, 'noble-pgdg', offline=True)[:2] == ('a' * 64, 123)
    with pytest.raises(lab.Refused, match='suite'):
        lab.release_index_digest(base, 'bookworm-pgdg', offline=True)


def test_offline_input_never_calls_network(tmp_path, monkeypatch):
    (tmp_path / 'test').write_bytes(b'evidence')
    monkeypatch.setattr(lab, 'fetch', lambda *args: pytest.fail('offline mode accessed network'))
    assert lab.load_input(tmp_path, 'test', 'https://unused.invalid', 100) == b'evidence'


@pytest.mark.parametrize('target', ['pgdg.asc', 'InRelease', 'Packages.gz', 'postgresql-17_17.12-1.pgdg24.04+1_amd64.deb'])
def test_tampered_offline_bundle_never_extracts(tmp_path, target):
    source = os.environ.get('PGDG_PROOF_BUNDLE')
    if not source:
        pytest.skip('verified public artifact bundle not configured')
    original = Path(source)
    bundle = tmp_path / 'bundle'
    bundle.mkdir()
    names = ['pgdg.asc', 'InRelease', 'Packages.gz'] + [Path(item[2]).name for item in lab.SUITES['noble-pgdg']]
    for name in names:
        os.link(original / name, bundle / name)
    path = bundle / target
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 1
    path.unlink()  # Never modify the original hard link.
    path.write_bytes(data)
    output = tmp_path / 'out'
    result = subprocess.run([sys.executable, str(SCRIPT), '--suite', 'noble-pgdg', '--output', str(output),
                             '--offline-bundle', str(bundle)], capture_output=True, text=True, timeout=120)
    assert result.returncode != 0
    assert not (output / 'root').exists()
