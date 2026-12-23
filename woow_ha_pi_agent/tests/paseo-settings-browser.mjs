// The Agent Connect settings page in a real browser, served by the real settings server and bridge
// (rootfs/usr/local/lib/pi-paseo-ha/server.mjs, bridge.mjs) over a stand-in for the plugin's host API that replays
// the timelines measured on pi1 on 2026-12-23 (agent-connect-1223/REPORT.md), in real time:
// Times count from the click, as in the report; they include the bridge's precheck status (1.2 s) and enable (1.5 s).
//   healthy         installing until 3.7 s, starting until 10.5 s, then running
//   identity-unsafe the same start, but at 10 s the plugin records DAEMON_IDENTITY_UNSAFE and retries
//   not-scheduled   enable answers { phase: 'disabled' } (plugin 0.1.28 with an 0.11.2-era off): nothing starts
// Every status answer takes 1.2 s, as on pi1. It clicks 啟動服務 and measures until the page says how it ended.
// Nothing leaves this machine and no Paseo or plugin process runs. Run with a preinstalled Playwright and browser:
//   PLAYWRIGHT_MODULE=/abs/index.mjs CHROMIUM_EXECUTABLE=/path/chrome [BASELINE_APP_JS=/released/app.js] \
//   [EVIDENCE_DIR=/dir] node tests/paseo-settings-browser.mjs
// With BASELINE_APP_JS (e.g. `git show 0.12.0-r14:rootfs/usr/local/share/pi-paseo-ha/app.js`) the same timelines
// also run against that page, and the new page must be faster on each.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { once } from 'node:events';
import { pathToFileURL } from 'node:url';
import { createServer } from '../rootfs/usr/local/lib/pi-paseo-ha/server.mjs';
import { createPaseoBridge } from '../rootfs/usr/local/lib/pi-paseo-ha/bridge.mjs';

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE ? pathToFileURL(process.env.PLAYWRIGHT_MODULE).href : 'playwright');
const panel = path.resolve(import.meta.dirname, '../rootfs/usr/local/share/pi-paseo-ha');
const evidence = process.env.EVIDENCE_DIR;
const STATUS_MS = 1200, ENABLE_MS = 1500;
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const targets = ['paseo', 'woowtech', 'apporo'].map(id => ({ id, label: id, appUrl: `https://${id}.invalid` }));

/** A plugin host API whose status follows `timeline(msSinceEnable)` -> { phase, running, lastError }. */
function fakePlugin(timeline, { scheduled = true } = {}) {
  let enabledAt = null;
  const api = {
    async status() {
      const since = enabledAt === null ? -1 : Date.now() - enabledAt;
      await sleep(STATUS_MS);
      const row = since < 0 ? { phase: 'disabled' } : timeline(since);
      return { phase: row.phase, daemon: { running: row.running === true, reachable: row.running === true }, settings: { target: 'paseo' },
        activeTarget: row.running ? 'paseo' : null, configurationPending: false, connectionTargets: targets, providers: [],
        state: { lastError: row.lastError ?? null } };
    },
    async lifecycle({ action }) {
      if (action === 'enable') {
        await sleep(ENABLE_MS);
        if (!scheduled) return { phase: 'disabled' };
        enabledAt = Date.now() - ENABLE_MS - STATUS_MS; // the click: the bridge read the status first
        return { phase: 'starting', scheduled: true };
      }
      enabledAt = null; return { phase: 'disabled' };
    },
    async saveConfig() {}, async pair() { throw Object.assign(new Error('not used'), { code: 'PAIRING_UNAVAILABLE' }); },
  };
  return { enabled: true, version: '0.1.28', api };
}
const healthy = upAt => ({ upAt, timeline: since => since < 3700 ? { phase: 'installing' } : since < upAt ? { phase: 'starting' } : { phase: 'running', running: true } });
const timelines = {
  // pi1's run, and the same with Paseo up a little later, so that one lucky poll does not decide the comparison.
  healthy: healthy(10500), 'healthy-11.0': healthy(11000), 'healthy-11.5': healthy(11500), 'healthy-12.0': healthy(12000), 'healthy-12.5': healthy(12500),
  'identity-unsafe': { timeline: since => since < 3700 ? { phase: 'installing' } : since < 10000 ? { phase: 'starting' }
    : { phase: 'error', lastError: { code: 'DAEMON_IDENTITY_UNSAFE', at: new Date(Date.now() - (since - 10000)).toISOString() } } },
  'not-scheduled': { timeline: () => ({ phase: 'disabled' }), scheduled: false },
};
const END = /^(服務已啟動|服務啟動失敗|服務啟動未完成|服務沒有開始啟動|尚未確認啟動完成)/;

