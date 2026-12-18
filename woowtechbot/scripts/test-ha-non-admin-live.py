#!/usr/bin/env python3
"""Verify a temporary real HA non-admin cannot use the add-on management API."""
import argparse
import getpass
import json
import secrets
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright


def browser_tokens(page):
    return page.evaluate("""() => {
      for (const storage of [window.localStorage, window.sessionStorage]) {
        const raw = storage.getItem('hassTokens');
        if (raw) return JSON.parse(raw);
      }
      const data = document.querySelector('home-assistant')?.hass?.auth?.data;
      return data ? {access_token: data.access_token,
        refresh_token: data.refresh_token} : {};
    }""")


def login(page, origin, username, password):
    page.goto(origin, wait_until='domcontentloaded')
    page.locator('input[name="username"]').fill(username)
    page.locator('input[name="password"]').fill(password)
    page.locator('input[name="password"]').press('Enter')
    page.locator('ha-sidebar').wait_for(state='visible')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin', required=True)
    parser.add_argument('--slug', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    origin = args.origin.rstrip('/')
    admin_username = input('HA admin username: ')
    admin_password = getpass.getpass('HA admin password (hidden): ')
    temporary_username = 'wtb-acceptance-' + secrets.token_hex(8)
    temporary_password = secrets.token_urlsafe(30)
    evidence = {
        'time_utc': datetime.now(timezone.utc).isoformat(),
        'scope': 'real HA temporary non-admin authorization and cleanup',
        'origin': origin,
        'slug': args.slug,
        'checks': {},
        'complete': False,
    }
    user_id = admin_refresh = member_refresh = None
    stage = 'admin_login'
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=True, args=['--disable-dev-shm-usage'])
        admin_context = browser.new_context()
        member_context = browser.new_context()
        admin_page = admin_context.new_page()
        member_page = member_context.new_page()
        try:
            login(admin_page, origin, admin_username, admin_password)
            admin_password = ''
            admin_tokens = browser_tokens(admin_page)
            admin_refresh = admin_tokens.get('refresh_token')
            if not admin_refresh:
                raise RuntimeError('admin refresh token unavailable for cleanup')
            stage = 'remove_stale_temporary_users'
            removed_stale = admin_page.evaluate("""async name => {
              const hass=document.querySelector('home-assistant').hass;
              const users=await hass.callWS({type:'config/auth/list'});
              const stale=users.filter(user => user.name === name);
              for (const user of stale) {
                await hass.callWS({type:'config/auth/delete', user_id:user.id});
              }
              return stale.length;
            }""", 'woowtechbot temporary acceptance user')
            evidence['checks']['stale_temporary_users_removed'] = removed_stale
            stage = 'create_temporary_user'
            created_response = admin_page.evaluate("""async name => {
              const hass = document.querySelector('home-assistant').hass;
              return await hass.callWS({type:'config/auth/create', name,
                group_ids:['system-users'], local_only:false});
            }""", 'woowtechbot temporary acceptance user')
            created = created_response.get('user', created_response)
            evidence['checks']['create_response_shape'] = sorted(
                created_response.keys())
            evidence['checks']['created_user_shape'] = sorted(created.keys())
            user_id = created['id']
            listed = admin_page.evaluate("""async userId => {
              const hass=document.querySelector('home-assistant').hass;
              const users=await hass.callWS({type:'config/auth/list'});
              return users.find(user => user.id === userId);
            }""", user_id)
            groups = sorted((listed or {}).get(
                'group_ids', created.get('group_ids', [])))
            if (not listed or listed.get('is_admin') is True
                    or 'system-admin' in groups):
                raise AssertionError('temporary user unexpectedly has admin rights')
            stage = 'create_temporary_credentials'
            admin_page.evaluate("""async ({userId,username,password}) => {
              const hass = document.querySelector('home-assistant').hass;
              await hass.callWS({type:'config/auth_provider/homeassistant/create',
                user_id:userId, username, password});
            }""", {
                'userId': user_id,
                'username': temporary_username,
                'password': temporary_password,
            })
            evidence['checks']['temporary_non_admin_created'] = True
            evidence['checks']['temporary_user_group'] = groups
            stage = 'member_login'
            login(member_page, origin, temporary_username, temporary_password)
            temporary_password = ''
            member_tokens = browser_tokens(member_page)
            member_refresh = member_tokens.get('refresh_token')
            evidence['checks']['real_non_admin_login'] = bool(member_refresh)
            if not member_refresh:
                raise RuntimeError('member refresh token unavailable for cleanup')
            stage = 'sidebar_visibility'
            sidebar_count = member_page.locator(
                f'ha-sidebar a[href$="/{args.slug}"]').count()
            evidence['checks']['sidebar_link_visible_to_non_admin'] = sidebar_count > 0
            stage = 'direct_route_authorization'
            member_page.goto(f'{origin}/{args.slug}', wait_until='domcontentloaded')
            member_page.wait_for_timeout(3000)
            iframe = member_page.locator('iframe').first
            if iframe.count() == 0 or not iframe.is_visible():
                evidence['checks']['non_admin_denied_before_ingress'] = True
                evidence['checks']['management_api_status'] = None
            else:
                frame = iframe.element_handle().content_frame()
                frame.wait_for_url('**/api/hassio_ingress/**', timeout=30000)
                prefix = frame.url.split('/_woowtechbot/', 1)[0]
                response = frame.evaluate("""async url => {
                  const auth=parent.document.querySelector('home-assistant').hass.auth;
                  if(auth.expired) await auth.refreshAccessToken();
                  const result=await fetch(url, {credentials:'same-origin', headers:{
                    'x-woow-action':'pairing',
                    'x-woow-ha-authorization':'Bearer '+auth.data.access_token}});
                  return {status:result.status};
                }""", prefix + '/_woowtechbot/api/status')
                evidence['checks']['management_api_status'] = response['status']
                if response['status'] not in (401, 403):
                    raise AssertionError('non-admin management API was not denied')
                evidence['checks']['non_admin_management_api_denied'] = True
            evidence['complete'] = True
        except Exception as error:
            evidence['failure'] = {'stage': stage, 'type': type(error).__name__}
            detail = str(error).replace(temporary_username, '[redacted]')
            detail = detail.replace(temporary_password, '[redacted]')
            evidence['failure']['detail'] = detail[:500]
        finally:
            admin_password = temporary_password = ''
            if member_refresh:
                response = member_context.request.post(
                    origin + '/auth/revoke', form={'token': member_refresh})
                evidence['checks']['temporary_member_session_revoked'] = (
                    response.status == 200)
            if user_id:
                try:
                    deleted = admin_page.evaluate("""async userId => {
                      const hass=document.querySelector('home-assistant').hass;
                      await hass.callWS({type:'config/auth/delete', user_id:userId});
                      const users=await hass.callWS({type:'config/auth/list'});
                      return !users.some(user => user.id === userId);
                    }""", user_id)
                    evidence['checks']['temporary_user_deleted'] = deleted is True
                except Exception:
                    evidence['checks']['temporary_user_deleted'] = False
            if admin_refresh:
                response = admin_context.request.post(
                    origin + '/auth/revoke', form={'token': admin_refresh})
                evidence['checks']['own_admin_session_revoked'] = (
                    response.status == 200)
            user_id = admin_refresh = member_refresh = None
            admin_context.close()
            member_context.close()
            browser.close()
    evidence['complete'] = bool(
        evidence['complete']
        and evidence['checks'].get('temporary_member_session_revoked') is True
        and evidence['checks'].get('temporary_user_deleted') is True
        and evidence['checks'].get('own_admin_session_revoked') is True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(
        evidence, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(evidence, ensure_ascii=False))
    return 0 if evidence['complete'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
