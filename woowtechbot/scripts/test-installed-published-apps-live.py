#!/usr/bin/env python3
"""Verify an existing synthetic Published App through real CF and HA Ingress.

Does not create/publish/delete apps or replace responses. The caller must supply
the actual tool-returned URL and an independently measured source SHA256.
HA credentials stay in RAM; the test revokes only its own HA browser login.
HA_ORIGIN and BOT_ORIGIN (required, no default hosts) name the instances under test.
"""
import argparse
import getpass
import hashlib
import importlib.util
import json
import os
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright
_spec = importlib.util.spec_from_file_location('installed_pairing',
    Path(__file__).with_name('test-installed-pairing-live.py'))
_pairing = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_pairing)
installed_version = _pairing.installed_version

# The instances under test are named by the caller; no host is built in.
HA = os.environ.get('HA_ORIGIN', '').rstrip('/')
PUBLIC = os.environ.get('BOT_ORIGIN', '').rstrip('/')


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, hdrs, newurl):
        return None


def inspect_response(status, headers, body, expected, head=False):
    headers = {k.lower(): v for k, v in headers.items()}
    csp = headers.get('content-security-policy', '')
    cache = {x.strip().lower() for x in headers.get('cache-control', '').split(',')}
    result = {
        'http_status': status,
        'html_mime': headers.get('content-type', '').startswith('text/html'),
        'no_store': 'no-store' in cache,
        'no_transform': 'no-transform' in cache,
        'opaque_sandbox': bool(re.search(r'(?:^|;)\s*sandbox\s+[^;]*\ballow-scripts\b', csp)) and
                          'allow-same-origin' not in csp,
        'empty_head': not body if head else None,
        'source_sha256': hashlib.sha256(body).hexdigest() if not head else None,
        'source_exact': hashlib.sha256(body).hexdigest() == expected if not head else None,
        'challenge_platform_script': b'/cdn-cgi/challenge-platform' in body if not head else None,
    }
    result['pass'] = status == 200 and all(result[k] for k in (
        'html_mime', 'no_store', 'no_transform', 'opaque_sandbox')) and (
        result['empty_head'] if head else result['source_exact'] and not result['challenge_platform_script'])
    return result


def calculate(page):
    page.locator('#calculate').click()
    default = page.locator('#total').inner_text()
    page.locator('#qty').fill('3')
    page.locator('#price').fill('80')
    page.locator('#calculate').click()
    changed = page.locator('#total').inner_text()
    page.locator('#price').fill('0.1')
    page.locator('#calculate').click()
    decimal = page.locator('#total').inner_text()
    return {'default': default, 'changed': changed, 'decimal': decimal,
            'pass': (default, changed, decimal) == ('241.00', '240.00', '0.30')}


