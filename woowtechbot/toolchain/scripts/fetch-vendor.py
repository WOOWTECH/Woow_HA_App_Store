#!/usr/bin/env python3
"""Assemble an offline vendor bundle from pinned public sources and verify every file.

Both offline bundles can be rebuilt from public sources. The sources.json next to each SHA256SUMS
maps every bundle path to a URL, to a list of URLs that serve the same bytes, to a file in this
repository (written local:<path relative to toolchain/>), or to one member of a pinned tar archive
(written {"url": ..., "sha256": <the archive's>, "member": <path in it>}), for a file whose own address
no longer serves the pinned bytes. The SHA256SUMS pins its bytes: amd64 uses
toolchain/locks/ and writes toolchain/vendor/, aarch64 uses toolchain/aarch64/locks/ and writes
toolchain/vendor-aarch64/.
A downloaded file whose hash differs from the manifest is deleted and the run fails; nothing
unlisted is ever added to the bundle.

    python3 toolchain/scripts/fetch-vendor.py --arch amd64
    python3 toolchain/scripts/fetch-vendor.py --arch aarch64
"""
import argparse
import concurrent.futures
import hashlib
import json
import re
import shutil
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

TOOLCHAIN = Path(__file__).resolve().parent.parent
ENTRY = re.compile(r'^([0-9a-f]{64})  ([A-Za-z0-9_./+@=-]+)$')
# LibreOffice's address sends every request to another mirror, and a slow one can keep a build waiting without an end in sight.
# When a file has more than one URL, an attempt that gets fewer than SLOW bytes in WINDOW seconds makes way for the next one.
SLOW, WINDOW, PAUSE = 30_000_000, 60, 2


def read_manifest(path):
    entries = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        match = ENTRY.match(line)
        if not match:
            raise ValueError(f'invalid manifest line: {line!r}')
        digest, name = match.groups()
        pure = Path(name)
        if pure.is_absolute() or '..' in pure.parts or pure.as_posix() != name or name == 'SHA256SUMS' or name in entries:
            raise ValueError(f'unsafe or duplicate manifest path: {name}')
        entries[name] = digest
    if not entries:
        raise ValueError('empty manifest')
    return entries


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def download(urls, target, expected, attempts=4):
    """Stream the file from one of urls, taken in turn, to target; keep it only if its sha256 equals expected."""
    partial = target.with_name(target.name + '.part')
    last = None
    for attempt in range(attempts):
        url = urls[attempt % len(urls)]
        try:
            request = urllib.request.Request(url, headers={'User-Agent': 'woowtechbot-fetch-vendor/1'})
            digest = hashlib.sha256()
            with urllib.request.urlopen(request, timeout=120) as response, partial.open('wb') as out:
                since, received = time.monotonic(), 0
                # read1 returns what has arrived. read would wait for the whole block, however slowly it comes.
                for block in iter(lambda: response.read1(1 << 16), b''):
                    digest.update(block)
                    out.write(block)
                    received += len(block)
                    if time.monotonic() - since >= WINDOW:
                        # The last attempt takes as long as it needs, so that a slow connection gets there as well.
                        if received < SLOW and len(urls) > 1 and attempt < attempts - 1:
                            raise TimeoutError(f'only {received} bytes in {WINDOW} seconds')
                        since, received = time.monotonic(), 0
                if response.length:  # what http.client still waits for, or None when the server did not say
                    raise ConnectionError(f'the connection ended after {out.tell()} of {out.tell() + response.length} bytes')
            if digest.hexdigest() != expected:
                partial.unlink(missing_ok=True)
                # A wrong hash is a failure of the source, not of the network: do not retry it.
                raise ValueError(f'{target.name}: {url}: sha256 {digest.hexdigest()} does not match the manifest ({expected})')
            partial.replace(target)
            return
        except ValueError:
            raise
        except Exception as error:  # noqa: BLE001 - network errors are retried, then reported
            last = error
            partial.unlink(missing_ok=True)
            print(f'{target.name}: attempt {attempt + 1} of {attempts}, {url}: {error}', file=sys.stderr, flush=True)
            time.sleep(PAUSE * (attempt + 1))
    raise RuntimeError(f'{url}: {last}')


