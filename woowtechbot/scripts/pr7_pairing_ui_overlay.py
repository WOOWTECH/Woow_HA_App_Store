"""PR7 static assets in a parent's existing authenticated Playwright page.

No login, token export, API mocks, pairing mutations, or browser shutdown here.
The parent owns UI actions, cancellation of its pairing, and browser cleanup.
This is a static overlay, not an installed candidate or native-phone acceptance.

Usage in the parent's existing synchronous Playwright controller:
    overlay = PairingUiOverlay(page, portal_frame.url).install()
    try:
        portal_frame.goto(portal_frame.url, wait_until='domcontentloaded')
        # Parent checks real auth/status, generates its own pairing, validates
        # address/code/clipboard/layout, then cancels and confirms cleared fields.
        # Do not record screenshots/traces while a pairing code is visible.
        evidence = overlay.evidence()
    finally:
        overlay.close()
        # Parent reloads the original page after its pairing cleanup.
"""
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

PR7_COMMIT = '069cbbe00a5e93c5d993074662167cf2f324c73b'
PR7_ASSET_SHA256 = {
    'index.html': '9bb677f68324dfe8d62dbe5ade0b0ac20bf9f8e4fa439fcc1aee5413aa3d1a03',
    'app.js': 'a5e9b565e28a2188b62dbb533093740334387cf12c1cc19d4819e0e51c1c52de',
    'style.css': '3663fd0707431b2aa9502686032d6e7ad7178ea79f1df7ef6d2920f35a7cc219',
}


class PairingUiOverlay:
    def __init__(self, page, portal_url):
        url = urlsplit(portal_url)
        top = urlsplit(page.url)
        if (url.scheme != 'https' or (url.scheme, url.netloc) != (top.scheme, top.netloc)
                or url.username or url.password or url.query or url.fragment
                or not url.path.startswith('/api/hassio_ingress/')
                or not url.path.endswith('/_woowtechbot/')):
            raise ValueError('expected same-origin HTTPS HA ingress portal')
        self.page = page
        self.base = portal_url
        assets = Path(__file__).resolve().parents[1] / 'addon' / 'pairing-ui'
        self.files = {name: (assets / name).read_bytes()
                      for name in ('index.html', 'app.js', 'style.css')}
        if any(sha256(body).hexdigest() != PR7_ASSET_SHA256[name]
               for name, body in self.files.items()):
            raise ValueError('static files differ from the recorded PR7 candidate')
        self.seen = {name: 0 for name in self.files}
        self.urls = {portal_url: 'index.html', **{portal_url + name: name for name in self.files}}
        self.installed = False
        self.handler = self._serve

    def _serve(self, route):
        name = self.urls[route.request.url]
        if route.request.method != 'GET':
            route.fallback()
            return
        response = route.fetch()
        if response.status != 200:
            route.fulfill(response=response)
            return
        # Keep real server CSP/frame/auth boundaries. Recalculate transport headers
        # for the replacement bytes; API routes do not match this route predicate.
        headers = {key: value for key, value in response.headers.items()
                   if key.lower() not in ('content-length', 'content-encoding', 'etag', 'last-modified')}
        headers['cache-control'] = 'no-store'
        route.fulfill(status=200, headers=headers, body=self.files[name])
        self.seen[name] += 1

    def install(self):
        if self.installed:
            raise ValueError('overlay already installed')
        self.match = lambda url: url in self.urls
        self.page.route(self.match, self.handler)
        self.installed = True
        return self

    def evidence(self):
        # Deliberately excludes HA URLs, ingress tokens, API payloads, clipboard,
        # pairing secrets and screenshots. This metadata alone is not a UI pass.
        return {
            'scope': 'PR7 static overlay in Chromium; backend provenance and UI checks recorded by parent',
            'source_commit': PR7_COMMIT,
            'assets': {name: {'sha256': sha256(body).hexdigest(), 'served': self.seen[name]}
                       for name, body in self.files.items()},
            'installed_candidate': False, 'native_mobile_tested': False,
        }

    def close(self):
        if self.installed:
            self.page.unroute(self.match, self.handler)
            self.installed = False
