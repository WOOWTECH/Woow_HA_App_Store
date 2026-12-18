#!/usr/bin/env python3
"""Read-only PR7 static overlay against authorized real HA. No pairing writes.

HA_ORIGIN (required, no default host) names the Home Assistant instance under test.
"""
import getpass
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from pr7_pairing_ui_overlay import PairingUiOverlay

# The Home Assistant instance under test is named by the caller; no host is built in.
ORIGIN = os.environ.get('HA_ORIGIN', '').rstrip('/')
CHROMIUM = os.environ.get('HA_UI_TEST_CHROMIUM') or None
OUTPUT = Path(__file__).resolve().parents[1] / '.test-pr7-ui' / 'result.json'

# Executed inside the frame: no address, ID, code, QR or token leaves Chromium.
READ_CHECK = """async () => {
  const auth = parent.document.querySelector('home-assistant').hass.auth;
  if (auth.expired) await auth.refreshAccessToken();
  const headers = {'X-Woow-HA-Authorization': 'Bearer ' + auth.data.access_token,
    'X-Woow-Action': 'pairing'};
  const get = async path => {
    const r = await fetch(new URL(path, location.href), {headers,
      credentials: 'same-origin', cache: 'no-store', redirect: 'error'});
    if (r.status !== 200) throw new Error('read failed');
    return r.json();
  };
  const [status, state] = await Promise.all([get('./api/status'), get('./api/pairing?kind=phone')]);
  const address = document.getElementById('phone-address');
  const code = document.getElementById('phone-code');
  const active = state.state === 'active';
  const valueMatches = active
    ? address.value === new URL(status.publicUrl).origin &&
      code.value === state.pairing.code.replace(/[\\s-]/g, '').toUpperCase()
    : address.value === '' && code.value === '';
  const disabled = ['copy-phone-address', 'copy-phone-code'].every(id =>
    document.getElementById(id).disabled === !active);
  return {real_status_200: true, real_phone_pending_200: true,
    existing_active_pending: active, value_matches_backend: valueMatches,
    readonly_fields: address.readOnly && code.readOnly,
    copy_buttons_state_matches: disabled,
    secret_visibility_matches: document.getElementById('phone-secret').hidden === !active,
    labels_present: ['phone-address', 'phone-code'].every(id =>
      !!document.querySelector('label[for="' + id + '"]')),
    inactive_qr_absent: active ? null : !document.getElementById('phone-qr').hasAttribute('src')};
}"""


def require_origin():
    """Stop with a clear message when the caller did not name the HA instance under test."""
    if not ORIGIN:
        raise SystemExit('HA_ORIGIN is not set. Export HA_ORIGIN=<origin of the Home Assistant instance under test>, for example https://ha.example.com')