async function scenario(browser, name, variant, appJs) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'paseo-settings-browser-'));
  for (const file of ['index.html', 'style.css']) fs.copyFileSync(path.join(panel, file), path.join(dir, file));
  fs.copyFileSync(appJs, path.join(dir, 'app.js'));
  const { timeline, scheduled } = timelines[name];
  const plugin = fakePlugin(timeline, { scheduled });
  const server = createServer({ bridge: createPaseoBridge(async () => plugin), directory: dir });
  server.listen(0, '127.0.0.1'); await once(server, 'listening');
  const context = await browser.newContext({ viewport: { width: 430, height: 900 }, locale: 'zh-TW' });
  const page = await context.newPage();
  const errors = [], polls = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('request', request => { if (request.url().endsWith('/api/paseo') && request.method() === 'GET') polls.push(Date.now()); });
  try {
    await page.goto(`http://127.0.0.1:${server.address().port}/paseo/setup`);
    await page.locator('#start:not([disabled])').waitFor({ timeout: 20000 });
    await page.locator('#notice').filter({ hasText: /已停止/ }).waitFor({ timeout: 20000 });
    const clicked = Date.now();
    await page.click('#start');
    await page.locator('#notice').filter({ hasText: END }).waitFor({ timeout: 135000 });
    const ms = Date.now() - clicked;
    const notice = await page.locator('#notice').textContent();
    const pollsAfter = polls.filter(at => at > clicked).length;
    await sleep(3000);
    const pollsLater = polls.filter(at => at > clicked).length;
    if (evidence) await page.screenshot({ path: path.join(evidence, `${name}-${variant}.png`) });
    assert.deepEqual(errors, [], `${name} ${variant}: no page error`);
    return { name, variant, ms, notice, pollsAfter, stoppedPolling: pollsLater === pollsAfter, startEnabled: await page.locator('#start').isEnabled() };
  } finally {
    await context.close(); server.close(); fs.rmSync(dir, { recursive: true, force: true });
  }
}

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE, headless: true, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
try {
  if (evidence) fs.mkdirSync(evidence, { recursive: true });
  const variants = [['r15', path.join(panel, 'app.js')], ...(process.env.BASELINE_APP_JS ? [['baseline', process.env.BASELINE_APP_JS]] : [])];
  const results = await Promise.all(Object.keys(timelines).flatMap(name => variants.map(([variant, file]) => scenario(browser, name, variant, file))));
  for (const row of results) console.log(JSON.stringify(row));
  if (evidence) fs.writeFileSync(path.join(evidence, 'results.json'), JSON.stringify(results, null, 2));
  const get = (name, variant) => results.find(row => row.name === name && row.variant === variant);
  const healthy = get('healthy', 'r15'), unsafe = get('identity-unsafe', 'r15'), idle = get('not-scheduled', 'r15');
  // pi1 measured 15.2 s with the 3 s poll. Paseo is up at upAt; the request in flight then and one more follow it
  // (1.2 s answers, 200 ms apart), plus 0.5 s for the browser.
  assert.ok(healthy.ms < 15200, `healthy: ${healthy.ms} ms`);
  const runs = Object.keys(timelines).filter(name => name.startsWith('healthy'));
  for (const name of runs) {
    const row = get(name, 'r15');
    assert.match(row.notice, /^服務已啟動/, name);
    assert.ok(row.ms <= timelines[name].upAt + 2 * STATUS_MS + 200 + 500, `${name}: ${row.ms} ms`);
    assert.ok(row.stoppedPolling, `${name}: polling stops once the start is confirmed`);
  }
  assert.match(unsafe.notice, /^服務啟動失敗：背景服務的身分檔（\.pi-paseo-owner\.json）權限太寬.*（代碼 DAEMON_IDENTITY_UNSAFE）$/);
  assert.ok(unsafe.ms <= 10000 + 2 * STATUS_MS + 200 + 500, `identity-unsafe: ${unsafe.ms} ms`);
  // The start answer itself: precheck status, enable, status after it.
  assert.match(idle.notice, /^服務沒有開始啟動：/); assert.ok(idle.ms <= ENABLE_MS + 2 * STATUS_MS + 500, `not-scheduled: ${idle.ms} ms`);
  assert.equal(idle.pollsAfter, 0, 'not-scheduled: no polling');
  for (const row of [healthy, unsafe, idle]) assert.ok(row.startEnabled, `${row.name}: start can be pressed again`);
  if (process.env.BASELINE_APP_JS) {
    const mean = variant => runs.reduce((sum, name) => sum + get(name, variant).ms, 0) / runs.length;
    console.log(`healthy starts, mean click-to-started: r15 ${Math.round(mean('r15'))} ms, baseline ${Math.round(mean('baseline'))} ms`);
    assert.ok(mean('r15') < mean('baseline'), 'the new page shows a started service sooner on average');
    assert.doesNotMatch(get('identity-unsafe', 'baseline').notice, /DAEMON_IDENTITY_UNSAFE/, 'the baseline page gives no reason');
    assert.ok(idle.ms < get('not-scheduled', 'baseline').ms, 'the baseline page waits for its deadline');
  }
  console.log('Agent Connect settings page in Chromium: passed');
} finally { await browser.close(); }
