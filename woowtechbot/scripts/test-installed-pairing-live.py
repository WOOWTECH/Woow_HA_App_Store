#!/usr/bin/env python3
"""Installed pairing UI acceptance; no response substitution or deployment.

Run interactively with --output /private/new-result.json --expected-version VERSION.
Both HA admin prompts use getpass. Credentials, pairing codes, QR data, cookies
and tokens stay in RAM; no browser storage state is exported. Output is sanitized.
HA_ORIGIN (required, no default host) names the Home Assistant instance under test.
--expected-version is declared metadata; Supervisor and loaded asset bytes supply
independent installed-version/frontend evidence. Real TTL and native app excluded.
"""
import argparse
import getpass
import hashlib
import json
import os
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

# The Home Assistant instance under test is named by the caller; no host is built in.
ORIGIN = os.environ.get('HA_ORIGIN', '').rstrip('/')
CHROMIUM = os.environ.get('HA_UI_TEST_CHROMIUM') or None
CDP_ENDPOINT = os.environ.get('HA_UI_TEST_CDP') or None
SOURCE_DIR = Path(__file__).resolve().parents[1] / 'addon' / 'pairing-ui'
# index.html currently links style.css (singular), not styles.css.
ASSET_NAMES = ('app.js', 'style.css', 'index.html')

# Evaluated in Chromium: return booleans, never codes, QR or account details.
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


def source_hashes():
    return {name: hashlib.sha256((SOURCE_DIR / name).read_bytes()).hexdigest()
            for name in ASSET_NAMES}


def installed_version(page):
    # Whitelist inside Chromium: Supervisor info can contain options/secrets.
    # Never return the response envelope, HA auth, URLs or exception messages.
    # Official frontend src/data/hassio/addon.ts fetchHassioAddonInfo contract:
    # callWS resolves the add-on data directly (Core unwraps the data envelope).
    return page.evaluate(r"""async () => {
      const source='HA authenticated WebSocket supervisor/api GET add-on info';
      try {
        const hass=document.querySelector('home-assistant').hass;
        const d=await hass.callWS({type:'supervisor/api',
          endpoint:'/addons/local_woowtechbot/info',method:'get'});
        const slug_matches=d?.slug==='local_woowtechbot';
        const version=slug_matches && typeof d.version==='string' &&
          /^[0-9A-Za-z][0-9A-Za-z._+\-]{0,79}$/.test(d.version) ? d.version : null;
        return {source,http_status:null,websocket_success:true,slug_matches,
          supervisor_result_ok:true,version,
          state:['started','stopped','error','unknown'].includes(d?.state)?d.state:null};
      } catch {
        return {source,http_status:null,websocket_success:false,slug_matches:false,
          supervisor_result_ok:false,version:null,state:null};
      }
    }""")


def loaded_asset_evidence(frame, responses, expected):
    evidence = []
    for name in ASSET_NAMES:
        observations = []
        for asset_name, response in responses:
            if asset_name != name or response.frame != frame:
                continue
            item = {'status': response.status,
                    'from_service_worker': response.from_service_worker}
            try:
                response.finished()
                body = response.body()
                item.update(bytes=len(body), sha256=hashlib.sha256(body).hexdigest())
                item['matches_local_source'] = bool(response.status == 200 and body and
                    not response.from_service_worker and item['sha256'] == expected[name])
            except Exception as error:
                item.update(matches_local_source=False, read_error=type(error).__name__)
            observations.append(item)
        evidence.append({'name': name, 'local_sha256': expected[name],
                         'observed': bool(observations), 'responses': observations,
                         'matches_local_source': bool(observations) and
                            all(o['matches_local_source'] for o in observations)})
    return evidence


def refresh_from_page(page):
    return page.evaluate("""() => {
      const data = document.querySelector('home-assistant')?.hass?.auth?.data;
      if (data?.refresh_token) return data.refresh_token;
      const raw = localStorage.getItem('hassTokens') || sessionStorage.getItem('hassTokens');
      return raw ? JSON.parse(raw).refresh_token : null;
    }""")


