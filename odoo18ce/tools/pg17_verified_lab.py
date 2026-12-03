#!/usr/bin/env python3
"""Fetch pinned PGDG packages into a new directory and test only synthetic PG17.

No apt installation, container runtime, HA access, existing PGDATA, or customer
data. Run with --help. Offline replay revalidates a previously saved bundle.
"""
import argparse
from email.parser import Parser
from email.utils import parsedate_to_datetime
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import time
import urllib.request

KEY_FINGERPRINT = 'B97B0AFCAA1A47F044F244A07FCC7D46ACCC4CF8'
KEY_URL = 'https://www.postgresql.org/media/keys/ACCC4CF8.asc'
BASE = 'https://apt.postgresql.org/pub/repos/apt/'
SUITES = {
    'noble-pgdg': [
        ('postgresql-17', '17.12-1.pgdg24.04+1', 'postgresql-17/postgresql-17_17.12-1.pgdg24.04+1_amd64.deb', 'b514c145a5bab6a984ffb9c457f590fce79d574a68e7b8672c6511030f803428'),
        ('postgresql-client-17', '17.12-1.pgdg24.04+1', 'postgresql-17/postgresql-client-17_17.12-1.pgdg24.04+1_amd64.deb', 'f34a296d8374df264afcb54cf2b171afe9bfad3b9971ea60a091db86ff6c8ded'),
        ('libpq5', '18.7-1.pgdg24.04+2', 'postgresql-18/libpq5_18.7-1.pgdg24.04+2_amd64.deb', 'c982d16d81c3dacba5b85797af37c5e6b34a73e20ddbbf41a61098276db53a3d'),
    ],
    'bookworm-pgdg': [
        ('postgresql-17', '17.12-1.pgdg12+1', 'postgresql-17/postgresql-17_17.12-1.pgdg12+1_amd64.deb', '40b74e0b676bab321b3d41acf7d5bed9a34ade59ac640b3e24c2fa87905e2ffd'),
        ('postgresql-client-17', '17.12-1.pgdg12+1', 'postgresql-17/postgresql-client-17_17.12-1.pgdg12+1_amd64.deb', '6c572106b1caedd8e8357ac932f52860f8f6dcec186579a56431ea964437ae32'),
        ('libpq5', '18.7-1.pgdg12+2', 'postgresql-18/libpq5_18.7-1.pgdg12+2_amd64.deb', '1da70ff2dbebd26da6b6a225f65b0d2a9a959dd6cfa7b0119af763c5e8b3a9e0'),
    ],
}


