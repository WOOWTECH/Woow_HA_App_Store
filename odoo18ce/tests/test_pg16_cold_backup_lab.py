"""Lightweight harness tests: no database subprocesses are started."""
import importlib.util
import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
import unittest
from unittest.mock import patch


BASE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('cold_lab', BASE / 'tests/in_image/pg16_cold_backup_lab.py')
lab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lab)
# The production script uses sibling imports.  Supply that path only during
# module loading, independent of which other test happens to be collected.
with patch.object(sys, 'path', [str(BASE / 'tools'), *sys.path]):
    spec = importlib.util.spec_from_file_location('backup', BASE / 'tools/pg17_backup_preflight.py')
    backup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(backup)


class ColdLabTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data = self.root / 'source/data'
        self.share = self.root / 'source/share/odoo_addons'
        (self.data / 'postgres/global').mkdir(parents=True)
        (self.data / 'postgres/PG_VERSION').write_text('16\n')
        (self.data / 'postgres/global/pg_control').write_bytes(b'synthetic control')
        (self.data / 'odoo/filestore').mkdir(parents=True)
        (self.data / 'odoo/filestore/value').write_bytes(b'synthetic file')
        self.share.mkdir(parents=True)
        (self.share / 'module').write_text('synthetic')

    def test_independent_import_restores_sys_path(self):
        script = '''
import runpy, sys
before = sys.path[:]
runpy.run_path(sys.argv[1], run_name='cold_lab_import_probe')
assert sys.path == before, 'test import leaked a tools path'
'''
        result = subprocess.run([sys.executable, '-I', '-c', script, __file__],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_no_acknowledgement_refuses_before_any_subprocess(self):
        with patch.dict(os.environ, {}, clear=True), patch('sys.argv', ['lab']), \
             patch.object(lab.subprocess, 'run', side_effect=AssertionError('subprocess forbidden')):
            with self.assertRaisesRegex(lab.LabFailure, 'acknowledgement'):
                lab.main()

    def test_arguments_are_never_accepted(self):
        with patch.dict(os.environ, {'PG16_SYNTHETIC_LAB': lab.ACK}, clear=True), \
             patch('sys.argv', ['lab', '/some/path']), \
             patch.object(lab.subprocess, 'run', side_effect=AssertionError('subprocess forbidden')):
            with self.assertRaisesRegex(lab.LabFailure, 'no arguments'):
                lab.main()

    def test_generated_archive_passes_real_preflight_and_restores_files(self):
        path = lab.make_archive(self.data, self.share, self.root)
        with path.open('rb') as stream:
            result = backup.verify_archive(stream, path.stat().st_size, lab.SLUG, self.data, self.share, lab.BACKUP)
        self.assertEqual(result['verified_files'], 4)
        dest = self.root / 'restore'
        with path.open('rb') as stream:
            lab.extract_generated(stream, dest)
        self.assertEqual((dest / 'data/odoo/filestore/value').read_bytes(), b'synthetic file')
        self.assertEqual((dest / 'share/odoo_addons/module').read_text(), 'synthetic')

    def test_restoration_limits_and_invalid_members_fail_closed(self):
        for name, kind in (('../escape', 'file'), ('data/link', 'link'), ('data/large', 'large')):
            with self.subTest(kind=kind):
                inner_raw = io.BytesIO()
                with tarfile.open(fileobj=inner_raw, mode='w:gz') as inner:
                    entry = tarfile.TarInfo(name)
                    if kind == 'link':
                        entry.type = tarfile.SYMTYPE
                        entry.linkname = '/outside'
                        inner.addfile(entry)
                    else:
                        entry.size = 2
                        inner.addfile(entry, io.BytesIO(b'xx'))
                outer_path = self.root / (kind + '.tar')
                with tarfile.open(outer_path, 'w') as outer:
                    app = inner_raw.getvalue()
                    entry = tarfile.TarInfo(lab.SLUG + '.tar.gz'); entry.size = len(app)
                    outer.addfile(entry, io.BytesIO(app))
                with patch.object(lab, 'MAX_RESTORE_BYTES', 1 if kind == 'large' else lab.MAX_RESTORE_BYTES):
                    with self.assertRaises(lab.LabFailure):
                        with outer_path.open('rb') as stream:
                            lab.extract_generated(stream, self.root / ('restore-' + kind))
        self.assertFalse((self.root / 'escape').exists())

    def test_preflight_refuses_missing_or_modified_data(self):
        path = lab.make_archive(self.data, self.share, self.root)
        (self.data / 'odoo/filestore/value').write_bytes(b'changed')
        with path.open('rb') as stream, self.assertRaises(backup.Refused):
            backup.verify_archive(stream, path.stat().st_size, lab.SLUG, self.data, self.share, lab.BACKUP)

    def test_same_archive_is_bound_to_preflight_and_each_extraction(self):
        path = lab.make_archive(self.data, self.share, self.root)
        with lab.SyntheticArchive(path) as bound:
            self.assertEqual(bound.sha256, hashlib.sha256(path.read_bytes()).hexdigest())
            with self.assertRaisesRegex(lab.LabFailure, 'preflight required'):
                bound.extract(self.root / 'unverified')
            self.assertEqual(bound.preflight(backup, self.data, self.share), 4)
            bound.extract(self.root / 'one')
            bound.extract(self.root / 'two')
            self.assertEqual((self.root / 'two/data/odoo/filestore/value').read_bytes(), b'synthetic file')
        self.assertFalse((self.root / 'unverified').exists())

    def test_archive_mutated_or_replaced_after_preflight_refuses_extract(self):
        for change in ('mutated', 'replaced'):
            with self.subTest(change=change):
                path = lab.make_archive(self.data, self.share, self.root)
                with lab.SyntheticArchive(path) as bound:
                    bound.preflight(backup, self.data, self.share)
                    if change == 'mutated':
                        with path.open('r+b') as stream:
                            stream.seek(128); stream.write(b'X')
                    else:
                        replacement = self.root / 'replacement'
                        replacement.write_bytes(path.read_bytes())
                        os.replace(replacement, path)
                    with self.assertRaisesRegex(lab.LabFailure, 'archive changed'):
                        bound.extract(self.root / ('restore-' + change))
                    self.assertFalse((self.root / ('restore-' + change)).exists())

    def test_archive_changed_during_preflight_or_extraction_refuses_evidence(self):
        for stage in ('preflight', 'extract'):
            with self.subTest(stage=stage):
                path = lab.make_archive(self.data, self.share, self.root)
                def change():
                    with path.open('ab') as stream:
                        stream.write(b'changed')
                class ChangingPreflight:
                    def verify_archive(self, *args):
                        result = backup.verify_archive(*args)
                        change()
                        return result
                with lab.SyntheticArchive(path) as bound:
                    if stage == 'preflight':
                        with self.assertRaisesRegex(lab.LabFailure, 'archive changed'):
                            bound.preflight(ChangingPreflight(), self.data, self.share)
                        self.assertFalse(bound.verified)
                    else:
                        bound.preflight(backup, self.data, self.share)
                        real_extract = lab.extract_generated
                        def patched(stream, dest):
                            real_extract(stream, dest)
                            change()
                        with patch.object(lab, 'extract_generated', side_effect=patched):
                            with self.assertRaisesRegex(lab.LabFailure, 'archive changed'):
                                bound.extract(self.root / 'partial')

    def test_bound_archive_refuses_links_nonprivate_and_oversized(self):
        path = lab.make_archive(self.data, self.share, self.root)
        link = self.root / 'link'; link.symlink_to(path)
        with self.assertRaises(OSError):
            with lab.SyntheticArchive(link):
                pass
        hardlink = self.root / 'hardlink'; os.link(path, hardlink)
        with self.assertRaisesRegex(lab.LabFailure, 'not private'):
            with lab.SyntheticArchive(path):
                pass
        hardlink.unlink()
        path.chmod(0o644)
        with self.assertRaisesRegex(lab.LabFailure, 'not private'):
            with lab.SyntheticArchive(path):
                pass
        path.chmod(0o600)
        with patch.object(lab, 'MAX_ARCHIVE_BYTES', 1):
            with self.assertRaisesRegex(lab.LabFailure, 'not private'):
                with lab.SyntheticArchive(path):
                    pass

    def test_invalid_preflight_receipt_cannot_enable_extraction(self):
        path = lab.make_archive(self.data, self.share, self.root)
        class InvalidPreflight:
            def verify_archive(self, *_args):
                return {'verified_files': True, 'addon': lab.SLUG}
        with lab.SyntheticArchive(path) as bound:
            bound.preflight(backup, self.data, self.share)
            with self.assertRaisesRegex(lab.LabFailure, 'invalid result'):
                bound.preflight(InvalidPreflight(), self.data, self.share)
            with self.assertRaisesRegex(lab.LabFailure, 'preflight required'):
                bound.extract(self.root / 'restore')

    def test_mock_pg_orchestration_produces_only_scoped_evidence(self):
        work = self.root / 'synthetic-lab'; work.mkdir()
        calls = []
        def fake_run(args, **_kwargs):
            command = Path(args[0]).name
            if command == 'postgres':
                return 'postgres (PostgreSQL) 16.15 (synthetic test)'
            if command == 'initdb':
                cluster = Path(args[2])
                (cluster / 'global').mkdir(parents=True)
                (cluster / 'global/pg_control').write_bytes(b'synthetic')
                (cluster / 'PG_VERSION').write_text('16\n')
                return ''
            raise AssertionError(command)
        def fake_psql(_sock, _db, sql):
            if sql.startswith('SELECT id, value'): return '1|synthetic alpha\n2|synthetic beta'
            if sql.startswith('SELECT last_value'): return '50|t'
            if sql.startswith('SELECT name, digest'):
                return lab.ATTACHMENT[:2] + '/' + lab.ATTACHMENT + '|' + lab.ATTACHMENT + '|' + str(len(lab.PAYLOAD))
            return ''
        def fake_ctl(cluster, _sock, action):
            calls.append((str(cluster), action))
        with patch.object(lab, 'run', side_effect=fake_run), \
             patch.object(lab, 'ctl', side_effect=fake_ctl), \
             patch.object(lab, 'psql', side_effect=fake_psql), \
             patch.object(lab, 'assert_cold'), patch.object(lab, 'check_damaged_cluster'), \
             patch.object(lab, 'load_preflight', return_value=(backup, 'c' * 64)), \
             patch.object(lab, 'file_digest', return_value='a' * 64), redirect_stdout(io.StringIO()):
            result = lab.exercise(work)
        self.assertEqual([action for _, action in calls], ['start', 'stop', 'start', 'stop'])
        self.assertEqual(result['scope'], 'synthetic-lab-only')
        self.assertIs(result['authorizes_migration'], False)
        self.assertEqual(result['archive_sha256'], hashlib.sha256((work / 'backup.tar').read_bytes()).hexdigest())
        self.assertEqual(result['postgres_version'], '16.15')
        self.assertIn('restored_pg16_stopped', result['checks'])

    def test_evidence_emitted_only_after_cleanup_success(self):
        result = {'schema': 'synthetic-pg16-cold-restore-v1', 'authorizes_migration': False}
        for cleanup_ok in (True, False):
            with self.subTest(cleanup_ok=cleanup_ok):
                work = self.root / ('work-' + str(cleanup_ok)); work.mkdir()
                output, errors = io.StringIO(), io.StringIO()
                with patch.object(lab, 'require_isolation'), \
                     patch.object(lab.tempfile, 'mkdtemp', return_value=str(work)), \
                     patch.object(lab, 'exercise', return_value=result), \
                     patch.object(lab, 'cleanup_clusters', return_value=cleanup_ok), \
                     redirect_stdout(output), redirect_stderr(errors):
                    if cleanup_ok:
                        lab.main()
                        self.assertIn('SYNTHETIC_LAB_EVIDENCE ', output.getvalue())
                        self.assertIn('"authorizes_migration":false', output.getvalue())
                    else:
                        with self.assertRaisesRegex(lab.LabFailure, 'cleanup incomplete'):
                            lab.main()
                        self.assertNotIn('SYNTHETIC_LAB_EVIDENCE ', output.getvalue())
                        self.assertTrue(work.exists())

    def test_failed_database_check_never_emits_evidence(self):
        work = self.root / 'work'; work.mkdir()
        output = io.StringIO()
        with patch.object(lab, 'require_isolation'), \
             patch.object(lab.tempfile, 'mkdtemp', return_value=str(work)), \
             patch.object(lab, 'exercise', side_effect=lab.LabFailure('restored rows mismatch')), \
             patch.object(lab, 'cleanup_clusters', return_value=True), redirect_stdout(output):
            with self.assertRaisesRegex(lab.LabFailure, 'restored rows mismatch'):
                lab.main()
        self.assertNotIn('SYNTHETIC_LAB_EVIDENCE ', output.getvalue())
        self.assertFalse(work.exists())

    def test_scratch_removal_failure_never_emits_evidence(self):
        work = self.root / 'work'; work.mkdir()
        output = io.StringIO()
        with patch.object(lab, 'require_isolation'), \
             patch.object(lab.tempfile, 'mkdtemp', return_value=str(work)), \
             patch.object(lab, 'exercise', return_value={'authorizes_migration': False}), \
             patch.object(lab, 'cleanup_clusters', return_value=True), \
             patch.object(lab.shutil, 'rmtree', side_effect=OSError('synthetic cleanup failure')), \
             redirect_stdout(output):
            with self.assertRaisesRegex(OSError, 'synthetic cleanup failure'):
                lab.main()
        self.assertNotIn('SYNTHETIC_LAB_EVIDENCE ', output.getvalue())
        self.assertTrue(work.exists())

    def test_cold_check_refuses_pid_and_unclean_state_without_starting_pg(self):
        cluster = self.data / 'postgres'
        pid = cluster / 'postmaster.pid'
        pid.write_text('synthetic')
        with patch.object(lab, 'run', side_effect=AssertionError('must not inspect a running cluster')):
            with self.assertRaisesRegex(lab.LabFailure, 'postmaster PID'):
                lab.assert_cold(cluster)
        pid.unlink()
        with patch.object(lab, 'run', return_value='Database cluster state: in production'):
            with self.assertRaisesRegex(lab.LabFailure, 'cleanly'):
                lab.assert_cold(cluster)
        with patch.object(lab, 'run', return_value='Database cluster state: shut down'):
            lab.assert_cold(cluster)

    def test_pid_file_states_are_fail_closed(self):
        cluster = self.data / 'postgres'
        pidfile = cluster / 'postmaster.pid'
        self.assertEqual(lab.pid_status(cluster), ('absent', None))
        pidfile.write_text('12345\n%s\n' % cluster)
        for proc, expected in (('stale', ('stale', None)), ('present', ('present', 12345)),
                               ('unknown', ('unknown', None))):
            with self.subTest(proc=proc), patch.object(lab, 'process_status', return_value=proc):
                self.assertEqual(lab.pid_status(cluster), expected)
        for bad in ('', '1\n%s\n' % cluster, '12345\n/other\n', 'bad\n%s\n' % cluster):
            pidfile.write_text(bad)
            self.assertEqual(lab.pid_status(cluster), ('unknown', None))
        pidfile.unlink()
        pidfile.symlink_to('/etc/passwd')
        self.assertEqual(lab.pid_status(cluster), ('unknown', None))

    def test_zombie_and_missing_processes_are_stale(self):
        for contents, expected in ((b'123 (synthetic) Z 1 0', 'stale'),
                                   (b'123 (name with ) chars) S 1 0', 'present'),
                                   (b'broken', 'unknown')):
            with self.subTest(expected=expected), patch('builtins.open', return_value=io.BytesIO(contents)):
                self.assertEqual(lab.process_status(123), expected)
        with patch('builtins.open', side_effect=FileNotFoundError):
            self.assertEqual(lab.process_status(123), 'stale')
        with patch('builtins.open', side_effect=PermissionError):
            self.assertEqual(lab.process_status(123), 'unknown')

    def test_expected_damaged_start_accepts_stale_pid_only_after_control_evidence(self):
        cluster = self.data / 'postgres'
        sock = self.root / 'sock'; sock.mkdir()
        def fail_start(*_args):
            (sock / 'postgres.log').write_text('synthetic pg_control error')
            raise lab.CommandFailure('pg_ctl', 1)
        for state in ('stale', 'absent'):
            with self.subTest(state=state), \
                 patch.object(lab, 'run', side_effect=lab.CommandFailure('pg_controldata', 1)), \
                 patch.object(lab, 'ctl', side_effect=fail_start), \
                 patch.object(lab, 'pid_status', return_value=(state, None)), \
                 redirect_stdout(io.StringIO()):
                lab.check_damaged_cluster(cluster, sock)
        with patch.object(lab, 'run', side_effect=lab.CommandFailure('pg_controldata', 1)), \
             patch.object(lab, 'ctl', side_effect=fail_start), \
             patch.object(lab, 'pid_status', return_value=('present', 12345)), \
             redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(lab.LabFailure, 'not safely resolved'):
                lab.check_damaged_cluster(cluster, sock)
        with patch.object(lab, 'run', side_effect=lab.CommandFailure('pg_controldata', 1)), \
             patch.object(lab, 'ctl', side_effect=lab.CommandFailure('pg_ctl', 1)), \
             redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(lab.LabFailure, 'unconfirmed reason'):
                lab.check_damaged_cluster(cluster, sock)

    def test_cleanup_never_signals_stale_or_unknown_pid(self):
        states = [('stale', None), ('absent', None), ('unknown', None), ('absent', None)]
        with patch.object(lab, 'pid_status', side_effect=states), \
             patch.object(lab, 'stop_verified_process', side_effect=AssertionError('must not signal')), \
             redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertFalse(lab.cleanup_clusters(self.root))

    def test_pidfd_stop_requires_matching_uid_executable_and_cluster(self):
        cluster = self.data / 'postgres'
        proc = SimpleNamespace(st_uid=os.geteuid(), st_dev=1, st_ino=1)
        executable = SimpleNamespace(st_uid=os.geteuid(), st_dev=2, st_ino=2)
        directory = SimpleNamespace(st_uid=os.geteuid(), st_dev=3, st_ino=3)
        def fake_stat(path):
            name = str(path)
            if name == '/proc/12345': return proc
            if name in ('/proc/12345/exe', str(lab.BIN / 'postgres')): return executable
            if name in ('/proc/12345/cwd', str(cluster)): return directory
            raise AssertionError(name)
        with patch.object(lab.os, 'pidfd_open', return_value=42, create=True), \
             patch.object(lab.os, 'close'), patch.object(lab.os, 'stat', side_effect=fake_stat), \
             patch.object(lab.signal, 'pidfd_send_signal', create=True) as send, \
             patch.object(lab.select, 'select', return_value=([42], [], [])), \
             patch.object(lab, 'pid_status', return_value=('stale', None)):
            self.assertTrue(lab.stop_verified_process(cluster, 12345))
            send.assert_called_once_with(42, lab.signal.SIGINT, None, 0)
        other = SimpleNamespace(st_uid=os.geteuid() + 1, st_dev=1, st_ino=1)
        proc = other
        with patch.object(lab.os, 'pidfd_open', return_value=42, create=True), \
             patch.object(lab.os, 'close'), patch.object(lab.os, 'stat', side_effect=fake_stat), \
             patch.object(lab.signal, 'pidfd_send_signal', create=True) as send:
            self.assertFalse(lab.stop_verified_process(cluster, 12345))
            send.assert_not_called()

        for changed_part in ('executable', 'directory'):
            proc = SimpleNamespace(st_uid=os.geteuid(), st_dev=1, st_ino=1)
            def mismatch_stat(path):
                name = str(path)
                if name == '/proc/12345': return proc
                if name == '/proc/12345/exe' and changed_part == 'executable':
                    return SimpleNamespace(st_dev=77, st_ino=77)
                if name == '/proc/12345/cwd' and changed_part == 'directory':
                    return SimpleNamespace(st_dev=77, st_ino=77)
                if name in ('/proc/12345/exe', str(lab.BIN / 'postgres')): return executable
                if name in ('/proc/12345/cwd', str(cluster)): return directory
                raise AssertionError(name)
            with self.subTest(changed_part=changed_part), \
                 patch.object(lab.os, 'pidfd_open', return_value=42, create=True), \
                 patch.object(lab.os, 'close'), patch.object(lab.os, 'stat', side_effect=mismatch_stat), \
                 patch.object(lab.signal, 'pidfd_send_signal', create=True) as send:
                self.assertFalse(lab.stop_verified_process(cluster, 12345))
                send.assert_not_called()

    def test_pidfd_wait_timeout_is_not_reported_as_cleanup_success(self):
        cluster = self.data / 'postgres'
        item = SimpleNamespace(st_uid=os.geteuid(), st_dev=1, st_ino=1)
        with patch.object(lab.os, 'pidfd_open', return_value=42, create=True), \
             patch.object(lab.os, 'close'), patch.object(lab.os, 'stat', return_value=item), \
             patch.object(lab.signal, 'pidfd_send_signal', create=True), \
             patch.object(lab.select, 'select', return_value=([], [], [])):
            self.assertFalse(lab.stop_verified_process(cluster, 12345))

    def test_cleanup_failure_does_not_mask_original_failure(self):
        work = self.root / 'work'; work.mkdir()
        errors = io.StringIO()
        with patch.object(lab, 'require_isolation'), patch.object(lab.tempfile, 'mkdtemp', return_value=str(work)), \
             patch.object(lab, 'exercise', side_effect=lab.LabFailure('original failure')), \
             patch.object(lab, 'cleanup_clusters', return_value=False), redirect_stderr(errors):
            with self.assertRaisesRegex(lab.LabFailure, '^original failure$'):
                lab.main()
        self.assertIn('cleanup incomplete', errors.getvalue())
        self.assertTrue(work.is_dir())


if __name__ == '__main__':
    unittest.main()
