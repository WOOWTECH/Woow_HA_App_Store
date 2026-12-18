#!/usr/bin/env python3
"""Verify the real published-origin fixture through Chromium and HA ingress.

The caller publishes the fixture and supplies its actual URL. This script does
not create, publish, delete, or mock apps, and does not change HA configuration.
HA_ORIGIN, APPS_ORIGIN and BOT_ORIGIN (required, no default hosts) name the instances under test.
"""
import argparse
import getpass
import importlib.util
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from playwright.sync_api import sync_playwright


# The instances under test are named by the caller; no host is built in.
HA = os.environ.get('HA_ORIGIN', '').rstrip('/')
APPS = os.environ.get('APPS_ORIGIN', '').rstrip('/')
BOT = os.environ.get('BOT_ORIGIN', '').rstrip('/')
_spec = importlib.util.spec_from_file_location(
    'installed_pairing', Path(__file__).with_name('test-installed-pairing-live.py'))
_pairing = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_pairing)


def fixture_values(page):
    page.wait_for_function("window.parity && window.parity.module !== 'pending' && "
                           "window.parity.json !== 'pending' && "
                           "window.parity.managementFetch !== 'pending'")
    values = page.evaluate('window.parity')
    assert values['module'] == 'ok', values
    assert values['classic'] == 'ok', values
    assert values['json'] == 42, values
    assert values['managementFetch'] == 'TypeError', values
    assert values['storageLeak'] is False, values
    assert values['cookieLeak'] is False, values
    assert values['storage'] == page.locator('#draft').input_value(), values
    page.locator('#calculate').click()
    assert page.locator('#answer').inner_text() == '42'
    return values


def ingress_base(frame_url):
    parsed = urlsplit(frame_url)
    match = re.match(r'(/api/hassio_ingress/[^/]+)', parsed.path)
    if not match:
        raise RuntimeError('sidebar iframe URL did not contain an HA ingress token')
    return HA + match.group(1)


def safe_url(value):
    return re.sub(r'/api/hassio_ingress/[^/]+',
                  '/api/hassio_ingress/<redacted>', value)


def redact(value):
    if isinstance(value, str):
        return safe_url(value)
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, dict):
        return {key: redact(item) for key, item in value.items()}
    return value