def download_member(archive, target, expected, attempts=4):
    """Fetch the pinned archive and keep only its one member, if the archive and the member both match their pins."""
    holder = target.with_name(target.name + '.archive')
    try:
        download([archive['url']], holder, archive['sha256'], attempts)
        try:
            with tarfile.open(holder) as tar:
                member = tar.getmember(archive['member'])
                if not member.isfile():
                    raise ValueError('not a regular file')
                data = tar.extractfile(member).read()
        except (tarfile.TarError, KeyError, ValueError) as error:
            raise ValueError(f'{target.name}: {archive["url"]}: member {archive["member"]}: {error}') from None
        if sha256(data) != expected:
            raise ValueError(f'{target.name}: {archive["url"]}: member {archive["member"]} sha256 {sha256(data)} does not match the manifest ({expected})')
        partial = target.with_name(target.name + '.part')
        partial.write_bytes(data)
        partial.replace(target)
    finally:
        holder.unlink(missing_ok=True)


def archive_source(name, source):
    """The archive form of a source, checked: an HTTPS URL, the archive's sha256 and a plain relative member path."""
    if set(source) != {'url', 'sha256', 'member'} or not all(isinstance(value, str) for value in source.values()):
        raise ValueError(f'{name}: an archive source names exactly url, sha256 and member')
    member = Path(source['member'])
    if (not source['url'].startswith(('https://', 'http://127.0.0.1:')) or not re.fullmatch(r'[0-9a-f]{64}', source['sha256'])
            or member.is_absolute() or '..' in member.parts or member.as_posix() != source['member']):
        raise ValueError(f'{name}: refusing an archive source that is not HTTPS, pinned and a plain member path')
    return source


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def fetch(manifest_path, sources_path, dest, repo_base, jobs=6, only=None):
    manifest = read_manifest(manifest_path)
    sources = json.loads(sources_path.read_text(encoding='utf-8'))
    if set(manifest) != set(sources):
        raise ValueError(f'manifest and sources differ: {sorted(set(manifest) ^ set(sources))[:5]}')
    dest.mkdir(parents=True, exist_ok=True)
    todo = []
    for name, expected in sorted(manifest.items()):
        if only is not None and not only(name):
            continue
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_file() and sha256_file(target) == expected:
            continue
        source = sources[name]
        if isinstance(source, str) and source.startswith('local:'):
            origin = (repo_base / source[len('local:'):]).resolve()
            if not origin.is_relative_to(repo_base.resolve()) or not origin.is_file():
                raise ValueError(f'{name}: local source is missing or outside the toolchain: {source}')
            if sha256_file(origin) != expected:
                raise ValueError(f'{name}: {source} does not match the manifest')
            shutil.copyfile(origin, target)
        elif isinstance(source, dict):
            todo.append((name, download_member, archive_source(name, source), target, expected))
        else:
            urls = [source] if isinstance(source, str) else source
            if not urls or not all(url.startswith(('https://', 'http://127.0.0.1:')) for url in urls):
                raise ValueError(f'{name}: refusing a non-HTTPS source')
            todo.append((name, download, urls, target, expected))
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = {pool.submit(get, where, target, expected): name for name, get, where, target, expected in todo}
        failures = []
        for future in concurrent.futures.as_completed(futures):
            try:
                future.result()
            except (ValueError, RuntimeError) as error:
                failures.append(str(error))
    if failures:
        raise SystemExit('fetch-vendor failed:\n  ' + '\n  '.join(sorted(failures)))
    if only is None:
        shutil.copyfile(manifest_path, dest / 'SHA256SUMS')
        # Final, independent pass: exactly the listed files, byte for byte.
        listed = set(manifest)
        present = {p.relative_to(dest).as_posix() for p in dest.rglob('*') if p.is_file() and p.name != 'SHA256SUMS'}
        if present != listed:
            raise SystemExit(f'bundle differs from the manifest: extra={sorted(present - listed)[:3]} missing={sorted(listed - present)[:3]}')
        bad = [name for name in sorted(listed) if sha256_file(dest / name) != manifest[name]]
        if bad:
            raise SystemExit(f'hash mismatch after assembly: {bad[:3]}')
    return len(manifest), len(todo)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--arch', choices=['amd64', 'aarch64'], required=True)
    parser.add_argument('--dest', type=Path, help='default: toolchain/vendor (amd64) or toolchain/vendor-aarch64')
    parser.add_argument('--jobs', type=int, default=6)
    args = parser.parse_args()
    locks = TOOLCHAIN / 'locks' if args.arch == 'amd64' else TOOLCHAIN / args.arch / 'locks'
    dest = (args.dest or (TOOLCHAIN / 'vendor' if args.arch == 'amd64' else TOOLCHAIN / f'vendor-{args.arch}')).resolve()
    total, fetched = fetch(locks / 'SHA256SUMS', locks / 'sources.json', dest, TOOLCHAIN, args.jobs)
    print(f'{args.arch} vendor bundle ready in {dest}: {total} files verified, {fetched} downloaded')


if __name__ == '__main__':
    sys.exit(main())
