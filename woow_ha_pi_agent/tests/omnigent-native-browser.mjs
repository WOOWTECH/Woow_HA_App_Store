// Real source-built Pi Web 0.25.0 (with the shared settings-tabs patch) + the real HA
// private bridge, with a local nginx process serving this repository's production
// ingress configuration.
// The model runtime is a fixture: no provider login, tokens or paid calls.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import http from 'node:http';
import os from 'node:os';
import { once } from 'node:events';
import { spawn } from 'node:child_process';
import { pathToFileURL } from 'node:url';
import { createServer } from '../rootfs/usr/local/lib/pi-omnigent-ha/server.mjs';
import { createServer as createPaseoServer } from '../rootfs/usr/local/lib/pi-paseo-ha/server.mjs';
import { createPaseoBridge } from '../rootfs/usr/local/lib/pi-paseo-ha/bridge.mjs';
import { createOmnigentBridge } from '../rootfs/usr/local/lib/pi-omnigent-ha/bridge.mjs';
import { createAccountsServer } from '../rootfs/usr/local/lib/pi-ai-accounts-ha/server.mjs';

const root = path.resolve(import.meta.dirname, '..');
const web = process.env.PI_WEB_ROOT;
const evidence = process.env.EVIDENCE_DIR;
assert.ok(web && evidence, 'PI_WEB_ROOT and EVIDENCE_DIR must be isolated test directories');
assert.equal(JSON.parse(fs.readFileSync(path.join(web, 'package.json'))).version, '0.25.0');
fs.mkdirSync(evidence, { recursive: true });
const home = fs.mkdtempSync(path.join(evidence, 'browser-home-'));
const { chromium } = await import(process.env.PLAYWRIGHT_MODULE ? pathToFileURL(process.env.PLAYWRIGHT_MODULE).href : 'playwright');
const prefix = '/api/hassio_ingress/nativefixture0123456789';
const nginx = fs.readFileSync(path.join(root, 'rootfs/etc/nginx/nginx.conf'), 'utf8');
const sdk = await import(pathToFileURL(path.join(web, 'node_modules/@earendil-works/pi-coding-agent/dist/index.js')).href);
const fixturePrompt = 'Omnigent setup: enter your server URL, username and password in Settings > Omnigent. No server or account has been supplied.';
const sessionDirectory = path.join(home, '.pi/agent/sessions', `--${home.replace(/^\//, '').replaceAll('/', '-')}--`);
function savedConversation(name, message) {
  const session = sdk.SessionManager.create(home, sessionDirectory);
  session.appendSessionInfo(name);
  session.appendMessage({ role: 'user', content: message, timestamp: Date.now() });
  return { id: session.getSessionId(), file: session.getSessionFile() };
}
const omniSession = savedConversation('Omnigent setup', fixturePrompt);
const paseoSession = savedConversation('Paseo setup', 'Paseo fixture setup; do not select this automatically.');
const originalConversationBytes = Object.fromEntries(fs.readdirSync(sessionDirectory).map(name => [name, fs.readFileSync(path.join(sessionDirectory, name), 'utf8')]));
function assertConversationHistory() {
  assert.deepEqual(fs.readdirSync(sessionDirectory).sort(), Object.keys(originalConversationBytes).sort(), 'opening setup cannot create a replacement conversation');
  const additions = [];
  for (const [name, original] of Object.entries(originalConversationBytes)) {
    const actual = fs.readFileSync(path.join(sessionDirectory, name), 'utf8');
    assert.ok(actual.startsWith(original), 'original session history remains byte-for-byte intact');
    const types = actual.slice(original.length).trim().split('\n').filter(Boolean).map(line => JSON.parse(line).type);
    additions.push(...types);
    assert.ok(types.every(type => ['model_change', 'thinking_level_change', 'custom'].includes(type)), `only native runtime metadata may append: ${types}`);
  }
  return additions;
}
const stateDir = path.join(home, '.pi/agent/omnigent-plugin');
fs.mkdirSync(stateDir, { recursive: true });
const calls = [];
let lifecycle = { active: true, registered: true };
const current = { phase: 'needs-login', enabled: true, loginConfirmed: false, host: { id: 'fixture', connected: false },
  engines: { pi: { available: true, version: '1.1.0' } } };