class Refused(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch(url, limit):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open(url, timeout=60) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise Refused('download exceeds limit')
    return data


def run(args, *, env, output=False):
    result = subprocess.run([str(a) for a in args], env=env, capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise Refused(f'{Path(args[0]).name} failed: {result.stderr.strip()[-1000:]}')
    return result.stdout if output else None


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load_input(bundle, name, url, limit):
    if bundle is None:
        return fetch(url, limit)
    path = bundle / name
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise Refused('invalid offline bundle file')
    return path.read_bytes()


def verify_key(key, directory, env):
    keyfile = directory / 'pgdg.asc'
    keyfile.write_bytes(key)
    listing = run(['gpg', '--batch', '--show-keys', '--with-colons', keyfile], env=env, output=True)
    lines = [line.split(':') for line in listing.splitlines()]
    primaries = [i for i, fields in enumerate(lines) if fields[0] == 'pub']
    if len(primaries) != 1:
        raise Refused('key must contain exactly one primary key')
    fingerprints = [fields[9] for fields in lines[primaries[0] + 1:] if fields[0] == 'fpr']
    if not fingerprints or fingerprints[0] != KEY_FINGERPRINT:
        raise Refused('PostgreSQL signing key fingerprint mismatch')
    ring = directory / 'pgdg.gpg'
    run(['gpg', '--batch', '--dearmor', '--output', ring, keyfile], env=env)
    return ring


def release_index_digest(release, suite, *, offline=False):
    fields = Parser().parsestr(release)
    if fields.get('Suite') != suite or fields.get('Codename') != suite:
        raise Refused('signed release suite mismatch')
    issued = parsedate_to_datetime(fields.get('Date', ''))
    now = datetime.now(timezone.utc)
    if issued.tzinfo is None or issued > now + timedelta(minutes=10):
        raise Refused('signed release date is invalid or in the future')
    if not offline and (now - issued > timedelta(days=14) or
            fields.get('Valid-Until') and parsedate_to_datetime(fields['Valid-Until']) < now):
        raise Refused('signed release is stale')
    if not fields.get('SHA256'):
        raise Refused('signed release has no SHA256 section')
    matches = [line.split() for line in fields['SHA256'].splitlines()
               if line.split() and line.split()[-1] == 'main/binary-amd64/Packages.gz']
    if len(matches) != 1 or len(matches[0]) != 3:
        raise Refused('signed package index digest is missing or ambiguous')
    return matches[0][0], int(matches[0][1]), issued.isoformat()


def verify_index(index, expected):
    records = []
    # Bound decompression: signed metadata is still external input.
    import io
    with gzip.GzipFile(fileobj=io.BytesIO(index)) as stream:
        plain = stream.read(32 * 1024 * 1024 + 1)
    if len(plain) > 32 * 1024 * 1024:
        raise Refused('package index is too large')
    for stanza in plain.decode('utf-8').split('\n\n'):
        fields = Parser().parsestr(stanza)
        for name, version, suffix, digest in expected:
            if fields.get('Package') == name and fields.get('Version') == version:
                if (fields.get('Architecture') != 'amd64' or fields.get('Filename') != 'pool/main/p/' + suffix
                        or fields.get('SHA256') != digest):
                    raise Refused('signed package record differs from the pinned artifact')
                records.append((name, version))
    if sorted(records) != sorted((name, version) for name, version, _, _ in expected):
        raise Refused('one or more pinned versions are absent or duplicated in signed index')


def smoke(output, suite, env):
    if suite != 'noble-pgdg' or platform.machine() != 'x86_64':
        raise Refused('smoke test requires the noble amd64 package on an amd64 host')
    os_release = Path('/etc/os-release').read_text()
    if 'ID=ubuntu\n' not in os_release or 'VERSION_ID="24.04"' not in os_release:
        raise Refused('smoke test is limited to Ubuntu 24.04')
    root = output / 'root'
    bindir = root / 'usr/lib/postgresql/17/bin'
    env = {**env, 'LD_LIBRARY_PATH': str(root / 'usr/lib/x86_64-linux-gnu')}
    reports = []
    versions = []
    for name in ('postgres', 'initdb', 'psql', 'pg_ctl', 'pg_isready', 'pg_controldata', 'pg_dumpall', 'pg_dump'):
        report = run(['ldd', bindir / name], env=env, output=True)
        reports.append(f'[{name}]\n{report}')
        if 'not found' in report:
            raise Refused('required dynamic library is missing')
        version = run([bindir / name, '--version'], env=env, output=True).strip()
        if '17.12' not in version:
            raise Refused(f'unexpected PostgreSQL version in {name}')
        versions.append(version)
    (output / 'ldd.txt').write_text('\n'.join(reports))
    (output / 'versions.txt').write_text('\n'.join(versions) + '\n')
    cluster = output / 'synthetic-data'
    sock = output / 'socket'
    sock.mkdir(mode=0o700)
    if len(os.fsencode(sock)) > 70:
        raise Refused('output path is too long for a private Unix socket')
    run([bindir / 'initdb', '-D', cluster, '-U', 'synthetic', '--auth=trust',
         '--locale=C', '--encoding=UTF8'], env=env)
    logpath = output / 'synthetic-postgres.log'
    with logpath.open('wb') as log:
        child = subprocess.Popen([str(bindir / 'postgres'), '-D', str(cluster), '-c', 'listen_addresses=',
                                  '-c', f'unix_socket_directories={sock}', '-c', 'unix_socket_permissions=0700',
                                  '-c', 'port=55432', '-c', 'logging_collector=off'],
                                 env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                ready = subprocess.run([str(bindir / 'pg_isready'), '-q', '-h', str(sock), '-p', '55432'],
                                       env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
                if ready.returncode == 0:
                    break
                if child.poll() is not None:
                    raise Refused('synthetic postgres exited during start')
                time.sleep(.2)
            else:
                raise Refused('synthetic postgres did not become ready')
            query = run([bindir / 'psql', '-X', '-w', '-v', 'ON_ERROR_STOP=1', '-h', sock,
                         '-p', '55432', '-U', 'synthetic', '-d', 'postgres', '-Atc',
                         "CREATE TABLE lab_sample (n int); INSERT INTO lab_sample VALUES (17); SELECT n FROM lab_sample"],
                        env=env, output=True)
            if query.splitlines()[-1:] != ['17']:
                raise Refused('synthetic query mismatch')
            dump = output / 'synthetic.sql'
            run([bindir / 'pg_dumpall', '-w', '-h', sock, '-p', '55432', '-U', 'synthetic',
                 '--file', dump], env=env)
            if not dump.is_file() or not dump.stat().st_size:
                raise Refused('synthetic dump is empty')
        finally:
            if child.poll() is None:
                child.send_signal(signal.SIGINT)
            try:
                child.wait(timeout=30)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=10)
                raise Refused('synthetic server did not stop cleanly; preserve the laboratory directory')
        if child.returncode != 0:
            raise Refused('synthetic server exited uncleanly; preserve the laboratory directory')
    control = run([bindir / 'pg_controldata', cluster], env=env, output=True)
    if not any(line.split(':', 1)[-1].strip() == 'shut down'
               for line in control.splitlines() if line.startswith('Database cluster state:')):
        raise Refused('synthetic cluster shutdown could not be verified')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--suite', choices=SUITES, required=True)
    p.add_argument('--output', type=Path, required=True, help='new private directory; must not exist')
    p.add_argument('--offline-bundle', type=Path, help='previously saved evidence directory; no network')
    p.add_argument('--smoke', action='store_true', help='create and run a synthetic local PG17 on Ubuntu 24.04 amd64')
    args = p.parse_args()
    try:
        if os.geteuid() == 0 or not args.output.is_absolute() or args.output.parent.resolve() != args.output.parent:
            raise Refused('use an unprivileged user and an absolute path with unlinked parent')
        args.output.mkdir(mode=0o700)  # never overwrite or adopt an existing directory
        out = args.output
        gnupg = out / 'gnupg'
        gnupg.mkdir(mode=0o700)
        env = {'PATH': '/usr/bin:/bin', 'HOME': str(out), 'GNUPGHOME': str(gnupg), 'LANG': 'C', 'LC_ALL': 'C'}
        evidence = out / 'evidence'
        evidence.mkdir(mode=0o700)
        bundle = args.offline_bundle
        key = load_input(bundle, 'pgdg.asc', KEY_URL, 100_000)
        ring = verify_key(key, evidence, env)
        inrelease = load_input(bundle, 'InRelease', BASE + f'dists/{args.suite}/InRelease', 2_000_000)
        (evidence / 'InRelease').write_bytes(inrelease)
        release = evidence / 'Release.verified'
        run(['gpgv', '--keyring', ring, '--output', release, evidence / 'InRelease'], env=env)
        expected_digest, size, issued = release_index_digest(release.read_text(), args.suite, offline=bundle is not None)
        index = load_input(bundle, 'Packages.gz', BASE + f'dists/{args.suite}/main/binary-amd64/Packages.gz', 10_000_000)
        if len(index) != size or sha(index) != expected_digest:
            raise Refused('package index does not match signed release')
        (evidence / 'Packages.gz').write_bytes(index)
        verify_index(index, SUITES[args.suite])
        metadata = []
        for name, version, suffix, digest in SUITES[args.suite]:
            filename = Path(suffix).name
            package = load_input(bundle, filename, BASE + 'pool/main/p/' + suffix, 100_000_000)
            if sha(package) != digest:
                raise Refused('package SHA256 mismatch')
            target = evidence / filename
            target.write_bytes(package)
            metadata.append({'package': name, 'version': version, 'sha256': digest,
                             'dependency_field': run(['dpkg-deb', '-f', target, 'Depends'], env=env, output=True).strip()})
        root = out / 'root'
        root.mkdir()
        for _, _, suffix, _ in SUITES[args.suite]:
            run(['dpkg-deb', '-x', evidence / Path(suffix).name, root], env=env)
        (out / 'manifest.json').write_text(json.dumps({'suite': args.suite, 'key_fingerprint': KEY_FINGERPRINT,
            'signed_release_date': issued, 'inrelease_sha256': sha(inrelease), 'signed_index_sha256': expected_digest,
            'packages': metadata, 'offline': bundle is not None}, indent=2) + '\n')
        if args.smoke:
            smoke(out, args.suite, env)
        print('Verified PGDG signed index and pinned packages; ' + ('synthetic PG17 smoke passed' if args.smoke else 'no database started'))
        print('Evidence: ' + str(evidence))
    except (Refused, OSError, ValueError, UnicodeError, subprocess.SubprocessError) as exc:
        print(f'verification refused or failed: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
