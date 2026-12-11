"""pi-agent-init calls the Supervisor over the app's own Unix socket (pipeline #328).

The Supervisor identifies an app by its socket (SUPERVISOR_SOCKET) and needs no token there.
A call over TCP with SUPERVISOR_TOKEN makes it log "App ... called the Supervisor API over TCP"
and raise the repair deprecated_tcp_api_request. This runs supervisor_options_post from the
shipped script with a stand-in curl and checks which transport it picks.
"""
import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
INIT = ROOT / 'rootfs/etc/s6-overlay/scripts/pi-agent-init'
DOCKERFILE = ROOT / 'Dockerfile'

CURL = """#!/bin/sh
printf '%s\\n' "$@" > "$CURL_ARGS"
printf 200
"""


class SupervisorSocketTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.tmp = Path(self.dir.name)
        match = re.search(r'^supervisor_options_post\(\) \{\n.*?^\}\n', INIT.read_text(), re.S | re.M)
        self.assertIsNotNone(match, 'harness: supervisor_options_post is gone from pi-agent-init; update this test')
        (self.tmp / 'fn.sh').write_text(match.group(0))
        (self.tmp / 'bin').mkdir()
        (self.tmp / 'bin/curl').write_text(CURL)
        (self.tmp / 'bin/curl').chmod(0o755)
        self.sock = self.tmp / 'supervisor.sock'
        listener = socket.socket(socket.AF_UNIX)
        listener.bind(str(self.sock))
        self.addCleanup(listener.close)

    def post(self, env):
        script = ('set -eu; bashio::log.info() { echo "INFO $*"; }; bashio::log.warning() { echo "WARN $*"; }; '
                  f'. "{self.tmp}/fn.sh"; supervisor_options_post \'{{"ingress_panel": true}}\' posted failed')
        args = self.tmp / 'curl.args'
        args.unlink(missing_ok=True)
        result = subprocess.run(['bash', '-c', script], capture_output=True, text=True, timeout=30,
                                env={'PATH': f'{self.tmp}/bin:{os.environ["PATH"]}', 'CURL_ARGS': str(args), **env})
        return result, (args.read_text().splitlines() if args.exists() else None)

    def test_socket_is_used_without_a_token(self):
        for env in ({'SUPERVISOR_SOCKET': str(self.sock), 'SUPERVISOR_TOKEN': 'fixture-token'},
                    {'SUPERVISOR_SOCKET': str(self.sock)}):
            with self.subTest(token='SUPERVISOR_TOKEN' in env):
                result, args = self.post(env)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn('INFO posted', result.stdout)
                self.assertEqual(args[args.index('--unix-socket') + 1], str(self.sock))
                self.assertIn('http://localhost/addons/self/options', args)
                self.assertFalse(any('Authorization' in a or 'fixture-token' in a for a in args), args)
                self.assertFalse(any('//supervisor' in a for a in args), args)

    def test_tcp_with_token_only_without_a_socket(self):
        for env in ({'SUPERVISOR_TOKEN': 'fixture-token'},
                    {'SUPERVISOR_SOCKET': str(self.tmp / 'missing.sock'), 'SUPERVISOR_TOKEN': 'fixture-token'}):
            with self.subTest(env=sorted(env)):
                result, args = self.post(env)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn('--unix-socket', args)
                self.assertIn('Authorization: Bearer fixture-token', args)
                self.assertIn('http://supervisor/addons/self/options', args)

    def test_neither_socket_nor_token_warns_without_a_call(self):
        result, args = self.post({})
        self.assertEqual(result.returncode, 1)
        self.assertIn('WARN failed (no SUPERVISOR_SOCKET or SUPERVISOR_TOKEN)', result.stdout)
        self.assertIsNone(args)

    def test_image_ships_a_bashio_that_uses_the_socket(self):
        # The base image's banner and every bashio::config call go through bashio's own transport.
        text = DOCKERFILE.read_text()
        self.assertIn('ARG BASHIO_VERSION=v0.20.0', text)
        self.assertIn('transport_args=(--unix-socket "${__BASHIO_SUPERVISOR_SOCKET}")', text)


if __name__ == '__main__':
    unittest.main()
