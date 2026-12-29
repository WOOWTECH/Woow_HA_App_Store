'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const html = readFileSync(path.join(__dirname, 'pairing-ui/index.html'), 'utf8');
const script = readFileSync(path.join(__dirname, 'pairing-ui/app.js'), 'utf8');
const PUBLIC_URL = 'https://phone.example.test';
const CODE = 'ABCDEFGHJKLM';
// Deliberately different from public_url: an invite must not choose the manual address.
const INVITE = 'openmausbot://pair?address=https%3A%2F%2Funtrusted.example.test&token=fixture-only';

// Execute the shipped UI with synthetic DOM/auth/HTTP/clock/clipboard boundaries.
// No browser, physical phone, HA, or external network is used by these tests.
async function uiHarness({ publicUrl = PUBLIC_URL, phoneCode = 'ABCD-EFGH-JKLM', active = false, clipboard, notices, adminEmailConfigured = true } = {}) {
  const elements = new Map();
  const windowEvents = new Map();
  const documentEvents = new Map();
  const timeouts = new Map();
  const intervals = new Map();
  const requests = [];
  const copied = [];
  let now = Date.parse('2026-11-22T00:00:00Z');
  let nextTimer = 0;
  let responseStatus = 200;
  let phone = active ? phonePairing() : null;
  let phoneState = active ? 'active' : 'none';

  function phonePairing() {
    return { id: 'synthetic-phone', kind: 'phone', code: phoneCode,
      expiresAt: now + 600_000, inviteUrl: INVITE, qrSvg: '<svg xmlns="http://www.w3.org/2000/svg"/>',
      externalUrl: 'https://another.example.test/pair#code=untrusted', url: 'https://ha.example.test/pair' };
  }

  class Element {
    constructor(attributes) {
      this.attributes = new Map([...attributes.matchAll(/([\w:-]+)(?:="([^"]*)")?/g)]
        .map((match) => [match[1], match[2] ?? '']));
      this.id = this.attributes.get('id');
      this.dataset = Object.fromEntries([...this.attributes].filter(([key]) => key.startsWith('data-'))
        .map(([key, value]) => [key.slice(5), value]));
      this.disabled = this.attributes.has('disabled');
      this.hidden = this.attributes.has('hidden');
      this.readOnly = this.attributes.has('readonly');
      this.value = '';
      this.textContent = '';
      this.selected = false;
      this.focused = false;
      this.classList = { toggle() {} };
      this.listeners = new Map();
    }
    setAttribute(key, value) { this.attributes.set(key, String(value)); }
    getAttribute(key) { return this.attributes.get(key) ?? null; }
    removeAttribute(key) { this.attributes.delete(key); }
    set href(value) { this.setAttribute('href', value); }
    get href() { return this.getAttribute('href'); }
    set src(value) { this.setAttribute('src', value); }
    focus() { this.focused = true; }
    select() { this.selected = true; }
    addEventListener(name, listener) { this.listeners.set(name, listener); }
  }

  for (const match of html.matchAll(/<[\w-]+\b([^>]*\bid="[^"]+"[^>]*)>/g)) {
    const element = new Element(match[1]);
    assert.equal(elements.has(element.id), false, 'HTML ids must be unique');
    elements.set(element.id, element);
  }
  const element = (id) => { assert.ok(elements.has(id), `missing UI element: ${id}`); return elements.get(id); };
  const document = {
    hidden: false,
    getElementById: element,
    querySelectorAll(selector) {
      const attributes = selector.split(',').map((part) => part.trim().slice(1, -1));
      return [...elements.values()].filter((item) => attributes.some((key) => item.attributes.has(key)));
    },
    addEventListener(name, listener) { documentEvents.set(name, listener); },
  };
  const auth = { expired: false, data: { access_token: 'synthetic-ha-auth' } };
  const window = {
    location: new URL('https://ha.example.test/api/hassio_ingress/synthetic/_woowtechbot/'),
    parent: { location: new URL('https://ha.example.test/'), document: {
      querySelector: () => ({ hass: { auth } }),
    } },
    addEventListener(name, listener) { windowEvents.set(name, listener); },
  };
  class Clock extends Date {
    constructor(...args) { super(...(args.length ? args : [now])); }
    static now() { return now; }
  }
  const context = vm.createContext({
    window, document, URL, Date: Clock, AbortController,
    navigator: { clipboard: { writeText: async (value) => {
      if (clipboard) await clipboard(value);
      copied.push(value);
    } } },
    setTimeout(callback, delay) { const id = ++nextTimer; timeouts.set(id, { callback, at: now + delay }); return id; },
    clearTimeout(id) { timeouts.delete(id); },
    setInterval(callback) { const id = ++nextTimer; intervals.set(id, callback); return id; },
    async fetch(input, options) {
      const url = new URL(input);
      const body = options.body ? JSON.parse(options.body) : null;
      requests.push({ path: url.pathname, kind: body?.kind ?? url.searchParams.get('kind'), method: options.method });
      let result;
      if (url.pathname.endsWith('/api/status')) {
        result = { adminEmailConfigured, emailReady: true, publicUrl, ...(notices === undefined ? {} : { notices }) };
      } else {
        assert.ok(url.pathname.endsWith('/api/pairing'), 'only portal endpoints are allowed');
        const kind = body?.kind ?? url.searchParams.get('kind');
        if (kind === 'phone' && options.method === 'POST') {
          phone = phonePairing(); phoneState = 'active';
        } else if (kind === 'phone' && options.method === 'DELETE') {
          phone = null; phoneState = 'none';
        }
        result = kind === 'phone' ? { state: phoneState, pairing: phone } : { state: 'none', pairing: null };
      }
      return { ok: responseStatus === 200, status: responseStatus, json: async () => result };
    },
  });
  vm.runInContext(script, context, { filename: 'pairing-ui/app.js' });
  const flush = () => new Promise((resolve) => setImmediate(resolve));
  await flush();
  return {
    element, requests, copied, auth,
    async click(id) { const target = element(id); if (!target.disabled) await target.listeners.get('click')?.({ preventDefault() {} }); await flush(); },
    async advance(ms) {
      now += ms;
      for (const callback of intervals.values()) callback();
      for (const [id, task] of [...timeouts]) {
        if (task.at > now || !timeouts.has(id)) continue;
        timeouts.delete(id);
        await task.callback();
      }
      await flush();
    },
    expireWithoutTimer() { now += 600_001; },
    consume() { phone = null; phoneState = 'used_or_expired'; },
    setPhoneCode(code) { phone.code = code; },
    rejectAuth(status) { responseStatus = status; },
    async pagehide() { windowEvents.get('pagehide')(); await flush(); },
    async visibilityChange() { documentEvents.get('visibilitychange')(); await flush(); },
    flush,
  };
}

function assertCleared(h) {
  assert.equal(h.element('phone-address').value, '');
  assert.equal(h.element('phone-code').value, '');
  assert.equal(h.element('copy-phone-address').disabled, true);
  assert.equal(h.element('copy-phone-code').disabled, true);
  assert.equal(h.element('phone-secret').hidden, true);
  assert.equal(h.element('phone-open').getAttribute('href'), null);
  assert.equal(h.element('phone-qr').getAttribute('src'), null);
}

test('phone manual fields use the configured public origin and the same one-time code; QR/deep link remain', async () => {
  const h = await uiHarness();
  assertCleared(h);
  await h.click('phone-generate');
  assert.equal(h.element('phone-address').readOnly, true);
  assert.equal(h.element('phone-code').readOnly, true);
  assert.equal(h.element('phone-address').value, PUBLIC_URL);
  assert.equal(h.element('phone-code').value, CODE);
  assert.equal(h.element('phone-code').value.length, 12);
  assert.equal(h.element('phone-open').href, INVITE);
  assert.ok(decodeURIComponent(h.element('phone-qr').getAttribute('src')).includes('<svg'));
  await h.click('copy-phone-address');
  await h.click('copy-phone-code');
  assert.deepEqual(h.copied, [PUBLIC_URL, CODE]);
  assert.deepEqual(h.requests.filter((request) => request.method === 'POST').map((request) => request.kind), ['phone']);
  assert.equal(h.element('browser-code').value, '');
  assert.ok(!h.element('feedback').textContent.includes(CODE));
});

for (const [label, phoneCode, expected] of [
  ['lowercase', 'abcdefghjklm', CODE],
  ['lowercase with grouping and whitespace', ' abcd-efgh jklm\t', CODE],
  ['lowest alphabet symbol', '2222-2222-2222', '222222222222'],
  ['highest alphabet symbol', 'zzzz zzzz zzzz', 'ZZZZZZZZZZZZ'],
]) {
  test(`valid 12-character phone code is normalized before display and copy: ${label}`, async () => {
    const h = await uiHarness({ active: true, phoneCode });
    assert.equal(h.element('phone-code').value, expected);
    await h.click('copy-phone-code');
    assert.deepEqual(h.copied, [expected]);
  });
}

for (const [label, phoneCode] of [
  ['11 symbols', CODE.slice(0, -1)],
  ['13 symbols', CODE + '2'],
  ['digit 0', '0' + CODE.slice(1)],
  ['digit 1', '1' + CODE.slice(1)],
  ['letter I', 'I' + CODE.slice(1)],
  ['letter O', 'O' + CODE.slice(1)],
  ['punctuation', '_' + CODE.slice(1)],
  ['empty after removing separators', ' - \t '],
  ['non-string', null],
]) {
  test(`invalid phone code is rejected and never displayed or copied: ${label}`, async () => {
    const h = await uiHarness({ active: true, phoneCode });
    assertCleared(h);
    assert.equal(h.element('phone-generate').disabled, true);
    await h.click('copy-phone-code');
    assert.deepEqual(h.copied, []);
  });
}

test('a malformed code returned by polling clears previously displayed valid phone data', async () => {
  const h = await uiHarness({ active: true });
  assert.equal(h.element('phone-code').value, CODE);
  h.setPhoneCode('bad-code');
  await h.advance(4000);
  assertCleared(h);
  assert.equal(h.element('phone-generate').disabled, true);
  assert.ok(!h.element('connection-message').textContent.includes('bad-code'));
  await h.click('copy-phone-code');
  assert.deepEqual(h.copied, []);
});

test('phone code, address, copy controls and invite clear at expiry', async () => {
  const h = await uiHarness({ active: true });
  await h.advance(600_001);
  assertCleared(h);
  await h.click('copy-phone-code');
  assert.deepEqual(h.copied, []);
});

test('copy checks the expiry itself even before the countdown callback runs', async () => {
  const h = await uiHarness({ active: true });
  h.expireWithoutTimer();
  await h.click('copy-phone-address');
  assertCleared(h);
  assert.deepEqual(h.copied, []);
});

test('cancelling clears the phone fields and calls only the pending-phone endpoint', async () => {
  const h = await uiHarness({ active: true });
  await h.click('phone-cancel');
  assertCleared(h);
  assert.deepEqual(h.requests.filter((request) => request.method !== 'GET').map(({ kind, method }) => ({ kind, method })),
    [{ kind: 'phone', method: 'DELETE' }]);
});

test('consumed pairing clears the phone fields on the next existing status poll', async () => {
  const h = await uiHarness({ active: true });
  h.consume();
  await h.advance(4000);
  assertCleared(h);
});

for (const status of [401, 403]) {
  test(`HA ${status} clears phone fields and disables generation`, async () => {
    const h = await uiHarness({ active: true });
    h.rejectAuth(status);
    await h.advance(4000);
    assertCleared(h);
    assert.equal(h.element('phone-generate').disabled, true);
  });
}

test('losing the parent HA auth clears phone fields before any further HTTP request', async () => {
  const h = await uiHarness({ active: true });
  delete h.auth.data.access_token;
  const requestCount = h.requests.length;
  await h.advance(4000);
  assertCleared(h);
  assert.equal(h.requests.length, requestCount);
});

test('pagehide clears the manual fields with the existing pairing state', async () => {
  const h = await uiHarness({ active: true });
  await h.pagehide();
  assertCleared(h);
});

test('clipboard denial selects the corresponding readonly field for manual copy', async () => {
  const h = await uiHarness({ active: true, clipboard: async () => { throw new Error('synthetic denial'); } });
  for (const field of ['address', 'code']) {
    await h.click(`copy-phone-${field}`);
    assert.equal(h.element(`phone-${field}`).focused, true);
    assert.equal(h.element(`phone-${field}`).selected, true);
  }
  assert.deepEqual(h.copied, []);
  assert.ok(!h.element('feedback').textContent.includes(CODE));
});

test('a delayed clipboard rejection cannot select or re-expose a cancelled pairing', async () => {
  let rejectCopy;
  const h = await uiHarness({ active: true, clipboard: () => new Promise((resolve, reject) => { rejectCopy = reject; }) });
  const copying = h.click('copy-phone-code');
  await h.flush();
  await h.click('phone-cancel');
  rejectCopy(new Error('synthetic denial'));
  await copying;
  assertCleared(h);
  assert.equal(h.element('phone-code').selected, false);
  assert.match(h.element('feedback').textContent, /已取消/);
});

for (const publicUrl of ['javascript:alert(1)', 'https://user:password@phone.example.test']) {
  test(`existing HTTP URL validation rejects unsafe manual address (${new URL(publicUrl).protocol})`, async () => {
    const h = await uiHarness({ publicUrl, active: true });
    assertCleared(h);
    assert.equal(h.element('phone-generate').disabled, true);
  });
}

for (const [label, publicUrl] of [
  ['relative path', '/api/hassio_ingress/synthetic/'],
  ['bare hostname', 'phone.example.test'],
  ['protocol-relative URL', '//phone.example.test'],
  ['non-root path', PUBLIC_URL + '/pair'],
  ['query', PUBLIC_URL + '/?pair=fixture'],
  ['fragment', PUBLIC_URL + '/#fixture'],
]) {
  test(`manual server address must be a complete HTTP(S) origin: ${label}`, async () => {
    const h = await uiHarness({ publicUrl, active: true });
    assertCleared(h);
    assert.equal(h.element('phone-generate').disabled, true);
    assert.equal(h.requests.some((request) => request.path.endsWith('/api/pairing')), false);
  });
}

test('a complete HTTP origin with a port remains supported', async () => {
  const h = await uiHarness({ publicUrl: 'http://phone.example.test:18799/', active: true });
  assert.equal(h.element('phone-address').value, 'http://phone.example.test:18799');
  await h.click('copy-phone-address');
  assert.deepEqual(h.copied, ['http://phone.example.test:18799']);
});

test('without a public URL, the phone controls remain disabled and reveal no manual data', async () => {
  const h = await uiHarness({ publicUrl: '' });
  assertCleared(h);
  await h.click('phone-generate');
  assert.equal(h.element('phone-generate').disabled, true);
  assert.equal(h.requests.some((request) => request.method === 'POST'), false);
});

test('options that are on but incomplete are listed as "XX 未啟用：…"; none means the card stays hidden', async () => {
  const quiet = await uiHarness();
  assert.equal(quiet.element('notices-card').hidden, true);
  assert.equal(quiet.element('notices-list').textContent, '');
  const h = await uiHarness({ publicUrl: '', adminEmailConfigured: false, notices: [
    { feature: 'Android 遠端推播', reason: '缺少中繼網址' },
    { feature: '模型輸出上限閘道', reason: '缺少模型服務網址' },
    { feature: 42, reason: 'ignored' },
  ] });
  assert.equal(h.element('notices-card').hidden, false);
  assert.equal(h.element('notices-list').textContent, 'Android 遠端推播 未啟用：缺少中繼網址\n模型輸出上限閘道 未啟用：缺少模型服務網址');
  assert.match(h.element('admin-status').textContent, /HA 管理員就是管理員/);
  // Without public_url only the phone asks for it.
  assert.match(h.element('phone-summary').textContent, /public_url/);
});
