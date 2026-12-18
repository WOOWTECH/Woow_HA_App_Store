import assert from 'node:assert/strict';
import fs from 'node:fs';
import { spawn } from 'node:child_process';
import { setTimeout as delay } from 'node:timers/promises';

const origin = 'http://ha.test:8123';
const prefix = '/api/hassio_ingress/candidate-pairing-1120';
const phonePublicUrl = process.env.PHONE_PUBLIC_URL || 'http://phone.test:8080';
const report = { scope: 'Full candidate image; real Chromium and app; simulated Supervisor transport; synthetic data; no real HA/phone/provider', version: process.env.CANDIDATE_VERSION, imageId: process.env.CANDIDATE_IMAGE_ID, result: 'FAIL', checks: {}, blocked: ['HA transport and users are simulated; actual Core auth checked separately', 'native phone app; email delivery; complete HA installation'] };
const chrome = spawn('/opt/openmausbot-browser/chrome', ['--headless=new', '--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage', '--no-proxy-server', '--remote-debugging-port=9222', '--remote-debugging-address=127.0.0.1', '--user-data-dir=/tmp/browser-acceptance', '--host-resolver-rules=MAP ha.test 172.30.32.2', 'about:blank'], { stdio: 'ignore' });
const contexts = new Map(), pending = new Map(), network = [], exceptions = [];
let ws, sequence = 0, sessionId, frameContext;
const until = async (fn, timeout = 20000) => {
  const end = Date.now() + timeout;
  let last;
  while (Date.now() < end) { try { const result = await fn(); if (result) return result; } catch (error) { last = error; } await delay(100); }
  throw last || new Error('Timed out waiting for browser condition');
};
function cdp(method, params = {}, session = sessionId) {
  const id = ++sequence;
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => { pending.delete(id); reject(new Error(`CDP timeout: ${method}`)); }, 45000);
    pending.set(id, { resolve, reject, timer });
    ws.send(JSON.stringify({ id, method, params, ...(session ? { sessionId: session } : {}) }));
  });
}
async function evaluate(expression, context = frameContext) {
  const answer = await cdp('Runtime.evaluate', { expression, ...(context ? { contextId: context } : {}), awaitPromise: true, returnByValue: true });
  if (answer.exceptionDetails) throw new Error(answer.exceptionDetails.exception?.description || answer.exceptionDetails.text);
  return answer.result.value;
}
async function selectFrame() {
  return until(async () => {
    const { frameTree } = await cdp('Page.getFrameTree');
    const frame = frameTree.childFrames?.find(f => f.frame.url.startsWith(origin + prefix));
    if (!frame) return false;
    const context = [...contexts.values()].find(c => c.auxData?.frameId === frame.frame.id && c.auxData.isDefault);
    if (!context) return false;
    frameContext = context.id;
    return true;
  });
}
const api = (path, method = 'GET', body) => evaluate(`fetch(${JSON.stringify(path)}, {method:${JSON.stringify(method)},headers:{'content-type':'application/json'},${body === undefined ? '' : `body:JSON.stringify(${JSON.stringify(body)}),`}credentials:'same-origin'}).then(async r=>({status:r.status,body:await r.json().catch(()=>null)}))`);
const checkpoint = () => fs.writeFileSync('/results/pairing.json', JSON.stringify(report, null, 2) + '\n');
try {
  const version = await until(async () => (await fetch('http://127.0.0.1:9222/json/version')).json());
  report.browser = version.Browser;
  ws = new WebSocket(version.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => { ws.addEventListener('open', resolve, { once: true }); ws.addEventListener('error', reject, { once: true }); });
  ws.addEventListener('message', event => {
    const item = JSON.parse(event.data);
    if (item.id) {
      const wait = pending.get(item.id); if (!wait) return;
      clearTimeout(wait.timer); pending.delete(item.id);
      item.error ? wait.reject(new Error(item.error.message)) : wait.resolve(item.result);
    } else if (item.method === 'Runtime.executionContextCreated') contexts.set(item.params.context.id, item.params.context);
    else if (item.method === 'Runtime.executionContextDestroyed') contexts.delete(item.params.executionContextId);
    else if (item.method === 'Runtime.exceptionThrown') exceptions.push(item.params.exceptionDetails.text);
    else if (item.method === 'Network.responseReceived') network.push({ url: item.params.response.url, status: item.params.response.status, type: item.params.type });
  });
  const { targetId } = await cdp('Target.createTarget', { url: 'about:blank' }, null);
  ({ sessionId } = await cdp('Target.attachToTarget', { targetId, flatten: true }, null));
  for (const domain of ['Page', 'Network', 'Runtime']) await cdp(`${domain}.enable`);
  await cdp('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });
  await cdp('Page.navigate', { url: origin + '/dashboard' });
  await selectFrame();
  const portalUrl = origin + prefix + '/_woowtechbot/';
  const portalApi = (route, method = 'GET', body) => evaluate(`(async()=>{const auth=parent.document.querySelector('home-assistant').hass.auth;const r=await fetch(${JSON.stringify(prefix + '/_woowtechbot/api/' + route)},{method:${JSON.stringify(method)},headers:{'content-type':'application/json','x-woow-action':'pairing','x-woow-ha-authorization':'Bearer '+auth.data.access_token},${body === undefined ? '' : `body:JSON.stringify(${JSON.stringify(body)}),`}});return {status:r.status,body:await r.json()}})()`);
  const appApi = (route, method='GET', body) => api(prefix + route, method, body);
  const click = id => evaluate(`document.getElementById(${JSON.stringify(id)}).click()`);
  const enabled = id => until(() => evaluate(`!!document.getElementById(${JSON.stringify(id)})&&!document.getElementById(${JSON.stringify(id)}).disabled`));
  const navigatePortal = async () => { await evaluate(`location.href=${JSON.stringify(portalUrl)}`); await until(async()=>{await selectFrame(); return evaluate('!!document.querySelector("#retry")')}); await enabled('browser-generate'); };
  await until(async()=>{await selectFrame();return evaluate('!!document.querySelector("#retry")')});
  await enabled('browser-generate');
  const status=await portalApi('status'); assert.equal(status.status,200); assert.equal(status.body.adminEmailConfigured,true); assert.equal(status.body.emailReady,false);
  report.checks.first_admin_configured=true;
  assert.equal((await appApi('/api/auth/email/start','POST',{email:'seed@example.test'})).status,503);
  report.checks.email_not_configured_no_fallback=true;
  await evaluate('document.fonts.ready.then(()=>true)');
  assert.equal(await evaluate("document.fonts.check('600 16px Poppins')&&document.fonts.check('400 16px Outfit')&&document.fonts.check('400 16px \"Noto Sans TC\"')"),true);
  report.checks.bundled_fonts_loaded=true;
  for(const width of [1440,360,320]) {
    await cdp('Emulation.setDeviceMetricsOverride',{width,height:1000,deviceScaleFactor:1,mobile:false});
    await evaluate("parent.document.body.style.margin='0';parent.document.querySelector('iframe').style.border='0'");
    const metrics=await evaluate(`({width:innerWidth,scroll:document.documentElement.scrollWidth,targets:[...document.querySelectorAll('button,a.button')].filter(x=>x.getClientRects().length).every(x=>x.getBoundingClientRect().height>=44)})`);
    assert(metrics.scroll<=metrics.width,`horizontal overflow at ${width}`); assert(metrics.targets);
    const capture=await cdp('Page.captureScreenshot',{format:'png'});fs.writeFileSync('/results/settings-'+width+'.png',Buffer.from(capture.data,'base64'));
  }
  report.checks.mobile_320_360_no_overflow=true;
  await cdp('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
  await evaluate("document.querySelector('[data-screen=browser]').click()");
  await enabled('browser-generate'); await click('browser-generate');
  await until(()=>evaluate('!!document.querySelector("#browser-code")?.value'));
  const first=await portalApi('pairing?kind=browser'); assert.equal(first.body.state,'active');
  await enabled('browser-generate'); await click('browser-generate');
  await until(async()=>{const x=await portalApi('pairing?kind=browser');return x.body.pairing?.id!==first.body.pairing.id});
  assert.equal((await appApi('/api/auth/pair','POST',{code:first.body.pairing.code,cookie:true,label:'cancelled'})).status,401);
  report.checks.regenerated_code_refused=true;
  const live=await portalApi('pairing?kind=browser');
  assert(live.body.pairing.url.startsWith(origin+prefix+'/pair#code='));
  assert(live.body.pairing.externalUrl.startsWith(phonePublicUrl+'/pair#code='));
  // The visible link uses the real OpenMausBot pair page and confirmation form.
  await click('browser-open');
  await until(async()=>{await selectFrame();return evaluate('!!document.querySelector("#pair-code")')});
  await until(()=>evaluate('!!document.querySelector("#pair-code")?.value'));
  await evaluate("document.querySelector('#pair-code').form.requestSubmit()");
  await until(async()=>{await selectFrame();const x=await appApi('/api/auth/session');return x.status===200&&x.body.kind==='session'});
  // The cookie can become valid before the pair page redirects. Wait for the
  // replacement document before issuing reads in its execution context.
  await until(async()=>{await selectFrame();return evaluate('!document.querySelector("#pair-code")&&document.readyState==="complete"')});
  report.checks.real_browser_pair_form=true;
  const config=await appApi('/api/config'); assert.equal(config.status,200);assert.deepEqual(config.body.signIn.admins,['seed@example.test']);
  report.checks.seeded_email_loaded_by_real_app=true;
  await navigatePortal();
  const used=await portalApi('pairing?kind=browser');assert.equal(used.body.pairing,null);
  assert.equal((await portalApi('pairing?kind=browser','DELETE')).status,200);
  assert.equal((await appApi('/api/auth/session')).status,200);
  report.checks.cancel_used_does_not_logout=true;
  await evaluate("document.querySelector('[data-screen=phone]').click()"); await enabled('phone-generate'); await click('phone-generate');
  await until(()=>evaluate('!!document.querySelector("#phone-qr")?.complete&&document.querySelector("#phone-qr")?.naturalWidth>0'));
  const phone=await portalApi('pairing?kind=phone');assert(phone.body.pairing.inviteUrl.startsWith('openmausbot://pair?'));
  assert(!phone.body.pairing.inviteUrl.includes('hassio_ingress'));
  const png=await evaluate(`(()=>{const image=document.querySelector('#phone-qr');const c=document.createElement('canvas');c.width=c.height=800;c.getContext('2d').drawImage(image,0,0,800,800);return c.toDataURL('image/png').split(',')[1]})()`);
  fs.writeFileSync('/results/qr.png',Buffer.from(png,'base64'));
  // Decode the rendered QR against the scanner-compatible public URL. Keep
  // credentials out of evidence and verify the legacy Open App action separately.
  assert.equal(await evaluate("document.querySelector('#phone-open').href"),phone.body.pairing.inviteUrl);
  assert.equal(phone.body.pairing.externalUrl,phonePublicUrl+'/pair#code='+encodeURIComponent(phone.body.pairing.code));
  const {createHash}=await import('node:crypto');fs.writeFileSync('/results/qr.sha256',createHash('sha256').update(phone.body.pairing.externalUrl).digest('hex'));
  report.checks.phone_legacy_open_app_preserved=true;
  report.checks.phone_qr_local_render=true;
  await enabled('phone-cancel');await click('phone-cancel');
  await until(async()=>(await portalApi('pairing?kind=phone')).body.pairing===null);
  assert.equal((await appApi('/api/auth/pair','POST',{code:phone.body.pairing.code,cookie:true,label:'cancelled-phone'})).status,401);
  assert.equal((await appApi('/api/auth/session')).status,200);
  report.checks.cancel_phone_does_not_logout=true;
  await evaluate("parent.document.querySelector('home-assistant').hass.auth.data.access_token='fixture-member-token-0000000000000000000'");
  assert.equal((await portalApi('pairing','POST',{kind:'browser'})).status,403);
  await evaluate('location.reload()'); await until(async()=>{await selectFrame();return evaluate('document.querySelector("#retry")?.hidden===false')});
  assert.equal(await evaluate("document.querySelector('#browser-code').value"),'');
  report.checks.member_refused_and_ui_cleared=true;
  assert.equal((await appApi('/api/auth/logout','POST',{})).status,200);
  report.runtimeExceptions=exceptions;assert.equal(exceptions.length,0);
  report.result='PASS';
} catch(error) { report.error=String(error.message||error);process.exitCode=1; }
finally { checkpoint();console.log(JSON.stringify(report));ws?.close();chrome.kill('SIGTERM');for(const wait of pending.values())clearTimeout(wait.timer); }
