"""Close-direction requests through HA Ingress, in the vendored Paseo host adapter.

nginx's ingress server (only the Supervisor reaches it) sends
X-Forwarded-Woow-Ingress-Proof with a per-boot secret (00-woow-options, nginx.conf). With that proof the adapter
accepts native Disable/Delete of hermes-paseo when the Origin equals HA Core's
X-Forwarded-Proto://X-Forwarded-Host and Fetch Metadata is absent or same-origin,
even though the browser origin (HA's) is not the Dashboard public URL and
paseo_ingress_url is unset. Plain-HTTP HA sends no Fetch Metadata, so the rc.5
close-direction rule alone cannot cover it. Everything else keeps rc.5's rules.
The vendored adapter is the plugin branch's own file (no local patch); its
ingress_proof_attests() is the one the plugin's /stop also loads.
"""
import asyncio
import importlib.util
import os
import pathlib
import secrets
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ingress_proof_adapter', ROOT / 'vendor/paseo/dashboard_control.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

PUBLIC = 'http://192.168.1.20:9119'   # what 00-woow-options derives when public_url is empty
HA = 'http://homeassistant.local:8123'
DISABLE = '/api/dashboard/agent-plugins/hermes-paseo/disable'
DELETE = '/api/dashboard/agent-plugins/hermes-paseo'


