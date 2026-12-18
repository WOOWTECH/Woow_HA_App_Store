#!/usr/bin/env python3
"""Verify only the current commercial30 fixture through the real public HA endpoint.

Requires its own .test-commercial30 state, prior artifact validations and receiver.
No API mocks. No claim of native Android or complete chat UI acceptance.
BOT_ORIGIN (required, no default host) names the public origin of the bot under test.
"""
import hashlib
import json
import os
import sys
import urllib.request
from urllib.parse import urlsplit
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]/'.test-commercial30'
BASE=os.environ.get('BOT_ORIGIN','').rstrip('/')
if not BASE:
    raise SystemExit('BOT_ORIGIN is not set. Export BOT_ORIGIN=<public origin of the bot under test>, for example https://bot.example.com')
s=json.loads((ROOT/'state.json').read_text())
token=json.loads((ROOT/'receiver.json').read_text())['token']
headers={'authorization':'Bearer '+token,'User-Agent':'woowtechbot-ha-acceptance/1.0'}

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, hdrs, newurl):
        return None

opener=urllib.request.build_opener(NoRedirect)

def get(path,auth=True):
    assert path.startswith('/api/') and not path.startswith('//')
    request=urllib.request.Request(BASE+path,headers=headers if auth else {'User-Agent':headers['User-Agent']})
    with opener.open(request,timeout=20) as r:return r.status,{k.lower():v for k,v in r.headers.items()},r.read()

def save(name,obj):
    p=ROOT/name;p.write_text(json.dumps(obj,ensure_ascii=False,indent=2));p.chmod(0o600)

r27=json.loads((ROOT/'round-27-attempt-1.json').read_text())
app_message=next(m for m in r27['messages'] if m.get('kind')=='app' and m['at']>=r27['started_at_ms'])
status,_,body=get('/api/threads/'+s['lanes']['delivery']['threadId']+'/messages/'+app_message['id']+'/app')
doc=json.loads(body)
save('app-document.json',doc)
print(json.dumps({'show_html_document_http':status,'keys':list(doc)}),flush=True)

raw=json.loads((ROOT/'round-29-attempt-1.json').read_text())
attachments=[a for m in raw['messages'] if m.get('at',0)>=raw['started_at_ms'] for a in m.get('attachments',[])]
assert len(attachments)==5
files={}
for n in (5,6,7,9,19):
    validation=json.loads((ROOT/f'validation-{n:02}.json').read_text())
    for a in validation['artifacts']:files[a['name']]=a
results=[]
for a in attachments:
    name=Path(a['path']).name
    status,h,data=get('/api/attachments/'+name)
    relative=a['source'].removeprefix(s['root']+'/')
    wanted=files[relative]
    result={'name':a['name'],'status':status,'mime_matches':h.get('content-type','').split(';')[0]==a['mime'],
            'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),
            'size_matches':len(data)==wanted['bytes'],'source_hash_matches':hashlib.sha256(data).hexdigest()==wanted['sha256']}
    result['content_type']=h.get('content-type','')
    result['mime_compatible']=result['mime_matches'] or (a['mime']=='application/zip' and h.get('content-type','').split(';')[0]=='application/octet-stream')
    assert result['size_matches'] and result['source_hash_matches'] and result['mime_compatible']
    results.append(result)
save('attachment-downloads.json',{'pass':True,'public_cf_authenticated':True,'files':results})
print(json.dumps({'attachment_downloads':len(results),'sha256_all_match':True}),flush=True)

r28=json.loads((ROOT/'round-28-attempt-1.json').read_text())
publish=next(m['tool'] for m in r28['messages'] if m.get('at',0)>=r28['started_at_ms'] and m.get('tool',{}).get('name')=='mcp__agents__publish_app')
result=json.loads(publish['output'])[0]['text']
if isinstance(result,str):result=json.loads(result)
url=result['url'];assert url.startswith(BASE+'/published/')
save('published-app-url.json',{'url':url})
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=__import__('os').environ.get('HA_UI_TEST_CHROMIUM') or None,headless=True,args=['--disable-dev-shm-usage'])
    context=browser.new_context();page=context.new_page();errors=[]
    page.on('pageerror',lambda e:errors.append({'type':type(e).__name__,'message':str(e)[:700]}))
    response=page.goto(url,wait_until='domcontentloaded',timeout=30000)
    assert response.status==200
    page.locator('#calculate').click();default=page.locator('#total').inner_text()
    page.locator('#qty').fill('3');page.locator('#price').fill('80');page.locator('#calculate').click()
    changed=page.locator('#total').inner_text()
    page.locator('#price').fill('0.1');page.locator('#calculate').click();decimal=page.locator('#total').inner_text()
    csp=response.headers.get('content-security-policy','')
    same_origin=(urlsplit(page.url).scheme,urlsplit(page.url).netloc)==(urlsplit(BASE).scheme,urlsplit(BASE).netloc)
    unredirected=response.request.redirected_from is None and page.url==url
    isolated='sandbox allow-scripts' in csp and 'allow-same-origin' not in csp
    result={'pass':default=='241.00' and changed=='240.00' and decimal=='0.30' and not errors and same_origin and unredirected and isolated,
            'public_cf_browser_http':response.status,'no_session_or_authorization':True,
            'default_total':default,'changed_total':changed,'decimal_total':decimal,'page_error_count':len(errors),'errors':errors,
            'csp_sandbox':isolated,'expected_final_origin':same_origin,'no_redirect':unredirected}
    save('published-app-browser.json',result)
    print(json.dumps(result),flush=True)
    assert result['pass']
    context.close();browser.close()
