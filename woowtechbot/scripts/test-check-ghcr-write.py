#!/usr/bin/env python3
"""scripts/check-ghcr-write.py against a local stand-in for ghcr.io, and its wiring in image-publish.yml."""
import base64
import http.server
import importlib.util
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('check_ghcr_write', ROOT / 'scripts/check-ghcr-write.py')
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)

GITHUB_TOKEN = 'workflow-token-TESTONLY-0123456789abcdef'
REGISTRY_TOKEN = 'registry-bearer-TESTONLY-9876543210'
LOCATION = '/v2/owner/name/blobs/uploads/0f1e2d3c?_state=abc'
DENIED_WRITE = {'errors': [{'code': 'DENIED', 'message': 'permission_denied: write_package'}]}
DENIED_ACCESS = {'errors': [{'code': 'DENIED', 'message': 'requested access to the resource is denied'}]}
ENV = {'GITHUB_TOKEN': GITHUB_TOKEN, 'GITHUB_ACTOR': 'someone', 'GITHUB_REPOSITORY': 'Owner/Repo',
       'GITHUB_REPOSITORY_OWNER': 'Owner'}


class Registry:
    """A local stand-in for ghcr.io. Each route has a list of scripted answers (status, headers, body); they are used
    in order and the last one repeats. Every request is recorded."""

    def __init__(self, token=None, upload=None):
        self.routes = {'token': token or [(200, {}, {'token': REGISTRY_TOKEN})],
                       'upload': upload or [(202, {'Location': LOCATION}, b'')]}
        self.requests = []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def handle_any(self):
                outer.requests.append({'method': self.command, 'path': self.path,
                                       'authorization': self.headers.get('Authorization', '')})
                if self.path.startswith('/token'):
                    route = 'token'
                elif self.command == 'POST' and self.path.endswith('/blobs/uploads/'):
                    route = 'upload'
                else:
                    route = None
                answers = outer.routes.get(route)
                if answers is None:
                    status, headers, body = 404, {}, b''
                else:
                    seen = sum(1 for r in outer.requests if outer.route_of(r) == route)
                    status, headers, body = answers[min(seen, len(answers)) - 1]
                if isinstance(body, (dict, list)):
                    body = json.dumps(body).encode()
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = do_DELETE = do_PUT = do_PATCH = do_HEAD = handle_any

            def log_message(self, *args):
                pass

        self.httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.httpd.daemon_threads = True
        self.url = f'http://127.0.0.1:{self.httpd.server_port}'
        threading.Thread(target=self.httpd.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()

    @staticmethod
    def route_of(request):
        if request['path'].startswith('/token'):
            return 'token'
        if request['method'] == 'POST' and request['path'].endswith('/blobs/uploads/'):
            return 'upload'
        return None

    def count(self, route):
        return sum(1 for r in self.requests if self.route_of(r) == route)

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class GhcrWriteCheck(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(check, 'RETRY_DELAY', 0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def registry(self, **routes):
        registry = Registry(**routes)
        self.addCleanup(registry.close)
        return registry

    def run_check(self, registry, mode='publish', image='ghcr.io/owner/name', env=None, owner_type='', url=None):
        out = io.StringIO()
        argv = ['--image', image, '--mode', mode, '--registry-url', url or registry.url]
        if owner_type:
            argv += ['--owner-type', owner_type]
        code = check.main(argv, {**ENV, **(env or {})}, out)
        return code, out.getvalue()

    def assertNoSecrets(self, text):
        for secret in (GITHUB_TOKEN, REGISTRY_TOKEN, base64.b64encode(f'someone:{GITHUB_TOKEN}'.encode()).decode()):
            self.assertNotIn(secret, text)

    # --- a package the token may write ---

    def test_writable_package_passes_after_two_requests_and_sends_nothing_else(self):
        registry = self.registry()
        code, text = self.run_check(registry)
        self.assertEqual(code, 0)
        self.assertIn('GHCR write check passed', text)
        self.assertIn('upload request: HTTP 202', text)
        self.assertIn('nothing was published', text)
        self.assertEqual([(r['method'], registry.route_of(r)) for r in registry.requests],
                         [('GET', 'token'), ('POST', 'upload')])   # the Location of the new upload is not followed
        self.assertNoSecrets(text)

    def test_requests_are_what_docker_push_sends_first(self):
        registry = self.registry()
        self.run_check(registry)
        token, upload = registry.requests
        self.assertIn('service=ghcr.io', token['path'])
        self.assertIn('scope=repository%3Aowner%2Fname%3Apush%2Cpull', token['path'])
        self.assertEqual(base64.b64decode(token['authorization'].removeprefix('Basic ')).decode(),
                         f'someone:{GITHUB_TOKEN}')
        self.assertEqual(upload['path'], '/v2/owner/name/blobs/uploads/')
        self.assertEqual(upload['authorization'], f'Bearer {REGISTRY_TOKEN}')

    def test_nothing_is_ever_completed_or_written(self):
        registry = self.registry()
        self.run_check(registry)
        self.assertEqual({r['method'] for r in registry.requests}, {'GET', 'POST'})
        source = (ROOT / 'scripts/check-ghcr-write.py').read_text()
        for forbidden in ("'PUT'", "'PATCH'", "'DELETE'", '/manifests/', 'subprocess', 'os.system', 'docker login'):
            self.assertFalse(forbidden in source, forbidden)

    def test_the_workflow_token_goes_only_to_the_token_endpoint(self):
        registry = self.registry()
        self.run_check(registry)
        for request in registry.requests[1:]:
            self.assertNotIn('Basic', request['authorization'])
            self.assertNotIn(GITHUB_TOKEN, request['authorization'])

    def test_the_location_of_the_new_upload_is_never_followed(self):
        other = self.registry()
        registry = self.registry(upload=[(202, {'Location': other.url + LOCATION}, b'')])
        code, text = self.run_check(registry)
        self.assertEqual(code, 0)
        self.assertEqual(other.requests, [])
        self.assertEqual(registry.count('upload'), 1)
        self.assertIn('the unused upload is left to expire', text)

    # --- refusals: the 2026-12-08 failure and its neighbours ---

    def test_refused_upload_is_the_december_eighth_failure_and_stops_a_publish(self):
        registry = self.registry(upload=[(403, {}, DENIED_WRITE)])
        code, text = self.run_check(registry)
        self.assertEqual(code, 1)
        self.assertIn('permission_denied: write_package', text)
        self.assertIn('upload request: HTTP 403 DENIED', text)
        self.assertNoSecrets(text)

    def test_explanation_is_in_both_languages_and_names_the_fix(self):
        registry = self.registry(upload=[(403, {}, DENIED_WRITE)])
        _, text = self.run_check(registry)
        for needle in ('GHCR 寫入權限檢查沒有通過', '已在建置之前停止', '只有套件擁有者能做', 'Manage Actions access',
                       '角色選「Write」', 'GHCR write check failed', 'stopped before the build',
                       'only the package owner can do it', 'give it the role "Write"', 'Owner/Repo',
                       'https://github.com/users/Owner/packages/container/name/settings',
                       'https://github.com/orgs/Owner/packages/container/name/settings'):
            self.assertIn(needle, text)
        self.assertLess(text.index('GHCR 寫入權限檢查沒有通過'), text.index('GHCR write check failed'))
        self.assertIn('::error title=GHCR write check failed::', text)

    def test_the_settings_url_follows_the_owner_type(self):
        denied = {'upload': [(403, {}, DENIED_WRITE)]}
        _, user = self.run_check(self.registry(**denied), owner_type='User')
        self.assertIn('/users/Owner/packages/container/name/settings', user)
        self.assertNotIn('/orgs/', user)
        _, org = self.run_check(self.registry(**denied), owner_type='Organization')
        self.assertIn('/orgs/Owner/packages/container/name/settings', org)
        self.assertNotIn('/users/', org)

    def test_refused_token_request_stops_a_publish(self):
        registry = self.registry(token=[(403, {}, DENIED_ACCESS)])
        code, text = self.run_check(registry)
        self.assertEqual(code, 1)
        self.assertIn('token request: HTTP 403 DENIED - requested access to the resource is denied', text)
        self.assertEqual(registry.count('upload'), 0)

    def test_rejected_credentials_stop_a_publish_and_mention_the_permission(self):
        registry = self.registry(token=[(401, {}, {'errors': [{'code': 'UNAUTHORIZED', 'message': 'bad'}]})])
        code, text = self.run_check(registry)
        self.assertEqual(code, 1)
        self.assertIn('token request: HTTP 401 UNAUTHORIZED', text)
        self.assertIn('permissions: packages: write', text)

    def test_refused_upload_with_401_stops_a_publish(self):
        registry = self.registry(upload=[(401, {}, {'errors': [{'code': 'UNAUTHORIZED', 'message': 'no'}]})])
        code, _ = self.run_check(registry)
        self.assertEqual(code, 1)

    def test_a_dry_run_is_only_warned(self):
        registry = self.registry(upload=[(403, {}, DENIED_WRITE)])
        code, text = self.run_check(registry, mode='dry-run')
        self.assertEqual(code, 0)
        self.assertIn('::warning title=GHCR write check would fail a publish::', text)
        self.assertNotIn('::error', text)
        self.assertIn('乾跑', text)
        self.assertIn('This is a dry run', text)
        self.assertIn('confirm=PUBLISH', text)

    # --- anything else must not stop a release ---

    def test_unexpected_upload_status_is_inconclusive(self):
        registry = self.registry(upload=[(404, {}, {'errors': [{'code': 'NAME_UNKNOWN', 'message': 'x'}]})])
        code, text = self.run_check(registry)
        self.assertEqual(code, 0)
        self.assertIn('inconclusive (upload request: HTTP 404)', text)
        self.assertIn('::warning title=GHCR write check inconclusive::', text)

    def test_server_errors_are_retried_and_then_inconclusive(self):
        registry = self.registry(token=[(500, {}, b'')])
        code, text = self.run_check(registry)
        self.assertEqual(code, 0)
        self.assertEqual(registry.count('token'), check.ATTEMPTS)
        self.assertIn('inconclusive (token request: HTTP 500)', text)

    def test_a_server_error_that_clears_is_retried_into_success(self):
        registry = self.registry(token=[(503, {}, b''), (200, {}, {'token': REGISTRY_TOKEN})])
        code, text = self.run_check(registry)
        self.assertEqual(code, 0)
        self.assertEqual(registry.count('token'), 2)
        self.assertIn('GHCR write check passed', text)

    def test_a_refusal_is_not_retried(self):
        registry = self.registry(upload=[(403, {}, DENIED_WRITE)])
        self.run_check(registry)
        self.assertEqual(registry.count('upload'), 1)

    def test_no_answer_is_inconclusive(self):
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            closed = probe.getsockname()[1]
        code, text = self.run_check(None, url=f'http://127.0.0.1:{closed}')
        self.assertEqual(code, 0)
        self.assertIn('inconclusive (token request: no answer)', text)

    def test_unreadable_token_answer_is_inconclusive(self):
        for body in (b'not json', b'{}', b'[]', json.dumps({'token': ''}).encode(), json.dumps({'token': 7}).encode(),
                     json.dumps({'token': 'a\n::error title=forged::x'}).encode(), json.dumps({'token': 'a\n::error::forged'}).encode(),
                     json.dumps({'token': 'a\r::error::forged'}).encode(), json.dumps({'token': 'a forged'}).encode()):
            registry = self.registry(token=[(200, {}, body)])
            code, text = self.run_check(registry)
            self.assertEqual(code, 0, body)
            self.assertIn('inconclusive (token request: HTTP 200)', text)
            self.assertNotIn('forged', text)
            self.assertEqual(registry.count('upload'), 0)

    def test_access_token_is_accepted_as_the_token_field(self):
        registry = self.registry(token=[(200, {}, {'access_token': REGISTRY_TOKEN})])
        code, text = self.run_check(registry)
        self.assertEqual(code, 0)
        self.assertIn('GHCR write check passed', text)

    def test_redirects_are_not_followed(self):
        other = self.registry()
        registry = self.registry(token=[(302, {'Location': other.url + '/token'}, b'')])
        code, text = self.run_check(registry)
        self.assertEqual(code, 0)
        self.assertEqual(other.requests, [])
        self.assertIn('inconclusive (token request: HTTP 302)', text)

    # --- nothing secret or hostile is printed ---

    def test_tokens_are_masked_even_when_the_registry_echoes_them(self):
        echo = {'errors': [{'code': 'DENIED', 'message': f'token {REGISTRY_TOKEN} / {GITHUB_TOKEN} refused'}]}
        registry = self.registry(upload=[(403, {}, echo)])
        code, text = self.run_check(registry)
        self.assertEqual(code, 1)
        self.assertNoSecrets(text)
        self.assertIn('token *** / *** refused', text)

    def test_the_chinese_text_cannot_crash_a_runner_that_prints_ascii_only(self):
        registry = self.registry(upload=[(403, {}, DENIED_WRITE)])
        env = {'PATH': os.environ.get('PATH', ''), **ENV, 'PYTHONIOENCODING': 'ascii'}   # no GITHUB_STEP_SUMMARY etc.
        done = subprocess.run([sys.executable, '-B', str(ROOT / 'scripts/check-ghcr-write.py'), '--image',
                               'ghcr.io/owner/name', '--mode', 'publish', '--registry-url', registry.url],
                              env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertNotIn('Traceback', done.stderr)
        self.assertIn('GHCR write check failed', done.stdout)
        self.assertIn('\\u', done.stdout)              # the Chinese lines arrive escaped, not as a crash
        self.assertNoSecrets(done.stdout + done.stderr)

    def test_registry_text_cannot_inject_log_commands(self):
        hostile = {'errors': [{'code': 'DENIED\n::error::forged', 'message': 'line\r\n::warning::forged ‮'}]}
        registry = self.registry(upload=[(403, {}, hostile)])
        _, text = self.run_check(registry)
        self.assertEqual([line for line in text.splitlines() if line.startswith(('::error::', '::warning::'))], [])
        self.assertNotIn('‮', text)

    def test_the_registry_token_is_masked_in_the_actions_log(self):
        registry = self.registry()
        _, text = self.run_check(registry, env={'GITHUB_ACTIONS': 'true'})
        self.assertIn(f'::add-mask::{REGISTRY_TOKEN}', text.splitlines())
        _, text = self.run_check(self.registry())
        self.assertNotIn('::add-mask::', text)

    def test_step_summary_is_written_without_secrets(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'summary.md'
            for routes, expected in (({}, 'passed'), ({'upload': [(403, {}, DENIED_WRITE)]}, 'DENIED')):
                path.write_text('')
                self.run_check(self.registry(**routes), env={'GITHUB_STEP_SUMMARY': str(path)})
                summary = path.read_text()
                self.assertIn(expected, summary)
                self.assertIn('`ghcr.io/owner/name`', summary)
                self.assertNoSecrets(summary)

    # --- arguments ---

    def test_bad_arguments_are_refused_before_any_request(self):
        registry = self.registry()
        for argv, env in (
            (['--image', 'docker.io/owner/name', '--mode', 'publish'], {}),
            (['--image', 'ghcr.io/Owner/Name', '--mode', 'publish'], {}),
            (['--image', 'ghcr.io/owner', '--mode', 'publish'], {}),
            (['--image', 'ghcr.io/owner/name:tag', '--mode', 'publish'], {}),
            (['--image', 'ghcr.io/owner/name', '--mode', 'publish', '--registry-url', 'http://example.com'], {}),
            (['--image', 'ghcr.io/owner/name', '--mode', 'publish', '--registry-url', 'https://example.com'], {}),
            (['--image', 'ghcr.io/owner/name', '--mode', 'publish', '--registry-url', registry.url], {'GITHUB_TOKEN': ''}),
            (['--image', 'ghcr.io/owner/name', '--mode', 'later'], {}),
            (['--image', 'ghcr.io/owner/name'], {}),
        ):
            out = io.StringIO()
            with mock.patch('sys.stderr', io.StringIO()):
                code = check.main(argv, {**ENV, **env}, out)
            self.assertEqual(code, 2, argv)
            self.assertNoSecrets(out.getvalue())
        self.assertEqual(registry.requests, [])

    def test_the_default_registry_is_ghcr_over_https(self):
        self.assertEqual(check.REGISTRY, 'https://ghcr.io')


class WorkflowWiring(unittest.TestCase):
    """image-publish.yml must ask before it builds and must not change what publishing is."""

    @classmethod
    def setUpClass(cls):
        cls.text = (ROOT / '.github/workflows/image-publish.yml').read_text()
        cls.steps = cls.text.split('\n      - ')

    def step(self, name):
        found = [s for s in self.steps if s.startswith(('name: ' + name))]
        self.assertEqual(len(found), 1, name)
        return found[0]

    def index(self, name):
        return next(i for i, s in enumerate(self.steps) if s.startswith('name: ' + name))

    def test_publish_includes_exact_source_commit_before_push(self):
        step = self.step('Publish to GHCR')
        self.assertIn('org.opencontainers.image.revision="%s"', step)
        self.assertIn('"$GITHUB_REPOSITORY" "$GITHUB_SHA"', step)
        self.assertLess(step.index('docker inspect --type=image'), step.index('docker push'))

    def test_the_preflight_runs_before_the_source_fetch_and_the_build(self):
        preflight = self.index('Check that the target GHCR package can be written')
        self.assertGreater(preflight, self.index('Check the requested tag and the target image'))
        for later in ('Obtain the pinned upstream source', 'Check the inputs and prepare', 'Free disk space',
                      'Build the image', 'Verify the image', 'Publish to GHCR'):
            self.assertLess(preflight, self.index(later), later)

    def test_the_preflight_step_uses_the_token_and_the_confirmation_only_through_env(self):
        step = self.step('Check that the target GHCR package can be written')
        self.assertIn('GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}', step)
        self.assertEqual(step.count('run:'), 1)
        self.assertIn('python3 -B scripts/check-ghcr-write.py --image "$IMAGE_REPO" --mode "$MODE"', step.split('run:')[1])
        self.assertNotIn('${{', step.split('run:')[1])
        self.assertNotIn('docker', step.split('run:')[1])

    def test_the_preflight_decides_publish_with_the_same_comparison_as_the_push_step(self):
        # GitHub compares strings without case, a shell test does not: with confirm=publish the push step would run
        # while a shell comparison here still called it a dry run and let a refusal through.
        comparison = "inputs.confirm == 'PUBLISH'"
        preflight = self.step('Check that the target GHCR package can be written')
        self.assertIn('MODE: ${{ ' + comparison + " && 'publish' || 'dry-run' }}", preflight)
        self.assertIn('if: ${{ ' + comparison + ' }}', self.step('Publish to GHCR'))
        self.assertNotIn('$CONFIRM', self.text)

    def test_publishing_is_still_gated_by_confirm_and_only_the_publish_step_pushes(self):
        self.assertIn("if: ${{ inputs.confirm == 'PUBLISH' }}", self.step('Publish to GHCR'))
        self.assertIn("if: ${{ inputs.confirm != 'PUBLISH' }}", self.step('Dry run notice'))
        self.assertEqual(self.text.count('docker push'), 1)
        self.assertEqual(self.text.count('docker login'), 1)
        self.assertIn("if: github.ref == 'refs/heads/main'", self.text)
        self.assertEqual(self.text.count('workflow_dispatch'), 1)
        self.assertNotIn('pull_request', self.text)
        self.assertNotIn('\n  push:', self.text)

    def test_the_job_keeps_exactly_the_permissions_it_had(self):
        self.assertIn('permissions:\n      contents: read\n      packages: write', self.text)


if __name__ == '__main__':
    unittest.main()
