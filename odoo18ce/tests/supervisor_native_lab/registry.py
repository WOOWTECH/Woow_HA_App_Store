#!/usr/bin/env python3
"""Read-only loopback registry for two trusted synthetic docker-save archives.

Experimental; Docker/client compatibility must be tested on the disposable VM.
Never use live-container commits, customer images or untrusted archives.
"""
import argparse
import gzip
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import tarfile

MAX_CONFIG = 8 * 1024 * 1024
MANIFEST_TYPE = 'application/vnd.docker.distribution.manifest.v2+json'
CONFIG_TYPE = 'application/vnd.docker.container.image.v1+json'
LAYER_TYPE = 'application/vnd.docker.image.rootfs.diff.tar.gzip'


def save_blob(root, source):
    temp = root / ('tmp-' + os.urandom(16).hex())
    digest = hashlib.sha256()
    size = 0
    with temp.open('xb') as out:
        while chunk := source.read(1024 * 1024):
            out.write(chunk)
            digest.update(chunk)
            size += len(chunk)
    hexdigest = digest.hexdigest()
    path = root / hexdigest
    if path.exists():
        if path.stat().st_size != size:
            raise ValueError('blob collision')
        temp.unlink()
    else:
        os.rename(temp, path)
    return {'digest': 'sha256:' + hexdigest, 'size': size}


def regular(tar, name):
    if not isinstance(name, str) or name.startswith('/') or '..' in Path(name).parts:
        raise ValueError('invalid docker-save path')
    member = tar.getmember(name)
    if not member.isfile():
        raise ValueError('docker-save member is not a regular file')
    return member


def import_image(tar_path, blob_root):
    with tarfile.open(tar_path, 'r:') as tar:
        names = [member.name for member in tar.getmembers()]
        if len(names) != len(set(names)):
            raise ValueError('duplicate archive entries')
        member = regular(tar, 'manifest.json')
        if member.size > MAX_CONFIG:
            raise ValueError('manifest too large')
        entries = json.load(tar.extractfile(member))
        if not isinstance(entries, list) or len(entries) != 1:
            raise ValueError('expected exactly one synthetic image')
        entry = entries[0]
        config_member = regular(tar, entry['Config'])
        if config_member.size > MAX_CONFIG:
            raise ValueError('config too large')
        config_bytes = tar.extractfile(config_member).read()
        config = json.loads(config_bytes)
        env = config.get('config', {}).get('Env') or []
        if not isinstance(env, list) or any(not isinstance(e, str) or e.split('=', 1)[0] in
                                           ('SUPERVISOR_TOKEN', 'HASSIO_TOKEN') for e in env):
            raise ValueError('runtime Supervisor token in image config')
        import io
        config_blob = save_blob(blob_root, io.BytesIO(config_bytes)) | {'mediaType': CONFIG_TYPE}
        layers = []
        if not isinstance(entry['Layers'], list):
            raise ValueError('invalid layers')
        for layer in entry['Layers']:
            member = regular(tar, layer)
            temp = blob_root / ('compress-' + os.urandom(16).hex())
            with tar.extractfile(member) as source, temp.open('xb') as out:
                with gzip.GzipFile(fileobj=out, mode='wb', mtime=0) as compressed:
                    shutil.copyfileobj(source, compressed, length=1024 * 1024)
            with temp.open('rb') as stream:
                layers.append(save_blob(blob_root, stream) | {'mediaType': LAYER_TYPE})
            temp.unlink()
        manifest = json.dumps({'schemaVersion': 2, 'mediaType': MANIFEST_TYPE,
                               'config': config_blob, 'layers': layers}, separators=(',', ':')).encode()
        return save_blob(blob_root, io.BytesIO(manifest))['digest']


def prepare(state, target_tar, control_tar, nonce):
    if not re.fullmatch(r'[0-9a-f]{32}', nonce):
        raise ValueError('invalid nonce')
    state = Path(state)
    if not state.is_absolute() or state.parent.resolve() != state.parent:
        raise ValueError('state path must have an unlinked parent')
    state.mkdir(mode=0o700)
    blobs = state / 'blobs'
    blobs.mkdir(mode=0o700)
    repositories = {}
    for kind, tar in (('target', target_tar), ('control', control_tar)):
        digest = import_image(tar, blobs)
        repositories['pg17-' + kind + '-' + nonce] = digest
    (state / 'index.json').write_text(json.dumps(repositories, sort_keys=True))
    return repositories


def serve(state):
    state = Path(state)
    if state.is_symlink() or state.resolve() != state or not state.is_dir():
        raise ValueError('invalid registry state')
    repos = json.loads((state / 'index.json').read_text())
    if (not isinstance(repos, dict) or len(repos) != 2 or
            any(not re.fullmatch(r'pg17-(?:target|control)-[0-9a-f]{32}', name) or
                not re.fullmatch(r'sha256:[0-9a-f]{64}', digest) for name, digest in repos.items())):
        raise ValueError('invalid registry index')

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_HEAD(self):
            self.handle_read(True)

        def do_GET(self):
            self.handle_read(False)

        def handle_read(self, head):
            if self.path == '/v2/':
                self.send_response(200)
                self.send_header('Docker-Distribution-Api-Version', 'registry/2.0')
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
            match = re.fullmatch(r'/v2/(pg17-(?:target|control)-[0-9a-f]{32})/(manifests|blobs)/([A-Za-z0-9:.]+)', self.path)
            if not match or match.group(1) not in repos:
                self.send_error(404)
                return
            repo, kind, ref = match.groups()
            if kind == 'manifests':
                if ref not in ('1.0.0', repos[repo]):
                    self.send_error(404)
                    return
                digest, media = repos[repo], MANIFEST_TYPE
            else:
                # Only blobs referenced by this repo's immutable manifest.
                manifest = json.loads((state / 'blobs' / repos[repo][7:]).read_bytes())
                allowed = {manifest['config']['digest'], *(x['digest'] for x in manifest['layers'])}
                if ref not in allowed:
                    self.send_error(404)
                    return
                digest, media = ref, 'application/octet-stream'
            path = state / 'blobs' / digest[7:]
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, 'rb') as stream:
                self.send_response(200)
                self.send_header('Content-Type', media)
                self.send_header('Content-Length', str(os.fstat(stream.fileno()).st_size))
                self.send_header('Docker-Content-Digest', digest)
                self.send_header('Docker-Distribution-Api-Version', 'registry/2.0')
                self.end_headers()
                if not head:
                    shutil.copyfileobj(stream, self.wfile, length=1024 * 1024)

    HTTPServer(('127.0.0.1', 51831), Handler).serve_forever()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('prepare', 'serve'))
    p.add_argument('--state-dir', required=True)
    p.add_argument('--target-tar')
    p.add_argument('--control-tar')
    p.add_argument('--nonce')
    args = p.parse_args()
    if args.action == 'prepare':
        if not args.target_tar or not args.control_tar or not args.nonce:
            p.error('prepare needs both archives and nonce')
        print(json.dumps(prepare(args.state_dir, args.target_tar, args.control_tar, args.nonce), sort_keys=True))
    else:
        if args.target_tar or args.control_tar or args.nonce:
            p.error('serve accepts only state-dir')
        serve(args.state_dir)


if __name__ == '__main__':
    main()