const plugin = { locations: () => ({ stateDir }), version: '0.3.34', lifecycle: async () => lifecycle,
  runtime: { status: async () => current,
    catalog: async () => ({ data: { engines: { pi: { models: [{ id: 'test-a', displayName: 'Test A' }, { id: 'test-b', displayName: 'Test B' }] } } } }),
    initialize: async input => { calls.push({ action: 'connect', ...input }); Object.assign(current, { loginConfirmed: true, server: input.server, host: { connected: true } }); return { ok: true }; },
    verify: async input => { calls.push({ action: 'verify', ...input }); return { ok: true }; },
    disconnect: async () => { calls.push({ action: 'disconnect' }); current.host.connected = false; current.loginConfirmed = false; return { ok: true }; } } };
// Agent Connect as the bridge sees it since 0.1.23: no web client and no web() in the
// plugin API; every target opens its official site. This one cannot switch targets.
const paseoOffer = 'eyJ2IjoyLCJzZXJ2ZXJJZCI6ImZpeHR1cmUifQ';
const paseoCalls = [];
const paseoPlugin = { enabled: true, version: 'fixture', api: {
  status: async () => ({ phase: 'ready', activeTarget: 'paseo', daemon: { running: true, reachable: true }, providers: [{ provider: 'claude', status: 'ready' }, { provider: 'codex', status: 'ready' }, { provider: 'pi', status: 'ready' }] }),
  pair: async () => { paseoCalls.push('pair'); return { target: 'paseo', url: `https://app.paseo.sh/#offer=${paseoOffer}` }; },
} };
const paseo = createPaseoServer({ bridge: createPaseoBridge(async () => paseoPlugin), directory: path.join(root, 'rootfs/usr/local/share/pi-paseo-ha') });
const paseoSocket = path.join(os.tmpdir(), `ha-paseo-browser-${process.pid}.sock`);
paseo.listen(paseoSocket); await once(paseo, 'listening');
const backend = createServer({ bridge: createOmnigentBridge(async () => plugin), directory: path.join(root, 'rootfs/usr/local/share/pi-omnigent-ha') });
const omniSocket = path.join(os.tmpdir(), `ha-omni-browser-${process.pid}.sock`);
backend.listen(omniSocket); await once(backend, 'listening');
// The AI accounts page with no CLI installed (this runner has none): it renders, offers no login and saves nothing.
const accounts = createAccountsServer({ env: { PATH: process.env.PATH, HOME: home, PI_CODING_AGENT_DIR: path.join(home, '.pi/agent') },
  directory: path.join(root, 'rootfs/usr/local/share/pi-ai-accounts-ha'), bins: { claude: path.join(home, 'no-claude'), codex: path.join(home, 'no-codex') } });
