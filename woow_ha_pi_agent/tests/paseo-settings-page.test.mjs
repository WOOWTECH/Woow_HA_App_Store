// The Agent Connect settings page (rootfs/usr/local/share/pi-paseo-ha/app.js) on a fake clock against scripted bridge
// timelines: how soon it shows a finished start, that it stops asking when done, and what it says when the plugin
// fails or never starts. The timelines are the ones measured on pi1 on 2026-12-23 (agent-connect-1223/REPORT.md):
// a healthy start (Paseo up 10.5 s after the click), a daemon refused as DAEMON_IDENTITY_UNSAFE, and a start the
// plugin 0.1.28 never scheduled (an off from the 0.11.2 era, phase stays disabled).
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';

const appFile = path.resolve(import.meta.dirname, '../rootfs/usr/local/share/pi-paseo-ha/app.js');
const SOURCE = fs.readFileSync(appFile, 'utf8');
const EPOCH = Date.parse('2026-12-23T01:58:00.000Z');
const LATENCY = 1200; // a status answer on pi1 takes 1-2 s
const DONE = /^服務已啟動/;

/** A bridge snapshot as bridge.mjs returns it. */
function snapshot(phase, extra = {}) {
  const running = ['running', 'ready'].includes(phase);
  return { installed: true, enabled: true, version: '0.1.28', phase, errorCode: null, errorAt: null, selectedTarget: 'paseo',
    activeTarget: running ? 'paseo' : null, configurationPending: false, targetSelectionAvailable: true, connectionTargets: [],
    settings: { target: 'paseo' }, running, reachable: running, providers: [], ...extra };
}
/** `phases`: [[ms after the click, snapshot], ...], the last one that started applies; before the click: `before`. */
function timeline({ before = snapshot('disabled'), phases, start = { startScheduled: true } }) {
  let clickAt = null;
  const at = now => {
    if (clickAt === null) return before;
    let current = before;
    for (const [from, value] of phases) if (now - clickAt >= from) current = value;
    return current;
  };
  return (request, now) => {
    if (request.method === 'GET') return { body: at(now) };
    if (request.action === 'start') {
      clickAt = now;
      return { body: { ...at(now), ...start, startedAt: new Date(now).toISOString() } };
    }
    return { body: at(now) };
  };
}

