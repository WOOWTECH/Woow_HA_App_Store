#!/usr/bin/env python3
"""Compare the active Python environment with the captured sandbox versions."""
import importlib.metadata as metadata
import pathlib
import re
import sys

lock = pathlib.Path(__file__).resolve().parent.parent / 'locks/python-all-sandbox.txt'
normalize = lambda name: re.sub(r'[-_.]+', '-', name).lower()
expected = {}
for line in lock.read_text(encoding='utf-8').splitlines():
    name, version = line.rsplit('==', 1)
    key = normalize(name)
    if key in expected:
        raise SystemExit(f'duplicate sandbox distribution: {key}')
    expected[key] = version
# HA's older CPU needs the additional Polars compatibility runtime. The
# sandbox's runtime-32 remains installed because polars declares it required.
expected['polars-runtime-compat'] = expected['polars']
actual = {}
for dist in metadata.distributions():
    key = normalize(dist.metadata['Name'])
    if key in actual:
        raise SystemExit(f'duplicate installed distribution: {key}')
    actual[key] = dist.version
for key in sorted(expected.keys() | actual.keys()):
    if expected.get(key) != actual.get(key):
        print(f'{key}: sandbox={expected.get(key)} actual={actual.get(key)}', file=sys.stderr)
if expected != actual:
    raise SystemExit(1)
print(f'{len(actual)} Python distribution versions match sandbox')
