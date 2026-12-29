'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const { createPortal, PORTAL } = require('./pairing-portal.cjs');
const { qrSvg } = require('./qr.cjs');

const ORIGIN = 'https://ha.example.test';
const PREFIX = '/api/hassio_ingress/test-token';

function pairingService({ beforeCall, clock = Date.now } = {}) {
  const live = new Map();
  const calls = [];
  let intercept = beforeCall;
  let next = 0;
  async function call(method, route, body) {
    calls.push({ method, route, body });
    if (intercept) {
      const overridden = await intercept({ method, route, body, calls, live });
      if (overridden) return overridden;
    }
    if (method === 'GET') return { status: 200, body: { pairings: [...live.values()] } };
    if (method === 'DELETE') {
      const id = decodeURIComponent(route.split('/').at(-1));
      return live.delete(id) ? { status: 200, body: {} } : { status: 404, body: {} };
    }
    const id = `pair-${++next}`;
    const entry = { id, code: `code-${next}`, expiresAt: clock() + 600_000 };
    if (body.label === 'HA phone') entry.inviteUrl = `openmausbot://pair?code=${entry.code}`;
    live.set(id, entry);
    return { status: 200, body: entry };
  }
  function setBeforeCall(fn) { intercept = fn; }
    return { call, calls, live, setBeforeCall };
}

// Build an HTTP harness where ingress context is chosen per server, while the
// production handler still receives genuine Node IncomingMessage/ServerResponse.
async function portalHarness(options = {}, { prefix = PREFIX } = {}) {
  const service = options.service || pairingService();
  const verified = [];
  const handler = createPortal({
    origin: ORIGIN,
    publicUrl: 'https://phone.example.test',
    adminEmailConfigured: true,
    seedStatus: 'ready', emailReady: true,
    verify: async token => { verified.push(token); return options.verify ? options.verify(token) : { id: token }; },
    call: service.call,
    renderQr: value => `<svg data-value="${value}"></svg>`,
    now: options.now || (() => Date.now()),
  });
  const server = http.createServer((req, res) => handler(req, res, prefix));
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  return {
    service, verified, server,
    async close() { await new Promise(resolve => server.close(resolve)); },
    request({ method = 'GET', route = '/api/status', headers = {}, body } = {}) {
      return new Promise((resolve, reject) => {
        const req = http.request({ host: '127.0.0.1', port: server.address().port,
          path: PORTAL + route, method, headers }, res => {
          const chunks = [];
          res.on('data', chunk => chunks.push(chunk));
          res.on('end', () => {
            const text = Buffer.concat(chunks).toString();
            resolve({ status: res.statusCode, headers: res.headers, body: text ? JSON.parse(text) : null });
          });
        });
        req.on('error', reject);
        req.end(body === undefined ? undefined : (typeof body === 'string' ? body : JSON.stringify(body)));
      });
    },
  };
}

function authHeaders(token = 'alice') {
  return { 'x-woow-action': 'pairing', 'x-woow-ha-authorization': `Bearer ${token}` };
}

async function withHarness(options, action) {
  const harness = await portalHarness(options);
  try { await action(harness); } finally { await harness.close(); }
}

test('public listener rejects the request even when ingress and HA headers are spoofed', async () => {
  const harness = await portalHarness({}, { prefix: null });
  try {
    const response = await harness.request({ route: '/api/status', headers: {
      ...authHeaders('spoofed'), host: 'ha.example.test', origin: ORIGIN,
      'x-ingress-path': PREFIX, 'x-forwarded-for': '172.30.32.2',
      'x-hass-user': 'admin', 'x-remote-user-id': 'owner',
    } });
    assert.equal(response.status, 404);
    assert.equal(harness.verified.length, 0);
    assert.equal(harness.service.calls.length, 0);
  } finally { await harness.close(); }
});

test('rejects missing auth, cross-origin requests, and unsupported methods before owner API calls', async () => {
  await withHarness({}, async h => {
    const missing = await h.request({ route: '/api/status', headers: { 'x-woow-action': 'pairing' } });
    assert.equal(missing.status, 401);
    assert.equal((await h.request({ route: '/api/status', headers: {
      ...authHeaders(), origin: 'https://evil.example',
    } })).status, 403);
    assert.equal((await h.request({ method: 'PATCH', route: '/api/pairing', headers: {
      ...authHeaders(), origin: ORIGIN,
    } })).status, 404);
    assert.equal(h.service.calls.length, 0);
  });
});