def run():
    require_origin()
    result = {'time_utc': datetime.now(timezone.utc).isoformat(),
        'scope': '候選前端＋真HA後端整合；唯讀 Chromium',
        'candidate_deployed': False, 'native_phone_tested': False,
        'complete': False, 'readonly_checks_passed': False,
        'pairing_mutations': 0, 'bot_operations': 0,
        'ownership': 'shared HA user+kind; POST replaces pending; DELETE has no expected ID',
        'not_tested': ['own pending mint', 'clipboard contents', 'expiry clearing',
            'cancel clearing', 'used clearing', 'native phone', 'installed candidate image'],
        'checks': {}, 'mobile_viewports': []}
    username = getpass.getpass('HA username (hidden): ')
    password = getpass.getpass('HA password (hidden): ')
    stage = 'launch'
    refresh = overlay = None
    blocked = []
    statuses = []
    page_errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROMIUM, headless=True,
            args=['--disable-dev-shm-usage'])
        context = browser.new_context(viewport={'width': 1440, 'height': 1000},
            service_workers='block')
        # Safety guard, never an API substitute. All allowed API requests go to HA.
        def guard(route):
            path = urlsplit(route.request.url).path
            if '/api/hassio_ingress/' in path and route.request.method not in ('GET', 'HEAD'):
                blocked.append(True)
                route.abort('blockedbyclient')
            else:
                route.continue_()
        context.route('**/*', guard)
        page = context.new_page()
        page.set_default_timeout(30000)
        def error_seen(error):
            # Attribute errors without serializing their message, stack or URL.
            stack = str(getattr(error, 'stack', ''))
            source = ('candidate_pairing_ui' if '/_woowtechbot/app.js' in stack else
                      'ha_frontend' if '/frontend_' in stack else 'unclassified')
            page_errors.append({'stage': stage, 'source': source})
        page.on('pageerror', error_seen)
        def response_seen(response):
            path = urlsplit(response.url).path
            if '/_woowtechbot/api/' in path:
                name = path.rsplit('/', 1)[-1]
                if name in ('status', 'pairing'):
                    statuses.append({'api': name, 'status': response.status,
                                     'method': response.request.method})
        page.on('response', response_seen)
        try:
            stage = 'login'
            page.goto(ORIGIN, wait_until='domcontentloaded')
            page.locator('input[name="username"]').fill(username)
            page.locator('input[name="password"]').fill(password)
            username = password = ''
            page.locator('input[name="password"]').press('Enter')
            page.locator('ha-sidebar').wait_for(state='visible')
            refresh = page.evaluate("""() => {
              const data = document.querySelector('home-assistant')?.hass?.auth?.data;
              if (data?.refresh_token) return data.refresh_token;
              for (const storage of [localStorage, sessionStorage]) {
                const raw = storage.getItem('hassTokens');
                if (raw) return JSON.parse(raw).refresh_token;
              }
              return null;
            }""")
            assert refresh
            result['checks']['real_ha_login'] = True
            stage = 'portal'
            page.locator('ha-sidebar a[href$="/local_woowtechbot"]').first.click()
            iframe = page.locator('iframe').first
            iframe.wait_for(state='visible')
            frame = iframe.element_handle().content_frame()
            frame.wait_for_url('**/api/hassio_ingress/**/_woowtechbot/')
            expect(frame.locator('#browser-generate')).to_be_enabled()
            stage = 'overlay'
            overlay = PairingUiOverlay(page, frame.url).install()
            frame.goto(frame.url, wait_until='domcontentloaded')
            expect(frame.locator('#browser-generate')).to_be_enabled()
            frame.locator('[data-screen="phone"]').click()
            frame.locator('#phone-generate:not([disabled])').wait_for(state='visible')
            stage = 'readonly_values'
            checks = frame.evaluate(READ_CHECK)
            result['checks'].update(checks)
            assert all(value is True for key, value in checks.items()
                       if key not in ('existing_active_pending', 'inactive_qr_absent'))
            assert checks['inactive_qr_absent'] is not False
            stage = 'mobile_viewports'
            for width in (320, 360, 390):
                page.set_viewport_size({'width': width, 'height': 844})
                layout = frame.evaluate("""() => {
                  const d = document.documentElement;
                  const visible = el => el && el.getClientRects().length > 0;
                  const targets = ['phone-generate', 'phone-cancel',
                    'copy-phone-address', 'copy-phone-code'].map(id => document.getElementById(id));
                  return {frame_width: innerWidth, no_horizontal_overflow:
                    d.scrollWidth <= d.clientWidth + 1,
                    visible_targets_min_44px: targets.filter(visible).every(el =>
                      el.getBoundingClientRect().height >= 44)};
                }""")
                result['mobile_viewports'].append({'browser_width': width, **layout})
                assert layout['no_horizontal_overflow'] and layout['visible_targets_min_44px']
            result['overlay'] = overlay.evidence()
            assert all(item['served'] > 0 for item in result['overlay']['assets'].values())
            assert not blocked
            result['readonly_checks_passed'] = True
        except Exception as error:
            # Playwright exception messages may include secrets or ingress URLs.
            result['failure'] = {'stage': stage, 'type': type(error).__name__}
        finally:
            username = password = ''
            if overlay:
                result['overlay'] = overlay.evidence()
                overlay.close()
            if refresh:
                try:
                    response = context.request.post(ORIGIN + '/auth/revoke', form={'token': refresh})
                    result['checks']['own_ha_login_revoked'] = response.status == 200
                except Exception:
                    result['checks']['own_ha_login_revoked'] = False
            refresh = None
            result['unexpected_ingress_writes_blocked'] = len(blocked)
            result['page_error_count'] = len(page_errors)
            result['page_error_sources'] = page_errors
            result['real_backend_responses'] = statuses
            context.close()
            browser.close()
    result['readonly_checks_passed'] = (result['readonly_checks_passed'] and
        result['checks'].get('own_ha_login_revoked', False))
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['readonly_checks_passed'] else 1


if __name__ == '__main__':
    raise SystemExit(run())