/** Runs app.js in a minimal DOM with a fake clock; `bridge(request, now)` answers /api/paseo after `latency` ms. */
async function openPage(bridge, { source = SOURCE, latency = LATENCY } = {}) {
  let now = EPOCH, seq = 0;
  const timers = [];
  const setTimer = (fn, ms = 0) => { const timer = { id: ++seq, at: now + Math.max(0, Number(ms) || 0), fn }; timers.push(timer); return timer.id; };
  const clearTimer = id => { const index = timers.findIndex(timer => timer.id === id); if (index >= 0) timers.splice(index, 1); };
  class FakeDate extends Date { constructor(...args) { super(...(args.length ? args : [now])); } static now() { return now; } }
  const element = id => ({ id, textContent: '', disabled: false, hidden: false, href: '', target: '', value: 'paseo', onclick: null, onchange: null,
    children: [], replaceChildren(...children) { this.children = children; }, removeAttribute(name) { if (name === 'href') this.href = ''; } });
  const ids = ['notice', 'back', 'target', 'save', 'refresh', 'start', 'stop', 'pair', 'open', 'pair-link', 'target-notice', 'engines'];
  const elements = Object.fromEntries(ids.map(id => [id, element(id)]));
  const metas = { 'meta[name=ingress-prefix]': { content: '' }, 'meta[name=paseo-token]': { content: 'a'.repeat(64) } };
  const requests = [], notices = [], listeners = {};
  const fetch = (url, init = {}) => {
    const body = init.body ? JSON.parse(init.body) : undefined;
    const request = { at: now, method: init.method || 'GET', action: body?.action, url };
    requests.push(request);
    const answer = bridge(request, now);
    return new Promise((resolve, reject) => {
      const id = setTimer(() => { request.answeredAt = now; resolve({ ok: (answer.status ?? 200) < 400, json: async () => answer.body }); }, latency);
      init.signal?.addEventListener('abort', () => { clearTimer(id); reject(Object.assign(new Error('aborted'), { name: 'AbortError' })); });
    });
  };
  const root = { classList: { add() {}, toggle() {}, contains: () => false }, dataset: {}, style: { setProperty() {} } };
  const context = { document: { querySelector: selector => metas[selector], getElementById: id => elements[id], documentElement: root,
    createElement: () => ({ className: '', textContent: '' }) }, location: { search: '' }, URLSearchParams, URL, fetch,
    setTimeout: setTimer, clearTimeout: clearTimer, Date: FakeDate, AbortController, confirm: () => true,
    localStorage: { getItem: () => null }, matchMedia: () => ({ matches: false }), MutationObserver: class { observe() {} disconnect() {} },
    KeyboardEvent: class {}, addEventListener: (type, fn) => { (listeners[type] ||= []).push(fn); } };
  context.window = context; context.parent = context;
  vm.createContext(context);
  vm.runInContext(source, context, { filename: 'app.js' });
  let last = null;
  const flush = async () => { for (let i = 0; i < 25; i++) await new Promise(resolve => setImmediate(resolve)); };
  const record = () => { const text = elements.notice.textContent; if (text !== last) { notices.push({ at: now, text }); last = text; } };
  /** Runs the timers due until `limit` ms of fake time have passed or `done()` holds; returns the fake time used. */
  async function run(limit, done = () => false) {
    const end = now + limit;
    await flush(); record();
    while (!done()) {
      timers.sort((a, b) => a.at - b.at || a.id - b.id);
      const next = timers[0];
      if (!next || next.at > end) { now = Math.max(now, end); break; }
      timers.shift(); now = next.at; next.fn();
      await flush(); record();
    }
    return now;
  }
  await run(5000);
  return { elements, requests, notices, timers, run, now: () => now, notice: () => elements.notice.textContent,
    click: async name => { elements[name].onclick(); await flush(); record(); } };
}
const healthy = (upAt = 10500) => timeline({ phases: [[0, snapshot('installing')], [3700, snapshot('starting')], [upAt, snapshot('running')]] });
/** Fake milliseconds from the click until the page says the service started (Paseo up `upAt` ms after the click). */
async function timeToReady(source, upAt = 10500, latency = LATENCY) {
  const page = await openPage(healthy(upAt), { source, latency });
  assert.equal(page.elements.start.disabled, false, 'start is enabled before the click');
  await page.click('start');
  const clickedAt = page.now();
  await page.run(130000, () => DONE.test(page.notice()));
  assert.match(page.notice(), DONE);
  return { ms: page.now() - clickedAt, page, clickedAt };
}
const mutant = (name, from, to) => {
  assert.equal(SOURCE.split(from).length, 2, `${name}: one place to mutate`);
  return SOURCE.replace(from, to);
};

test('a healthy start is shown about one poll after Paseo is up, and polling then stops', async () => {
  const { ms, page, clickedAt } = await timeToReady(SOURCE);
  // Paseo answers 10.5 s after the click: the request in flight then, and one more, at most (1.2 s answers).
  assert.ok(ms <= 10500 + 2 * LATENCY + 200, `ready shown ${ms} ms after the click`);
  assert.match(page.notice(), /服務已啟動 · Paseo · 外掛 0\.1\.28/);
  const polls = page.requests.filter(request => request.method === 'GET' && request.at > clickedAt);
  assert.ok(polls.length >= 4);
  // An answer slower than 1 s: the next request goes out 200 ms after it.
  for (let i = 1; i < polls.length; i++) assert.equal(polls[i].at - polls[i - 1].answeredAt, 200, 'the next status request follows a slow answer after 200 ms');
  // A fast answer: one request per second, counted from when the previous one was sent.
  const fast = await timeToReady(SOURCE, 10500, 300);
  const fastPolls = fast.page.requests.filter(request => request.method === 'GET' && request.at > fast.clickedAt);
  for (let i = 1; i < fastPolls.length; i++) assert.equal(fastPolls[i].at - fastPolls[i - 1].at, 1000, 'one status request per second');
  assert.ok(fast.ms <= 10500 + 1000 + 300, `fast answers: ready shown ${fast.ms} ms after the click`);
  const count = page.requests.length;
  await page.run(30000);
  assert.equal(page.requests.length, count, 'no status request after the start is confirmed');
  assert.equal(page.timers.length, 0, 'no poll is left scheduled');
  assert.equal(page.elements.pair.disabled, false, 'pairing is available');
});

