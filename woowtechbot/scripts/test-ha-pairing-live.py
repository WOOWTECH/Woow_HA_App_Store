#!/usr/bin/env python3
"""Exercise an already installed, isolated HA pairing fixture; credentials stay in RAM."""
import argparse
import getpass
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin', required=True)
    parser.add_argument('--slug', required=True)
    parser.add_argument('--mode', choices=('fixture', 'production'), default='fixture')
    parser.add_argument('--public-origin', default=os.environ.get('BOT_ORIGIN', ''),
                        help='public origin of the bot under test (default: $BOT_ORIGIN); required in production mode')
    parser.add_argument('--published-route')
    parser.add_argument('--delete-published-app', action='store_true')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    origin = args.origin.rstrip('/')
    public_origin = args.public_origin.rstrip('/')
    if (args.mode == 'production' or args.delete_published_app) and not public_origin:
        parser.error('--public-origin or BOT_ORIGIN is not set. Export BOT_ORIGIN=<public origin of the bot under test>, for example https://bot.example.com')
    # This test mutates pairing state and signs out its own app session. Only
    # the explicitly named disposable fixture is supported.
    expected_slug = ('local_woowtechbot_pairing_verify_1120'
                     if args.mode == 'fixture' else 'local_woowtechbot')
    if args.slug != expected_slug:
        parser.error(f'expected {expected_slug} for {args.mode} mode')
    if args.delete_published_app and not args.published_route:
        parser.error('--delete-published-app requires --published-route')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    username = input('HA username: ')
    password = getpass.getpass('HA password (hidden): ')
    result = {'time_utc': datetime.now(timezone.utc).isoformat(),
        'scope': ('real HA Core/Supervisor and Chromium; isolated minimal pairing add-on'
                  if args.mode == 'fixture' else
                  'real HA Core/Supervisor and Chromium; installed woowtechbot production candidate'),
        'slug': args.slug, 'mode': args.mode, 'checks': {}, 'complete': False,
        'not_covered': ((['complete toolchain image installation']
                         if args.mode == 'fixture' else []) +
                        ['native phone app', 'real non-admin HA account',
                         'email delivery', 'HA reboot'])}
    stage = 'login'
    frame = prefix = refresh = tokens = None
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=['--disable-dev-shm-usage'])
        context = browser.new_context(viewport={'width': 1440, 'height': 1000})
        context.grant_permissions(['clipboard-read', 'clipboard-write'], origin=origin)
        page = context.new_page()
        page.set_default_timeout(45000)
        documents = []
        def record_document(response):
            if response.request.resource_type == 'document' and '/api/hassio_ingress/' in response.url:
                documents.append({'status': response.status,
                    'csp': response.headers.get('content-security-policy'),
                    'x_frame_options': response.headers.get('x-frame-options')})
        page.on('response', record_document)

        def app_api(route, method='GET', body=None):
            return frame.evaluate('''async ({url,method,body}) => {
              const r=await fetch(url,{method,credentials:'same-origin',
                headers:{'content-type':'application/json'},
                ...(body===null?{}:{body:JSON.stringify(body)})});
              return {status:r.status,body:await r.json().catch(()=>null)};
            }''', {'url': prefix + route, 'method': method, 'body': body})

        def raw_app(route, method='GET'):
            return frame.evaluate('''async ({url,method}) => {
              const r=await fetch(url,{method,credentials:'same-origin'});
              return {status:r.status,headers:Object.fromEntries(r.headers.entries()),
                body:method==='HEAD'?'':await r.text()};
            }''', {'url': prefix + route, 'method': method})

        def portal_api(route, method='GET', body=None, invalid=False, missing=False):
            return frame.evaluate('''async ({url,method,body,invalid,missing}) => {
              const auth=parent.document.querySelector('home-assistant').hass.auth;
              if(auth.expired) await auth.refreshAccessToken();
              const headers={'content-type':'application/json','x-woow-action':'pairing'};
              if(!missing) headers['x-woow-ha-authorization']='Bearer '+
                (invalid?'invalid-token-for-negative-check':auth.data.access_token);
              else headers['x-remote-user-admin']='1';
              const r=await fetch(url,{method,headers,credentials:'same-origin',
                ...(body===null?{}:{body:JSON.stringify(body)})});
              return {status:r.status,body:await r.json().catch(()=>null)};
            }''', {'url': prefix + '/_woowtechbot/api/' + route, 'method': method,
                   'body': body, 'invalid': invalid, 'missing': missing})

        def ready():
            frame.locator('#browser-generate').wait_for(state='attached')
            expect(frame.locator('#browser-generate')).to_be_enabled(timeout=45000)

        try:
            page.goto(origin, wait_until='domcontentloaded')
            page.locator('input[name="username"]').fill(username)
            page.locator('input[name="password"]').fill(password)
            password = ''
            page.locator('input[name="password"]').press('Enter')
            page.locator('ha-sidebar').wait_for(state='visible')
            stage = 'session_tokens'
            tokens = page.evaluate("""() => {
              for (const storage of [window.localStorage, window.sessionStorage]) {
                const raw = storage.getItem('hassTokens');
                if (raw) return JSON.parse(raw);
              }
              const data = document.querySelector('home-assistant')?.hass?.auth?.data;
              return data ? {refresh_token: data.refresh_token} : {};
            }""")
            refresh = tokens.get('refresh_token')
            if not refresh:
                raise RuntimeError('HA browser refresh token was not available for cleanup')
            result['checks']['real_ha_login'] = True
            stage = 'sidebar_portal'
            page.locator(f'ha-sidebar a[href$="/{args.slug}"]').first.click()
            iframe = page.locator('iframe').first
            iframe.wait_for(state='visible')
            frame = iframe.element_handle().content_frame()
            frame.wait_for_url('**/api/hassio_ingress/**/_woowtechbot/')
            prefix = frame.url.split('/_woowtechbot/', 1)[0]
            ready()
            result['checks']['real_sidebar_redirect_and_admin_auth'] = True
            status = portal_api('status')
            assert status['status'] == 200
            assert status['body']['adminEmailConfigured'] is True
            assert status['body']['seedStatus'] in ('seeded', 'already-processed', 'existing-admins')
            assert status['body']['emailReady'] is (args.mode == 'production')
            result['checks']['first_admin_seed_status'] = True
            browser_before = portal_api('pairing?kind=browser')
            phone_before = portal_api('pairing?kind=phone')
            assert browser_before['status'] == phone_before['status'] == 200
            assert browser_before['body']['state'] != 'active'
            assert phone_before['body']['state'] != 'active'
            result['checks']['no_preexisting_portal_pairing_replaced'] = True
            if args.mode == 'fixture':
                assert frame.locator('#phone-generate').is_disabled()
                assert portal_api('pairing', 'POST', {'kind': 'phone'})['status'] == 409
                result['checks']['phone_requires_independent_public_url'] = True
            else:
                stage = 'phone_ui_ready'
                expect(frame.locator('#phone-generate')).to_be_enabled(timeout=15000)
                frame.locator('[data-screen="phone"]').click()
                frame.locator('#phone-generate').click()
                expect(frame.locator('#phone-qr')).to_be_visible(timeout=15000)
                stage = 'phone_payload'
                phone = portal_api('pairing?kind=phone')['body']['pairing']
                external = urlsplit(phone['externalUrl'])
                invite = urlsplit(phone['inviteUrl'])
                phone_contract = {
                    'external_origin': f'{external.scheme}://{external.netloc}',
                    'external_path': external.path,
                    'external_fragment_has_code': external.fragment.startswith('code='),
                    'invite_scheme': invite.scheme,
                    'invite_host': invite.netloc,
                    'invite_has_query': bool(invite.query),
                    'qr_svg': phone['qrSvg'].lstrip().startswith('<svg'),
                }
                result['checks']['phone_payload_contract'] = phone_contract
                assert phone_contract == {
                    'external_origin': public_origin,
                    'external_path': '/pair',
                    'external_fragment_has_code': True,
                    'invite_scheme': 'openmausbot',
                    'invite_host': 'pair',
                    'invite_has_query': True,
                    'qr_svg': True,
                }
                old_phone_code = phone['code']
                stage = 'phone_cancel'
                frame.locator('#phone-cancel').click()
                expect(frame.locator('#phone-cancel')).to_be_hidden(timeout=15000)
                stage = 'phone_cancelled_code'
                refused = context.request.post(
                    public_origin + '/api/auth/pair',
                    data={'code': old_phone_code, 'cookie': True})
                assert refused.status == 401
                old_phone_code = phone = None
                result['checks']['public_phone_link_qr_and_cancel'] = True
                frame.locator('[data-screen="browser"]').click()
            assert portal_api('status', invalid=True)['status'] == 401
            assert portal_api('status', missing=True)['status'] == 401
            result['checks']['invalid_token_and_spoofed_header_refused'] = True
            assert app_api('/api/config')['status'] in (401, 403)
            email_probe = app_api('/api/auth/email/start', 'POST', {'email': 'seed@example.test'})
            if args.mode == 'fixture':
                assert email_probe['status'] == 503
                result['checks']['unpaired_app_protected_and_unconfigured_mail_blocked'] = True
            else:
                assert email_probe['status'] in (400, 403)
                result['checks']['unpaired_app_protected_and_off_list_mail_blocked'] = True
            # Capture only our iframe before minting any secret or loading an
            # account page; the HA sidebar and avatar are excluded.
            iframe.screenshot(path=str(args.output.with_suffix('.png')))
            stage = 'regenerate'
            frame.locator('[data-screen="browser"]').click()
            frame.locator('#browser-generate').click()
            expect(frame.locator('#browser-code')).not_to_have_value('', timeout=15000)
            first = portal_api('pairing?kind=browser')['body']['pairing']
            frame.locator('#copy-code').click()
            expect(frame.locator('#feedback')).to_have_text(re.compile('^已複製配對碼'))
            assert page.evaluate('navigator.clipboard.readText()') == first['code']
            frame.locator('#copy-link').click()
            expect(frame.locator('#feedback')).to_have_text(re.compile('^已複製一次性配對連結'))
            expected_copy = first['externalUrl'] if args.mode == 'production' else first['url']
            assert page.evaluate('navigator.clipboard.readText()') == expected_copy
            expected_copy = None
            page.evaluate("navigator.clipboard.writeText('')")
            result['checks']['clipboard_code_and_link_with_browser_permission'] = True
            ready()
            frame.locator('#browser-generate').click()
            expect(frame.locator('#browser-code')).not_to_have_value(first['code'], timeout=15000)
            expect(frame.locator('#browser-code')).not_to_have_value('')
            assert app_api('/api/auth/pair', 'POST', {'code': first['code'], 'cookie': True})['status'] == 401
            first = None
            live = portal_api('pairing?kind=browser')['body']['pairing']
            assert live['url'].startswith(prefix + '/pair#code=')
            if args.mode == 'fixture':
                assert live['externalUrl'] is None
            else:
                assert live['externalUrl'].startswith(public_origin + '/pair#code=')
            live = None
            result['checks']['regeneration_invalidates_old_code'] = True
            stage = 'real_app_pair_form'
            frame.locator('#browser-open').click()
            frame.locator('#pair-code').wait_for(state='visible')
            expect(frame.locator('#pair-code')).not_to_have_value('')
            frame.locator('#pair-code').press('Enter')
            expect(frame.locator('#pair-code')).to_have_count(0, timeout=15000)
            session = app_api('/api/auth/session')
            assert session['status'] == 200 and session['body']['kind'] == 'session'
            config = app_api('/api/config')
            assert config['status'] == 200 and len(config['body']['signIn']['admins']) >= 1
            config = session = None
            result['checks']['real_pair_form_and_seeded_admin_loaded'] = True
            if args.published_route:
                stage = 'published_apps_ingress'
                route = args.published_route
                assert route.startswith('/published/') and route.endswith('/')
                listed = app_api('/api/published-apps')
                assert listed['status'] == 200
                app = next((item for item in listed['body']['apps']
                            if urlsplit(item.get('url', '')).path == route), None)
                assert app is not None
                html = raw_app(route)
                csp = html['headers'].get('content-security-policy', '')
                assert html['status'] == 200 and 'Published Apps rc.9' in html['body']
                assert 'sandbox allow-scripts' in csp and 'allow-same-origin' not in csp
                assert html['headers'].get('cache-control') == 'no-store'
                head = raw_app(route, 'HEAD')
                post = raw_app(route, 'POST')
                assert head['status'] == 200 and head['body'] == ''
                assert post['status'] == 405 and post['headers'].get('allow') == 'GET, HEAD'
                for file, mime in (
                    ('report.docx', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'),
                    ('report.xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
                    ('report.pptx', 'application/vnd.openxmlformats-officedocument.presentationml.presentation')):
                    office = raw_app(route + file)
                    assert office['status'] == 200 and office['headers'].get('content-type') == mime
                assert raw_app('/api/cloud/services/hosting/v1/apps')['status'] != 200
                result['checks']['published_app_over_real_ha_ingress'] = {
                    'listed': True, 'html': True, 'cspOpaqueSandbox': True,
                    'head': True, 'postRefused': True, 'officeMime': True,
                    'relayApiPrivate': True,
                }
                if args.delete_published_app:
                    deleted = app_api('/api/published-apps/delete', 'POST', {'id': app['id']})
                    assert deleted['status'] == 200 and deleted['body']['ok'] is True
                    public = context.request.get(public_origin + route)
                    assert public.status == 404
                    result['checks']['own_published_app_deleted'] = True
                app = listed = None
            stage = 'cancel_used_preserves_session'
            frame.goto(prefix + '/_woowtechbot/', wait_until='domcontentloaded')
            ready()
            assert portal_api('pairing?kind=browser')['body']['pairing'] is None
            assert portal_api('pairing?kind=browser', 'DELETE')['status'] == 200
            assert app_api('/api/auth/session')['status'] == 200
            result['checks']['cancel_used_pairing_preserves_login'] = True
            stage = 'logout_and_redirect'
            assert app_api('/api/auth/logout', 'POST', {})['status'] == 200
            assert app_api('/api/auth/session')['status'] in (401, 403)
            result['checks']['own_app_session_revoked'] = True
            frame.goto(prefix + '/', wait_until='domcontentloaded')
            frame.wait_for_url('**/_woowtechbot/')
            ready()
            result['checks']['logout_returns_to_management_portal'] = True
            result['complete'] = True
        except Exception as error:
            # Browser assertion text can contain a pairing code or ingress URL.
            result['failure'] = {'stage': stage, 'type': type(error).__name__}
            result['failure']['url'] = page.url
            if 'Content Security Policy' in str(error):
                result['failure']['message'] = 'Test wait blocked by page CSP; do not weaken CSP.'
            result['ingress_documents'] = documents
            if frame:
                try:
                    result['failure']['portal_message'] = frame.locator('#connection-message').text_content(timeout=1000)
                except Exception:
                    pass
        finally:
            password = ''
            if frame and prefix:
                try:
                    for kind in ('browser', 'phone'):
                        portal_api('pairing?kind=' + kind, 'DELETE')
                    if not result['checks'].get('own_app_session_revoked'):
                        app_api('/api/auth/logout', 'POST', {})
                        result['checks']['own_app_session_revoked'] = app_api('/api/auth/session')['status'] in (401, 403)
                except Exception:
                    result['checks']['pending_cleanup_error'] = True
            if refresh:
                response = context.request.post(origin + '/auth/revoke', form={'token': refresh})
                result['checks']['own_ha_refresh_revoked'] = response.status == 200
            try:
                page.evaluate("navigator.clipboard.writeText('')")
            except Exception:
                pass
            refresh = tokens = None
            context.close()
            browser.close()
    result['complete'] = result['complete'] and result['checks'].get('own_ha_refresh_revoked', False)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['complete'] else 1


if __name__ == '__main__':
    raise SystemExit(run())
