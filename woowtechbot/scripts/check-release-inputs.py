#!/usr/bin/env python3
"""Fail before a large build if Supervisor and source versions disagree."""
import argparse
import json
from pathlib import Path
import re

# Home Assistant architecture name -> the Architecture field `docker image inspect` reports.
DOCKER_ARCH = {'amd64': 'amd64', 'aarch64': 'arm64'}


def check(root, image=None, arch='amd64', *, for_publish=False):
    lock = json.loads((root / 'source.lock.json').read_text())
    version = lock['version']
    if not isinstance(version, str) or not re.fullmatch(r'\d+\.\d+\.\d+(?:-rc\.\d+|-dev\.207)?', version):
        raise ValueError('unsupported release version')
    if for_publish and '-dev.' in version:
        raise ValueError('development builds are local only')
    # This repository uses one quoted, top-level manifest version. Do not add a
    # YAML dependency to the offline build just to compare that scalar.
    config = (root / 'config.yaml').read_text()
    # Require one unambiguous top-level stage in the repository's scalar format.
    stages = re.findall(r"""^(?:stage|'stage'|"stage")[ \t]*:[^\n]*""", config, re.M)
    if stages != ['stage: stable']:
        raise ValueError('config.yaml must set stage: stable exactly once')
    versions = re.findall(r'^version: "([^"]+)"\s*$', config, re.M)
    if versions != [version]:
        raise ValueError('config.yaml and source.lock.json versions disagree')
    lock_arches = lock['arch']
    if (not isinstance(lock_arches, list) or not lock_arches or len(set(lock_arches)) != len(lock_arches)
            or any(name not in DOCKER_ARCH for name in lock_arches)):
        raise ValueError('unverified architecture')
    # The manifest uses one flow list, e.g. `arch: [amd64, aarch64]`; it must match the lock.
    manifest_arches = re.findall(r'^arch: \[([a-z0-9, ]+)\]\s*$', config, re.M)
    if len(manifest_arches) != 1 or [name.strip() for name in manifest_arches[0].split(',')] != lock_arches:
        raise ValueError('config.yaml and source.lock.json architectures disagree')
    if arch not in lock_arches:
        raise ValueError('unverified architecture')
    if image is not None:
        if len(image) != 1:
            raise ValueError('expected exactly one inspected image')
        info = image[0]
        labels = info.get('Config', {}).get('Labels') or {}
        if info.get('Architecture') != DOCKER_ARCH[arch]:
            raise ValueError('image architecture mismatch')
        if any(labels.get(key) != version for key in ('io.hass.version', 'org.opencontainers.image.version')):
            raise ValueError('HA and OCI image versions must both match the source')
        if 'upstream_version' in lock:
            import runpy
            runpy.run_path(str(root / 'scripts/check-core.py'))['verify'](
                labels, (root / 'core.lock.json').read_bytes())
    return version


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument('--image-inspect', type=Path)
    parser.add_argument('--arch', choices=sorted(DOCKER_ARCH), default='amd64',
                        help='Home Assistant architecture the inspected image was built for')
    parser.add_argument('--for-publish', action='store_true', help='require an eligible image or Store release')
    args = parser.parse_args()
    try:
        image = json.loads(args.image_inspect.read_text()) if args.image_inspect else None
        print(check(args.root, image, args.arch, for_publish=args.for_publish))
    except (ValueError, KeyError, TypeError) as error:
        parser.exit(1, f'release inputs: {error}\n')
