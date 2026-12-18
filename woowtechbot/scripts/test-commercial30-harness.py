#!/usr/bin/env python3
"""Offline harness safety checks; not HA, model or commercial acceptance."""
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('commercial30', Path(__file__).with_name('run-commercial30-ha.py'))
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)


class HarnessSafety(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.patch = patch.object(harness, 'PRIVATE', Path(self.tmp.name))
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.state = {'root': '/tmp/wtb-commercial30-00000000-0000-4000-8000-000000000001',
                      'lanes': {}, 'rounds': {'29': {}}, 'originalIds': ['original'], 'originalSessionIds': ['original-session']}

    def write(self, name, value):
        (harness.PRIVATE / name).write_text(json.dumps(value))

    def attachment_attempt(self, attempt, relative_sources):
        attachments = [{'source': source, 'path': f'/data/.openmausbot/attachments/{attempt}-{i}.pdf'}
                       for i, source in enumerate(relative_sources)]
        self.write(f'round-29-attempt-{attempt}.json',
                   {'started_at_ms': 10, 'messages': [{'at': 11, 'attachments': attachments}]})

    def test_successful_bot_ids_survive_later_setup_failure(self):
        calls = []

        def remote(_js, cfg, timeout):
            calls.append(cfg)
            if len(calls) == 1:
                return {'originalIds': ['original'], 'originalSessionIds': ['original-session'], 'fixtures': {}}
            if len(calls) == 4:
                raise RuntimeError('connection unavailable before next creation')
            lane = cfg['name'].split()[-1]
            return {'id': lane, 'name': cfg['name'], 'threadId': lane+'-thread',
                    'toolScope': {'allow': ['native:*', 'mcp:ogb:*', 'mcp:agents:*']},
                    'modelSelection': {'instanceId': 'claude', 'model': 'claude-haiku-5-5'}}

        with patch.object(harness, 'remote', remote), self.assertRaises(RuntimeError):
            harness.setup()
        state = json.loads((harness.PRIVATE / 'state.json').read_text())
        self.assertEqual(set(state['lanes']), {'memory', 'office'})
        self.assertEqual(state['originalIds'], ['original'])

    def test_cleanup_includes_relative_sources_and_later_attempts(self):
        self.write('state.json', self.state)
        self.attachment_attempt(1, ['r06/quote.pdf', 'r07/proposal.docx'])
        self.attachment_attempt(2, [self.state['root']+'/r05/quote.xlsx', 'r09/slides.pptx', 'r19/deliverables.zip'])
        captured = []

        def remote(js, cfg, timeout):
            captured.append(cfg)
            return {'own_attachment_copies_retained': 1}

        with patch.object(harness, 'remote', remote), contextlib.redirect_stdout(io.StringIO()):
            harness.cleanup()
        sources = {a['source'] for a in captured[0]['ownedAttachments']}
        self.assertEqual(len(sources), 5)
        self.assertTrue(all(p.startswith(self.state['root']+'/') for p in sources))
        self.assertEqual(json.loads((harness.PRIVATE/'cleanup.json').read_text())['own_attachment_copies_retained'], 1)

    def test_unexpected_source_or_incomplete_inventory_prevents_remote_cleanup(self):
        for source in ['../outside.pdf', 'r06/quote.pdf']:
            with self.subTest(source=source):
                self.write('state.json', self.state)
                self.attachment_attempt(1, [source])
                with patch.object(harness, 'remote') as remote, self.assertRaises(AssertionError):
                    harness.cleanup()
                remote.assert_not_called()


if __name__ == '__main__':
    unittest.main()
