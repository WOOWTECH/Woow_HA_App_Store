#!/usr/bin/env python3
"""Real natural-TTL expiry only; UUID HA admin fixture, secrets only in RAM."""
import getpass
import json
import secrets
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from pr7_pairing_ui_overlay import PairingUiOverlay
from test_pr7_phone_manual_live import CHROMIUM, ORIGIN, READ_CHECK, require_origin
from test_pr7_phone_manual_active_live import login, refresh_from_page

OUTPUT = Path(__file__).resolve().parents[1] / '.test-pr7-ui' / 'expiry-result.json'



def run():
    require_origin()
    admin_name = getpass.getpass('HA admin username (hidden): ')
    admin_password = getpass.getpass('HA admin password (hidden): ')
    fixture_name = 'pr7-expiry-' + str(uuid4())
    fixture_password = secrets.token_urlsafe(40)
    result = {'time_utc': datetime.now(timezone.utc).isoformat(),
        'scope': '候選前端＋真HA後端整合；UUID 臨時 HA admin；自然 TTL expiry 專項',
        'candidate_deployed': False, 'native_phone_tested': False,
        'complete': False, 'expiry_checks_passed': False, 'checks': {}, 'cleanup': {},
        'not_tested': ['native phone app', 'installed candidate image'],
        'not_repeated': ['cancel/use/clipboard/mobile: covered by active-result.json'],
        'server_clock_modified': False, 'api_mocked': False,
        'wait_segment_limit_seconds': 30, 'wait_segments_ms': []}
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

            stage = 'natural_expiry_wait'
            code_before_expiry = frame.locator('#phone-code').input_value()
            assert len(code_before_expiry) == 12
            assert 0 < result['received_ttl_seconds'] <= 610
            expected = datetime.fromtimestamp(first['expiresAt']/1000, timezone.utc).isoformat()
            result['expected_expiry_utc'] = expected
            result['wait_started_utc'] = datetime.now(timezone.utc).isoformat()
            started = time.monotonic()
            print(json.dumps({'event':'expiry_wait_started', 'expected_expiry_utc':expected,
                'received_ttl_seconds':result['received_ttl_seconds']}), flush=True)
            # Read the real clock; do not install a fake clock, inject responses,
            # change TTL or redeem/cancel this pairing before its natural expiry.
            target = first['expiresAt']/1000 + 1.5
            while time.time() < target:
                wait_ms = max(1, min(30000, int((target-time.time())*1000)))
                frame.wait_for_timeout(wait_ms)
                result['wait_segments_ms'].append(wait_ms)
                print(json.dumps({'event':'expiry_wait', 'remaining_seconds':
                    max(0, round(first['expiresAt']/1000-time.time()))}), flush=True)
            result['waited_seconds_monotonic'] = round(time.monotonic()-started, 3)
            assert result['waited_seconds_monotonic'] >= result['received_ttl_seconds'] - 2
            assert time.time()*1000 >= first['expiresAt']
            stage = 'natural_expiry_fields'
            result['checks']['natural_expiry_clears_fields_qr_link_copy'] = cleared()
            assert result['checks']['natural_expiry_clears_fields_qr_link_copy']
            badge = frame.locator('#phone-badge').text_content()
            assert badge in ('已到期', '已使用或失效')
            result['expiry_badge'] = badge
            result['observed_expired_utc'] = datetime.now(timezone.utc).isoformat()
            stage = 'expired_backend_pending'
            result['checks']['expired_backend_pending_absent'] = phone()['pairing'] is None
            assert result['checks']['expired_backend_pending_absent']
            result['checks']['one_mint_no_cancel_or_redeem_before_expiry'] = (
                sum(r['api'] == 'portal_pairing' and r['method'] == 'POST' for r in backend) == 1
                and not any(r['method'] == 'DELETE' or r['api'] == 'app_auth_pair' for r in backend))
            assert result['checks']['one_mint_no_cancel_or_redeem_before_expiry']
            stage = 'expired_code_refused'
            app_session_possible = True  # Any session in this fresh context is ours.
            refused = api('/api/auth/pair', 'POST',
                {'code':code_before_expiry, 'cookie':True}, portal=False)
            result['checks']['expired_visible_code_401'] = refused['status'] == 401
            assert result['checks']['expired_visible_code_401']
            assert all(asset['served'] > 0 for asset in overlay.evidence()['assets'].values())
            assert not any(error['source'] == 'candidate_pairing_ui' for error in errors)
            result['expiry_checks_passed'] = True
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
                        session = api('/api/auth/session', portal=False)
                        if session['status'] == 200:
                            assert api('/api/auth/logout', 'POST', {}, portal=False)['status'] == 200
                        result['cleanup']['own_app_session_absent'] = (
                            api('/api/auth/session', portal=False)['status'] in (401, 403))
                    except Exception:
                        result['cleanup']['own_app_session_absent'] = False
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
            result['real_backend_response_counts'] = [
                {'api':api_name,'method':method,'status':status,'count':count}
                for (api_name,method,status),count in Counter(
                    (r['api'],r['method'],r['status']) for r in backend).items()]
            result['own_pairing_ids_observed'] = len(owned_ids)
            admin_refresh = fixture_refresh = user_id = None
            admin_context.close()
            fixture_context.close()
            browser.close()
    required_cleanup = ('own_pending_absent', 'own_app_session_absent', 'clipboard_empty',
        'fixture_ha_login_revoked', 'own_temporary_user_deleted',
        'existing_user_ids_preserved', 'own_admin_login_revoked')
    result['expiry_checks_passed'] = bool(result['expiry_checks_passed'] and
        all(result['cleanup'].get(key) is True for key in required_cleanup))
    result['complete'] = result['expiry_checks_passed']
    result['finished_utc'] = datetime.now(timezone.utc).isoformat()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['expiry_checks_passed'] else 1


if __name__ == '__main__':
    raise SystemExit(run())
