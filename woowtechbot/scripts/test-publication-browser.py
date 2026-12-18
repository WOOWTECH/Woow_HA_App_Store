#!/usr/bin/env python3
"""Real Chromium regression, isolated relay/edges with synthetic app/HA upstreams."""
import argparse
import hashlib
import json
import os
import select
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parent.parent


def run():
    result = {'scope': 'isolated Chromium / real hosting relay and edges; synthetic app and HA upstreams',
              'installed_ha_tested': False, 'checks': {}, 'complete': False}
    with tempfile.TemporaryDirectory(prefix='wtb-browser-cert-') as tmp:
        key, cert = Path(tmp) / 'key.pem', Path(tmp) / 'cert.pem'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                        '-subj', '/CN=apps.example.test', '-addext',
                        'subjectAltName=DNS:apps.example.test,DNS:bot.example.test,DNS:ha.example.test,IP:127.0.0.1',
                        '-keyout', str(key), '-out', str(cert)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        child = subprocess.Popen(['node', str(ROOT / 'scripts/fixtures/publication-browser.cjs')],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                 env={**os.environ, 'FIXTURE_TLS_KEY': str(key), 'FIXTURE_TLS_CERT': str(cert)})
        try:
            if not select.select([child.stdout], [], [], 20)[0]:
                raise RuntimeError('fixture startup timed out')
            fixture = json.loads(child.stdout.readline())
            assert fixture['ready']
            origins, site = fixture['origins'], fixture['sitePath']
            with sync_playwright() as pw:
                browser_args = ['--disable-dev-shm-usage', '--no-proxy-server',
                                '--host-resolver-rules=MAP *.example.test 127.0.0.1']
                browser = pw.chromium.launch(headless=True, args=browser_args)
                # Certificate relaxation is confined to these synthetic loopback hosts.
                context = browser.new_context(ignore_https_errors=True)
                try:
                    seed = context.new_page()
                    for origin in [origins['bot'], origins['ha']]:
                        seed.goto(origin + '/fixture-seed', wait_until='load')
                    seed.close()
                    def get(url, headers=None, max_redirects=0):
                        parsed = urlsplit(url)
                        target = 'https://127.0.0.1:' + str(fixture['port']) + parsed.path
                        if parsed.query:
                            target += '?' + parsed.query
                        return context.request.get(target, headers={'Host': parsed.netloc, **(headers or {})},
                                                   max_redirects=max_redirects)
                    app = context.new_page()
                    errors = []
                    app.on('pageerror', lambda error: errors.append(type(error).__name__))
                    response = app.goto(origins['published'] + site, wait_until='networkidle')
                    assert response.status == 200
                    assert hashlib.sha256(response.body()).hexdigest() == fixture['index_sha256']
                    assert 'allow-same-origin' in response.headers.get('content-security-policy', '')
                    assert 'no-transform' in response.headers.get('cache-control', '')
                    app.wait_for_function("Object.values(window.parity).every(v=>v!=='pending')")
                    values = app.evaluate('window.parity')
                    assert values['module'] == values['classic'] == 'ok'
                    assert values['json'] == 42 and values['storage'] == '報價草稿42'
                    assert not values['cookieLeak'] and not values['storageLeak']
                    assert values['managementFetch'] == 'TypeError'
                    app.locator('#calculate').click()
                    assert app.locator('#answer').inner_text() == '42'
                    assert not errors
                    result['checks']['modules_json_classic_calculator_and_storage'] = True
                    result['checks']['published_origin_cannot_read_management_cookie_or_storage'] = True
                    app.locator('#draft').fill('使用者修改的草稿99')
                    app.locator('#save-draft').click()
                    app.reload(wait_until='networkidle')
                    assert app.locator('#draft').input_value() == '使用者修改的草稿99'
                    result['checks']['draft_survives_reload'] = True
                    app.close()
                    again = context.new_page()
                    again.goto(origins['published'] + site, wait_until='networkidle')
                    assert again.locator('#draft').input_value() == '使用者修改的草稿99'
                    again.close()
                    result['checks']['draft_available_in_new_page'] = True

                    for origin in [origins['bot'], origins['ha'] + '/api/hassio_ingress/fixture']:
                        for code in [200, 401, 403, 500, 302]:
                            response = get(origin + '/api/auth/session?status=' + str(code))
                            assert response.status == code
                            assert response.headers.get('cache-control') == 'no-store'
                        response = get(origin + '/api/pair?status=403')
                        assert response.status == 403 and response.headers.get('cache-control') == 'no-store'
                        for untrusted in [origins['published'], 'null']:
                            response = get(origin + '/api/config', headers={'Origin': untrusted})
                            assert response.status == 403
                        response = get(origin + site + '?keep=query')
                        assert response.status == 302
                        assert response.headers['location'] == origins['published'] + site + '?keep=query'
                        assert 'set-cookie' not in response.headers
                    result['checks']['both_management_edges_no_store_across_statuses'] = True
                    result['checks']['published_and_opaque_origins_denied_by_both_management_edges'] = True
                    result['checks']['legacy_links_redirect_with_path_and_query_preserved'] = True

                    sidebar = context.new_page()
                    sidebar.goto(origins['ha'] + '/fixture-sidebar', wait_until='networkidle')
                    frame = sidebar.locator('#sidebar').element_handle().content_frame()
                    frame.wait_for_function("window.parity?.module==='ok'&&window.parity.json===42")
                    assert frame.url == origins['published'] + site
                    values = frame.evaluate('window.parity')
                    assert values['parent'] == 'SecurityError'
                    assert values['storage'] == '使用者修改的草稿99' and not values['storageLeak'] and not values['cookieLeak']
                    frame.locator('#calculate').click()
                    assert frame.locator('#answer').inner_text() == '42'
                    result['checks']['sidebar_navigation_keeps_working_on_separate_origin'] = True
                    result['checks']['published_iframe_cannot_read_ha_parent_storage'] = True
                    embed = context.new_page()
                    embed.goto('https://embed.example.test:' + str(fixture['port']) + '/fixture-embed', wait_until='networkidle')
                    embedded = embed.locator('#public-embed').element_handle().content_frame()
                    embedded.wait_for_function("window.parity?.module==='ok'&&window.parity.json===42")
                    assert embedded.evaluate('window.parity.parent') == 'SecurityError'
                    assert not embedded.evaluate('window.parity.storageLeak||window.parity.cookieLeak')
                    embed.close()
                    result['checks']['public_third_party_embedding_kept_with_parent_isolation'] = True
                    response = get('https://127.0.0.1:' + str(fixture['port']) + '/fixture-stats')
                    stats = response.json()
                    assert not any(x['origin'] in [origins['published'], 'null'] for x in stats['upstream'])
                    assert sum(x['origin'] == origins['published'] for x in stats['denied']) >= 2
                    result['checks']['denied_requests_never_reach_app_upstream'] = True
                    result['page_errors'] = errors
                    sidebar.close()
                finally:
                    context.close()
                    browser.close()
                profile = str(Path(tmp) / 'isolated-browser-profile')
                persistent = pw.chromium.launch_persistent_context(profile, headless=True,
                    args=browser_args, ignore_https_errors=True)
                try:
                    draft = persistent.new_page()
                    draft.goto(origins['published'] + site, wait_until='networkidle')
                    draft.locator('#draft').fill('瀏覽器重啟後的草稿123')
                    draft.locator('#save-draft').click()
                finally:
                    persistent.close()
                recovered = pw.chromium.launch_persistent_context(profile, headless=True,
                    args=browser_args, ignore_https_errors=True)
                try:
                    draft = recovered.new_page()
                    draft.goto(origins['published'] + site, wait_until='networkidle')
                    assert draft.locator('#draft').input_value() == '瀏覽器重啟後的草稿123'
                    result['checks']['draft_survives_browser_process_restart'] = True
                finally:
                    recovered.close()
            result['complete'] = all(result['checks'].values())
        finally:
            if child.stdin:
                child.stdin.close()
            try:
                child.wait(timeout=6)
            except subprocess.TimeoutExpired:
                child.terminate()
                try:
                    child.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=4)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error('run without Python -O; assertions must remain enabled')
    result = run()
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(0 if result['complete'] else 1)