const aiSocket = path.join(os.tmpdir(), `ha-ai-browser-${process.pid}.sock`);
accounts.server.listen(aiSocket); await once(accounts.server, 'listening');
const reserve = http.createServer(); reserve.listen(0, '127.0.0.1'); await once(reserve, 'listening');
const port = reserve.address().port; await new Promise(resolve => reserve.close(resolve));
const log = fs.openSync(path.join(evidence, 'pi-web.log'), 'w');
const child = spawn(process.execPath, [path.join(web, 'node_modules/next/dist/bin/next'), 'start', '-H', '127.0.0.1', '-p', String(port)], {
  cwd: web, stdio: ['ignore', log, log],
  env: { PATH: process.env.PATH, HOME: home, NODE_ENV: 'production', NEXT_TELEMETRY_DISABLED: '1',
    PI_CODING_AGENT_DIR: path.join(home, '.pi/agent'), PI_WEB_HOSTNAME: '127.0.0.1', PI_SKIP_VERSION_CHECK: '1', PI_WEB_SKIP_VERSION_CHECK: '1', PI_TELEMETRY: '0' },
});
fs.closeSync(log);
let browser;
const escaped = [], errors = [], results = [], promptRequests = [];
// Run the actual nginx config; only bind addresses, private socket paths and
// temporary logs differ. The front proxy simulates Supervisor path stripping;
// it never rewrites application response bodies or injects browser code.
const nginxReserve = http.createServer(); nginxReserve.listen(0, '127.0.0.1'); await once(nginxReserve, 'listening');
const nginxPort = nginxReserve.address().port; await new Promise(resolve => nginxReserve.close(resolve));
const nginxConfig = nginx.replace('pid /var/run/nginx.pid;', `pid ${evidence}/nginx.pid;`)
  .replace('error_log /dev/stderr info;', `error_log ${evidence}/nginx-error.log info;`)
  .replace('access_log /dev/stdout;', `access_log ${evidence}/nginx-access.log;`)
  .replace('include /etc/nginx/mime.types;', `include ${process.env.NGINX_MIME_TYPES || '/etc/nginx/mime.types'};`)
  .replace('listen 172.30.32.1:30142', `listen 127.0.0.1:${nginxPort}`)
  .replace('allow 172.30.32.2;', 'allow 127.0.0.1;')
  .replaceAll('/run/pi-agent-settings/omnigent-ha.sock', omniSocket).replaceAll('/run/pi-agent-settings/paseo-ha.sock', paseoSocket)
  .replaceAll('/run/pi-agent-settings/ai-accounts-ha.sock', aiSocket)
  .replaceAll('127.0.0.1:30141', `127.0.0.1:${port}`)
  .replace('http {', `http { client_body_temp_path ${evidence}/body-temp; proxy_temp_path ${evidence}/proxy-temp; fastcgi_temp_path ${evidence}/fastcgi-temp; uwsgi_temp_path ${evidence}/uwsgi-temp; scgi_temp_path ${evidence}/scgi-temp;`);
