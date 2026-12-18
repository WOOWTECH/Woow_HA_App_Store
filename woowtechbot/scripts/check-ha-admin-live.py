#!/usr/bin/env python3
"""Read-only HA browser/token contract check; no add-on installation or mail."""
import argparse
import getpass
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def verify(origin, token):
    script = r"""
const {verifyHaAdmin}=require(process.argv[1]);
let input=''; for await(const chunk of process.stdin) input+=chunk;
const {origin,token}=JSON.parse(input);
try { await verifyHaAdmin(origin,token); console.log(JSON.stringify({status:200,admin:true})); }
catch(e) { console.log(JSON.stringify({status:e.status||500,admin:false})); }
"""
    result = subprocess.run(['node', '--input-type=commonjs', '-e',
        '(async()=>{' + script + '})()', str(ROOT / 'addon/ha-admin.cjs')],
        input=json.dumps({'origin': origin, 'token': token}), text=True,
        capture_output=True, timeout=15, check=True)
    return json.loads(result.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    origin = args.origin.rstrip('/')
    username = input('HA username: ')
    password = getpass.getpass('HA password (hidden): ')
    evidence = {'time_utc': datetime.now(timezone.utc).isoformat(), 'origin': origin,
        'scope': 'real HA login, same-origin iframe auth bridge and server-side current_user verification',
        'checks': {}, 'not_covered': ['actual add-on portal installation', 'non-admin real account', 'native phone', 'email delivery']}
    refresh = token = None
    stage = 'login'
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=['--disable-dev-shm-usage'])
        context = browser.new_context()
        page = context.new_page()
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
              return data ? {access_token: data.access_token,
                refresh_token: data.refresh_token} : {};
            }""")
            refresh = tokens.get('refresh_token')
            if not refresh:
                raise RuntimeError('HA browser refresh token was not available for cleanup')
            stage = 'iframe_auth_contract'
            evidence['checks']['auth_contract'] = page.evaluate("""() => {
              const hass=document.querySelector('home-assistant')?.hass;
              return {hasHass:!!hass, hasAuth:!!hass?.auth,
                refresh:typeof hass?.auth?.refreshAccessToken,
                hasToken:!!hass?.auth?.data?.access_token};
            }""")
            token = page.evaluate("""async () => {
              const iframe=document.createElement('iframe'); document.body.append(iframe);
              try {
                const auth=iframe.contentWindow.parent.document.querySelector('home-assistant').hass.auth;
                if(auth.expired) await auth.refreshAccessToken(); return auth.data.access_token;
              } finally { iframe.remove(); }
            }""")
            evidence['checks']['real_browser_iframe_access_token'] = bool(token)
            stage = 'core_verification'
            config = context.request.get(origin + '/api/config', headers={'authorization': 'Bearer ' + token}).json()
            evidence['core_version'] = config.get('version')
            evidence['checks']['real_core_admin_verification'] = verify(origin, token)
            assert evidence['checks']['real_core_admin_verification'] == {'status': 200, 'admin': True}
        except Exception as error:
            evidence['failure_type'] = type(error).__name__
            evidence['failure_stage'] = stage
            evidence['failure_url'] = page.url
            try:
                evidence['failure_page'] = page.locator('body').inner_text()[:500]
            except Exception:
                pass
        finally:
            password = ''
            if refresh:
                response = context.request.post(origin + '/auth/revoke', form={'token': refresh})
                evidence['checks']['own_refresh_session_revoked'] = response.status == 200
                if token:
                    evidence['checks']['revoked_token_refused'] = verify(origin, token)
            token = refresh = tokens = None
            context.close(); browser.close()
    evidence['complete'] = (not evidence.get('failure_type') and
        evidence['checks'].get('own_refresh_session_revoked') is True and
        evidence['checks'].get('revoked_token_refused') == {'status': 401, 'admin': False})
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(evidence, ensure_ascii=False))
    return 0 if evidence['complete'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