test('rejects invalid JSON body and invalid pairing kind', async () => {
  await withHarness({}, async h => {
    const base = { ...authHeaders(), origin: ORIGIN, 'content-type': 'application/json' };
    assert.equal((await h.request({ method: 'POST', route: '/api/pairing', headers: base, body: '{' })).status, 400);
    assert.equal((await h.request({ method: 'POST', route: '/api/pairing', headers: base, body: { kind: 'owner' } })).status, 400);
    assert.equal(h.service.calls.length, 0);
  });
});

test('no HA administrator proof means no owner pairing API call', async () => {
  const service = pairingService();
  await withHarness({ service, verify: async () => null }, async h => {
    const response = await h.request({ route: '/api/pairing?kind=browser', headers: authHeaders() });
    assert.equal(response.status, 403);
    assert.equal(service.calls.length, 0);
  });
});

test('phone QR uses the public code link while preserving the legacy Open App invite', async () => {
  await withHarness({}, async h => {
    const browser = await h.request({ method: 'POST', route: '/api/pairing', headers: {
      ...authHeaders('alice'), origin: ORIGIN, 'content-type': 'application/json',
    }, body: { kind: 'browser' } });
    const phone = await h.request({ method: 'POST', route: '/api/pairing', headers: {
      ...authHeaders('alice'), origin: ORIGIN, 'content-type': 'application/json',
    }, body: { kind: 'phone' } });
    assert.equal(browser.status, 200);
    assert.equal(browser.body.pairing.kind, 'browser');
    assert.equal(browser.body.pairing.url, `${ORIGIN}${PREFIX}/pair#code=code-1`);
    assert.equal(browser.body.pairing.inviteUrl, null);
    assert.equal(browser.body.pairing.qrSvg, null);
    assert.equal(phone.status, 200);
    assert.equal(phone.body.pairing.kind, 'phone');
    assert.equal(phone.body.pairing.code, 'code-2');
    assert.equal(phone.body.pairing.url, `${ORIGIN}${PREFIX}/pair#code=code-2`);
    assert.equal(phone.body.pairing.externalUrl, 'https://phone.example.test/pair#code=code-2');
    assert.equal(phone.body.pairing.inviteUrl, 'openmausbot://pair?code=code-2');
    assert.equal(phone.body.pairing.qrSvg, '<svg data-value="https://phone.example.test/pair#code=code-2"></svg>');
    assert(!phone.body.pairing.qrSvg.includes('hassio_ingress'));
    assert(!phone.body.pairing.qrSvg.includes('openmausbot:'));
    const pendingPhone = await h.request({ route: '/api/pairing?kind=phone', headers: authHeaders() });
    assert.deepEqual(pendingPhone.body.pairing, phone.body.pairing); // Same one-time code; no new mint.
    assert.deepEqual(h.service.calls.filter(c => c.method === 'POST').map(c => c.body), [
      { label: 'HA browser', ttlMs: 600_000, scopes: ['admin', 'client'] },
      { label: 'HA phone', ttlMs: 600_000, scopes: ['admin', 'client'] },
    ]);
  });
});

test('pending pairings are scoped by HA user and kind', async () => {
  await withHarness({}, async h => {
    const issue = async (user, kind) => h.request({ method: 'POST', route: '/api/pairing', headers: {
      ...authHeaders(user), origin: ORIGIN, 'content-type': 'application/json',
    }, body: { kind } });
    const aBrowser = await issue('alice', 'browser');
    const aPhone = await issue('alice', 'phone');
    const bBrowser = await issue('bob', 'browser');
    assert.equal(aBrowser.body.pairing.id, 'pair-1');
    assert.equal(aPhone.body.pairing.id, 'pair-2');
    assert.equal(bBrowser.body.pairing.id, 'pair-3');
    assert.equal(h.service.live.size, 3);
  });
});

test('regeneration deletes only the old pending code before minting its replacement', async () => {
  await withHarness({}, async h => {
    const issue = (user, kind) => h.request({ method: 'POST', route: '/api/pairing', headers: {
      ...authHeaders(user), origin: ORIGIN, 'content-type': 'application/json',
    }, body: { kind } });
    await issue('alice', 'browser');
    await issue('alice', 'phone');
    await issue('bob', 'browser');
    h.service.calls.length = 0;
    const response = await issue('alice', 'browser');
    assert.equal(response.status, 200);
    assert.deepEqual(h.service.calls.map(({ method, route }) => [method, route]), [
      ['DELETE', '/api/auth/pairing/pair-1'],
      ['POST', '/api/auth/pairing'],
    ]);
    assert.equal(h.service.live.has('pair-1'), false);
    assert.equal(h.service.live.has('pair-2'), true); // Alice's phone code remains pending.
    assert.equal(h.service.live.has('pair-3'), true); // Bob's browser code remains pending.
    assert.equal(h.service.live.has('pair-4'), true);
  });
});