test('the 3 s poll of 0.12.0-r14 is slower on the same timelines (mutant)', async () => {
  // The poll of 0.12.0-r14: 3 s after each answer.
  const slow = mutant('3 s poll', 'Math.max(POLL_GAP_MS, lastSent + START_POLL_MS - Date.now())', '3000');
  let saved = 0, runs = 0, slowWorst = 0, fastWorst = 0;
  for (let upAt = 8000; upAt <= 13000; upAt += 250, runs++) {
    const fast = (await timeToReady(SOURCE, upAt)).ms, before = (await timeToReady(slow, upAt)).ms;
    assert.ok(fast <= upAt + 2 * LATENCY + 200, `Paseo up at ${upAt} ms: ready shown at ${fast} ms`);
    saved += before - fast; slowWorst = Math.max(slowWorst, before - upAt); fastWorst = Math.max(fastWorst, fast - upAt);
  }
  // One cycle is 1.2 s (the answer, then 200 ms) against 4.2 s (the answer, then 3 s).
  assert.ok(saved / runs >= 1200, `1 s polling saves ${Math.round(saved / runs)} ms on average`);
  assert.ok(fastWorst < slowWorst, `worst lag behind Paseo: 1 s poll ${fastWorst} ms, 3 s poll ${slowWorst} ms`);
  console.log(`settings page lag behind Paseo, 21 timelines: average saving ${Math.round(saved / runs)} ms; worst ${fastWorst} ms (1 s) vs ${slowWorst} ms (3 s)`);
  assert.ok(slowWorst > 1000 + 2 * LATENCY, `the 3 s poll can lag ${slowWorst} ms behind Paseo`);
});

test('a start that never completes is reported once after 120 s and polling stops', async () => {
  const page = await openPage(timeline({ phases: [[0, snapshot('installing')], [3000, snapshot('starting')]] }));
  await page.click('start');
  const clickedAt = page.now();
  await page.run(125000, () => /尚未確認啟動完成/.test(page.notice()));
  assert.match(page.notice(), /^尚未確認啟動完成。/);
  assert.ok(page.now() - clickedAt >= 120000 && page.now() - clickedAt <= 120000 + 2 * LATENCY + 200, `reported after ${page.now() - clickedAt} ms`);
  assert.doesNotMatch(page.notice(), /最近一次錯誤/, 'no error was recorded');
  const polls = page.requests.filter(request => request.method === 'GET' && request.at > clickedAt).length;
  assert.ok(polls >= 85 && polls <= 100, `${polls} status requests in 120 s (1.4 s each)`);
  const count = page.requests.length;
  await page.run(30000);
  assert.equal(page.requests.length, count, 'the page never retries by itself');
  assert.equal(page.elements.start.disabled, false);
});

test('DAEMON_IDENTITY_UNSAFE (pi1 run 2) is explained as soon as the plugin reports it', async () => {
  const errorAt = new Date(EPOCH + 5000 + 10000).toISOString();
  const page = await openPage(timeline({ phases: [[0, snapshot('installing')], [3500, snapshot('starting')],
    [10000, snapshot('error', { errorCode: 'DAEMON_IDENTITY_UNSAFE', errorAt })], [20000, snapshot('installing')]] }));
  await page.click('start');
  const clickedAt = page.now();
  await page.run(130000, () => /服務啟動失敗/.test(page.notice()));
  assert.ok(page.now() - clickedAt <= 10000 + 2 * LATENCY + 200, `explained ${page.now() - clickedAt} ms after the click, not after 120 s`);
  assert.equal(page.notice(), '服務啟動失敗：背景服務的身分檔（.pi-paseo-owner.json）權限太寬，常見於舊版留下的檔案；外掛為了安全不接手這個服務。請更新 Agent Connect 外掛，或把該檔權限改成只有本人可讀寫（600）。（代碼 DAEMON_IDENTITY_UNSAFE）');
  const count = page.requests.length;
  await page.run(30000);
  assert.equal(page.requests.length, count, 'polling stopped');
  assert.equal(page.elements.pair.disabled, true);
});

test('a start the plugin did not schedule (pi1 run 1, phase stays disabled) is reported at once', async () => {
  const page = await openPage(timeline({ phases: [[0, snapshot('disabled')]], start: { startScheduled: false } }));
  await page.click('start');
  const clickedAt = page.now();
  await page.run(130000, () => /沒有開始啟動/.test(page.notice()));
  assert.equal(page.now() - clickedAt, LATENCY, 'reported with the start answer itself');
  assert.match(page.notice(), /^服務沒有開始啟動：外掛沒有排程背景服務，狀態仍是「已停止」，不必再等待。/);
  assert.equal(page.requests.filter(request => request.at > clickedAt).length, 0, 'no polling');
  assert.equal(page.elements.start.disabled, false, 'start can be pressed again');
  assert.equal(page.elements.start.textContent, '啟動服務');
  // The same receipt on the page of 0.12.0-r14 waits out the 120 s deadline (mutant without the new branch).
  const released = await openPage(timeline({ phases: [[0, snapshot('disabled')]], start: { startScheduled: false } }),
    { source: mutant('no not-started branch', "action === 'start' && data.startScheduled !== true", 'false') });
  await released.click('start');
  const releasedAt = released.now();
  await released.run(130000, () => /尚未確認啟動完成/.test(released.notice()));
  assert.ok(released.now() - releasedAt >= 120000, 'without it the page waits 120 s');
});