class IngressProofTests(unittest.TestCase):
    def setUp(self):
        self.proof = secrets.token_hex(32)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.proof_file = pathlib.Path(temp.name) / 'proof'
        self.proof_file.write_text(self.proof)
        self.proof_file.chmod(0o600)
        for name, value in (('HERMES_PASEO_INGRESS_PROOF_FILE', str(self.proof_file)),
                            ('HERMES_PASEO_INGRESS_ORIGIN', None)):
            old = os.environ.get(name)
            self.addCleanup(lambda n=name, o=old: os.environ.__setitem__(n, o) if o is not None else os.environ.pop(n, None))
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        self.client = self.build(PUBLIC)

    def build(self, public_url):
        self.order = []
        life = SimpleNamespace(error=None)
        async def run():
            await asyncio.Event().wait()
        life.run = run
        life.stop_for_disable = lambda record: self.order.append('stopped')
        life.mark_disabled = lambda: self.order.append('recorded')
        app = FastAPI()
        @app.middleware('http')
        async def native_auth_gate(request, call_next):
            if request.headers.get('x-test-session') == 'valid':
                request.state.session = 'verified-by-native-gate'
            return await call_next(request)
        @app.post(DISABLE)
        def disable():
            self.order.append('disabled')
            return {'ok': True}
        @app.delete(DELETE)
        def remove():
            self.order.append('removed')
            return {'ok': True}
        def auth(request):
            if getattr(request.state, 'session', None) != 'verified-by-native-gate':
                raise HTTPException(401)
        self.signaler = Mock()
        server = SimpleNamespace(app=app, _require_token=auth)
        module.install(server, enabled=lambda: True, public_origin=lambda: public_url,
                       control=module.Control(lambda: os.getpid(), self.signaler, 0), lifecycle=life)
        return TestClient(app)

    def ingress(self, **extra):
        """Headers of a sidebar fetch as nginx forwards it (plain-HTTP HA: no metadata)."""
        headers = {'x-test-session': 'valid', 'origin': HA,
                   'x-forwarded-proto': 'http', 'x-forwarded-host': 'homeassistant.local:8123',
                   'x-forwarded-woow-ingress-proof': self.proof}
        headers.update(extra)
        return {k: v for k, v in headers.items() if v is not None}

    def call(self, method, path, headers, client=None):
        with (client or self.client) as c:
            return c.request(method, path, headers=headers)

    def assert_both(self, headers, status, detail=None, client=None):
        for method, path, done in (('POST', DISABLE, 'disabled'), ('DELETE', DELETE, 'removed')):
            with self.subTest(route=method, headers=sorted(headers)):
                self.order.clear()
                r = self.call(method, path, headers, client)
                self.assertEqual(r.status_code, status, r.text)
                if detail is not None:
                    self.assertEqual(r.json()['detail'], detail)
                self.assertEqual(self.order, ['stopped', done, 'recorded'] if status == 200 else [])

    # --- accepted -------------------------------------------------------------------

    def test_plain_http_sidebar_can_disable_and_remove(self):
        self.assert_both(self.ingress(), 200)

    def test_trustworthy_sidebar_with_same_origin_metadata(self):
        self.assert_both(self.ingress(**{'sec-fetch-site': 'same-origin', 'sec-fetch-mode': 'cors'}), 200)

    def test_https_and_default_port_normalize(self):
        self.assert_both(self.ingress(origin='https://ha.example.test',
                                      **{'x-forwarded-proto': 'https', 'x-forwarded-host': 'ha.example.test:443',
                                         'sec-fetch-site': 'same-origin'}), 200)

    def test_unusable_public_url_still_works_with_proof(self):
        client = self.build('')
        self.assert_both(self.ingress(), 200, client=client)

    # --- refused: the proof alone is never enough ------------------------------------

    def test_no_session_is_refused_before_anything_else(self):
        self.assert_both(self.ingress(**{'x-test-session': None}), 401)

    def test_wrong_missing_or_malformed_proof_falls_back_to_origin_rules(self):
        for proof in (None, '', secrets.token_hex(32), self.proof.upper(), self.proof + '0',
                      self.proof[:-1], ' ' + self.proof):
            self.assert_both(self.ingress(**{'x-forwarded-woow-ingress-proof': proof}), 403, 'ORIGIN_DENIED')

    def test_proof_file_unset_unreadable_or_malformed(self):
        os.environ.pop('HERMES_PASEO_INGRESS_PROOF_FILE')
        self.assert_both(self.ingress(), 403)
        os.environ['HERMES_PASEO_INGRESS_PROOF_FILE'] = str(self.proof_file) + '.missing'
        self.assert_both(self.ingress(), 403)
        os.environ['HERMES_PASEO_INGRESS_PROOF_FILE'] = str(self.proof_file)
        for content in ('', self.proof + '\n', 'z' * 64, self.proof[:32]):
            self.proof_file.write_text(content)
            self.assert_both(self.ingress(**{'x-forwarded-woow-ingress-proof': content.strip() or None}), 403)

    def test_duplicate_proof_header_is_invalid(self):
        headers = [(k, v) for k, v in self.ingress().items()] + [('x-forwarded-woow-ingress-proof', self.proof)]
        with self.client as c:
            r = c.request('DELETE', DELETE, headers=headers)
        self.assertEqual((r.status_code, r.json()['detail']), (400, 'INVALID_REQUEST'))
        self.assertEqual(self.order, [])

    def test_duplicate_proof_header_is_invalid_even_with_same_origin_metadata(self):
        headers = list(self.ingress(**{'sec-fetch-site': 'same-origin', 'sec-fetch-mode': 'cors'}).items())
        headers.append(('x-forwarded-woow-ingress-proof', self.proof))
        with self.client as c:
            r = c.request('POST', DISABLE, headers=headers)
        self.assertEqual((r.status_code, r.json()['detail']), (400, 'INVALID_REQUEST'))
        self.assertEqual(self.order, [])

    def test_hosts_without_the_proof_file_keep_rc5_behaviour_for_duplicates(self):
        # Podman, k3s and PaaS leave the variable unset: a repeated header of this name
        # is just another header, never a 400, and never a reason to accept.
        os.environ.pop('HERMES_PASEO_INGRESS_PROOF_FILE')
        dup = [('x-forwarded-woow-ingress-proof', self.proof)] * 2
        def headers(**extra):
            return [(k, v) for k, v in self.ingress(**{'x-forwarded-woow-ingress-proof': None, **extra}).items()] + dup
        for method, path in (('POST', DISABLE), ('DELETE', DELETE)):
            with self.subTest(route=method), self.client as c:
                self.order.clear()
                r = c.request(method, path, headers=headers())
                self.assertEqual((r.status_code, r.json()['detail']), (403, 'ORIGIN_DENIED'))
                self.assertEqual(self.order, [])
        os.environ['HERMES_PASEO_INGRESS_ORIGIN'] = HA
        with self.client as c:
            r = c.request('POST', DISABLE, headers=headers())
        self.assertEqual(r.status_code, 200, r.text)

    def test_round_one_header_name_is_not_a_proof(self):
        # 0.1.19 round 1 used X-Woow-Ingress-Proof; Hermes core relays that name to other
        # gateways, so the adapter must not accept it.
        self.assert_both(self.ingress(**{'x-forwarded-woow-ingress-proof': None,
                                         'x-woow-ingress-proof': self.proof}), 403, 'ORIGIN_DENIED')

    def test_origin_must_equal_forwarded_proto_and_host(self):
        # A same-site page on another port of the same host (plain HTTP sends the
        # SameSite cookies along) cannot set X-Forwarded-* on a simple request.
        for extra in ({'origin': 'http://homeassistant.local:8080'},
                      {'origin': 'https://homeassistant.local:8123'},
                      {'origin': 'null'},
                      {'origin': None},
                      {'x-forwarded-host': None},
                      {'x-forwarded-proto': None},
                      {'x-forwarded-proto': 'ftp'},
                      {'x-forwarded-host': 'homeassistant.local:8123, proxy.test'},
                      {'x-forwarded-host': 'homeassistant.local:8123/x'}):
            self.assert_both(self.ingress(**extra), 403)

    def test_fetch_metadata_other_than_same_origin_is_refused(self):
        for extra in ({'sec-fetch-site': 'cross-site'}, {'sec-fetch-site': 'same-site'},
                      {'sec-fetch-site': 'none'}, {'sec-fetch-mode': 'no-cors'},
                      {'sec-fetch-mode': 'navigate'},
                      {'sec-fetch-site': 'same-origin', 'sec-fetch-mode': 'no-cors'}):
            self.assert_both(self.ingress(**extra), 403, 'ORIGIN_DENIED')

    def test_duplicate_forwarding_headers_are_invalid(self):
        for name in ('x-forwarded-host', 'x-forwarded-proto', 'origin'):
            headers = list(self.ingress().items()) + [(name, self.ingress()[name])]
            with self.subTest(name=name), self.client as c:
                r = c.request('DELETE', DELETE, headers=headers)
                self.assertEqual(r.status_code, 400)
        self.assertEqual(self.order, [])

    def test_query_string_is_not_relaxed(self):
        with self.client as c:
            r = c.request('DELETE', DELETE + '?profile=other', headers=self.ingress())
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.order, [])

    def test_a_malformed_ingress_origin_stays_closed_with_proof(self):
        os.environ['HERMES_PASEO_INGRESS_ORIGIN'] = 'ftp://ha.example'
        self.assert_both(self.ingress(), 503, 'INVALID_DASHBOARD_ORIGIN')

    def test_host_reload_route_ignores_the_proof(self):
        # The proof only relaxes close-direction routes; reload keeps exact origins.
        with self.client as c:
            r = c.post(module.PREFIX + '/reload', headers=self.ingress(**{'sec-fetch-site': 'same-origin'}),
                       json={'confirm': True})
        self.assertEqual(r.status_code, 403)
        self.signaler.assert_not_called()

    # --- rules without the proof are rc.5's (VERIFY F1 corrections stay true) ---------

    def test_without_proof_configured_ingress_origin_still_works(self):
        os.environ['HERMES_PASEO_INGRESS_ORIGIN'] = HA
        self.assert_both(self.ingress(**{'x-forwarded-woow-ingress-proof': None, 'sec-fetch-site': 'same-origin'}), 200)

    def test_without_proof_plain_http_exact_origin_works(self):
        # rc.5 (F1): no Fetch Metadata is fine when the Origin is configured exactly.
        os.environ['HERMES_PASEO_INGRESS_ORIGIN'] = HA
        self.assert_both(self.ingress(**{'x-forwarded-woow-ingress-proof': None}), 200)

    def test_without_proof_plain_http_unconfigured_origin_is_denied(self):
        # The case the proof exists for: plain-HTTP sidebar, paseo_ingress_url empty.
        self.assert_both(self.ingress(**{'x-forwarded-woow-ingress-proof': None}), 403, 'ORIGIN_DENIED')

    def test_without_proof_trustworthy_same_origin_works(self):
        # rc.5 (F1): browser-attested same-origin metadata, any well-formed Origin.
        self.assert_both(self.ingress(**{'x-forwarded-woow-ingress-proof': None, 'sec-fetch-site': 'same-origin',
                                         'sec-fetch-mode': 'cors'}), 200)

    def test_without_proof_empty_allow_list_and_no_metadata_is_denied(self):
        client = self.build('')
        self.assert_both(self.ingress(**{'x-forwarded-woow-ingress-proof': None}), 403, client=client)


if __name__ == '__main__':
    unittest.main(verbosity=1)
