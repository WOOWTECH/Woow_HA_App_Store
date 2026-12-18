import assert from 'node:assert/strict';
import fs from 'node:fs';
import { createHash } from 'node:crypto';
import { spawn } from 'node:child_process';
import { setTimeout as delay } from 'node:timers/promises';

const origin = 'http://ha.test:8123';
const prefix = '/api/hassio_ingress/candidate-browser-1120';
const portalUrl = origin + prefix + '/_woowtechbot/';
// The bubble helmet icons all three editions ship; branding/test-branding.mjs pins the same files.
const HELMET_ICONS = {
  'app-icon.svg': '4a991ddc765b7965f9a8ce2b5fd4ccaaf72af25e431a9fa1a20e0437d66d0d60',
  'app-icon-192.png': 'd9fbee8920207bb7785c687f420206e6d16f07d71cf8f0c583c336a2f51eb7a3',
  'app-icon-512.png': 'b72b2084d7653dff9b74d643fcbe6653cee2d986f7fe2c93abb01ee507da8e0e',
  'apple-touch-icon.png': '20bc2578d17d24a762ac8e02999a4d53da4f3da8dc291a1a2605232927ca0a3b',
};
const report = { scope: 'Full candidate image; real Chromium and app; simulated Supervisor transport; synthetic data; no real HA/phone/provider', version: process.env.CANDIDATE_VERSION, imageId: process.env.CANDIDATE_IMAGE_ID, result: 'FAIL', pages: [], websockets: [], blocked: [] };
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
  const run = (id) => cdp('Runtime.evaluate', { expression, ...(id ? { contextId: id } : {}), awaitPromise: true, returnByValue: true });
  let answer;
  try {
    answer = await run(context);
  } catch (error) {
    // The app frame was replaced (a reload or a navigation): run once more in its current context.
    if (!context || context !== frameContext || !/Cannot find context/.test(error.message)) throw error;
    await selectFrame();
    answer = await run(frameContext);
  }
  if (answer.exceptionDetails) throw new Error(answer.exceptionDetails.exception?.description || answer.exceptionDetails.text);
  return answer.result.value;
}
async function selectFrame() {
  return until(async () => {
    const { frameTree } = await cdp('Page.getFrameTree');
    const frame = frameTree.childFrames?.find(f => f.frame.url.startsWith(origin + prefix));
    if (!frame) return false;
    const context = [...contexts.values()].filter(c => c.auxData?.frameId === frame.frame.id && c.auxData.isDefault).at(-1);
    if (!context) return false;
    frameContext = context.id;
    return true;
  });
}
const api = (path, method = 'GET', body) => evaluate(`fetch(${JSON.stringify(path)}, {method:${JSON.stringify(method)},headers:{'content-type':'application/json'},${body === undefined ? '' : `body:JSON.stringify(${JSON.stringify(body)}),`}credentials:'same-origin'}).then(async r=>({status:r.status,body:await r.json().catch(()=>null)}))`);
const checkpoint = () => fs.writeFileSync('/results/browser.json', JSON.stringify(report, null, 2) + '\n');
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
    // Newer Chrome identifies a destroyed context by its unique id; a reloaded frame must never keep its old context.
    else if (item.method === 'Runtime.executionContextDestroyed') { contexts.delete(item.params.executionContextId); for (const [id, c] of contexts) if (c.uniqueId && c.uniqueId === item.params.executionContextUniqueId) contexts.delete(id); }
    else if (item.method === 'Runtime.executionContextsCleared') contexts.clear();
    else if (item.method === 'Runtime.exceptionThrown') exceptions.push(item.params.exceptionDetails.text);
    else if (item.method === 'Network.responseReceived') network.push({ url: item.params.response.url, status: item.params.response.status, type: item.params.type });
  });
  const { targetId } = await cdp('Target.createTarget', { url: 'about:blank' }, null);
  ({ sessionId } = await cdp('Target.attachToTarget', { targetId, flatten: true }, null));
  for (const domain of ['Page', 'Network', 'Runtime']) await cdp(`${domain}.enable`);
  await cdp('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });
  await cdp('Page.navigate', { url: origin + '/dashboard' });
  await selectFrame();
  report.step = 'management-portal'; checkpoint();
  // The portal frame can reload while it checks Home Assistant: pick its current context on every try.
  await until(async () => { await selectFrame(); return evaluate('Boolean(document.querySelector("#retry"))'); });
  await until(async () => { await selectFrame(); return evaluate('Boolean(document.querySelector("#browser-generate")) && !document.querySelector("#browser-generate").disabled'); });
  await evaluate('document.querySelector("[data-screen=browser]").click()');
  await until(async () => { await selectFrame(); return evaluate('!document.querySelector("#browser-generate").disabled'); });
  await evaluate('document.querySelector("#browser-generate").click()');
  const pairHref = await until(() => evaluate('document.querySelector("#browser-open")?.href || ""'));
  const pairUrl = new URL(pairHref);
  assert.equal(pairUrl.origin, origin, 'Management portal pair link changed origin');
  assert(pairUrl.pathname.startsWith(prefix + '/pair'), 'Management portal pair link escaped ingress prefix');
  report.pairLink = { path: pairUrl.pathname, result: 'PASS' }; checkpoint();
  await evaluate('document.querySelector("#browser-open").click()');
  await until(async () => { await selectFrame(); return evaluate('Boolean(document.querySelector("#pair-code")?.value)'); });
  await evaluate('document.querySelector("#pair-code").form.requestSubmit()');
  await until(async () => { await selectFrame(); const a = await api('/api/auth/session'); return a.status === 200 && a.body.kind === 'session'; });
  report.paired = true;
  await evaluate(`location.href=${JSON.stringify(portalUrl)}`);
  report.step = 'open-app-after-pair'; checkpoint();
  const appHref = await until(async () => {
    await selectFrame();
    return evaluate('document.querySelector("#open-app")?.href || ""');
  });
  const appUrl = new URL(appHref);
  assert.equal(appUrl.origin, origin, 'Management portal app link changed origin');
  assert(appUrl.pathname === prefix || appUrl.pathname.startsWith(prefix + '/'), 'Management portal app link escaped ingress prefix');
  report.appLink = { path: appUrl.pathname, result: 'PASS' }; checkpoint();
  await evaluate('document.querySelector("#open-app").click()');
  report.step = 'wait-for-app-shell'; checkpoint();
  await until(async () => { await selectFrame(); return evaluate(`Boolean(document.querySelector('[data-sidebar-account]')?.closest('button') || Array.from(document.querySelectorAll('button')).find(e=>(e.getAttribute('aria-label')||'').startsWith('You')))`); });
  report.brandAssets = [];
  const links = await evaluate(`Array.from(document.querySelectorAll('link[rel=icon],link[rel=apple-touch-icon],link[rel=manifest]')).map(e=>e.href)`);
  assert.equal(links.length, 3, 'Expected favicon, touch icon and manifest');
  const getBytes = (url) => evaluate(`fetch(${JSON.stringify(url)}).then(async r=>({status:r.status,bytes:[...new Uint8Array(await r.arrayBuffer())]}))`);
  const checkAsset = async (url) => {
    const parsed = new URL(url);
    assert(parsed.pathname.startsWith(prefix + '/'), 'Brand asset escaped Ingress');
    const name = parsed.pathname.split('/').pop();
    const expectedBytes = fs.readFileSync('/app/dist/' + name);
    const expectedHash = createHash('sha256').update(expectedBytes).digest('hex');
    if (HELMET_ICONS[name]) assert.equal(expectedHash, HELMET_ICONS[name], `${name} is not the bubble helmet icon`);
    assert.equal(parsed.searchParams.get('v'), expectedHash.slice(0,12), 'Asset URL hash does not match shipped bytes');
    const served = await getBytes(url);
    assert.equal(served.status, 200);
    assert.equal(createHash('sha256').update(Buffer.from(served.bytes)).digest('hex'), expectedHash);
    report.brandAssets.push({name,version:parsed.searchParams.get('v'),status:served.status});
    return served;
  };
  for (const url of links) {
    const served = await checkAsset(url);
    if (new URL(url).pathname.endsWith('/manifest.webmanifest')) {
      const manifest = JSON.parse(Buffer.from(served.bytes).toString());
      for (const icon of manifest.icons) await checkAsset(new URL(icon.src, url).href);
    }
  }
  checkpoint();
  report.step = 'open-settings'; checkpoint();
  await evaluate(`(()=>{const b=document.querySelector('[data-sidebar-account]')?.closest('button')||Array.from(document.querySelectorAll('button')).find(e=>(e.getAttribute('aria-label')||'').startsWith('You'));if(!b)throw new Error('Profile menu button absent');b.click()})()`);
  await until(() => evaluate(`Boolean(Array.from(document.querySelectorAll('button,[role=menuitem]')).find(e=>/^Settings/.test(e.innerText.trim())))`));
  await evaluate(`Array.from(document.querySelectorAll('button,[role=menuitem]')).find(e=>/^Settings/.test(e.innerText.trim())).click()`);
  await until(() => evaluate('Boolean(document.querySelector("[data-settings-page]"))'));
  report.step = 'enable-advanced-settings'; checkpoint();
  await evaluate(`(()=>{const s=document.querySelector('[data-settings-advanced-switch]');if(s?.getAttribute('aria-checked')==='false')s.click()})()`);
  await until(() => evaluate('Boolean(document.querySelector("[data-settings-page=general]"))'));
  const settingsIcon = await evaluate(`document.querySelector('img[src*="app-icon.svg"]')?.src`);
  assert(settingsIcon, 'Settings brand icon is absent');
  await checkAsset(settingsIcon);
  const pages = await evaluate(`Array.from(document.querySelectorAll('[data-settings-page]')).filter(e=>e.getClientRects().length).map(e=>({id:e.dataset.settingsPage,label:e.innerText.trim()}))`);
  assert(pages.length >= 8, 'Expected at least eight settings pages');
  for (const page of pages) {
    await evaluate(`document.querySelector('[data-settings-page="${page.id}"]').click()`);
    await until(() => evaluate(`Boolean(document.querySelector('[data-settings-page="${page.id}"][aria-current=page]'))`));
    await until(() => evaluate(`Boolean(document.querySelector('[data-settings-page-body="${page.id}"]')?.innerText.trim().length > 30)`));
    const state = await evaluate(`({heading:document.querySelector('[data-settings-header]')?.innerText?.trim()||'',bodyLength:document.querySelector('[data-settings-page-body="${page.id}"]')?.innerText?.length||0,prefix:location.pathname.startsWith(${JSON.stringify(prefix)})})`);
    assert(state.prefix && state.bodyLength > 30 && state.heading.length, `Page ${page.id} did not render`);
    report.pages.push({ ...page, ...state, result: 'PASS' }); checkpoint();
  }
  await evaluate(`document.querySelector('button[aria-label="Close settings"]').click()`);
  await until(() => evaluate('!document.querySelector("[data-settings-page-open]")'));
  report.mainPages = [];
  for (const page of [
    { id: 'automations', heading: 'Automations', selector: '[data-tour="automations-page"]' },
    { id: 'team-map', heading: 'Team map', selector: 'main h1' },
    { id: 'published-apps', heading: 'Published apps', selector: 'h1' },
  ]) {
    await until(() => evaluate(`Boolean(document.querySelector('[data-sidebar-nav="${page.id}"]'))`));
    await evaluate(`document.querySelector('[data-sidebar-nav="${page.id}"]').click()`);
    await until(() => evaluate(`Boolean(document.querySelector('[data-sidebar-nav="${page.id}"][aria-current=page]'))`));
    await until(() => evaluate(`Array.from(document.querySelectorAll(${JSON.stringify(page.selector)})).some(e=>e.innerText.trim()===${JSON.stringify(page.heading)})`));
    if (page.id === 'published-apps') await until(() => evaluate('document.querySelector("[data-published-apps]")?.dataset.publishedApps === "0"'));
    report.mainPages.push({ id: page.id, heading: page.heading, result: 'PASS', scope: 'Page navigation and content rendering; no automation execution or app publication' }); checkpoint();
  }
  assert.equal((await api('/api/config', 'PATCH', { features: { browser: true }, browserEngine: { engine: 'chrome' } })).status, 200);
  const created = await api('/api/bots', 'POST', { name: 'Candidate isolated browser' });
  assert.equal(created.status, 201); const botId = created.body.bot.id;
  assert.equal((await api(`/api/bots/${botId}`, 'PATCH', { computer: 'browser' })).status, 200);
  report.step = 'avatar-editor'; checkpoint();
  // A bot made through the API reaches the sidebar by the live event stream; where that is slow, a reload lists it.
  report.botListedBeforeReload = await until(() => evaluate(`Boolean(document.querySelector('[data-bot-actions="${botId}"]'))`), 15000).catch(() => false);
  if (!report.botListedBeforeReload) {
    await evaluate('setTimeout(() => location.reload(), 50), true');
    await until(async () => { await selectFrame(); return evaluate(`Boolean(document.querySelector('[data-bot-actions="${botId}"]'))`); }, 60000);
  }
  const avatarSection = '[data-bot-settings-section="identity"]';
  const avatarPreview = `${avatarSection} [data-bubble-helmet]`;
  const openAvatarEditor = async () => {
    await until(() => evaluate(`Boolean(document.querySelector('[data-bot-actions="${botId}"]'))`));
    await evaluate(`document.querySelector('[data-bot-actions="${botId}"]').click()`);
    const editProfile = 'Array.from(document.querySelectorAll("[data-bot-menu] [role=menuitem]")).find(e=>/^edit profile$/i.test(e.innerText.trim()))';
    if (!(await evaluate(`Boolean(${editProfile})`))) {
      await until(() => evaluate('Boolean(document.querySelector("[data-bot-menu-more]"))'));
      await evaluate('document.querySelector("[data-bot-menu-more]").click()');
    }
    await until(() => evaluate(`Boolean(${editProfile})`));
    await evaluate(`${editProfile}.click()`);
    await until(() => evaluate(`Boolean(document.querySelector('${avatarSection} button'))`));
    if (!(await evaluate(`document.querySelector('${avatarSection} button').getAttribute('aria-expanded')==='true'`))) {
      await evaluate(`document.querySelector('${avatarSection} button').click()`);
    }
    await until(() => evaluate(`Boolean(document.querySelector('${avatarPreview}'))`));
  };
  await openAvatarEditor();
  report.step = 'avatar-choices'; checkpoint();
  const avatarChoices = await evaluate(`(()=>{const e=document.querySelector('${avatarSection}');return {bodies:e.querySelectorAll('button[aria-label^="Use the "][aria-label$=" body"]').length,expressions:e.querySelectorAll('button[aria-label^="Use "][aria-label$=" expression"]').length,festivalRows:e.querySelectorAll('[data-festival-bodies]').length,festivalNames:/Halloween|Diwali/.test(e.innerText)}})()`);
  assert.deepEqual(avatarChoices, { bodies: 10, expressions: 10, festivalRows: 0, festivalNames: false });
  // The bubble helmet (owner 2026-11-28/29): a new bot is the circle, drawn from the shared spec in a clipped 64-unit box.
  const helmet = (scope) => `(()=>{const h=document.querySelector('${scope}');return h&&{outline:h.getAttribute('data-bubble-helmet'),dome:h.querySelector('[data-bubble-dome]')?.getAttribute('d'),fill:h.querySelector('[data-bubble-dome]')?.getAttribute('fill'),edge:h.querySelector('[data-bubble-edge]')?.getAttribute('stroke'),face:h.querySelector('[data-bubble-face]')?.getAttribute('data-bubble-face'),ink:h.querySelector('[data-bubble-face]')?.getAttribute('data-bubble-ink'),box:h.ownerSVGElement?.getAttribute('viewBox'),clip:getComputedStyle(h.ownerSVGElement).overflow}})()`;
  const fresh = await evaluate(helmet(avatarPreview));
  assert.equal((await api('/api/bots?messages=0')).body?.bots?.find(b => b.id === botId)?.mascotBody, 'circle', 'A new bot is not the circle');
  assert.deepEqual({ outline: fresh.outline, dome: fresh.dome, box: fresh.box, clip: fresh.clip },
    { outline: 'circle', dome: 'M5 34a27 27 0 1 0 54 0a27 27 0 1 0 -54 0Z', box: '0 0 64 64', clip: 'hidden' });
  assert.equal(await evaluate(`document.querySelector('${avatarSection} button[aria-label="Use the Circle body"]')?.getAttribute('aria-pressed')`), 'true');
  assert.equal(fresh.edge, fresh.fill, 'The edge of an ordinary colour is the colour itself');
  await evaluate(`document.querySelector('${avatarSection} [data-avatar-face-color="black"]').click()`);
  await until(() => evaluate(`document.querySelector('${avatarSection} [data-bubble-face]')?.getAttribute('data-bubble-ink')==='#111111'`));
  await evaluate(`document.querySelector('${avatarSection} [data-avatar-face-color="white"]').click()`);
  await until(() => evaluate(`document.querySelector('${avatarSection} [data-bubble-face]')?.getAttribute('data-bubble-ink')==='#ffffff'`));
  report.step = 'avatar-expression'; checkpoint();
  const beforeFace = await evaluate(`document.querySelector('${avatarSection} [data-bubble-eyes]').innerHTML`);
  await evaluate(`Array.from(document.querySelectorAll('${avatarSection} button[aria-label]')).find(e=>e.getAttribute('aria-label').toLowerCase()==='use happy expression').click()`);
  await until(() => evaluate(`document.querySelector('${avatarSection} [data-bubble-face]')?.getAttribute('data-bubble-face')==='happy'`));
  const afterFace = await evaluate(`document.querySelector('${avatarSection} [data-bubble-eyes]').innerHTML`);
  assert.notEqual(afterFace, beforeFace, 'Choosing an expression did not change the rendered eyes');
  report.step = 'avatar-pearl'; checkpoint();
  // Chrome is drawn pearl white, edged in silver, and named so.
  assert.equal(await evaluate(`document.querySelector('${avatarSection} button[aria-label="Use pearl white mascot color"]')?.getAttribute('title')`), 'Pearl white');
  await evaluate(`document.querySelector('${avatarSection} button[aria-label="Use pearl white mascot color"]').click()`);
  await until(() => evaluate(`document.querySelector('${avatarPreview} [data-bubble-dome]')?.getAttribute('fill')==='#E6E8EC'`));
  const pearl = await evaluate(helmet(avatarPreview));
  assert.deepEqual({ fill: pearl.fill, edge: pearl.edge, ink: pearl.ink }, { fill: '#E6E8EC', edge: '#A8ADB4', ink: '#ffffff' });
  await evaluate(`document.querySelector('${avatarSection} button[aria-label="Use the Star body"]').click()`);
  report.step = 'avatar-persistence'; checkpoint();
  await until(() => evaluate(`document.querySelector('${avatarPreview}')?.getAttribute('data-bubble-helmet')==='star'`));
  const afterTile = await evaluate(`document.querySelector('${avatarPreview} [data-bubble-dome]').getAttribute('d')`);
  await until(async () => { const row = (await api('/api/bots?messages=0')).body?.bots?.find(b => b.id === botId); return row?.mascotBody === 'star' && row?.mascotExpression === 'happy' && row?.mascotFaceColor === 'white' && row?.color === 'chrome'; });
  await evaluate(`document.querySelector('aside[role="dialog"] button[aria-label="Close settings"]').click()`);
  await until(() => evaluate('!document.querySelector("aside[role=dialog]")'));
  await openAvatarEditor();
  const reopenedAvatar = await evaluate(`(()=>{const e=document.querySelector('${avatarSection}');const h=e.querySelector('[data-bubble-helmet]');return {face:h?.querySelector('[data-bubble-face]')?.getAttribute('data-bubble-face'),ink:h?.querySelector('[data-bubble-face]')?.getAttribute('data-bubble-ink'),tile:h?.querySelector('[data-bubble-dome]')?.getAttribute('d'),edge:h?.querySelector('[data-bubble-edge]')?.getAttribute('stroke'),star:e.querySelector('button[aria-label="Use the Star body"]')?.getAttribute('aria-pressed'),happy:Array.from(e.querySelectorAll('button[aria-label]')).find(b=>b.getAttribute('aria-label').toLowerCase()==='use happy expression')?.getAttribute('aria-pressed'),white:e.querySelector('[data-avatar-face-color="white"]')?.getAttribute('aria-pressed')}})()`);
  assert.deepEqual(reopenedAvatar, { face: 'happy', ink: '#ffffff', tile: afterTile, edge: '#A8ADB4', star: 'true', happy: 'true', white: 'true' });
  const circleTile = await evaluate(`document.querySelector('${avatarSection} button[aria-label="Use the Circle body"] [data-bubble-dome]').getAttribute('d')`);
  assert.equal((await api(`/api/bots/${botId}`, 'PATCH', { mascotBody: 'pumpkin' })).status, 200);
  // The saved festival body arrives by the live event stream; where that is slow, a reload shows it.
  const showsCircle = () => evaluate(`document.querySelector('${avatarPreview} [data-bubble-dome]')?.getAttribute('d')===${JSON.stringify(circleTile)}`);
  if (!(await until(showsCircle, 15000).catch(() => false))) {
    await evaluate(`document.querySelector('aside[role="dialog"] button[aria-label="Close settings"]')?.click()`);
    await until(() => evaluate('!document.querySelector("aside[role=dialog]")'));
    await evaluate('setTimeout(() => location.reload(), 50), true');
    await until(async () => { await selectFrame(); return evaluate(`Boolean(document.querySelector('[data-bot-actions="${botId}"]'))`); }, 60000);
    // Right after a reload the app can still close a dialog it restores; open the editor again if it closed.
    for (let attempt = 0; ; attempt++) {
      try { await openAvatarEditor(); break; } catch (error) { if (attempt >= 2) throw error; await delay(1500); }
    }
    await until(showsCircle);
  }
  const legacy = (await api('/api/bots?messages=0')).body?.bots?.find(b => b.id === botId);
  assert.equal(legacy?.mascotBody, 'pumpkin', 'Legacy festival ID was overwritten');
  assert.equal((await api(`/api/bots/${botId}`, 'PATCH', { mascotBody: 'star' })).status, 200);
  report.avatar = { ...avatarChoices, newBotCircle: true, clipped: true, blackWhite: true, expressionChanged: true, pearlWhite: true, bodyChanged: true, reopened: true, legacyFestivalCircle: true, result: 'PASS' }; checkpoint();
  for (const kind of ['relative-string', 'absolute-url-object']) {
    const path = `/api/bots/${botId}/browser/stream?maxWidth=640&maxHeight=480`;
    const constructor = kind === 'relative-string' ? JSON.stringify(path) : `new URL(${JSON.stringify('ws://ha.test:8123' + path)})`;
    const result = await evaluate(`new Promise(resolve=>{let opened=false,finished=false;const s=new WebSocket(${constructor});s.binaryType='arraybuffer';const finish=r=>{if(finished)return;finished=true;clearTimeout(timer);s.close();resolve(r)};const timer=setTimeout(()=>finish({opened,frame:false,error:'timeout'}),25000);s.onopen=()=>opened=true;s.onmessage=e=>{if(typeof e.data!=='string'){s.send(JSON.stringify({type:'ack'}));finish({opened,frame:true,bytes:e.data.byteLength})}};s.onerror=()=>finish({opened,frame:false,error:'error'});s.onclose=e=>finish({opened,frame:false,error:'closed',code:e.code,reason:e.reason})})`);
    report.websockets.push({ kind, ...result }); checkpoint();
    assert(result.opened && result.frame && result.bytes > 0, `Actual browser WebSocket failed: ${JSON.stringify(result)}`);
  }
  const phones = await api('/api/usb-phones');
  report.phoneScreen = { status: phones.status, available: phones.body?.available ?? false, reasonCode: phones.body?.reasonCode ?? null, deviceCount: phones.body?.devices?.length ?? 0 };
  report.blocked.push('USB phone/scrcpy WebSocket needs an authorized physical connected phone; URL shapes above are both browser streams, not phone validation');
  report.runtimeExceptions = exceptions;
  report.offPrefixResponses = network.filter(r => { const u = new URL(r.url); return u.origin === origin && !u.pathname.startsWith(prefix + '/') && !['/dashboard', '/favicon.ico'].includes(u.pathname); }).map(r => ({ path: new URL(r.url).pathname, status: r.status }));
  assert.equal(report.offPrefixResponses.length, 0, 'App request escaped ingress prefix');
  assert.equal(exceptions.length, 0, 'Uncaught browser runtime exception');
  report.step = 'complete';
  report.result = 'PASS';
} catch (error) {
  report.error = String(error.message || error); process.exitCode = 1;
  try { await selectFrame(); report.diagnostic = await evaluate(`({buttons:Array.from(document.querySelectorAll('button')).slice(0,30).map(e=>({label:e.getAttribute('aria-label')||e.innerText.trim().slice(0,80),page:e.dataset.settingsPage||null,disabled:e.disabled,hidden:e.hidden})),settingsPage:document.querySelector('[data-settings-page-open]')?.dataset.settingsPageOpen||null,connection:{hidden:document.querySelector('#connection')?.hidden,title:document.querySelector('#connection-title')?.innerText||'',message:document.querySelector('#connection-message')?.innerText||''},browserGenerate:{disabled:document.querySelector('#browser-generate')?.disabled,hidden:document.querySelector('#browser-generate')?.hidden},parentAuth:Boolean(parent.document.querySelector('home-assistant')?.hass?.auth?.data?.access_token),location:location.pathname})`); } catch {}
  report.networkTail = network.slice(-20);
}
finally {
  checkpoint(); console.log(JSON.stringify(report));
  ws?.close(); chrome.kill('SIGTERM');
  for (const wait of pending.values()) clearTimeout(wait.timer);
}
