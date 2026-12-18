#!/usr/bin/env python3
"""Real installed CF and HA Ingress auth-cache acceptance.

Use two fresh, owned one-use pairing codes. Hidden inputs stay in RAM; no mail,
model, bot or other session changes. Both own sessions and the HA login are
logged out. No route interception, mocked response or storage-state export.
HA_ORIGIN and BOT_ORIGIN (required, no default hosts) name the instances under test.
"""
import argparse
import getpass
import importlib.util
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

# The instances under test are named by the caller; no host is built in.
HA = os.environ.get('HA_ORIGIN', '').rstrip('/')
BOT = os.environ.get('BOT_ORIGIN', '').rstrip('/')
_spec = importlib.util.spec_from_file_location('installed_pairing',
    Path(__file__).with_name('test-installed-pairing-live.py'))
_pairing = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_pairing)


def observation(response, status=None):
    cache = response.headers.get('cache-control', '')
    item = {'status': response.status,
            'no_store': 'no-store' in {v.strip().lower() for v in cache.split(',')}}
    assert item['no_store']
    if status is not None:
        assert response.status == status
    return item


def run(args):
    credentials = [getpass.getpass(p) for p in (
        'HA admin username (hidden): ', 'HA admin password (hidden): ',
        'Own public pairing code (hidden): ', 'Own Ingress pairing code (hidden): ')]
    result = {'at': datetime.now(timezone.utc).isoformat(),
        'scope': 'real installed HA, CF and authenticated HA sidebar; no response substitution',
        'expected_version': args.expected_version, 'checks': {}, 'complete': False}
    stage = 'launch'
    refresh = None
    paired = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True,
            executable_path=os.environ.get('HA_UI_TEST_CHROMIUM') or None,
            args=['--disable-dev-shm-usage'])
        ha = browser.new_context()
        public = browser.new_context()
        page = ha.new_page()
        page.set_default_timeout(45000)
        try:
            stage = 'ha_login'
            refresh = _pairing.login(page, credentials[0], credentials[1])
            credentials[0] = credentials[1] = ''
            installed = _pairing.installed_version(page)
            result['installed'] = installed
            assert installed['supervisor_result_ok'] and installed['state'] == 'started'
            assert installed['version'] == args.expected_version
            page.locator('ha-sidebar a[href$="/local_woowtechbot"]').first.click()
            iframe = page.locator('iframe').first
            iframe.wait_for(state='visible')
            frame = iframe.element_handle().content_frame()
            frame.wait_for_url('**/api/hassio_ingress/**')
            token = urlsplit(frame.url).path.split('/api/hassio_ingress/')[1].split('/')[0]
            ingress = HA + '/api/hassio_ingress/' + token
            for index, (kind, context, base) in enumerate((
                    ('cf', public, BOT), ('ingress', ha, ingress))):
                stage = kind + '_anonymous'
                row = {}
                result[kind] = row
                row['anonymous_session'] = observation(context.request.get(
                    base + '/api/auth/session', timeout=15000, max_redirects=0), 403)
                for route in ('/api/auth/pair', '/api/pair'):
                    response = context.request.post(base + route, data='invalid-content-type',
                        headers={'content-type': 'text/plain'}, timeout=15000, max_redirects=0)
                    row[route.rsplit('/', 1)[-1] + '_bad_content_type'] = observation(response, 415)
                stage = kind + '_pair'
                response = context.request.post(base + '/api/auth/pair', data={
                    'code': credentials[index + 2], 'cookie': True,
                    'label': 'HA rc13 no-store acceptance'},
                    headers={'origin': BOT if kind == 'cf' else HA},
                    timeout=15000, max_redirects=0)
                credentials[index + 2] = ''
                row['pair'] = observation(response, 200)
                paired.append((context, base, BOT if kind == 'cf' else HA))
                cookie = response.headers.get('set-cookie', '')
                row['cookie'] = {'host_only': not re.search(r'(?:^|;)\s*domain=', cookie, re.I),
                    'http_only': bool(re.search(r'(?:^|;)\s*httponly(?:;|$)', cookie, re.I)),
                    'secure': bool(re.search(r'(?:^|;)\s*secure(?:;|$)', cookie, re.I)),
                    'same_site_lax': bool(re.search(r'(?:^|;)\s*samesite=lax(?:;|$)', cookie, re.I))}
                assert cookie and all(row['cookie'].values())
                response = context.request.get(base + '/api/auth/session', timeout=15000,
                    max_redirects=0)
                row['session'] = observation(response, 200)
                body = response.json()
                row['session']['cookie_authenticated'] = body.get('kind') == 'session' and body.get('via') == 'cookie'
                assert row['session']['cookie_authenticated']
                result['checks'][kind + '_real_anonymous_pair_cookie_session_no_store'] = True
            result['checks']['real_ha_sidebar_opened'] = True
        except Exception as error:
            result['failure'] = {'stage': stage, 'type': type(error).__name__}
        finally:
            credentials = []
            cleanup = {}
            for context, base, origin in paired:
                kind = 'cf' if base == BOT else 'ingress'
                try:
                    response = context.request.post(base + '/api/auth/logout', data={},
                        headers={'origin': origin}, timeout=15000, max_redirects=0)
                    cleanup[kind + '_own_logout'] = observation(response, 200)
                    response = context.request.get(base + '/api/auth/session', timeout=15000,
                        max_redirects=0)
                    cleanup[kind + '_revoked'] = observation(response)
                    assert response.status in (401, 403)
                except Exception as error:
                    cleanup[kind + '_error'] = type(error).__name__
            if not refresh:
                try:
                    refresh = _pairing.refresh_from_page(page)
                except Exception:
                    pass
            if refresh:
                try:
                    cleanup['own_ha_login_revoked'] = ha.request.post(HA + '/auth/revoke',
                        form={'token': refresh}, timeout=15000, max_redirects=0).status == 200
                except Exception as error:
                    cleanup['ha_cleanup_error'] = type(error).__name__
            refresh = None
            result['cleanup'] = cleanup
            public.close()
            ha.close()
            browser.close()
    result['complete'] = (len(result['checks']) == 3 and all(result['checks'].values())
        and result['cleanup'].get('own_ha_login_revoked') is True
        and all(result['cleanup'].get(kind + '_revoked', {}).get('status') in (401, 403)
                for kind in ('cf', 'ingress')))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--expected-version', required=True)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if not HA:
        parser.error('HA_ORIGIN is not set. Export HA_ORIGIN=<origin of the Home Assistant instance under test>, for example https://ha.example.com')
    if not BOT:
        parser.error('BOT_ORIGIN is not set. Export BOT_ORIGIN=<public origin of the bot under test>, for example https://bot.example.com')
    if not __debug__:
        parser.error('assertions must remain enabled')
    if not args.output.is_absolute():
        parser.error('use an absolute private output path')
    fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    result = run(args)
    with os.fdopen(fd, 'w') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['complete'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
