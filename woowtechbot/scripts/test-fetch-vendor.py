#!/usr/bin/env python3
"""toolchain/scripts/fetch-vendor.py: verified download of the amd64 and aarch64 offline bundles."""
import contextlib
import hashlib
import http.server
import importlib.util
import io
import json
import tarfile
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('fetch_vendor', ROOT / 'toolchain/scripts/fetch-vendor.py')
fv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fv)

sha = lambda data: hashlib.sha256(data).hexdigest()


class Server:
    def __init__(self, files):
        self.files, self.requests = files, []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                outer.requests.append(self.path)
                body = outer.files.get(self.path)
                if callable(body):
                    return body(self)
                self.send_response(200 if body is not None else 404)
                self.end_headers()
                if body is not None:
                    self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.httpd.server_port}'
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class FetchVendor(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.tmp = Path(self.temp.name)
        self.files = {'/a.bin': b'alpha', '/dir/b.bin': b'beta'}
        self.server = Server(self.files)
        self.addCleanup(self.server.close)
        (self.tmp / 'toolchain/locks').mkdir(parents=True)
        (self.tmp / 'toolchain/locks/local.json').write_bytes(b'{"x":1}')
        self.manifest = {'a.bin': sha(b'alpha'), 'sub/b.bin': sha(b'beta'), 'local.json': sha(b'{"x":1}')}
        self.sources = {'a.bin': self.server.url + '/a.bin', 'sub/b.bin': self.server.url + '/dir/b.bin',
                        'local.json': 'local:locks/local.json'}
        self.write()

    def write(self):
        (self.tmp / 'SHA256SUMS').write_text(''.join(f'{h}  {p}\n' for p, h in sorted(self.manifest.items())))
        (self.tmp / 'sources.json').write_text(json.dumps(self.sources))

    def run_fetch(self, **kwargs):
        return fv.fetch(self.tmp / 'SHA256SUMS', self.tmp / 'sources.json', self.tmp / 'bundle', self.tmp / 'toolchain', **kwargs)

    def test_downloads_and_verifies_every_file(self):
        self.assertEqual(self.run_fetch(), (3, 2))
        self.assertEqual((self.tmp / 'bundle/sub/b.bin').read_bytes(), b'beta')
        self.assertEqual((self.tmp / 'bundle/SHA256SUMS').read_text(), (self.tmp / 'SHA256SUMS').read_text())
        self.assertEqual(list((self.tmp / 'bundle').rglob('*.part')), [])

    def test_a_second_run_downloads_nothing(self):
        self.run_fetch()
        self.server.requests.clear()
        self.assertEqual(self.run_fetch(), (3, 0))
        self.assertEqual(self.server.requests, [])

    def test_a_changed_source_is_rejected_and_not_kept(self):
        self.files['/a.bin'] = b'tampered'
        with self.assertRaises(SystemExit) as caught:
            self.run_fetch()
        self.assertIn('does not match the manifest', str(caught.exception))
        self.assertFalse((self.tmp / 'bundle/a.bin').exists())
        self.assertEqual(list((self.tmp / 'bundle').rglob('*.part')), [])
        self.assertEqual(self.server.requests.count('/a.bin'), 1, 'a wrong hash must not be retried')

    def test_a_corrupted_existing_file_is_replaced(self):
        (self.tmp / 'bundle').mkdir()
        (self.tmp / 'bundle/a.bin').write_bytes(b'rotten')
        self.run_fetch()
        self.assertEqual((self.tmp / 'bundle/a.bin').read_bytes(), b'alpha')

    def drip(self, handler, parts=(b'a', b'l', b'p', b'h', b'a'), pause=.1):
        """Send alpha in parts, until the other side has had enough."""
        handler.send_response(200)
        handler.send_header('Content-Length', '5')
        handler.end_headers()
        try:
            for part in parts:
                handler.wfile.write(part)
                handler.wfile.flush()
                time.sleep(pause)
        except OSError:
            pass

    def fetch_from(self, *paths, window=30):
        """Fetch a.bin from these places, without a pause between the attempts."""
        self.sources['a.bin'] = [self.server.url + path for path in paths]
        self.write()
        with mock.patch.multiple(fv, WINDOW=window, PAUSE=0), contextlib.redirect_stderr(io.StringIO()) as told:
            self.run_fetch()
        self.assertEqual((self.tmp / 'bundle/a.bin').read_bytes(), b'alpha')
        self.assertEqual(list((self.tmp / 'bundle').rglob('*.part')), [])
        return [path for path in self.server.requests if path in paths], told.getvalue()

    def test_a_place_that_is_too_slow_makes_way_for_the_next(self):
        self.files['/slow.bin'] = self.drip
        asked, told = self.fetch_from('/slow.bin', '/a.bin', window=.15)
        self.assertEqual(asked, ['/slow.bin', '/a.bin'])
        self.assertRegex(told, r'a\.bin: attempt 1 of 4, http://127\.0\.0\.1:\d+/slow\.bin: only [1-4] bytes in 0\.15 seconds')

    def test_a_place_that_becomes_too_slow_makes_way_for_the_next(self):
        self.files['/slow.bin'] = lambda handler: self.drip(handler, (b'alp', b'h', b'a'), .2)
        with mock.patch.object(fv, 'SLOW', 3):
            asked, told = self.fetch_from('/slow.bin', '/a.bin', window=.15)
        self.assertEqual(asked, ['/slow.bin', '/a.bin'])
        self.assertIn('only 1 bytes', told)

    def test_the_last_attempt_takes_as_long_as_it_needs(self):
        self.files['/slow.bin'] = self.files['/slower.bin'] = self.drip
        self.assertEqual(self.fetch_from('/slow.bin', '/slower.bin', window=.15)[0], ['/slow.bin', '/slower.bin'] * 2)

    def test_the_only_place_may_be_slow(self):
        self.files['/slow.bin'] = self.drip
        self.assertEqual(self.fetch_from('/slow.bin', window=.15)[0], ['/slow.bin'])

    def test_a_place_that_is_fast_enough_is_kept(self):
        self.files['/slow.bin'] = self.drip
        with mock.patch.object(fv, 'SLOW', 1):
            self.assertEqual(self.fetch_from('/slow.bin', '/a.bin', window=.15)[0], ['/slow.bin'])

    def test_a_place_must_send_thirty_megabytes_a_minute(self):
        self.assertEqual((fv.SLOW, fv.WINDOW), (30_000_000, 60))

    def test_a_file_that_is_gone_comes_from_the_next_place(self):
        self.assertEqual(self.fetch_from('/gone.bin', '/a.bin')[0], ['/gone.bin', '/a.bin'])

    def cut(self, handler):
        """Send two of the five letters of alpha."""
        handler.send_response(200)
        handler.send_header('Content-Length', '5')
        handler.end_headers()
        handler.wfile.write(b'al')

    def test_a_connection_that_ends_early_is_tried_again(self):
        self.files['/cut.bin'] = self.cut
        asked, told = self.fetch_from('/cut.bin', '/a.bin')
        self.assertEqual(asked, ['/cut.bin', '/a.bin'])
        self.assertIn('the connection ended after 2 of 5 bytes', told)

    def test_a_complete_file_is_kept_whatever_the_length_header_says(self):
        for number, headers in enumerate(({}, {'Content-Length': 'abc'}, {'Content-Length': '5, 5'}, {'Content-Length': '-5'},
                                          {'Transfer-Encoding': 'chunked', 'Content-Length': '9'})):
            def send(handler, headers=headers):
                handler.send_response(200)
                for name, value in headers.items():
                    handler.send_header(name, value)
                handler.end_headers()
                handler.wfile.write(b'5\r\nalpha\r\n0\r\n\r\n' if 'Transfer-Encoding' in headers else b'alpha')
            self.files[f'/odd{number}.bin'] = send
            (self.tmp / 'bundle/a.bin').unlink(missing_ok=True)
            with self.subTest(headers=headers):
                self.assertEqual(self.fetch_from(f'/odd{number}.bin', '/a.bin'), ([f'/odd{number}.bin'], ''))

    def test_a_wrong_file_is_not_replaced_by_the_next_place(self):
        self.files['/wrong.bin'] = b'tampered'
        with self.assertRaisesRegex(SystemExit, r'a\.bin: http://\S+/wrong\.bin: sha256 .* does not match the manifest'):
            self.fetch_from('/wrong.bin', '/a.bin')
        self.assertNotIn('/a.bin', self.server.requests)

    def test_a_file_that_no_place_delivers_ends_the_run(self):
        self.files['/cut.bin'] = self.cut
        with self.assertRaisesRegex(SystemExit, r'/cut\.bin: the connection ended after 2 of 5 bytes'):
            self.fetch_from('/gone.bin', '/cut.bin')
        self.assertEqual([path for path in self.server.requests if path in ('/gone.bin', '/cut.bin')], ['/gone.bin', '/cut.bin'] * 2)
        self.assertEqual(list((self.tmp / 'bundle').rglob('*.part')), [])

    def test_every_place_must_be_https(self):
        for places in ([self.server.url + '/a.bin', 'http://example.com/a.bin'], [self.server.url + '/a.bin', 'local:locks/local.json'], []):
            self.sources['a.bin'] = places
            self.write()
            with self.assertRaisesRegex(ValueError, 'non-HTTPS', msg=places):
                self.run_fetch()

    def test_manifest_and_sources_must_agree(self):
        del self.sources['a.bin']
        self.write()
        with self.assertRaisesRegex(ValueError, 'differ'):
            self.run_fetch()

    def test_a_local_source_must_match_its_hash(self):
        (self.tmp / 'toolchain/locks/local.json').write_bytes(b'{"x":2}')
        with self.assertRaisesRegex(ValueError, 'does not match the manifest'):
            self.run_fetch()

    def test_a_local_source_cannot_leave_the_toolchain(self):
        (self.tmp / 'outside.txt').write_bytes(b'x')
        self.manifest['local.json'] = sha(b'x')
        self.sources['local.json'] = 'local:../outside.txt'
        self.write()
        with self.assertRaisesRegex(ValueError, 'outside the toolchain'):
            self.run_fetch()

    def test_plain_http_to_another_host_is_refused(self):
        self.sources['a.bin'] = 'http://example.com/a.bin'
        self.write()
        with self.assertRaisesRegex(ValueError, 'non-HTTPS'):
            self.run_fetch()

    def test_an_unlisted_file_in_the_bundle_fails_the_final_check(self):
        (self.tmp / 'bundle').mkdir()
        (self.tmp / 'bundle/extra.bin').write_bytes(b'unlisted')
        with self.assertRaisesRegex(SystemExit, 'extra'):
            self.run_fetch()

    def archive(self, members):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode='w:bz2') as tar:
            for name, data in members.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        return buffer.getvalue()

    def use_archive(self, members, member='bin/tool', pinned=None):
        packed = self.archive(members)
        self.files['/pkg.tar.bz2'] = packed
        self.manifest['tool'] = sha(b'the tool')
        self.sources['tool'] = {'url': self.server.url + '/pkg.tar.bz2', 'sha256': pinned or sha(packed), 'member': member}
        self.write()

    def test_one_member_of_a_pinned_archive_is_kept(self):
        self.use_archive({'info/index.json': b'{}', 'bin/tool': b'the tool'})
        self.assertEqual(self.run_fetch(), (4, 3))
        self.assertEqual((self.tmp / 'bundle/tool').read_bytes(), b'the tool')
        self.assertEqual(sorted(p.name for p in (self.tmp / 'bundle').iterdir()), ['SHA256SUMS', 'a.bin', 'local.json', 'sub', 'tool'])

    def test_an_archive_with_another_hash_is_refused(self):
        self.use_archive({'bin/tool': b'the tool'}, pinned=sha(b'another archive'))
        with self.assertRaisesRegex(SystemExit, 'does not match the manifest'):
            self.run_fetch()
        self.assertEqual(sorted(p.name for p in (self.tmp / 'bundle').iterdir()), ['a.bin', 'local.json', 'sub'])

    def test_a_member_with_another_hash_is_refused(self):
        self.use_archive({'bin/tool': b'a changed tool'})
        with self.assertRaisesRegex(SystemExit, 'member bin/tool sha256'):
            self.run_fetch()
        self.assertFalse((self.tmp / 'bundle/tool').exists())

    def test_a_missing_member_is_refused(self):
        self.use_archive({'bin/other': b'the tool'})
        with self.assertRaisesRegex(SystemExit, 'member bin/tool'):
            self.run_fetch()

    def test_an_archive_source_must_be_https_pinned_and_a_plain_member(self):
        for source in ({'url': 'http://example.invalid/p.tar.bz2', 'sha256': '0' * 64, 'member': 'bin/tool'},
                       {'url': 'https://example.invalid/p.tar.bz2', 'sha256': 'abc', 'member': 'bin/tool'},
                       {'url': 'https://example.invalid/p.tar.bz2', 'sha256': '0' * 64, 'member': '../tool'},
                       {'url': 'https://example.invalid/p.tar.bz2', 'sha256': '0' * 64, 'member': '/bin/tool'},
                       {'url': 'https://example.invalid/p.tar.bz2', 'sha256': '0' * 64}):
            self.manifest['tool'] = sha(b'the tool')
            self.sources['tool'] = source
            self.write()
            with self.assertRaises(ValueError, msg=str(source)):
                self.run_fetch()

    def test_unsafe_manifest_paths_are_rejected(self):
        for name in ('../x', '/x', 'a//b'):
            (self.tmp / 'SHA256SUMS').write_text(f'{sha(b"x")}  {name}\n')
            with self.assertRaises(ValueError, msg=name):
                fv.read_manifest(self.tmp / 'SHA256SUMS')


