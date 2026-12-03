#!/usr/bin/env python3
"""Create disposable addon sources locally; never contact HAOS or Supervisor."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys

VM = 'dev-haos-pg17-lab-31c4b9/haos-pg17-offline'
IMAGE = re.compile(r'[a-z0-9][a-z0-9._/:\-]*@sha256:[0-9a-f]{64}\Z')
VERSION = re.compile(r'[0-9]{4}\.[0-9]{1,2}\.[0-9]+\Z')


def prepare(parent, image, version, vm, *, nonce=None):
    if vm != VM or not IMAGE.fullmatch(image) or not VERSION.fullmatch(version):
        raise ValueError('invalid VM label, image digest or Supervisor version')
    parent = Path(parent)
    if not parent.is_absolute() or parent.resolve() != parent or parent.is_symlink():
        raise ValueError('parent must be absolute and unlinked')
    info = parent.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ValueError('parent must be private and owned by this user')
    nonce = secrets.token_hex(16) if nonce is None else nonce
    if not isinstance(nonce, str) or not re.fullmatch(r'[0-9a-f]{32}', nonce):
        raise ValueError('invalid nonce')
    bundle = parent / ('synthetic-cold-' + nonce)
    bundle.mkdir(mode=0o700)
    registry = Path(__file__).with_name('registry.py').read_bytes()
    fd = os.open(bundle / 'registry.py', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(registry)
    identity = {'nonce': nonce, 'supervisor_version': version, 'vm_label': VM}
    for label, kind in (('Target', 'target'), ('Controller', 'control')):
        slug = 'pg17_cold_' + kind + '_' + nonce
        directory = bundle / slug
        directory.mkdir(mode=0o700)
        config = {'name': 'Synthetic Cold ' + label + ' ' + nonce, 'slug': slug,
                  'version': '1.0.0', 'description': 'Disposable offline synthetic backup lab',
                  'arch': ['amd64', 'aarch64'], 'startup': 'application', 'boot': 'manual',
                  'init': False, 'image': '127.0.0.1:51831/pg17-' + kind + '-' + nonce}
        if kind == 'target':
            config['backup'] = 'cold'
        else:
            config.update({'hassio_api': True, 'hassio_role': 'manager',
                           'options': {'ack': 'DISABLED'}, 'schema': {'ack': 'str'}})
        script = Path(__file__).with_name('target.py' if kind == 'target' else 'controller.py').read_bytes()
        files = {'config.json': json.dumps(config, indent=2).encode() + b'\n',
                 'identity.json': json.dumps(identity, sort_keys=True).encode() + b'\n',
                 'run.py': script,
                 'Dockerfile': ('FROM ' + image + '\nCOPY identity.json /identity.json\n'
                                'COPY run.py /run.py\nENTRYPOINT ["python3", "-u", "/run.py"]\nCMD []\n').encode()}
        for name, content in files.items():
            fd = os.open(directory / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(content)
    return {'bundle': str(bundle), 'target': 'local_pg17_cold_target_' + nonce,
            'controller': 'local_pg17_cold_control_' + nonce, 'nonce': nonce, 'vm_label': VM}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--parent', required=True)
    p.add_argument('--image', required=True)
    p.add_argument('--supervisor-version', required=True)
    p.add_argument('--vm-label', required=True)
    args = p.parse_args()
    try:
        print(json.dumps(prepare(args.parent, args.image, args.supervisor_version, args.vm_label), sort_keys=True))
    except (ValueError, OSError):
        print('preparation refused; preserve any partial bundle', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