def run(args):
    result = {'time_utc': datetime.now(timezone.utc).isoformat(),
              'scope': 'real installed HA / public CF HTTP and Chromium, no response substitution',
              'native_phone_tested': False, 'checks': {}, 'complete': False}
    stage = 'public_http'
    refresh = None
    try:
        opener = urllib.request.build_opener(NoRedirect)
        public = {}
        result['public_http'] = public
        for method in ('GET', 'HEAD'):
            req = urllib.request.Request(args.published_url, method=method,
                                         headers={'User-Agent': 'woowtechbot-ha-acceptance/1.0'})
            with opener.open(req, timeout=25) as response:
                public[method] = inspect_response(response.status, dict(response.headers),
                                                  response.read(), args.source_sha256, method == 'HEAD')
            assert public[method]['pass']
        result['checks']['cf_get_head_untransformed_and_isolated'] = True
        username = getpass.getpass('HA admin username (hidden): ')
        password = getpass.getpass('HA admin password (hidden): ')
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=os.environ.get('HA_UI_TEST_CHROMIUM') or None,
                                        headless=True, args=['--disable-dev-shm-usage'])
            # Blocking workers injects a Playwright script that itself reads
            # navigator.serviceWorker inside opaque-origin sandbox documents.
            anonymous = browser.new_context()
            ha = browser.new_context(viewport={'width': 1440, 'height': 1000})
            page = ha.new_page()
            page.set_default_timeout(45000)
            try:
                stage = 'anonymous_cf_browser'
                app = anonymous.new_page()
                errors = []
                app.on('pageerror', lambda e: errors.append(type(e).__name__))
                response = app.goto(args.published_url, wait_until='domcontentloaded', timeout=30000)
                assert response.status == 200 and response.request.redirected_from is None
                assert app.url == args.published_url
                browser_response = inspect_response(response.status, response.headers,
                                                    response.body(), args.source_sha256)
                values = calculate(app)
                result['anonymous_cf_browser'] = {'http': browser_response, 'calculation': values,
                                                 'no_session_supplied': True, 'page_errors': len(errors)}
                assert browser_response['pass'] and values['pass'] and not errors
                result['checks']['anonymous_cf_real_calculation_zero_errors'] = True
                stage = 'ha_login'
                page.goto(HA, wait_until='domcontentloaded')
                page.locator('input[name="username"]').fill(username)
                page.locator('input[name="password"]').fill(password)
                username = password = ''
                page.locator('input[name="password"]').press('Enter')
                page.locator('ha-sidebar').wait_for(state='visible')
                refresh = page.evaluate("""() => {
                  const data=document.querySelector('home-assistant')?.hass?.auth?.data;
                  if(data?.refresh_token)return data.refresh_token;
                  const raw=localStorage.getItem('hassTokens')||sessionStorage.getItem('hassTokens');
                  return raw?JSON.parse(raw).refresh_token:null;
                }""")
                assert refresh
                version = installed_version(page)
                result['installed_version'] = version
                assert (version['supervisor_result_ok'] and version['version'] == args.expected_version
                        and version['state'] == 'started')
                stage = 'ha_sidebar'
                page.locator('ha-sidebar a[href$="/local_woowtechbot"]').first.click()
                iframe = page.locator('iframe').first
                iframe.wait_for(state='visible')
                frame = iframe.element_handle().content_frame()
                frame.wait_for_url('**/api/hassio_ingress/**')
                prefix = frame.url.split('/_woowtechbot/', 1)[0].rstrip('/')
                if '/_woowtechbot/' not in frame.url:
                    token = urlsplit(frame.url).path.split('/api/hassio_ingress/')[1].split('/')[0]
                    prefix = HA + '/api/hassio_ingress/' + token
                target = prefix + urlsplit(args.published_url).path
                stage = 'ha_ingress_http'
                ingress = {}
                result['ha_ingress_http'] = ingress
                for method in ('GET', 'HEAD'):
                    response = ha.request.fetch(target, method=method, max_redirects=0)
                    ingress[method] = inspect_response(response.status, response.headers,
                                                       response.body(), args.source_sha256, method == 'HEAD')
                    assert ingress[method]['pass']
                stage = 'ha_ingress_browser'
                ingress_errors = []
                page.on('pageerror', lambda e: ingress_errors.append(type(e).__name__))
                response = frame.goto(target, wait_until='domcontentloaded')
                assert response.status == 200 and response.request.redirected_from is None
                values = calculate(frame)
                result['ha_ingress_browser'] = {'calculation': values, 'page_errors': len(ingress_errors)}
                assert values['pass'] and not ingress_errors
                result['checks']['real_sidebar_ingress_same_source_and_zero_errors'] = True
            finally:
                username = password = ''
                if not refresh:
                    refresh = page.evaluate("""() => document.querySelector('home-assistant')?.hass?.auth?.data?.refresh_token || null""")
                if refresh:
                    result['own_ha_login_revoked'] = ha.request.post(HA + '/auth/revoke',
                        form={'token': refresh}, max_redirects=0).status == 200
                refresh = None
                anonymous.close()
                ha.close()
                browser.close()
        result['complete'] = all(result['checks'].values()) and result.get('own_ha_login_revoked') is True
    except Exception as error:
        result['failure'] = {'stage': stage, 'type': type(error).__name__}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--published-url', required=True)
    parser.add_argument('--source-sha256', required=True)
    parser.add_argument('--expected-version', required=True)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if not HA:
        parser.error('HA_ORIGIN is not set. Export HA_ORIGIN=<origin of the Home Assistant instance under test>, for example https://ha.example.com')
    if not PUBLIC:
        parser.error('BOT_ORIGIN is not set. Export BOT_ORIGIN=<public origin of the bot under test>, for example https://bot.example.com')
    if not __debug__:
        parser.error('run without Python -O; acceptance assertions must remain enabled')
    if not re.fullmatch(r'[0-9A-Za-z][0-9A-Za-z._+\-]{0,79}', args.expected_version):
        parser.error('expected-version must be a version label')
    if not re.fullmatch(re.escape(PUBLIC) + r'/published/[a-f0-9]{24}/', args.published_url):
        parser.error('expected the actual tool-returned woowtechbot HA published URL')
    if not re.fullmatch(r'[a-f0-9]{64}', args.source_sha256):
        parser.error('source SHA256 must come from the independently read fixture file')
    if not args.output.is_absolute():
        parser.error('use an absolute private output path')
    args.output.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    result = run(args)
    with os.fdopen(fd, 'w') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['complete'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
