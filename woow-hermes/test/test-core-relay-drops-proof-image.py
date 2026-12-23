"""Hermes core in the image does not carry the Ingress proof to another gateway.

nginx's ingress server sends X-Forwarded-Woow-Ingress-Proof on every request it
proxies, including the sidebar's /api/relay/<connection>/... calls, which Hermes
core forwards to a member's saved remote gateway (possibly another host, possibly
plain http). Core drops every x-forwarded-* request header there
(webapp_relay_proxy.relay_http), and that prefix is why the header has this name.

Runs the image's own core code with its own Python, with no network: the saved
connection is faked and the outbound request is captured by an httpx mock
transport. A control header without the x-forwarded- prefix (the 0.1.19 round-1
name) does cross, which shows the capture sees what core would send.

Usage (CI candidate job):
  docker run --rm --network none -v "$PWD/hermes/test:/t:ro" \
    --entrypoint /opt/hermes/.venv/bin/python IMAGE /t/test-core-relay-drops-proof-image.py
Locally, a Hermes source checkout can stand in: HERMES_CORE_SRC=/path/to/hermes-agent.
"""
import os
import pathlib
import sys

source = os.environ.get('HERMES_CORE_SRC')
if source:
    sys.path.insert(0, source)

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from hermes_cli import webapp_relay_target as reach
from hermes_cli.web_routers import webapp_relay_proxy as relay

PROOF = 'x-forwarded-woow-ingress-proof'
CONTROL = 'x-woow-ingress-proof'
SECRET = '0123456789abcdef' * 4
# The shipped header name, read from the shipped files (the image's own, or the
# repository's when run from a checkout) so a rename cannot skip this test.
ADDON = pathlib.Path(__file__).resolve().parents[1]
if (ADDON / 'rootfs').is_dir():
    SHIPPED = (ADDON / 'rootfs/etc/nginx/woow/proxy-common.conf', ADDON / 'rootfs/opt/woow/ws_relay.py',
               ADDON / 'vendor/paseo/dashboard_control.py')
else:
    SHIPPED = (pathlib.Path('/etc/nginx/woow/proxy-common.conf'), pathlib.Path('/opt/woow/ws_relay.py'),
               pathlib.Path('/opt/hermes-paseo-dashboard-control/dashboard_control.py'))
for shipped in SHIPPED:
    text = shipped.read_text().lower()
    assert PROOF in text and CONTROL not in text.replace(PROOF, ''), shipped

sent = []


def capture(request):
    sent.append(request)
    # A raw stream, as from a real transport: core streams the body back (aiter_raw).
    return httpx.Response(200, headers={'content-type': 'application/json'}, stream=httpx.ByteStream(b'{"ok": true}'))


async def saved_connection(state, connection_id, rejected=None):
    return reach.Target(connection_id=connection_id, label='remote gateway',
                        base_url='http://remote-gateway.invalid:9119',
                        headers={'Authorization': 'Bearer saved-credential'})


relay._resolve = saved_connection
relay.relay_client = lambda state: httpx.AsyncClient(transport=httpx.MockTransport(capture))

app = FastAPI()
app.include_router(relay.router)
app.state.auth_required = False

with TestClient(app) as client:
    for method in ('GET', 'POST', 'DELETE'):
        sent.clear()
        response = client.request(method, '/api/relay/conn-1/api/status', headers={
            PROOF: SECRET, CONTROL: SECRET,
            'x-forwarded-host': 'homeassistant.local:8123', 'x-forwarded-proto': 'http',
            'sec-fetch-site': 'same-origin', 'x-relay-probe': 'kept'})
        assert response.status_code == 200, (method, response.status_code, response.text)
        assert len(sent) == 1, (method, len(sent))
        outbound = sent[0]
        assert outbound.url.host == 'remote-gateway.invalid', outbound.url
        names = {name.lower() for name in outbound.headers.keys()}
        assert PROOF not in names, (method, 'core relayed the Ingress proof')
        assert SECRET not in [value for name, value in outbound.headers.items() if name.lower() != CONTROL]
        assert not any(name.startswith('x-forwarded-') for name in names), (method, names)
        # Controls: the capture sees ordinary headers, and an unprefixed name would leak.
        assert outbound.headers.get('x-relay-probe') == 'kept', (method, names)
        assert outbound.headers.get(CONTROL) == SECRET, (method, names)
        assert outbound.headers.get('authorization') == 'Bearer saved-credential'

print('Hermes core relay drops X-Forwarded-Woow-Ingress-Proof: ok')
