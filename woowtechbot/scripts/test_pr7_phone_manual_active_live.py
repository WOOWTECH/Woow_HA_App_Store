#!/usr/bin/env python3
"""Real PR7 active pairing with a UUID HA admin fixture; credentials stay in RAM."""
import getpass
import json
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from pr7_pairing_ui_overlay import PairingUiOverlay
from test_pr7_phone_manual_live import CHROMIUM, ORIGIN, READ_CHECK, require_origin

OUTPUT = Path(__file__).resolve().parents[1] / '.test-pr7-ui' / 'active-result.json'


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


def run():
    require_origin()
    admin_name = getpass.getpass('HA admin username (hidden): ')
    admin_password = getpass.getpass('HA admin password (hidden): ')
    fixture_name = 'pr7-ui-' + str(uuid4())
    fixture_password = secrets.token_urlsafe(40)
    result = {'time_utc': datetime.now(timezone.utc).isoformat(),
        'scope': '候選前端＋真HA後端整合；UUID 臨時 HA admin；active Chromium',
        'candidate_deployed': False, 'native_phone_tested': False,
        'complete': False, 'active_checks_passed': False, 'checks': {}, 'cleanup': {},
        'not_tested': ['real TTL expiry clearing', 'native phone app', 'installed candidate image'],
        'mobile_viewports': []}
    stage = 'launch'
    user_id = admin_refresh = fixture_refresh = frame = overlay = None
    created_attempted = fixture_verified = minted_attempted = app_session_possible = False
    owned_ids = set()
    errors = []
    backend = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROMIUM, headless=True,
            args=['--disable-dev-shm-usage'])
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
            errors.append({'stage': stage, 'source': 'candidate_pairing_ui'
                if '/_woowtechbot/app.js' in stack else 'ha_frontend'
                if '/frontend_' in stack else 'unclassified'})
        page.on('pageerror', error_seen)

        def response_seen(response):
            # Only classify known auth endpoints. Never serialize full URLs or bodies.
            path = response.url.split('?', 1)[0]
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
            stage = 'create_fixture_user'
            admin_page.evaluate("""async () => {
              const users=await document.querySelector('home-assistant').hass.callWS({type:'config/auth/list'});
              window.__pr7BeforeIds=users.map(u=>u.id);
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
                u.group_ids.includes('system-admin') && !window.__pr7BeforeIds.includes(id);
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
            stage = 'candidate_overlay'
            page.locator('ha-sidebar a[href$="/local_woowtechbot"]').first.click()
            iframe = page.locator('iframe').first
            iframe.wait_for(state='visible')
            frame = iframe.element_handle().content_frame()
            frame.wait_for_url('**/api/hassio_ingress/**/_woowtechbot/')
            overlay = PairingUiOverlay(page, frame.url).install()
            frame.goto(frame.url, wait_until='domcontentloaded')
            expect(frame.locator('#browser-generate')).to_be_enabled()
            frame.locator('[data-screen="phone"]').click()
            expect(frame.locator('#phone-generate')).to_be_enabled()
            assert phone()['pairing'] is None
            assert api('/api/auth/session', portal=False)['status'] in (401, 403)
            result['checks']['no_existing_fixture_pending_or_app_session'] = True

            stage = 'mint_and_values'
            first = mint()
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
            assert all(asset['served'] > 0 for asset in overlay.evidence()['assets'].values())
            assert not any(error['source'] == 'candidate_pairing_ui' for error in errors)
            result['active_checks_passed'] = True
        except Exception as error:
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
            if overlay:
                result['overlay'] = overlay.evidence()
                try:
                    overlay.close()
                except Exception:
                    pass  # Context shutdown also removes this local route.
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
                      const before=window.__pr7BeforeIds;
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
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['active_checks_passed'] else 1


if __name__ == '__main__':
    raise SystemExit(run())