def run(args):
    username = getpass.getpass('HA admin username (hidden): ')
    password = getpass.getpass('HA admin password (hidden): ')
    result = {'time_utc': datetime.now(timezone.utc).isoformat(),
              'scope': 'remaining live checks: authenticated HA ingress redirect, isolated origin canaries, persistent-profile process restart',
              'url': args.url, 'checks': {}, 'complete': False,
              'fixture_contract': {
                  'assets': 'index.html loads ./classic.js and type=module ./module.js, which imports ./module-part.js; fetch ./data.json expects {value:42}',
                  'draft': 'input #draft and #save-draft store/recover key wtb_fixture_draft; initial value is 報價草稿42',
                  'parity': 'window.parity classic=ok, module=ok, json=42, managementFetch=TypeError, storageLeak=false, cookieLeak=false; leak checks are evaluated after synthetic bot/HA canaries are seeded in a separate fresh context',
                  'management_probe': f'fixture probes {BOT}/api/config with credentials:include and expects TypeError for cross-origin access; HA ingress isolation uses /api/health with a 200 no-Origin baseline then 403 for published/null Origin'
              }}
    refresh = None
    stage = 'validate_url'
    try:
        parsed = urlsplit(args.url)
        assert parsed.scheme == 'https' and parsed.netloc == urlsplit(APPS).netloc
        assert re.fullmatch(r'/published/[a-f0-9]{24}/', parsed.path)
        assert parsed.username is None and parsed.password is None
        assert not parsed.fragment

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True,
                executable_path=os.environ.get('HA_UI_TEST_CHROMIUM') or None,
                args=['--disable-dev-shm-usage'])
            ha = browser.new_context(viewport={'width': 1440, 'height': 1000})
            anonymous = browser.new_context()
            page = ha.new_page()
            page.set_default_timeout(45000)
            try:
                stage = 'ha_login'
                refresh = _pairing.login(page, username, password)
                username = password = ''
                result['installed'] = _pairing.installed_version(page)
                assert result['installed']['supervisor_result_ok']
                assert result['installed']['state'] == 'started'
                assert result['installed']['version'] == args.expected_version

                stage = 'sidebar_ingress'
                link = page.locator('ha-sidebar a[href$="/local_woowtechbot"]')
                link.first.click()
                iframe = page.locator('iframe').first
                iframe.wait_for(state='visible')
                frame = iframe.element_handle().content_frame()
                frame.wait_for_url('**/api/hassio_ingress/**')
                base = ingress_base(frame.url)
                result['ingress_base_observed'] = safe_url(base)

                stage = 'ingress_management_http'
                ingress_checks = {}
                baseline = ha.request.get(base + '/api/health', timeout=20000, max_redirects=0)
                result['ingress_management_baseline'] = {'status': baseline.status}
                assert baseline.status == 200, result['ingress_management_baseline']
                for origin in (APPS, 'null'):
                    response = ha.request.get(base + '/api/health', headers={'Origin': origin},
                                              timeout=20000, max_redirects=0)
                    row = {'status': response.status,
                           'allow_origin': response.headers.get('access-control-allow-origin')}
                    ingress_checks[origin] = row
                    assert response.status == 403 and not row['allow_origin'], row
                result['ingress_management'] = ingress_checks
                result['checks']['actual_ingress_rejects_published_and_null_origins'] = True

                stage = 'legacy_ingress_redirect'
                old_path = parsed.path + (('?' + parsed.query) if parsed.query else '')
                target = base + old_path
                # The sidebar may already be on the new apps URL. Return its
                # original iframe to ingress root before exercising legacy path.
                frame.goto(base + '/', wait_until='domcontentloaded', timeout=60000)
                assert urlsplit(frame.url).netloc == urlsplit(HA).netloc, frame.url
                redirect_response = frame.goto(target, wait_until='domcontentloaded', timeout=60000)
                chain = []
                response = redirect_response
                while response:
                    location = response.headers.get('location')
                    chain.append({'status': response.status, 'url': safe_url(response.url),
                                  'location': safe_url(location) if location else None})
                    request = response.request.redirected_from
                    response = request.response() if request else None
                assert redirect_response and redirect_response.status == 200, chain
                assert urlsplit(frame.url).netloc == urlsplit(APPS).netloc, frame.url
                assert urlsplit(frame.url).path == parsed.path, frame.url
                observed_query = urlsplit(frame.url).query
                assert parse_qsl(observed_query, keep_blank_values=True) == parse_qsl(
                    parsed.query, keep_blank_values=True), frame.url
                assert any(item['status'] in (301, 302, 307, 308) for item in chain), chain
                result['legacy_ingress_navigation'] = {'chain': list(reversed(chain)),
                    'final_url': safe_url(frame.url), 'query_parameters_preserved': True,
                    'query_encoding_normalized': observed_query != parsed.query}
                values = fixture_values(frame)
                assert values['storage'] == '報價草稿42', values
                assert values['parent'] == 'SecurityError', values
                result['checks']['published_iframe_cannot_read_ha_parent_storage'] = True
                result['checks']['sidebar_frame_follows_real_ingress_redirect_to_apps'] = True
                result['checks']['live_module_relative_json_and_management_cors_rejection'] = True

                # Frame has no reload method; revisit its current published URL.
                frame.goto(frame.url, wait_until='networkidle', timeout=60000)
                assert fixture_values(frame)['storage'] == '報價草稿42'
                result['checks']['published_frame_revisit'] = True

            finally:
                username = password = ''
                if not refresh:
                    try:
                        refresh = _pairing.refresh_from_page(page)
                    except Exception:
                        pass
                if refresh:
                    try:
                        result['cleanup'] = {'own_ha_login_revoked':
                            ha.request.post(HA + '/auth/revoke', form={'token': refresh},
                                            timeout=20000, max_redirects=0).status == 200}
                    except Exception as error:
                        result['cleanup'] = {'error': type(error).__name__}
                refresh = None
                anonymous.close()
                ha.close()
                browser.close()

            stage = 'fresh_context_origin_canaries'
            canary_browser = pw.chromium.launch(headless=True,
                executable_path=os.environ.get('HA_UI_TEST_CHROMIUM') or None,
                args=['--disable-dev-shm-usage'])
            canary_context = canary_browser.new_context()
            try:
                for origin, key, value in (
                        (BOT, 'bot_fixture_secret', 'synthetic-bot-canary'),
                        (HA, 'ha_fixture_secret', 'synthetic-ha-canary')):
                    seed = canary_context.new_page()
                    seed.goto(origin, wait_until='domcontentloaded', timeout=45000)
                    seed.evaluate("""({key,value}) => {
                      localStorage.setItem(key, value);
                      document.cookie = 'fixture_cookie=synthetic; Path=/; Secure; SameSite=Lax';
                    }""", {'key': key, 'value': value})
                    stored = seed.evaluate('(key) => localStorage.getItem(key)', key)
                    assert stored == value, {'origin': origin, 'key': key}
                    canary_context.add_cookies([{
                        'name': 'fixture_http_cookie', 'value': 'synthetic',
                        'url': origin, 'httpOnly': True, 'secure': True,
                        'sameSite': 'Lax'}])
                    seed.close()
                canary_page = canary_context.new_page()
                canary_page.goto(args.url, wait_until='networkidle', timeout=60000)
                canaries = fixture_values(canary_page)
                assert canaries['storageLeak'] is False, canaries
                assert canaries['cookieLeak'] is False, canaries
                result['canary_evidence'] = {
                    'seeded_origins': [BOT, HA],
                    'local_storage_keys': ['bot_fixture_secret', 'ha_fixture_secret'],
                    'cookies': ['fixture_cookie (script-visible)',
                                'fixture_http_cookie (HttpOnly via context.add_cookies)'],
                    'published_parity': {'storageLeak': canaries['storageLeak'],
                                         'cookieLeak': canaries['cookieLeak']}}
                result['checks']['fresh_context_canaries_not_visible_to_published_origin'] = True
            finally:
                canary_context.close()
                canary_browser.close()

            stage = 'persistent_profile_browser_process_restart'
            with tempfile.TemporaryDirectory(prefix='wtb-published-origin-profile-') as profile:
                persistent = pw.chromium.launch_persistent_context(
                    profile, headless=True,
                    executable_path=os.environ.get('HA_UI_TEST_CHROMIUM') or None,
                    args=['--disable-dev-shm-usage'])
                try:
                    draft = persistent.new_page()
                    draft.goto(args.url, wait_until='networkidle', timeout=60000)
                    fixture_values(draft)
                    draft.locator('#draft').fill('瀏覽器程序重啟草稿140')
                    draft.locator('#save-draft').click()
                    assert draft.evaluate("localStorage.getItem('wtb_fixture_draft')") == '瀏覽器程序重啟草稿140'
                finally:
                    persistent.close()
                reopened = pw.chromium.launch_persistent_context(
                    profile, headless=True,
                    executable_path=os.environ.get('HA_UI_TEST_CHROMIUM') or None,
                    args=['--disable-dev-shm-usage'])
                try:
                    draft = reopened.new_page()
                    draft.goto(args.url, wait_until='networkidle', timeout=60000)
                    values = fixture_values(draft)
                    assert values['storage'] == '瀏覽器程序重啟草稿140', values
                finally:
                    reopened.close()
            result['checks']['draft_survives_browser_process_restart'] = True
        result['complete'] = (all(result['checks'].values()) and
                              result.get('cleanup', {}).get('own_ha_login_revoked') is True)
    except Exception as error:
        result['failure'] = {'stage': stage, 'type': type(error).__name__,
                             'detail': safe_url(str(error))[:500]}
    finally:
        username = password = ''
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True, help='actual published URL on the published-apps origin (APPS_ORIGIN)')
    parser.add_argument('--expected-version', default='0.1.7-rc.13')
    parser.add_argument('--output', required=True, type=Path, help='absolute path for JSON evidence')
    args = parser.parse_args()
    if not HA:
        parser.error('HA_ORIGIN is not set. Export HA_ORIGIN=<origin of the Home Assistant instance under test>, for example https://ha.example.com')
    if not APPS:
        parser.error('APPS_ORIGIN is not set. Export APPS_ORIGIN=<origin that serves the published apps>, for example https://apps.example.com')
    if not BOT:
        parser.error('BOT_ORIGIN is not set. Export BOT_ORIGIN=<public origin of the bot under test>, for example https://bot.example.com')
    if not args.output.is_absolute():
        parser.error('--output must be an absolute path')
    if not __debug__:
        parser.error('run without Python -O; acceptance assertions must remain enabled')
    args.output.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    result = run(args)
    result = redact(result)
    with os.fdopen(fd, 'w') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['complete'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