class RealAarch64Locks(unittest.TestCase):
    """The committed manifest, source map and lock files describe one consistent bundle."""

    locks = ROOT / 'toolchain/aarch64/locks'
    platform = 'linux-aarch64'

    def test_manifest_and_sources_cover_the_same_files(self):
        manifest = fv.read_manifest(self.locks / 'SHA256SUMS')
        sources = json.loads((self.locks / 'sources.json').read_text())
        self.assertEqual(set(manifest), set(sources))

    def test_every_source_is_pinned_https_or_a_repository_file(self):
        sources = json.loads((self.locks / 'sources.json').read_text())
        manifest = fv.read_manifest(self.locks / 'SHA256SUMS')
        for name, source in sources.items():
            if isinstance(source, str) and source.startswith('local:'):
                origin = ROOT / 'toolchain' / source[len('local:'):]
                self.assertEqual(fv.sha256_file(origin), manifest[name], name)
            elif isinstance(source, dict):
                self.assertEqual(set(source), {'url', 'sha256', 'member'}, name)
                self.assertTrue(source['url'].startswith('https://'), name)
                self.assertRegex(source['sha256'], r'^[0-9a-f]{64}$', name)
            else:
                for url in [source] if isinstance(source, str) else source:
                    self.assertTrue(url.startswith('https://'), name)
                    self.assertNotIn('/main/', url, f'{name}: pin a commit or release, not a branch')

    def test_micromamba_comes_from_its_conda_forge_build(self):
        # The release asset at micromamba-releases 2.10.0-0 was replaced on 2026-12-18 with other bytes; conda-forge's
        # build 0 of the same version still holds the pinned executable.
        subdir = self.platform
        self.assertEqual(json.loads((self.locks / 'sources.json').read_text())['micromamba']['url'],
                         f'https://conda.anaconda.org/conda-forge/{subdir}/micromamba-2.10.0-0.tar.bz2')

    def test_libreoffice_has_a_place_that_outlives_its_release(self):
        # The stable folder drops a version once it is old, and each request there goes to another mirror.
        cpu, name = {'linux-64': ('x86_64', 'x86-64'), 'linux-aarch64': ('aarch64', 'aarch64')}[self.platform]
        self.assertEqual(json.loads((self.locks / 'sources.json').read_text())['libreoffice.tar.gz'], [
            f'https://download.documentfoundation.org/libreoffice/stable/26.2.7/deb/{cpu}/LibreOffice_26.2.7_Linux_{name}_deb.tar.gz',
            f'https://downloadarchive.documentfoundation.org/libreoffice/old/26.2.7.3/deb/{cpu}/LibreOffice_26.2.7.3_Linux_{name}_deb.tar.gz'])

    def test_requirement_hashes_are_the_hashes_of_the_listed_files(self):
        manifest = fv.read_manifest(self.locks / 'SHA256SUMS')
        files = {p.rsplit('/', 1)[1]: h for p, h in manifest.items() if p.startswith('wheels/')}
        hashes = set(files.values())
        count = 0
        for line in (self.locks / 'requirements-hashed.txt').read_text().splitlines():
            self.assertRegex(line, r'^[A-Za-z0-9_.-]+==[^ ]+( --hash=sha256:[0-9a-f]{64})+$')
            for digest in line.split('--hash=sha256:')[1:]:
                self.assertIn(digest.strip(), hashes, line)
            count += 1
        self.assertEqual(count, len(files), 'one file per requirement')

    def test_conda_lock_is_an_explicit_list_for_the_platform_with_md5(self):
        lines = (self.locks / 'conda-explicit.txt').read_text().splitlines()
        self.assertIn(f'# platform: {self.platform}', lines)
        self.assertIn('@EXPLICIT', lines)
        urls = [line for line in lines if line.startswith('https://')]
        self.assertGreater(len(urls), 300)
        for url in urls:
            self.assertRegex(url, rf'^https://conda\.anaconda\.org/conda-forge/({self.platform}|noarch)/[^#/ ]+#[0-9a-f]{{32}}$')
        self.assertEqual(len(urls), len(set(urls)))

    def test_architecture_independent_files_match_the_amd64_bundle(self):
        amd64 = fv.read_manifest(ROOT / 'toolchain/locks/SHA256SUMS')
        arm = fv.read_manifest(self.locks / 'SHA256SUMS')
        for name in ('sans.ttf', 'serif.ttf', 'package.json', 'package-lock.json', 'OFL-NotoTC.txt', 'OFL-NotoSerifTC.txt'):
            self.assertEqual(arm[name], amd64[name], name)
        for name in [n for n in amd64 if n.startswith('tessdata/')]:
            self.assertEqual(arm[name], amd64[name], name)
        for name in ('micromamba', 'libreoffice.tar.gz', 'requirements-hashed.txt'):
            self.assertNotEqual(arm[name], amd64[name], f'{name} is architecture-specific')


