#!/usr/bin/env python3
"""Lock the wheels matching the recorded pip-installed sandbox distributions."""
from pathlib import Path
import hashlib
from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging.version import Version

root = Path(__file__).resolve().parent.parent
wheels = list((root / 'vendor/wheels').glob('*.whl'))
lines = []
specs = (root / 'locks/sandbox-pip-installed.txt').read_text().splitlines()
specs += (root / 'locks/ha-python-extra.txt').read_text().splitlines()
for spec in specs:
    name, version = spec.split('==', 1)
    matches = [w for w in wheels if (lambda p: canonicalize_name(p[0]) == canonicalize_name(name) and p[1] == Version(version))(parse_wheel_filename(w.name))]
    if not matches:
        raise SystemExit(f'Missing wheel: {spec}')
    hashes = sorted({hashlib.sha256(w.read_bytes()).hexdigest() for w in matches})
    lines.append(spec + ' ' + ' '.join('--hash=sha256:' + h for h in hashes))
(root / 'vendor/requirements-hashed.txt').write_text('\n'.join(lines) + '\n')
print(f'Locked {len(lines)} distributions')