test('cancel accepts an already-used 404 and never revokes a session', async () => {
  const service = pairingService({ beforeCall: ({ method, route, live }) => {
    if (method === 'DELETE') { live.delete(decodeURIComponent(route.split('/').at(-1))); return { status: 404, body: {} }; }
  } });
  await withHarness({ service }, async h => {
    await h.request({ method: 'POST', route: '/api/pairing', headers: {
      ...authHeaders(), origin: ORIGIN, 'content-type': 'application/json',
    }, body: { kind: 'browser' } });
    const response = await h.request({ method: 'DELETE', route: '/api/pairing?kind=browser', headers: {
      ...authHeaders(), origin: ORIGIN,
    } });
    assert.equal(response.status, 200);
    assert.equal(response.body.state, 'none');
    assert.deepEqual(service.calls.filter(c => c.method === 'DELETE').map(c => c.route), ['/api/auth/pairing/pair-1']);
    assert.equal(service.calls.some(c => /session|logout|revoke/i.test(c.route)), false);
  });
});

test('concurrent mint requests for one user serialize and leave one outstanding code', async () => {
  const service = pairingService();
  await withHarness({ service }, async h => {
    const mint = () => h.request({ method: 'POST', route: '/api/pairing', headers: {
      ...authHeaders(), origin: ORIGIN, 'content-type': 'application/json',
    }, body: { kind: 'browser' } });
    const responses = await Promise.all([mint(), mint()]);
    assert.deepEqual(responses.map(r => r.status), [200, 200]);
    assert.equal(service.live.size, 1);
    const getCalls = service.calls.filter(c => c.method === 'GET');
    const deletes = service.calls.filter(c => c.method === 'DELETE');
    const mints = service.calls.filter(c => c.method === 'POST');
    assert.equal(mints.length, 2);
    assert.equal(deletes.length, 1);
  });
});

test('phone mint is blocked without publicUrl', async () => {
  const service = pairingService();
  const original = require('./pairing-portal.cjs').createPortal;
  assert.equal(typeof original, 'function');
  const handler = original({ origin: ORIGIN, publicUrl: '', adminEmailConfigured: false,
    seedStatus: 'ready', emailReady: false, verify: async () => ({ id: 'alice' }), call: service.call });
  const server = http.createServer((req, res) => handler(req, res, PREFIX));
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  try {
    const req = http.request({ host: '127.0.0.1', port: server.address().port, method: 'POST', path: `${PORTAL}/api/pairing`,
      headers: { ...authHeaders(), origin: ORIGIN, 'content-type': 'application/json' } });
    const response = await new Promise((resolve, reject) => {
      req.on('response', res => { const chunks = []; res.on('data', c => chunks.push(c)); res.on('end', () => resolve({ status: res.statusCode, body: JSON.parse(Buffer.concat(chunks)) })); });
      req.on('error', reject); req.end(JSON.stringify({ kind: 'phone' }));
    });
    assert.equal(response.status, 409);
    assert.equal(service.calls.length, 0);
  } finally { await new Promise(resolve => server.close(resolve)); }
});

test('a failed cancellation preserves the old pending code and prevents a new mint', async () => {
  const service = pairingService({ beforeCall: ({ method }) => method === 'DELETE' ? { status: 500, body: {} } : null });
  await withHarness({ service }, async h => {
    const mint = () => h.request({ method: 'POST', route: '/api/pairing', headers: {
      ...authHeaders(), origin: ORIGIN, 'content-type': 'application/json',
    }, body: { kind: 'browser' } });
    // First mint uses a healthy DELETE path because no old entry exists.
    service.setBeforeCall(null);
    assert.equal((await mint()).status, 200);
    service.setBeforeCall(({ method }) => method === 'DELETE' ? { status: 500, body: {} } : null);
    service.calls.length = 0;
    assert.equal((await mint()).status, 502);
    assert.equal(service.calls.some(c => c.method === 'POST'), false);
    assert.equal(service.live.has('pair-1'), true);
  });
});

test('owner service failures become bounded gateway errors', async () => {
  const service = pairingService();
  await withHarness({ service }, async h => {
    const headers = { ...authHeaders(), origin: ORIGIN, 'content-type': 'application/json' };
    assert.equal((await h.request({ method: 'POST', route: '/api/pairing', headers, body: { kind: 'browser' } })).status, 200);
    service.setBeforeCall(({ method }) => method === 'GET' ? { status: 503, body: { error: 'mock unavailable' } } : null);
    const status = await h.request({ route: '/api/pairing?kind=browser', headers: authHeaders() });
    assert.equal(status.status, 502);
    service.setBeforeCall(({ method }) => method === 'POST' ? { status: 503, body: { error: 'mock unavailable' } } : null);
    const mint = await h.request({ method: 'POST', route: '/api/pairing', headers, body: { kind: 'browser' } });
    assert.equal(mint.status, 502);
    assert.equal(service.live.size, 0);
  });
});