class RealAmd64Locks(RealAarch64Locks):
    """The audited amd64 bundle can be rebuilt from public sources as well (the same checks, with the amd64 platform)."""

    locks = ROOT / 'toolchain/locks'
    platform = 'linux-64'

    def test_requirement_hashes_are_the_hashes_of_the_listed_files(self):
        manifest = fv.read_manifest(self.locks / 'SHA256SUMS')
        files = {digest for name, digest in manifest.items() if name.startswith('wheels/')}
        listed = set()
        for line in (self.locks / 'requirements-hashed.txt').read_text().splitlines():
            self.assertRegex(line, r'^[A-Za-z0-9_.-]+==[^ ]+( --hash=sha256:[0-9a-f]{64})+$')
            listed.update(digest.strip() for digest in line.split('--hash=sha256:')[1:])
        self.assertEqual(listed, files, 'every listed file is a requirement hash, and the other way round')

    def test_architecture_independent_files_match_the_amd64_bundle(self):
        self.skipTest('this is the amd64 bundle itself')

    def test_jieba_comes_from_its_hash_locked_source_archive(self):
        manifest = fv.read_manifest(self.locks / 'SHA256SUMS')
        self.assertIn('wheels/jieba-0.42.1.tar.gz', manifest)
        self.assertEqual([name for name in manifest if 'jieba' in name and name.endswith('.whl')], [],
                         'PyPI has no jieba wheel; a locally built one cannot be rebuilt from public sources')


if __name__ == '__main__':
    unittest.main()