test('an error left from an earlier start does not end a new one that the plugin scheduled', async () => {
  const old = snapshot('error', { errorCode: 'DAEMON_UNREACHABLE', errorAt: new Date(EPOCH - 600000).toISOString() });
  const page = await openPage(timeline({ before: old, phases: [[0, old], [2500, snapshot('installing')], [9000, snapshot('running')]] }));
  assert.match(page.notice(), /^服務啟動失敗：背景服務已啟動，但沒有回應。（代碼 DAEMON_UNREACHABLE）$/, 'the earlier failure is shown on load');
  await page.click('start');
  const clickedAt = page.now();
  await page.run(130000, () => DONE.test(page.notice()) || /服務啟動失敗/.test(page.notice()));
  assert.match(page.notice(), DONE, 'the stale error did not end the start');
  assert.ok(page.now() - clickedAt <= 9000 + 2 * LATENCY + 200);
  assert.ok(page.notices.some(row => row.at > clickedAt && /^正在啟動 Paseo，會自動更新狀態/.test(row.text)), 'progress was shown meanwhile');
  // Without the time check, the first 1 s poll would end the start on the stale error (mutant).
  const unguarded = await openPage(timeline({ before: old, phases: [[0, old], [2500, snapshot('installing')], [9000, snapshot('running')]] }),
    { source: mutant('no stale check', '!data.startScheduled && !staleError(data)', '!data.startScheduled') });
  await unguarded.click('start');
  await unguarded.run(130000, () => DONE.test(unguarded.notice()) || /服務啟動失敗/.test(unguarded.notice()));
  assert.match(unguarded.notice(), /服務啟動失敗/);
});

test('a new error during a scheduled start ends it with its reason; unlisted and invalid codes stay plain', async () => {
  const cases = [
    ['PROVIDER_AUTH_REQUIRED', '服務啟動失敗：AI 工具尚未登入，請到設定的「AI 帳號」登入。（代碼 PROVIDER_AUTH_REQUIRED）'],
    ['PROVIDER_SOMETHING_NEW', '服務啟動失敗：AI 工具回報錯誤。（代碼 PROVIDER_SOMETHING_NEW）'],
    ['OMNIGENT_GATEWAY_INVALID', '服務啟動失敗：Omnigent 閘道設定有問題。（代碼 OMNIGENT_GATEWAY_INVALID）'],
    ['WORKSPACE_LIST_FAILED', '服務啟動失敗：外掛回報錯誤（代碼 WORKSPACE_LIST_FAILED），請查看外掛紀錄。'],
    ['NODE_VERSION_UNSUPPORTED', '服務啟動失敗：這個映像的 Node.js 版本不受支援。（代碼 NODE_VERSION_UNSUPPORTED）'],
    ['<b>bad</b>', '服務啟動未完成。請重新整理狀態並查看外掛紀錄；尚未確認連線成功。'],
    [null, '服務啟動未完成。請重新整理狀態並查看外掛紀錄；尚未確認連線成功。'],
  ];
  for (const [code, text] of cases) {
    const page = await openPage(timeline({ phases: [[0, snapshot('installing')], [4000, snapshot('error', { errorCode: code, errorAt: code ? new Date(EPOCH + 9000).toISOString() : null })]] }));
    await page.click('start');
    await page.run(130000, () => /服務啟動(失敗|未完成)/.test(page.notice()));
    assert.equal(page.notice(), text, String(code));
  }
});

test('the reason table covers the codes the task names and every code the bridge lists', () => {
  const table = SOURCE.slice(SOURCE.indexOf('const reasons = {'), SOURCE.indexOf('};', SOURCE.indexOf('const reasons = {')));
  for (const code of ['DAEMON_IDENTITY_UNSAFE', 'DAEMON_UNREACHABLE', 'RESTART_REQUIRED', 'NODE_VERSION_UNSUPPORTED', 'PROVIDER_AUTH_REQUIRED',
    'CONFIG_CORRUPT', 'PORT_UNAVAILABLE', 'RUNTIME_FAILED']) assert.ok(table.includes(`${code}:`), code);
  for (const line of table.split('\n').slice(1)) assert.doesNotMatch(line, /請查看外掛紀錄/, 'a listed reason says what is wrong');
});