fs.writeFileSync(path.join(evidence, 'nginx.conf'), nginxConfig);
const nginxLog = fs.openSync(path.join(evidence, 'nginx-process.log'), 'w');
const proxy = spawn(process.env.NGINX_EXECUTABLE || 'nginx', ['-p', evidence, '-c', path.join(evidence, 'nginx.conf')], { stdio: ['ignore', nginxLog, nginxLog] }); fs.closeSync(nginxLog);
const ingress = http.createServer((req, res) => {
  if (!req.url.startsWith(prefix + '/')) { escaped.push(req.url); res.writeHead(404).end(); return; }
  const url = req.url.slice(prefix.length);
  const upstream = http.request({ hostname: '127.0.0.1', port: nginxPort,
    path: req.url.slice(prefix.length), method: req.method,
    headers: { ...req.headers, 'x-ingress-path': prefix } }, response => {
      res.writeHead(response.statusCode, response.headers); response.pipe(res);
    });
  upstream.on('error', () => { if (!res.headersSent) res.writeHead(502); res.end(); });
  req.pipe(upstream);
});
try {
  for (let attempt = 0; ; attempt++) {
    try { const response = await fetch(`http://127.0.0.1:${nginxPort}/`); if (response.ok) break; } catch {}
    if (attempt > 60 || child.exitCode !== null) throw new Error('Compiled Pi Web did not start; see pi-web.log');
    await new Promise(resolve => setTimeout(resolve, 500));
  }
  ingress.listen(0, '127.0.0.1'); await once(ingress, 'listening');
  const base = `http://127.0.0.1:${ingress.address().port}${prefix}`;
  const pageChunks = fs.readdirSync(path.join(web, '.next/static/chunks/app')).filter(name => /^page-[a-f0-9]{16}\.js$/.test(name));
  assert.equal(pageChunks.length, 1, 'one compiled page chunk');
  const chunkResponse = await fetch(`${base}/_next/static/chunks/app/${pageChunks[0]}`);
  assert.equal(chunkResponse.status, 200, 'compiled page chunk through actual nginx ingress');
  const servedChunk = await chunkResponse.text();
  const iconExpression = servedChunk.match(/(?:let|var)\s+[\w$]+=([^;]*catppuccin[^;]*);function\s+[\w$]+\(/)?.[1];
  // 0.25 compiles `const CATPPUCCIN_ICONS_ROOT = "/icons/catppuccin"` to a plain literal; nginx's quoted "/icons/"
  // rule puts the Ingress prefix in front of it once (0.12 needed a patched expression for this).
  assert.ok(iconExpression, 'Catppuccin path in the served page chunk');
  const iconBase = new Function('window', `return ${iconExpression}`)({ __INGRESS_PATH__: prefix });
  assert.equal(iconBase, `${prefix}/icons/catppuccin`, 'nginx must not add a second ingress prefix');
  const iconResponse = await fetch(new URL(base).origin + `${iconBase}/latte/json.svg`);
  assert.equal(iconResponse.status, 200, 'Catppuccin icon survives the real nginx and Supervisor path strip');
  assert.match(iconResponse.headers.get('content-type') || '', /image\/svg\+xml/);
  results.push({ catppuccinIngressIcon: true, iconStatus: iconResponse.status });
  const observe = context => context.on('request', request => {
    if (request.method() !== 'POST') return;
    let body; try { body = request.postDataJSON(); } catch { return; }
    if (['prompt', 'steer', 'follow_up'].includes(body?.type)) promptRequests.push(body.type);
  });
  browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE, headless: true, args: ['--no-sandbox'] });
  // A stale conversation from a previous image must not open on a fresh home visit.
  fs.writeFileSync(path.join(stateDir, 'onboarding.json'), JSON.stringify({ sessionId: omniSession.id }), { mode: 0o600 });
  for (const viewport of [{ width: 1365, height: 900 }, { width: 768, height: 1024 }, { width: 390, height: 844 }]) {
    const callsBefore = calls.length;
    const context = await browser.newContext({ viewport, locale: 'en-US' });
    observe(context);
    await context.route(/^https:\/\/app\.paseo\.sh\//, route => route.fulfill({ status: 200, contentType: 'text/html', body: '<!doctype html><title>official site fixture</title>' }));
    const page = await context.newPage(); page.on('pageerror', error => errors.push(error.message));
    await page.goto(base + '/');
    // Upstream hydrates as desktop, then closes the phone drawer. Waiting on
    // its resolved state avoids clicking Settings just before it slides away.
    await page.locator('.sidebar-container:not(.sidebar-mobile-pending)').waitFor({ state: 'attached' });
    await page.waitForTimeout(1100);
    assert.notEqual(new URL(page.url()).searchParams.get('session'), omniSession.id, 'legacy setup session stays closed');
    assert.equal(await page.getByRole('link', { name: 'Omnigent', exact: true }).count(), 0, 'no floating Omnigent link on home');
    assert.equal(await page.getByRole('link', { name: 'Agent Connect', exact: true }).count(), 0, 'no floating Paseo link on home');
    assert.equal((await context.request.get(base + '/omnigent/onboarding')).status(), 404);
    assert.equal((await context.request.get(base + '/omnigent/launcher.js')).status(), 404);
    assert.equal((await context.request.get(base + '/paseo/launcher.js')).status(), 404, 'retired Paseo launcher route, not a 503 naming the errno');
    assertConversationHistory();

    const phone = viewport.width <= 640;
    const dialog = page.locator('.settings-dialog-surface');
    // Pi Web 0.25: a phone opens Settings at its section list (.settings-phone-home) and a section has a Back
    // button to that list; wider screens show the tab row. The sidebar holds the Settings button.
    const openSettings = async ({ fresh = false } = {}) => {
      const button = page.getByRole('button', { name: 'Settings', exact: true });
      // Right after loading, a phone first closes the drawer (see above): wait for that, then open it.
      if (fresh && phone) await page.locator('.sidebar-container.sidebar-closed').waitFor({ state: 'attached' });
      if ((fresh && phone) || !(await button.isVisible())) await page.getByRole('button', { name: 'Show sidebar', exact: true }).click();
      await button.click();
      await dialog.waitFor();
    };
    const sectionNames = { paseo: 'Agent Connect', aiaccounts: 'AI 帳號', omnigent: 'Omnigent', mcp: 'MCP', general: 'General' };
    const select = async section => {
      const name = sectionNames[section];
      if (await dialog.locator('.settings-section-tabs').isVisible()) {
        await dialog.locator('.settings-section-tabs').getByRole('button', { name, exact: true }).click();
        return;
      }
      const back = dialog.locator('.settings-phone-back');
      if (await back.isVisible()) await back.click();
      await dialog.locator('.settings-phone-home').getByRole('button', { name, exact: true }).click();
      await dialog.locator('.settings-phone-home').waitFor({ state: 'detached' });
    };
    await openSettings({ fresh: true });
    const labels = await dialog.locator('.settings-section-tab').allTextContents();
    assert.equal(labels[labels.indexOf('Omnigent') + 1], 'Agent Connect');
    assert.equal(labels[labels.indexOf('Agent Connect') + 1], 'AI 帳號', 'the AI accounts tab follows Agent Connect');
    assert.equal(labels[labels.indexOf('MCP') + 1], 'Omnigent', 'native settings must put Omnigent immediately after MCP');
    if (await dialog.locator('.settings-section-tabs').isVisible()) {
      // Each label stays inside its own tab: "Agent Connect" is wider than a native 96px tab and once spilled over its neighbours.
      const spilled = await dialog.locator('.settings-section-tab').evaluateAll(tabs => tabs.filter(tab => {
        const box = tab.getBoundingClientRect();
        return [...tab.children].some(child => { const part = child.getBoundingClientRect(); return part.left < box.left - 0.5 || part.right > box.right + 0.5; });
      }).map(tab => tab.textContent));
      assert.deepEqual(spilled, [], 'every Settings tab label fits inside its tab');
    }
    if (phone) {
      const items = await dialog.locator('.settings-phone-home-item .settings-phone-home-label > span:first-child').allTextContents();
      assert.equal(items[items.indexOf('Omnigent') + 1], 'Agent Connect');
      assert.equal(items[items.indexOf('Agent Connect') + 1], 'AI 帳號');
      assert.equal(items[items.indexOf('MCP') + 1], 'Omnigent', 'the phone section list must have the same order');
    }
    await select('paseo');
    const paseoFrame = page.frameLocator('iframe[title="Agent Connect"]');
    // Controls remain disabled while the script loads and reads initial state.
    // Wait for confirmed readiness before attempting pairing.
    await paseoFrame.locator('#notice').filter({ hasNotText: '讀取中' }).waitFor();
    await paseoFrame.locator('#pair:enabled').waitFor();
    assert.deepEqual(await paseoFrame.locator('#target option').evaluateAll(nodes => nodes.map(node => node.value)), ['paseo', 'woowtech', 'apporo']);
    assert.equal(await paseoFrame.locator('#target').isDisabled(), true, 'legacy package cannot silently accept a new target');
    assert.equal(await paseoFrame.locator('#onboarding').count(), 0, 'Settings must not link to a setup conversation');
    assert.equal(await page.locator('iframe[title="Agent Connect"]').getAttribute('src'), prefix + '/paseo/setup?embedded=1');
    await paseoFrame.locator('#pair').click();
    await paseoFrame.locator('#pair-link:not([hidden])').waitFor();
    const pairLink = paseoFrame.locator('#pair-link');
    assert.equal(await pairLink.getAttribute('href'), `https://app.paseo.sh/#offer=${paseoOffer}`);
    assert.equal(await pairLink.getAttribute('target'), '_blank'); assert.match(await pairLink.getAttribute('rel'), /noopener/);
    await paseoFrame.locator('#stop').scrollIntoViewIfNeeded();
    assert.equal(await paseoFrame.locator('html').evaluate(node => node.scrollWidth > innerWidth), false);
    // The Paseo option opens the official site in a new tab (answered locally: no real network).
    assert.equal(await paseoFrame.locator('#open').getAttribute('href'), 'https://app.paseo.sh/');
    assert.equal(await paseoFrame.locator('#open').getAttribute('target'), '_blank');
    const [officialPage] = await Promise.all([context.waitForEvent('page'), paseoFrame.locator('#open').click()]);
    await officialPage.waitForLoadState('domcontentloaded');
    assert.equal(officialPage.url(), 'https://app.paseo.sh/');
    await officialPage.close();
    const setupResponse = await context.request.get(base + '/paseo/setup');
    assert.ok(setupResponse.headers()['content-security-policy'].includes("frame-ancestors 'self'"));
    assert.ok(!(await setupResponse.text()).includes('paseo-web'), 'the settings page links no local client');
    // The bundled client is gone. The real nginx config answers these paths itself with its fixed 404 page: not Pi Web
    // (which was seen to redirect the old open link `/paseo-web/` to a URL without the Ingress prefix) and not the
    // bridge (JSON). The status alone cannot tell the three apart, so the page itself is checked.
    for (const retired of ['/paseo-web', '/paseo-web/', '/paseo-web/welcome', '/paseo-web/settings', '/paseo-web/_expo/static/js/web/index-0123456789abcdef.js']) {
      const response = await context.request.get(base + retired, { maxRedirects: 0 });
      assert.equal(response.status(), 404, `${retired} is no longer served`);
      assert.match(response.headers()['content-type'] || '', /^text\/html/, `${retired}: nginx's page is HTML, the bridge answers JSON`);
      assert.equal(response.headers().location, undefined, `${retired}: no redirect`);
      const body = await response.text();
      assert.match(body, /<center><h1>404 Not Found<\/h1><\/center>[\s\S]*<center>nginx<\/center>/, `${retired}: nginx's own error page`);
      assert.doesNotMatch(body, /NOT_FOUND|could not be found/, `${retired}: neither the bridge's code nor Pi Web's page`);
    }
    await page.screenshot({ path: path.join(evidence, `paseo-${viewport.width}.png`), fullPage: true });
    await select('aiaccounts');
    const aiFrame = page.frameLocator('iframe[title="AI 帳號"]');
    assert.equal(await page.locator('iframe[title="AI 帳號"]').getAttribute('src'), prefix + '/ai-accounts?embedded=1');
    await aiFrame.locator('#notice').filter({ hasNotText: '正在讀取狀態' }).waitFor();
    assert.deepEqual(await aiFrame.locator('section.provider h2').allTextContents(), ['Claude Code', 'Codex']);
    assert.equal(await aiFrame.getByRole('button', { name: '登入', exact: true }).first().isDisabled(), true, 'no login without a CLI');
    assert.equal(await aiFrame.locator('#back').getAttribute('target'), '_parent');
    assert.equal(await aiFrame.locator('html').evaluate(node => node.scrollWidth > innerWidth), false);
    assert.equal(fs.existsSync(path.join(home, '.pi/agent/ai-accounts')), false, 'opening the tab saves nothing');
    await page.screenshot({ path: path.join(evidence, `ai-accounts-tab-${viewport.width}.png`), fullPage: true });
    await select('omnigent');
    const frame = page.frameLocator('iframe[title="Omnigent"]');
    await frame.locator('#notice').filter({ hasNotText: '正在讀取狀態' }).waitFor();
    await frame.locator('#setup button:enabled').waitFor();
    assert.equal(await page.locator('iframe[title="Omnigent"]').getAttribute('src'), `${prefix}/omnigent?embedded=1`);
    assert.equal(await frame.locator('[name=server]').inputValue(), '');
    assert.equal(await frame.locator('[name=username]').inputValue(), '');
    assert.equal(await frame.locator('[name=password]').getAttribute('type'), 'password');
    assert.equal(calls.length, callsBefore, 'opening settings must not trigger model calls');
    await page.screenshot({ path: path.join(evidence, `native-top-${viewport.width}.png`), fullPage: true });
    await frame.locator('[name=password]').fill('discard-this-fixture');
    await select('mcp');
    // Pi Web 0.25 keeps a visited section mounted (hidden) while Settings is open; closing Settings unmounts it.
    assert.equal(await page.locator('iframe[title="Omnigent"]').isHidden(), true, 'leaving the panel hides its frame');
    await dialog.locator('.settings-dialog-close').click();
    await dialog.waitFor({ state: 'hidden' });
    assert.equal(await page.locator('iframe[title="Omnigent"]').count(), 0, 'closing Settings unmounts the password form');
    await openSettings();
    await select('omnigent');
    await frame.locator('#notice').filter({ hasNotText: '正在讀取狀態' }).waitFor();
    await frame.locator('#setup button:enabled').waitFor();
    assert.equal(await frame.locator('[name=password]').inputValue(), '');
    await frame.locator('[name=server]').fill('https://example.test');
    await frame.locator('[name=username]').fill('fixture');
    await frame.locator('[name=password]').fill('fixture-password-only');
    await frame.locator('#setup button').click();
    await frame.locator('#setup button:enabled').waitFor();
    assert.equal(calls.at(-1).verify, false);
    assert.equal(await frame.locator('[name=password]').inputValue(), '');
    assert.equal(await frame.locator('#onboarding').count(), 0);
    await frame.locator('#engine').selectOption('pi');
    for (const model of ['test-a', 'test-b']) {
      await frame.locator('#model').selectOption(model); await frame.locator('#verify button').click();
      await frame.locator('#verify button:enabled').waitFor();
      assert.deepEqual(calls.at(-1), { action: 'verify', engine: 'pi', model });
    }
    const overflow = await frame.locator('html').evaluate(node => node.scrollWidth > innerWidth);
    assert.equal(overflow, false, 'embedded form fits the viewport');
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
    await page.screenshot({ path: path.join(evidence, `native-${viewport.width}.png`), fullPage: true });
    page.once('dialog', item => item.accept()); await frame.locator('#disconnect').click();
    await frame.locator('#setup button:enabled').waitFor(); assert.equal(calls.at(-1).action, 'disconnect');
    await frame.locator('[name=username]').focus(); await page.keyboard.press('Escape');
    await dialog.waitFor({ state: 'hidden' });
    await openSettings();
    assert.equal(await page.locator('.settings-section-tab[aria-current=page]').textContent(), 'Omnigent', 'last section survives closing settings');
    if (phone) await select('omnigent');
    await page.frameLocator('iframe[title="Omnigent"]').locator('#notice').filter({ hasNotText: '正在讀取狀態' }).waitFor();
    await page.frameLocator('iframe[title="Omnigent"]').locator('#setup button:enabled').waitFor();
    await page.goto(base + '/omnigent');
    await page.locator('#notice').filter({ hasNotText: '正在讀取狀態' }).waitFor();
    await page.locator('#setup button:enabled').waitFor();
    assert.equal(await page.locator('#back').getAttribute('href'), prefix + '/');
    assert.equal(await page.locator('#back').getAttribute('target'), null, 'standalone fallback stays standalone');
    results.push({ viewport, nativeNavigation: true, fallback: true, modelSelections: 2, paseo: { officialSiteLinks: true, openInNewTab: true, retiredClient404: true, mobileScroll: true } });
    await context.close();
  }
  assert.deepEqual(escaped.filter(url => url !== '/favicon.ico'), []);
  assert.deepEqual(errors, []);
  assert.ok(!fs.readFileSync(path.join(evidence, 'nginx-access.log'), 'utf8').includes(paseoOffer), 'pairing offers never reach nginx access log');
  assert.deepEqual(promptRequests, [], 'no prompts or provider calls');
  fs.writeFileSync(path.join(evidence, 'browser-receipt.json'), JSON.stringify({ piWeb: '0.25.0', upstream: 'source build with the shared settings-tabs patch', proxy: 'actual nginx + simulated HA Supervisor path stripping', modelRuntime: 'fixture only', results, errors, escaped }, null, 2));
  console.log('PASS settings-only Omnigent: no startup conversation or floating link; native settings binding, model selection, disconnect, Paseo and ingress work on desktop/tablet/mobile.');
} finally {
  await browser?.close(); ingress.closeAllConnections(); ingress.close(); backend.closeAllConnections(); backend.close(); paseo.closeAllConnections(); paseo.close(); accounts.close();
  proxy.kill('SIGTERM'); if (proxy.exitCode === null) await once(proxy, 'exit');
  child.kill('SIGTERM'); if (child.exitCode === null) await once(child, 'exit');
  fs.rmSync(home, { recursive: true, force: true });
}
