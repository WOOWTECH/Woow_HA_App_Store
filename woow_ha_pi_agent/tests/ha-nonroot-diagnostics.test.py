"""Diagnostics keep all ordinary failures, while identity failures stop probes."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('nonroot_verify', ROOT / 'tests/ha-nonroot/verify.py')
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)


class Diagnostics(unittest.TestCase):
    def test_multiple_failures_do_not_hide_later_runtime_seams(self):
        visited = []

        def fail(name, error):
            def probe(context):
                self.assertEqual(context, 'safe')
                visited.append(name)
                raise error
            return probe

        def late(context):
            visited.append('official-provider')
            return {'modelCalls': 0}

        result = verify.diagnose(lambda: 'safe', {
            'preservation': fail('preservation', AssertionError('custom MCP drift')),
            'next-cache': fail('next-cache', PermissionError('disk write denied')),
            'official-provider': late})
        self.assertEqual(visited, ['preservation', 'next-cache', 'official-provider'])
        self.assertFalse(result['success'])
        self.assertTrue(result['hardPrerequisitesPassed'])
        self.assertEqual([s['status'] for s in result['seams'].values()], ['failed', 'failed', 'passed'])

    def test_hard_prerequisite_failure_blocks_every_seam(self):
        visited = []

        def unsafe():
            raise AssertionError('root service UID')

        result = verify.diagnose(unsafe, {'provider': lambda _: visited.append('unsafe')})
        self.assertFalse(result['success'])
        self.assertFalse(result['hardPrerequisitesPassed'])
        self.assertEqual(visited, [])
        self.assertEqual(result['blockedSeams'], ['provider'])

    def test_late_identity_failure_stops_subsequent_probes_without_erasing_failures(self):
        visited = []

        def drift(_):
            raise AssertionError('retained history drift')

        def identity(_):
            raise verify.HardPrerequisiteError('provider UID changed')

        result = verify.diagnose(lambda: {}, {'preservation': drift, 'identity': identity,
            'later': lambda _: visited.append('unsafe')})
        self.assertFalse(result['success'])
        self.assertFalse(result['hardPrerequisitesPassed'])
        self.assertEqual(result['seams']['preservation']['status'], 'failed')
        self.assertEqual(result['blockedSeams'], ['later'])
        self.assertEqual(visited, [])

    def test_explicit_failed_report_is_not_a_pass_and_does_not_stop_collection(self):
        result = verify.diagnose(lambda: {}, {'first': lambda _: {'success': False, 'errors': ['drift']},
            'second': lambda _: {'success': True}})
        self.assertFalse(result['success'])
        self.assertEqual(result['seams']['first']['status'], 'failed')
        self.assertEqual(result['seams']['second']['status'], 'passed')

    def test_preservation_records_auth_custom_mcp_and_missing_history_together(self):
        with tempfile.TemporaryDirectory(prefix='ha-diagnostic-') as temporary:
            data = Path(temporary)
            manifest = {}
            for name in ('auth.json', 'mcp.json', 'history.jsonl'):
                file = data / name
                file.write_text('synthetic-original\n')
                file.chmod(0o600)
                info = file.stat()
                manifest[name] = dict(payload=file.read_text(), ino=info.st_ino, mtime=info.st_mtime_ns, mode=0o600)
            (data / 'auth.json').write_text('synthetic-auth-drift\n')
            (data / 'mcp.json').write_text('synthetic-custom-mcp-drift\n')
            (data / 'history.jsonl').unlink()
            result = verify.preservation({'manifest': manifest}, data)
            self.assertFalse(result['success'])
            errors = result['errors']
            self.assertTrue(any(e['file'] == 'auth.json' and e['contract'] == 'exact bytes' for e in errors))
            self.assertTrue(any(e['file'] == 'mcp.json' and e['contract'] == 'exact bytes' for e in errors))
            self.assertTrue(any(e['file'] == 'history.jsonl' and 'FileNotFoundError' in e['contract'] for e in errors))

    def test_only_all_passed_seams_produce_success(self):
        result = verify.diagnose(lambda: {}, {'a': lambda _: {'uid': 1000}, 'b': lambda _: {'modelCalls': 0}})
        self.assertTrue(result['success'])
        self.assertTrue(result['hardPrerequisitesPassed'])
        self.assertEqual(len(result['seams']), 2)

    def test_unknown_lifecycle_fields_are_not_allowed_as_metadata(self):
        with tempfile.TemporaryDirectory(prefix='ha-diagnostic-') as temporary:
            data = Path(temporary)
            file = data / 'pi-paseo/state.json'
            file.parent.mkdir()
            original = dict(installationId='synthetic-only', enabled=False)
            file.write_text(json.dumps(dict(original, unexpected='drift')))
            info = file.stat()
            manifest = {'pi-paseo/state.json': dict(payload=json.dumps(original), mode=0o600, ino=info.st_ino, mtime=info.st_mtime_ns)}
            result = verify.preservation({'manifest': manifest}, data)
            self.assertFalse(result['success'])
            self.assertTrue(any(e['contract'] == 'unknown lifecycle fields' and e['actual'] == ['unexpected'] for e in result['errors']))


if __name__ == '__main__':
    unittest.main(verbosity=2)
