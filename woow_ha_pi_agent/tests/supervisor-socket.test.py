"""pi-agent-init calls the Supervisor over the app's own Unix socket (pipeline #328).

It also turns the sidebar panel on only when /addons/self/info says it is off (pipeline #389):
a POST of ingress_panel=true while the panel is on makes HA Core log "Overwriting panel" at ERROR.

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


# Stand-in curl for the panel tests: one line of arguments per call (joined by \x1f,
# so an argument with spaces stays one), the info body for /addons/self/info, 200 otherwise.
PANEL_CURL = """#!/bin/bash
(IFS=$'\\x1f'; printf '%s\\n' "$*") >> "$CURL_CALLS"
for a in "$@"; do
  case "$a" in */addons/self/info) printf '%s' "$INFO_BODY"; exit 0 ;; esac
done
printf 200
"""


def function(name):
    match = re.search(r'^' + name + r'\(\) \{\n.*?^\}\n', INIT.read_text(), re.S | re.M)
    assert match, f'harness: {name} is gone from pi-agent-init; update this test'
    return match.group(0)


class IngressPanelOnceTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.tmp = Path(self.dir.name)
        (self.tmp / 'fn.sh').write_text(''.join(function(n) for n in
            ('supervisor_options_post', 'supervisor_ingress_panel', 'ensure_ingress_panel')))
        (self.tmp / 'bin').mkdir()
        (self.tmp / 'bin/curl').write_text(PANEL_CURL)
        (self.tmp / 'bin/curl').chmod(0o755)
        self.sock = self.tmp / 'supervisor.sock'
        listener = socket.socket(socket.AF_UNIX)
        listener.bind(str(self.sock))
        self.addCleanup(listener.close)

    def run_init(self, info_body, env=None):
        env = {'SUPERVISOR_SOCKET': str(self.sock), 'SUPERVISOR_TOKEN': 'fixture-token'} if env is None else env
        script = ('set -eu; bashio::log.info() { echo "INFO $*"; }; bashio::log.warning() { echo "WARN $*"; }; '
                  'bashio::log.error() { echo "ERROR $*"; }; '
                  f'. "{self.tmp}/fn.sh"; ensure_ingress_panel; echo done')
        calls = self.tmp / 'curl.calls'
        calls.unlink(missing_ok=True)
        result = subprocess.run(['bash', '-c', script], capture_output=True, text=True, timeout=30,
                                env={'PATH': f'{self.tmp}/bin:{os.environ["PATH"]}', 'CURL_CALLS': str(calls),
                                     'INFO_BODY': info_body, **env})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('done', result.stdout)
        self.assertNotIn('ERROR', result.stdout)
        lines = calls.read_text().splitlines() if calls.exists() else []
        return result, [line.split('\x1f') for line in lines]

    def split(self, calls):
        info = [c for c in calls if any(a.endswith('/addons/self/info') for a in c)]
        posts = [c for c in calls if 'POST' in c]
        self.assertEqual(len(info) + len(posts), len(calls), calls)
        return info, posts

    def assert_info_over_socket(self, info):
        self.assertEqual(len(info), 1, info)
        call = info[0]
        self.assertEqual(call[call.index('--unix-socket') + 1], str(self.sock))
        self.assertIn('http://localhost/addons/self/info', call)
        self.assertNotIn('POST', call)
        self.assertFalse(any('Authorization' in a or 'fixture-token' in a for a in call), call)

    def test_panel_on_sends_no_post(self):
        result, calls = self.run_init('{"result": "ok", "data": {"slug": "x", "ingress_panel": true}}')
        info, posts = self.split(calls)
        self.assert_info_over_socket(info)
        self.assertEqual(posts, [])
        self.assertIn('INFO Sidebar panel already enabled', result.stdout)
        self.assertNotIn('WARN', result.stdout)

    def test_panel_off_posts_once(self):
        result, calls = self.run_init('{"result": "ok", "data": {"slug": "x", "ingress_panel": false}}')
        info, posts = self.split(calls)
        self.assert_info_over_socket(info)
        self.assertEqual(len(posts), 1, posts)
        post = posts[0]
        self.assertIn('{"ingress_panel": true}', post)
        self.assertEqual(post[post.index('--unix-socket') + 1], str(self.sock))
        self.assertIn('http://localhost/addons/self/options', post)
        self.assertFalse(any('Authorization' in a for a in post), post)
        self.assertIn('INFO Sidebar panel enabled via Supervisor API', result.stdout)
        self.assertNotIn('WARN', result.stdout)

    def test_unreadable_state_warns_without_post(self):
        for body in ('<html>502 Bad Gateway</html>', '', '{"result": "ok", "data": {"slug": "x"}}',
                     '{"result": "ok", "data": {"ingress_panel": "true"}}', '{"result": "error", "data": null}'):
            with self.subTest(body=body):
                result, calls = self.run_init(body)
                info, posts = self.split(calls)
                self.assert_info_over_socket(info)
                self.assertEqual(posts, [])
                self.assertIn('WARN Could not read the sidebar panel state from the Supervisor', result.stdout)

    def test_info_falls_back_to_tcp_with_token_only_without_a_socket(self):
        result, calls = self.run_init('{"data": {"ingress_panel": true}}', env={'SUPERVISOR_TOKEN': 'fixture-token'})
        info, posts = self.split(calls)
        self.assertEqual(len(info), 1)
        self.assertNotIn('--unix-socket', info[0])
        self.assertIn('Authorization: Bearer fixture-token', info[0])
        self.assertIn('http://supervisor/addons/self/info', info[0])
        self.assertEqual(posts, [])

    def test_neither_socket_nor_token_warns_without_a_call(self):
        result, calls = self.run_init('{"data": {"ingress_panel": false}}', env={})
        self.assertEqual(calls, [])
        self.assertIn('WARN Could not read the sidebar panel state', result.stdout)

    def test_init_calls_ensure_not_a_blind_post(self):
        text = INIT.read_text()
        self.assertEqual(len(re.findall(r'^ensure_ingress_panel$', text, re.M)), 1)
        self.assertEqual(text.count('\'{"ingress_panel": true}\''), 1)
        self.assertNotIn('bashio::addon', function('supervisor_ingress_panel'))


if __name__ == '__main__':
    unittest.main()
