"""Loopback-only contract for the real base-addon startup dependency."""
import importlib.util
import json
from pathlib import Path
import tempfile
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


class SupervisorFixture(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('ha_supervisor_fixture', ROOT / 'tests/ha-nonroot/supervisor.py')
        self.fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.fixture)
        self.temp = tempfile.TemporaryDirectory(prefix='ha-supervisor-')
        self.addCleanup(self.temp.cleanup)
        self.fixture.OPTIONS = Path(self.temp.name) / 'options.json'
        self.fixture.AUDIT = Path(self.temp.name) / 'requests.json'
        self.fixture.OPTIONS.write_text(json.dumps(dict(log_level='info', reset_video_tools=True, env_vars=[])))
        self.server = self.fixture.ThreadingHTTPServer(('127.0.0.1', 0), self.fixture.Supervisor)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close)

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def request(self, path, body=None, token=None):
        request = Request('http://127.0.0.1:' + str(self.server.server_port) + path,
                          data=json.dumps(body).encode() if body is not None else None,
                          headers={'Authorization': 'Bearer ' + (token or self.fixture.TOKEN),
                                   'Content-Type': 'application/json'})
        with urlopen(request, timeout=3) as response:
            return json.load(response)

    def test_exact_base_routes_and_options(self):
        config = self.request('/addons/self/options/config')
        self.assertEqual(config['data']['log_level'], 'info')
        self.assertEqual(config['result'], 'ok')
        self.assertEqual(self.request('/supervisor/ping')['result'], 'ok')
        self.assertEqual(self.request('/addons/self/info')['data']['update_available'], False)
        # Off, so the real boot's pi-agent-init takes the POST path (pipeline #389).
        self.assertIs(self.request('/addons/self/info')['data']['ingress_panel'], False)
        self.assertEqual(self.request('/info')['data']['timezone'], 'Etc/UTC')

    def test_root_bootstrap_posts_and_options_persist(self):
        self.request('/addons/self/options', {'ingress_panel': True})
        self.request('/addons/self/options', {'options': {'reset_video_tools': False}})
        self.assertFalse(self.request('/addons/self/options/config')['data']['reset_video_tools'])
        audit = json.loads(self.fixture.AUDIT.read_text())
        self.assertTrue(all(set(r) == {'method', 'path', 'status'} for r in audit))

    def test_wrong_auth_and_unimplemented_routes_fail(self):
        with self.assertRaises(HTTPError) as denied:
            self.request('/addons/self/options/config', token='wrong-fixture-value')
        self.assertEqual(denied.exception.code, 401)
        with self.assertRaises(HTTPError) as unknown:
            self.request('/provider/login')
        self.assertEqual(unknown.exception.code, 404)


if __name__ == '__main__':
    unittest.main(verbosity=2)
