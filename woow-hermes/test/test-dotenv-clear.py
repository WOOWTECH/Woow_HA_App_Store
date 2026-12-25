"""03-woow-dotenv: a provider key cleared in the options is removed from /opt/data/.env (0.1.20).

Up to 0.1.19 an empty option was skipped, so the key written earlier stayed in .env and Hermes kept
using it (stg 2026-12-24, fix list M-3). Now the key is removed while .env still holds the value the
add-on applied; a key changed in the dashboard since then, or one only ever set there, is kept.
The real script runs with /opt/data and /data moved under a temp root, chown stubbed, real jq.
Only synthetic values.
"""
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'rootfs/etc/cont-init.d/03-woow-dotenv'
KEYS = {'minimax_api_key': 'MINIMAX_API_KEY', 'openrouter_api_key': 'OPENROUTER_API_KEY',
        'github_token': 'GITHUB_TOKEN'}


class Box:
    def __init__(self, root):
        self.root = Path(root)
        self.data = self.root / 'opt/data'
        self.addon = self.root / 'data'
        self.data.mkdir(parents=True)
        self.addon.mkdir(parents=True)
        bindir = self.root / 'bin'
        bindir.mkdir()
        (bindir / 'chown').write_text('#!/bin/sh\nexit 0\n')
        (bindir / 'chown').chmod(0o700)
        text = SCRIPT.read_text().replace('#!/command/with-contenv bash', '#!/bin/bash')
        for old, new in (('DATA=/opt/data', f'DATA={self.data}'), ('APPLIED=/data/applied', f'APPLIED={self.addon}/applied'),
                         ('OPTIONS=/data/options.json', f'OPTIONS={self.addon}/options.json')):
            assert old in text, old
            text = text.replace(old, new)
        self.script = self.root / 'dotenv.sh'
        self.script.write_text(text)
        self.env = dict(os.environ, PATH=f'{bindir}:/usr/bin:/bin')

    def start(self, **options):
        (self.addon / 'options.json').write_text(json.dumps({k: options.get(k, '') for k in KEYS}))
        result = subprocess.run(['/bin/bash', str(self.script)], env=self.env, capture_output=True, text=True, timeout=20)
        assert result.returncode == 0, result.stderr
        return result.stdout + result.stderr

    def dotenv(self):
        path = self.data / '.env'
        if not path.exists():
            return {}
        return dict(line.split('=', 1) for line in path.read_text().splitlines() if '=' in line)

    def edit(self, key, value):
        """What the dashboard does: rewrite one line."""
        path = self.data / '.env'
        lines = [line for line in path.read_text().splitlines() if not line.startswith(f'{key}=')]
        path.write_text('\n'.join(lines + [f'{key}={value}', '']))


class ClearRemoves(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.box = Box(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_set_then_cleared_removes_all_three(self):
        values = {k: f'synthetic-{k}-1' for k in KEYS}
        self.box.start(**values)
        self.assertEqual({KEYS[k]: v for k, v in values.items()}, {k: v for k, v in self.box.dotenv().items() if k in KEYS.values()})
        log = self.box.start()
        for key in KEYS.values():
            self.assertNotIn(key, self.box.dotenv())
            self.assertIn(f'removed {key}', log)
        self.assertEqual(sorted(p.name for p in (self.box.addon / 'applied').iterdir()), [])
        for value in values.values():
            self.assertNotIn(value, log)

    def test_other_lines_stay(self):
        (self.box.data / '.env').write_text('OTHER=keep-me\nAPI_SERVER_KEY=stale\n')
        self.box.start(minimax_api_key='synthetic-m')
        self.box.start()
        self.assertEqual(self.box.dotenv(), {'OTHER': 'keep-me'})

    def test_changed_in_the_dashboard_is_kept(self):
        self.box.start(github_token='synthetic-from-addon')
        self.box.edit('GITHUB_TOKEN', 'synthetic-from-dashboard')
        log = self.box.start()
        self.assertEqual(self.box.dotenv()['GITHUB_TOKEN'], 'synthetic-from-dashboard')
        self.assertIn('kept GITHUB_TOKEN', log)
        self.assertNotIn('synthetic-from-dashboard', log)
        # The add-on no longer claims it: a later empty start does not touch it either.
        self.box.start()
        self.assertEqual(self.box.dotenv()['GITHUB_TOKEN'], 'synthetic-from-dashboard')

    def test_quoted_rewrite_of_the_same_value_still_counts_as_ours(self):
        self.box.start(openrouter_api_key='synthetic-or')
        self.box.edit('OPENROUTER_API_KEY', "'synthetic-or'")
        self.box.start()
        self.assertNotIn('OPENROUTER_API_KEY', self.box.dotenv())

    def test_dashboard_only_key_is_never_touched(self):
        (self.box.data / '.env').write_text('MINIMAX_API_KEY=synthetic-dashboard-only\n')
        log = self.box.start()
        self.assertEqual(self.box.dotenv()['MINIMAX_API_KEY'], 'synthetic-dashboard-only')
        self.assertNotIn('MINIMAX_API_KEY', log)

    def test_upgrade_from_0_1_19_with_the_field_already_cleared(self):
        # 0.1.19 left the applied hash and the .env line behind when the field was cleared.
        (self.box.data / '.env').write_text('MINIMAX_API_KEY=synthetic-old\n')
        (self.box.addon / 'applied').mkdir()
        (self.box.addon / 'applied/minimax_api_key').write_text(hashlib.sha256(b'synthetic-old').hexdigest() + '\n')
        self.box.start()
        self.assertNotIn('MINIMAX_API_KEY', self.box.dotenv())

    def test_unchanged_value_is_not_rewritten_and_new_value_replaces(self):
        self.box.start(minimax_api_key='synthetic-a')
        self.box.edit('MINIMAX_API_KEY', 'synthetic-dashboard')
        self.box.start(minimax_api_key='synthetic-a')
        self.assertEqual(self.box.dotenv()['MINIMAX_API_KEY'], 'synthetic-dashboard')
        self.box.start(minimax_api_key='synthetic-b')
        self.assertEqual(self.box.dotenv()['MINIMAX_API_KEY'], 'synthetic-b')

    def test_mode_0600(self):
        self.box.start(minimax_api_key='synthetic-a')
        self.box.start()
        self.assertEqual(oct((self.box.data / '.env').stat().st_mode & 0o777), '0o600')


if __name__ == '__main__':
    unittest.main()