def login(page, username, password):
    page.goto(ORIGIN, wait_until='domcontentloaded')
    page.locator('input[name="username"]').fill(username)
    page.locator('input[name="password"]').fill(password)
    page.locator('input[name="password"]').press('Enter')
    page.locator('ha-sidebar').wait_for(state='visible')
    refresh = refresh_from_page(page)
    if not refresh:
        raise RuntimeError('own login cleanup token unavailable')
    return refresh


def run(expected_version, expected_hashes):
    admin_name = getpass.getpass('HA admin username (hidden): ')
    admin_password = getpass.getpass('HA admin password (hidden): ')
    fixture_name = 'installed-pairing-' + str(uuid4())
    fixture_password = secrets.token_urlsafe(40)
    result = {'time_utc': datetime.now(timezone.utc).isoformat(),
        'scope': '安裝版前端＋真 HA 後端；UUID 臨時 HA admin；Chromium',
        'metadata': {'expected_version': expected_version},
        'frontend_source': 'real network response bytes; local addon/pairing-ui SHA256',
        'native_phone_tested': False, 'bot_operations': 0,
        'complete': False, 'active_checks_passed': False,
        'installed_checks_passed': False, 'checks': {}, 'cleanup': {},
        'not_tested': ['real TTL expiry clearing', 'native phone app',
                       'full image provenance beyond Supervisor version and frontend hashes'],
        'mobile_viewports': []}
    stage = 'launch'
    user_id = admin_refresh = fixture_refresh = frame = None
    created_attempted = fixture_verified = minted_attempted = app_session_possible = False
    owned_ids = set()
    errors = []
    backend = []
    asset_responses = []
    with sync_playwright() as p:
        browser = (p.chromium.connect_over_cdp(CDP_ENDPOINT) if CDP_ENDPOINT else
                   p.chromium.launch(executable_path=CHROMIUM, headless=True,
                                     args=['--disable-dev-shm-usage']))
        result['chromium_version'] = browser.version
        admin_context = browser.new_context(service_workers='block')
        fixture_context = browser.new_context(service_workers='block',
            viewport={'width': 1440, 'height': 1000})
        fixture_context.grant_permissions(['clipboard-read', 'clipboard-write'], origin=ORIGIN)
        admin_page = admin_context.new_page()
        page = fixture_context.new_page()
        admin_page.set_default_timeout(30000)
        page.set_default_timeout(30000)

        def error_seen(error):
            stack = str(getattr(error, 'stack', ''))
            errors.append({'stage': stage, 'source': 'installed_pairing_ui'
                if '/_woowtechbot/app.js' in stack else 'ha_frontend'
                if '/frontend_' in stack else 'unclassified'})
        page.on('pageerror', error_seen)

        def response_seen(response):
            # Only classify known auth endpoints. Never serialize full URLs or bodies.
            parts = urlsplit(response.url)
            path = parts.path
            origin = urlsplit(ORIGIN)
            if (parts.scheme, parts.netloc) != (origin.scheme, origin.netloc):
                return
            if '/api/hassio_ingress/' in path and '/_woowtechbot/' in path:
                tail = path.rsplit('/_woowtechbot/', 1)[1]
                if not tail and response.request.resource_type == 'document':
                    tail = 'index.html'
                if tail in ASSET_NAMES:
                    asset_responses.append((tail, response))
            if '/_woowtechbot/api/' in path:
                kind = 'portal_' + path.rsplit('/', 1)[-1]
            elif '/api/hassio_ingress/' in path and '/api/auth/' in path:
                kind = 'app_auth_' + path.rsplit('/', 1)[-1]
            else:
                return
            if kind in ('portal_status', 'portal_pairing', 'app_auth_pair',
                        'app_auth_logout', 'app_auth_session'):
                backend.append({'api': kind, 'method': response.request.method,
                                'status': response.status})
        page.on('response', response_seen)

        def api(path, method='GET', body=None, portal=True):
            assert path in (('status', 'pairing?kind=phone') if portal else
                            ('/api/auth/pair', '/api/auth/session', '/api/auth/logout'))
            return frame.evaluate("""async ({path,method,body,portal}) => {
              const headers = {'Content-Type':'application/json'};
              if (portal) {
                const auth=parent.document.querySelector('home-assistant').hass.auth;
                if(auth.expired) await auth.refreshAccessToken();
                headers['X-Woow-HA-Authorization']='Bearer '+auth.data.access_token;
                headers['X-Woow-Action']='pairing';
              }
              const prefix=location.pathname.split('/_woowtechbot/')[0];
              const url=portal ? new URL('./api/'+path,location.href) : prefix+path;
              const r=await fetch(url,{method,headers,credentials:'same-origin',
                cache:'no-store',redirect:'error',
                ...(body===null ? {} : {body:JSON.stringify(body)})});
              return {status:r.status,body:await r.json().catch(()=>null)};
            }""", {'path': path, 'method': method, 'body': body, 'portal': portal})

        def phone():
            r = api('pairing?kind=phone')
            assert r['status'] == 200
            return r['body']

        def cleared():
            expect(frame.locator('#phone-secret')).to_be_hidden(timeout=15000)
            return frame.evaluate("""() => {
              const el=id=>document.getElementById(id);
              return !el('phone-address').value && !el('phone-code').value &&
                el('copy-phone-address').disabled && el('copy-phone-code').disabled &&
                !el('phone-qr').hasAttribute('src') &&
                !el('phone-open').hasAttribute('href') &&
                !el('phone-expiry').hasAttribute('datetime');
            }""")

        def mint():
            nonlocal minted_attempted
            assert fixture_verified
            expect(frame.locator('#phone-generate')).to_be_enabled()
            minted_attempted = True
            frame.locator('#phone-generate').click()
            expect(frame.locator('#phone-secret')).to_be_visible(timeout=15000)
            expect(frame.locator('#phone-generate')).to_be_enabled()
            value = phone()
            assert value['state'] == 'active'
            owned_ids.add(value['pairing']['id'])
            return value['pairing']

        try:
            stage = 'admin_login'
            admin_refresh = login(admin_page, admin_name, admin_password)
            admin_name = admin_password = ''
            stage = 'installed_version'
            version = installed_version(admin_page)
            result['installed_version_evidence'] = version
            result['checks']['installed_version_observed'] = bool(
                version['websocket_success'] and version['slug_matches'] and
                version['supervisor_result_ok'] and version['version'] and
                version['state'] == 'started')
            assert result['checks']['installed_version_observed']
            if expected_version is not None:
                version['matches_expected_metadata'] = version['version'] == expected_version
                assert version['matches_expected_metadata']
            stage = 'create_fixture_user'
            admin_page.evaluate("""async () => {
              const users=await document.querySelector('home-assistant').hass.callWS({type:'config/auth/list'});
              window.__installedPairingBeforeIds=users.map(u=>u.id);
            }""")
            created_attempted = True
            user_id = admin_page.evaluate("""async name => {
              const r=await document.querySelector('home-assistant').hass.callWS({
                type:'config/auth/create',name,group_ids:['system-admin'],local_only:false});
              return (r.user || r).id;
            }""", fixture_name)
            assert user_id
            result['checks']['unique_new_admin_created'] = admin_page.evaluate("""async ({id,name}) => {
              const users=await document.querySelector('home-assistant').hass.callWS({type:'config/auth/list'});
              const u=users.find(u=>u.id===id);
              return !!u && u.name===name && u.is_owner!==true &&
                u.group_ids.includes('system-admin') && !window.__installedPairingBeforeIds.includes(id);
            }""", {'id': user_id, 'name': fixture_name})
            assert result['checks']['unique_new_admin_created']
            stage = 'create_fixture_credentials'
            admin_page.evaluate("""async ({id,username,password}) => {
              await document.querySelector('home-assistant').hass.callWS({
                type:'config/auth_provider/homeassistant/create',user_id:id,username,password});
            }""", {'id': user_id, 'username': fixture_name, 'password': fixture_password})
            stage = 'fixture_login'
            fixture_refresh = login(page, fixture_name, fixture_password)
            fixture_password = ''
            fixture_verified = page.evaluate("""id =>
              document.querySelector('home-assistant').hass.user.id===id""", user_id)
            assert fixture_verified
            result['checks']['real_isolated_admin_login'] = True
            stage = 'installed_portal'
            page.locator('ha-sidebar a[href$="/local_woowtechbot"]').first.click()
            iframe = page.locator('iframe').first
            iframe.wait_for(state='visible')
            frame = iframe.element_handle().content_frame()
            frame.wait_for_url('**/api/hassio_ingress/**/_woowtechbot/')
            frame.wait_for_load_state('load')
            expect(frame.locator('#browser-generate')).to_be_enabled()
            frame.locator('[data-screen="phone"]').click()
            expect(frame.locator('#phone-generate')).to_be_enabled()
            stage = 'installed_asset_hashes'
            assets = loaded_asset_evidence(frame, asset_responses, expected_hashes)
            result['installed_assets'] = assets
            # JS and the actual linked stylesheet are required. If the browser's
            # document response is available, it too must match the local bytes.
            result['checks']['required_script_stylesheet_hashes_match'] = all(
                a['matches_local_source'] for a in assets if a['name'] != 'index.html')
            document = next(a for a in assets if a['name'] == 'index.html')
            result['index_document_hash_available'] = document['observed']
            result['checks']['all_observed_assets_match_local_source'] = all(
                a['matches_local_source'] for a in assets if a['observed'])
            assert result['checks']['required_script_stylesheet_hashes_match']
            assert result['checks']['all_observed_assets_match_local_source']
            if not document['observed']:
                result['not_tested'].append('index.html response bytes unavailable')
            stage = 'isolated_pending_baseline'
            assert phone()['pairing'] is None
            assert api('/api/auth/session', portal=False)['status'] in (401, 403)
            result['checks']['no_existing_fixture_pending_or_app_session'] = True

            stage = 'mint_and_values'
            first = mint()
            public = api('status')['body']['publicUrl']
            assert urlsplit(public).scheme == 'https'
            assert first['externalUrl'] == public.rstrip('/') + '/pair#code=' + quote(first['code'], safe='')
            result['checks']['scanner_compatible_public_pair_link'] = True
            checks = frame.evaluate(READ_CHECK)
            assert checks['existing_active_pending'] is True
            assert all(value is True for key, value in checks.items() if key != 'inactive_qr_absent')
            result['checks']['active_fields_match_real_backend'] = True
            result['checks']['readonly_labels_copy_enabled'] = True
            frame.wait_for_function("""() => {const i=document.getElementById('phone-qr');
              return i.complete && i.naturalWidth>0;}""")
            result['checks']['qr_and_invite_match_same_pairing'] = frame.evaluate("""p =>
              document.getElementById('phone-qr').getAttribute('src') ===
                'data:image/svg+xml;charset=utf-8,'+encodeURIComponent(p.qrSvg) &&
              document.getElementById('phone-open').href === new URL(p.inviteUrl).href &&
              document.getElementById('phone-expiry').dateTime === new Date(p.expiresAt).toISOString()
            """, first)
            assert result['checks']['qr_and_invite_match_same_pairing']
            result['received_ttl_seconds'] = round((first['expiresAt'] - time.time()*1000)/1000)

            stage = 'real_clipboard'
            for field, button, label in (('phone-address', 'copy-phone-address', '伺服器網址'),
                                         ('phone-code', 'copy-phone-code', '配對碼')):
                frame.evaluate("navigator.clipboard.writeText('')")
                frame.locator('#' + button).click()
                expect(frame.locator('#feedback')).to_contain_text('已複製' + label)
                equal = frame.evaluate("""async id => {
                  const value=document.getElementById(id).value;
                  return !!value && await navigator.clipboard.readText()===value;
                }""", field)
                assert equal
                result['checks'][field.replace('-', '_') + '_real_clipboard_exact'] = True
            frame.evaluate("navigator.clipboard.writeText('')")

            stage = 'active_mobile_viewports'
            for width in (320, 360, 390):
                page.set_viewport_size({'width': width, 'height': 844})
                layout = frame.evaluate("""async () => {
                  await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
                  const ids=['phone-address','phone-code','copy-phone-address',
                    'copy-phone-code','phone-generate','phone-cancel'];
                  const elements=ids.map(id=>document.getElementById(id));
                  return {frame_width:innerWidth,
                    active_fields_visible:elements.every(el=>el.getClientRects().length>0),
                    no_horizontal_overflow:document.documentElement.scrollWidth<=innerWidth+1,
                    fields_and_buttons_fit:elements.every(el=>{const r=el.getBoundingClientRect();
                      return r.left>=-1 && r.right<=innerWidth+1;}),
                    buttons_min_44px:elements.filter(el=>el.tagName==='BUTTON').every(el=>
                      el.getBoundingClientRect().height>=44)};
                }""")
                assert all(value is True for key, value in layout.items() if key != 'frame_width')
                result['mobile_viewports'].append({'browser_width': width, **layout})

            stage = 'cancel_and_clear'
            frame.locator('#phone-cancel').click()
            # Secrets also hide while DELETE is in flight; wait for its final UI state.
            expect(frame.locator('#phone-badge')).to_have_text('已取消', timeout=15000)
            stage = 'cancel_fields_cleared'
            result['checks']['cancel_fields_cleared'] = cleared()
            assert result['checks']['cancel_fields_cleared']
            stage = 'cancel_backend_pending_absent'
            result['checks']['cancel_backend_pending_absent'] = phone()['pairing'] is None
            assert result['checks']['cancel_backend_pending_absent']
            stage = 'cancelled_code_refused'
            app_session_possible = True  # Fresh context: any session would be ours.
            refused = api('/api/auth/pair', 'POST', {'code': first['code'], 'cookie': True}, portal=False)
            assert refused['status'] == 401
            result['checks']['cancel_clears_all_fields_and_rejects_code'] = True

            stage = 'redeem_manual_code'
            second = mint()
            assert second['id'] != first['id']
            manual_code = frame.locator('#phone-code').input_value()
            assert len(manual_code) == 12
            redeemed = api('/api/auth/pair', 'POST', {'code': manual_code, 'cookie': True,
                'label': fixture_name}, portal=False)
            assert redeemed['status'] == 200
            session = api('/api/auth/session', portal=False)
            assert session['status'] == 200 and session['body']['kind'] == 'session'
            result['checks']['visible_normalized_code_redeemed_real_backend'] = True
            stage = 'used_poll_and_clear'
            assert cleared()  # Wait for the real backend poll, without clock manipulation.
            assert phone()['pairing'] is None
            expect(frame.locator('#phone-badge')).to_have_text('已使用或失效')
            assert api('/api/auth/session', portal=False)['status'] == 200
            result['checks']['real_used_poll_clears_all_fields_preserves_session'] = True
            assert not any(error['source'] == 'installed_pairing_ui' for error in errors)
            result['active_checks_passed'] = True
        except (Exception, KeyboardInterrupt) as error:
            result['failure'] = {'stage': stage, 'type': type(error).__name__}
        finally:
            admin_name = admin_password = fixture_password = ''
            for target, is_fixture in ((admin_page, False), (page, True)):
                try:
                    if is_fixture and not fixture_refresh:
                        fixture_refresh = refresh_from_page(target)
                    elif not is_fixture and not admin_refresh:
                        admin_refresh = refresh_from_page(target)
                except Exception:
                    pass
            if frame and fixture_verified:
                if minted_attempted:
                    try:
                        assert page.evaluate("""id =>
                          document.querySelector('home-assistant').hass.user.id===id""", user_id)
                        remaining = phone()
                        if remaining['pairing']:
                            # Only this UUID user's pending key; password never left RAM.
                            owned_ids.add(remaining['pairing']['id'])
                            assert api('pairing?kind=phone', 'DELETE')['status'] == 200
                        result['cleanup']['own_pending_absent'] = phone()['pairing'] is None
                    except Exception:
                        result['cleanup']['own_pending_absent'] = False
                if app_session_possible:
                    try:
                        if api('/api/auth/session', portal=False)['status'] == 200:
                            assert api('/api/auth/logout', 'POST', {}, portal=False)['status'] == 200
                        result['cleanup']['own_app_session_revoked'] = (
                            api('/api/auth/session', portal=False)['status'] in (401, 403))
                    except Exception:
                        result['cleanup']['own_app_session_revoked'] = False
                try:
                    frame.evaluate("navigator.clipboard.writeText('')")
                    result['cleanup']['clipboard_empty'] = frame.evaluate(
                        "async () => await navigator.clipboard.readText()==='' ")
                except Exception:
                    result['cleanup']['clipboard_empty'] = False
            if fixture_refresh:
                try:
                    r=fixture_context.request.post(ORIGIN+'/auth/revoke',form={'token':fixture_refresh})
                    result['cleanup']['fixture_ha_login_revoked'] = r.status == 200
                except Exception:
                    result['cleanup']['fixture_ha_login_revoked'] = False
            if created_attempted:
                try:
                    # Recover only this exact UUID name if create's response was lost.
                    # Never delete by a shared name or IDs predating this run.
                    cleanup = admin_page.evaluate("""async ({id,name}) => {
                      const hass=document.querySelector('home-assistant').hass;
                      const before=window.__installedPairingBeforeIds;
                      let users=await hass.callWS({type:'config/auth/list'});
                      const candidates=users.filter(u=>u.name===name && !before.includes(u.id));
                      if (!id) {
                        if(candidates.length>1) throw new Error('ambiguous fixture');
                        id=candidates[0]?.id;
                      }
                      if(id) {
                        const u=users.find(u=>u.id===id);
                        if(u && (before.includes(id) || u.name!==name || u.is_owner===true ||
                          !u.group_ids.includes('system-admin'))) throw new Error('fixture changed');
                        if(u) await hass.callWS({type:'config/auth/delete',user_id:id});
                      }
                      users=await hass.callWS({type:'config/auth/list'});
                      return {own_temporary_user_deleted:!users.some(u=>u.id===id),
                        existing_user_ids_preserved:before.every(id=>users.some(u=>u.id===id))};
                    }""", {'id': user_id, 'name': fixture_name})
                    result['cleanup'].update(cleanup)
                except Exception:
                    result['cleanup']['own_temporary_user_deleted'] = False
            if admin_refresh:
                try:
                    r=admin_context.request.post(ORIGIN+'/auth/revoke',form={'token':admin_refresh})
                    result['cleanup']['own_admin_login_revoked'] = r.status == 200
                except Exception:
                    result['cleanup']['own_admin_login_revoked'] = False
            result['page_error_sources'] = errors
            result['real_backend_responses'] = backend
            result['own_pairing_ids_observed'] = len(owned_ids)
            admin_refresh = fixture_refresh = user_id = None
            admin_context.close()
            fixture_context.close()
            browser.close()
    required_cleanup = ('own_pending_absent', 'own_app_session_revoked', 'clipboard_empty',
        'fixture_ha_login_revoked', 'own_temporary_user_deleted',
        'existing_user_ids_preserved', 'own_admin_login_revoked')
    result['active_checks_passed'] = bool(result['active_checks_passed'] and
        all(result['cleanup'].get(key) is True for key in required_cleanup))
    result['installed_checks_passed'] = result['active_checks_passed']
    result['complete'] = result['installed_checks_passed']
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path,
                        help='New private JSON output file; existing evidence is not overwritten')
    parser.add_argument('--expected-version', required=True,
                        help='Expected version metadata; never used as the observed version')
    args = parser.parse_args()
    if not ORIGIN:
        parser.error('HA_ORIGIN is not set. Export HA_ORIGIN=<origin of the Home Assistant instance under test>, for example https://ha.example.com')
    if args.expected_version is not None and not re.fullmatch(
            r'[0-9A-Za-z][0-9A-Za-z._+\-]{0,79}', args.expected_version):
        parser.error('expected-version must be a version label')
    if not args.output.is_absolute():
        parser.error('output must be an absolute private path')
    if not __debug__:
        parser.error('run without Python -O; acceptance assertions must remain enabled')
    # Reserve a fresh 0600 file before any HA activity; no storage state is saved.
    args.output.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    try:
        fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                     getattr(os, 'O_NOFOLLOW', 0), 0o600)
    except OSError:
        parser.error('cannot create a new private output file')
    with os.fdopen(fd, 'w', encoding='utf-8') as output:
        try:
            result = run(args.expected_version, source_hashes())
        except (Exception, KeyboardInterrupt) as error:
            # Playwright exceptions may contain ingress URLs: export type only.
            result = {'complete': False, 'installed_checks_passed': False,
                      'metadata': {'expected_version': args.expected_version},
                      'failure': {'stage': 'setup_or_shutdown', 'type': type(error).__name__}}
        output.write(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
        output.flush()
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['installed_checks_passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