test('phone invite URL validation failure cleans up the untrusted minted code', async () => {
  const service = pairingService({ beforeCall: ({ method, route, body, live }) => {
    if (method === 'POST') {
      const entry = { id: 'unsafe', code: 'code', expiresAt: Date.now() + 60_000, inviteUrl: 'https://evil.test/' };
      live.set(entry.id, entry); return { status: 200, body: entry };
    }
    if (method === 'DELETE') { live.delete(decodeURIComponent(route.split('/').at(-1))); return { status: 200, body: {} }; }
  } });
  await withHarness({ service }, async h => {
    const response = await h.request({ method: 'POST', route: '/api/pairing', headers: {
      ...authHeaders(), origin: ORIGIN, 'content-type': 'application/json',
    }, body: { kind: 'phone' } });
    assert.equal(response.status, 502);
    assert.deepEqual(service.calls.filter(c => ['POST', 'DELETE'].includes(c.method)).map(c => c.method), ['POST', 'DELETE']);
    assert.equal(service.live.size, 0);
  });
});

test('expired or already-used pending codes disappear from status', async () => {
  let now = Date.now();
  const service = pairingService({ clock: () => now, beforeCall: ({ method, live }) => {
    if (method === 'GET') return { status: 200, body: { pairings: [...live.values()].filter(p => p.expiresAt > now) } };
  } });
  await withHarness({ service, now: () => now }, async h => {
    const mint = await h.request({ method: 'POST', route: '/api/pairing', headers: {
      ...authHeaders(), origin: ORIGIN, 'content-type': 'application/json',
    }, body: { kind: 'browser' } });
    assert.equal(mint.status, 200);
    now += 600_001;
    const status = await h.request({ route: '/api/pairing?kind=browser', headers: authHeaders() });
    assert.equal(status.status, 200);
    assert.equal(status.body.pairing, null);
    assert.equal(status.body.state, 'used_or_expired');
  });
});

test('a code consumed in the owner service disappears from portal status', async () => {
  const service = pairingService();
  await withHarness({ service }, async h => {
    const headers = { ...authHeaders(), origin: ORIGIN, 'content-type': 'application/json' };
    const mint = await h.request({ method: 'POST', route: '/api/pairing', headers, body: { kind: 'browser' } });
    service.live.delete(mint.body.pairing.id); // Simulate redemption in the owner service.
    const status = await h.request({ route: '/api/pairing?kind=browser', headers: authHeaders() });
    assert.equal(status.status, 200);
    assert.equal(status.body.pairing, null);
    assert.equal(status.body.state, 'used_or_expired');
  });
});

test('QR SVG treats URL-like and markup input as encoded data, never SVG markup', () => {
  const svg = qrSvg('openmausbot://pair?next=https://evil.test/<svg onload=alert(1)>');
  assert.match(svg, /^<svg xmlns="http:\/\/www\.w3\.org\/2000\/svg"/);
  assert.match(svg, /<path /);
  assert.doesNotMatch(svg, /<script|<image|onload=|evil\.test|xlink:href/i);
  assert.throws(() => qrSvg('x'.repeat(2049)), /invalid QR value/);
});

// 0.1.9: ingress_origin and first_admin_email are optional.
async function automaticHarness({ verify, notices = [] } = {}) {
  const service = pairingService();
  const handler = createPortal({
    origin: null, publicUrl: '', adminEmailConfigured: false, seedStatus: 'empty-email', emailReady: false, notices,
    verify: verify || (async token => ({ id: token })), call: service.call,
  });
  const server = http.createServer((req, res) => handler(req, res, PREFIX));
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const here = `http://127.0.0.1:${server.address().port}`;
  const request = ({ method = 'GET', route = '/api/status', headers = {}, body } = {}) => new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', port: server.address().port, path: PORTAL + route, method, headers }, res => {
      const chunks = [];
      res.on('data', chunk => chunks.push(chunk));
      res.on('end', () => {
        const text = Buffer.concat(chunks).toString();
        let parsed = text;
        try { parsed = text ? JSON.parse(text) : null; } catch { /* asset */ }
        resolve({ status: res.statusCode, headers: res.headers, body: parsed });
      });
    });
    req.on('error', reject);
    req.end(body === undefined ? undefined : JSON.stringify(body));
  });
  return { service, here, request, close: () => new Promise(resolve => server.close(resolve)) };
}

