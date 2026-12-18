#!/usr/bin/env python3
"""Check the common source before preparing a build or accepting its OCI metadata."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import re
import sys


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def labels(raw):
    lock = json.loads(raw)
    return {'io.woowtech.core.sha256': sha(raw),
            'io.woowtech.core.version': lock['upstream_version'],
            'io.woowtech.core.revision': lock['upstream_commit']}


def verify(labels_in_image, raw):
    for name, value in labels(raw).items():
        require(labels_in_image.get(name) == value, 'wrong or missing image label ' + name)


def check(root, platform):
    is_ha = platform == 'ha'
    raw = (root / ('core.lock.json' if is_ha else 'source.lock.json')).read_bytes()
    lock = json.loads(raw)
    patches = lock['patches']
    folder = root / 'patches'
    require(list(patches) and all(re.fullmatch(r'[0-9]{4}-[a-z0-9-]+\.patch', n)
                                  for n in patches), 'invalid patch list')
    require(set(p.name for p in folder.iterdir()) == set(patches) | (set() if is_ha else {'series'}),
            'unexpected patch directory content')
    if is_ha:
        local = json.loads((root / 'source.lock.json').read_bytes())
        for name in ('upstream_repository', 'upstream_commit', 'upstream_version', 'port_commit',
                     'port_tree', 'port_base_commit', 'port_listing_sha256', 'node_base', 'engines'):
            require(local[name] == lock[name], 'wrong source field ' + name)
        script = ast.parse((root / 'scripts/prepare-source.py').read_text())
        series, = [ast.literal_eval(n.value) for n in script.body if isinstance(n, ast.Assign)
                   and any(isinstance(t, ast.Name) and t.id == 'SERIES' for t in n.targets)]
        require(series == tuple(patches.items()), 'HA patch order or digest differs')
    else:
        require((folder / 'series').read_text().splitlines() == list(patches), 'wrong patch order')
        env = (root / 'source.env').read_text().splitlines()
        for key, value in [('SOURCE_LOCK_SHA256', sha(raw)), ('SOURCE_COMMIT', lock['upstream_commit']),
                           ('ENGINES', repr(lock['engines'])), ('NODE_DIGEST', lock['node_base'].split('@')[1])]:
            key = 'WOOWTECHBOT_' + key + '='
            require([v for v in env if v.startswith(key)] == [key + value], 'wrong ' + key)
    branding = root / 'branding' if is_ha else root
    groups = [(folder, patches), (branding, lock['branding'])]
    if is_ha:
        groups.append((root, lock['notices']))
    else:
        groups.append((root, lock['runtime']))
    for base, files in groups:
        for name, digest in files.items():
            path = base / name
            require(path.resolve().is_relative_to(base.resolve()) and not path.is_symlink()
                    and path.is_file() and sha(path.read_bytes()) == digest, 'invalid input ' + name)
    return raw


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('platform', choices=['ha', 'paas'])
    parser.add_argument('--inspect', action='store_true', help='read docker image inspect JSON from stdin')
    parser.add_argument('--labels', action='store_true')
    args = parser.parse_args()
    try:
        data = check(Path(__file__).resolve().parents[1], args.platform)
        if args.inspect:
            image, = json.load(sys.stdin)
            verify(image['Config']['Labels'], data)
        if args.labels:
            for key, val in labels(data).items():
                print(key + '=' + val)
    except (OSError, ValueError, KeyError, TypeError) as error:
        sys.exit('core verification failed: ' + str(error))