test('without ingress_origin or first_admin_email the first HA administrator who pairs gets an administrator pairing', async () => {
  const notice = { key: 'android_push', feature: 'Android 遠端推播', reason: '缺少中繼網址', log: 'Android push needs its HTTPS relay URL' };
  const h = await automaticHarness({ notices: [notice] });
  try {
    const status = await h.request({ headers: authHeaders() });
    assert.equal(status.status, 200);
    assert.equal(status.body.haOrigin, 'automatic');
    assert.equal(status.body.adminEmailConfigured, false);
    assert.deepEqual(status.body.notices, [{ feature: 'Android 遠端推播', reason: '缺少中繼網址' }]);
    const minted = await h.request({ method: 'POST', route: '/api/pairing', headers: {
      ...authHeaders('first-ha-admin'), origin: h.here, 'content-type': 'application/json' }, body: { kind: 'browser' } });
    assert.equal(minted.status, 200);
    // The link is relative to the Ingress page, so it keeps the browser's own HA address.
    assert.equal(minted.body.pairing.url, `${PREFIX}/pair#code=code-1`);
    assert.deepEqual(h.service.calls.at(-1), { method: 'POST', route: '/api/auth/pairing',
      body: { label: 'HA browser', ttlMs: 600_000, scopes: ['admin', 'client'] } });
    const phone = await h.request({ method: 'POST', route: '/api/pairing', headers: {
      ...authHeaders('first-ha-admin'), origin: h.here, 'content-type': 'application/json' }, body: { kind: 'phone' } });
    assert.equal(phone.status, 409);
    assert.match(phone.body.error, /public_url/);
  } finally { await h.close(); }
});

test('automatic HA origin keeps the same-origin rule: another Origin, or none on a change, is refused', async () => {
  const h = await automaticHarness();
  try {
    const json = { ...authHeaders(), 'content-type': 'application/json' };
    assert.equal((await h.request({ method: 'POST', route: '/api/pairing', headers: { ...json, origin: 'https://evil.example' }, body: { kind: 'browser' } })).status, 403);
    assert.equal((await h.request({ method: 'POST', route: '/api/pairing', headers: json, body: { kind: 'browser' } })).status, 403);
    assert.equal((await h.request({ headers: { ...authHeaders(), origin: 'http://127.0.0.1:1' } })).status, 403);
    assert.equal(h.service.calls.length, 0);
    const page = await h.request({ route: '/' });
    assert.equal(page.status, 200);
    assert.match(page.headers['content-security-policy'], /frame-ancestors 'self'$/);
  } finally { await h.close(); }
});

test('automatic HA origin: an unreachable internal Core says which option fixes it', async () => {
  const { AccessError } = require('./ha-admin.cjs');
  const h = await automaticHarness({ verify: async () => { throw new AccessError(503, '暫時無法向 Home Assistant 確認身分，請稍後重試。'); } });
  try {
    const response = await h.request({ headers: authHeaders() });
    assert.equal(response.status, 503);
    assert.match(response.body.error, /Home Assistant 網址/);
  } finally { await h.close(); }
});

test('automatic HA origin: Core is asked at its internal addresses in order; only unreachable moves on', async () => {
  const { verifyAtInternalCore } = require('./pairing-portal.cjs');
  const { AccessError } = require('./ha-admin.cjs');
  const { INTERNAL_CORES } = require('./ingress-path.cjs');
  assert.deepEqual([...INTERNAL_CORES], ['http://homeassistant:8123', 'http://homeassistant']);
  const asked = [];
  const redirecting = async (core, token) => {
    asked.push(core);
    if (core.endsWith(':8123')) throw new AccessError(503, 'unreachable');
    return { id: token };
  };
  assert.deepEqual(await verifyAtInternalCore('t1', redirecting), { id: 't1' });
  assert.deepEqual(asked, ['http://homeassistant:8123', 'http://homeassistant']);
  asked.length = 0;
  await verifyAtInternalCore('t2', redirecting);
  assert.deepEqual(asked, ['http://homeassistant'], 'the address that answered is asked first next time');
  asked.length = 0;
  const notAdmin = async core => { asked.push(core); throw new AccessError(403, 'not admin'); };
  await assert.rejects(verifyAtInternalCore('t3', notAdmin), error => error.status === 403);
  assert.equal(asked.length, 1, 'an answer from Core is final');
  await assert.rejects(verifyAtInternalCore('t4', async () => { throw new AccessError(503, 'down'); }), error => error.status === 503);
});
