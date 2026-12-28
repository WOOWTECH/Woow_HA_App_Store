'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const { parseManagedMcp, syncManagedMcp, startManagedMcpSync, isNotReady, RETRY_DELAYS_MS } = require('./managed-mcp.cjs');

const definitions = enabled => [
  { name: 'ha_apporo_odoo_ro', url: 'http://127.0.0.1:8093/mcp', enabled },
  { name: 'ha_woow_prod_odoo_ro', url: 'http://127.0.0.1:8094/mcp', enabled: false },
];

test('managed MCP configuration only accepts the two fixed loopback services', () => {
  assert.deepEqual(parseManagedMcp(JSON.stringify(definitions(true))), definitions(true));
  for (const value of [
    'not-json', '[]',
    JSON.stringify([definitions(true)[0], definitions(true)[0]]),
    JSON.stringify([{ ...definitions(true)[0], url: 'https://production.example/mcp' }, definitions(true)[1]]),
    JSON.stringify([{ ...definitions(true)[0], extra: true }, definitions(true)[1]]),
  ]) assert.throws(() => parseManagedMcp(value), /invalid managed MCP/);
});

test('managed MCP sync adds, repairs, removes and refuses name conflicts over the loopback owner API', async t => {
  const state = new Map();
  const calls = [];
  const server = http.createServer(async (req, res) => {
    const chunks = []; for await (const chunk of req) chunks.push(chunk);
    const body = chunks.length ? JSON.parse(Buffer.concat(chunks).toString('utf8')) : undefined;
    calls.push([req.method, req.url, body]);
    const name = decodeURIComponent((req.url || '').split('/').pop());
    if (req.method === 'GET' && req.url === '/api/mcp/servers') return reply(res, 200, { servers: [...state.entries()].map(([entryName, value]) => ({ name: entryName, ...value })) });
    if (req.method === 'POST' && req.url === '/api/mcp/servers') {
      const { name: entryName, ...value } = body;
      state.set(entryName, { ...value, enabled: false });
      return reply(res, 201, { servers: [] });
    }
    if (req.method === 'PATCH') { state.set(name, { ...state.get(name), ...body }); return reply(res, 200, { servers: [] }); }
    if (req.method === 'PUT') { state.set(name, body); return reply(res, 200, { servers: [] }); }
    if (req.method === 'DELETE') { state.delete(name); return reply(res, 200, { servers: [] }); }
    reply(res, 404, { error: 'not found' });
  });
  function reply(res, status, body) { res.writeHead(status, { 'content-type': 'application/json' }); res.end(JSON.stringify(body)); }
  await new Promise((resolve, reject) => { server.once('error', reject); server.listen(0, '127.0.0.1', resolve); });
  const target = { host: '127.0.0.1', port: server.address().port };
  t.after(async () => { await new Promise(resolve => server.close(resolve)); });

  assert.deepEqual(await syncManagedMcp(target, definitions(true)), ['added ha_apporo_odoo_ro']);
  assert.deepEqual(state.get('ha_apporo_odoo_ro'), { type: 'http', url: 'http://127.0.0.1:8093/mcp', headers: {}, enabled: true, resultBudget: 16000, apps: true });
  assert.deepEqual(calls.slice(-2).map(call => [call[0], call[1]]), [
    ['POST', '/api/mcp/servers'], ['PATCH', '/api/mcp/servers/ha_apporo_odoo_ro'],
  ]);
  const afterAdd = calls.length;
  assert.deepEqual(await syncManagedMcp(target, definitions(true)), []);
  assert.equal(calls.length, afterAdd + 1, 'idempotent sync only lists the registry');

  state.set('ha_apporo_odoo_ro', { type: 'http', url: 'http://127.0.0.1:8093/mcp', enabled: false, resultBudget: 1, apps: false });
  const beforeDisabled = calls.length;
  const disabled = { ...state.get('ha_apporo_odoo_ro') };
  assert.deepEqual(await syncManagedMcp(target, definitions(true)), []);
  assert.deepEqual(state.get('ha_apporo_odoo_ro'), disabled);
  assert.equal(calls.length, beforeDisabled + 1, 'restart may only read a disabled service');

  state.set('ha_apporo_odoo_ro', { ...disabled, enabled: true });
  assert.deepEqual(await syncManagedMcp(target, definitions(true)), ['updated ha_apporo_odoo_ro']);
  assert.deepEqual(state.get('ha_apporo_odoo_ro'), { type: 'http', url: 'http://127.0.0.1:8093/mcp', headers: {}, enabled: true, resultBudget: 16000, apps: true });

  assert.deepEqual(await syncManagedMcp(target, definitions(false)), ['removed ha_apporo_odoo_ro']);
  assert.equal(state.has('ha_apporo_odoo_ro'), false);

  state.set('ha_apporo_odoo_ro', { type: 'http', url: 'https://other.example/mcp', enabled: true, apps: true });
  await assert.rejects(syncManagedMcp(target, definitions(true)), /conflicts with an existing server/);
  assert.equal(state.get('ha_apporo_odoo_ro').url, 'https://other.example/mcp');
});

// Helpers for the startup tests: a fake clock so the 60 s window and the
// background delays run instantly, and a sync that fails with chosen errors.
function fakeTime() {
  let now = 0;
  const sleeps = [];
  return { now: () => now, sleeps, sleep: async ms => { sleeps.push(ms); now += ms; } };
}
const notReady = () => Object.assign(new Error('connect ECONNREFUSED 127.0.0.1:8799'), { managedMcpStage: 'list' });
const slowList = () => Object.assign(new Error('managed MCP request timed out'), { managedMcpStage: 'list' });
const collect = () => { const lines = { log: [], warn: [] }; return { lines, log: m => lines.log.push(m), warn: m => lines.warn.push(m) }; };

test('not ready means nothing was changed; refused changes and conflicts are real problems', () => {
  assert.equal(isNotReady(notReady()), true);
  assert.equal(isNotReady(slowList()), true);
  assert.equal(isNotReady(Object.assign(new Error('cannot list MCP servers (503)'), { managedMcpStage: 'list' })), true);
  assert.equal(isNotReady(new Error('connect ENOENT /tmp/socket')), true);
  // A slow answer to a change may have been applied: not retried as "not ready".
  assert.equal(isNotReady(new Error('managed MCP request timed out')), false);
  assert.equal(isNotReady(Object.assign(new Error('cannot list MCP servers (200)'), { managedMcpStage: 'list' })), false);
  assert.equal(isNotReady(new Error('MCP server ha_apporo_odoo_ro conflicts with an existing server')), false);
  assert.equal(isNotReady(new Error('cannot add MCP server ha_apporo_odoo_ro (400)')), false);
});

test('no protected Odoo connection turned on: startup does not wait and a server that never answers is not fatal', async () => {
  const time = fakeTime();
  const out = collect();
  let calls = 0;
  const sync = async () => { calls += 1; throw notReady(); };
  const run = startManagedMcpSync({}, definitions(false).map(d => ({ ...d, enabled: false })),
    { ...out, sync, sleep: time.sleep, now: time.now, firstWindowMs: 60000 });
  const result = await run.done;
  assert.equal(result.status, 'gave-up');
  // No 60 s fast-poll window: only the spaced background clean-up attempts.
  assert.deepEqual(time.sleeps, [...RETRY_DELAYS_MS]);
  assert.equal(calls, RETRY_DELAYS_MS.length);
  assert.match(out.lines.log[0], /no protected Odoo connection is turned on; startup does not wait/);
  assert.equal(out.lines.warn.length, 1, 'one line when the background clean-up gives up, no per-retry noise');
});

test('no protected Odoo connection turned on: an entry left from an earlier setting is still removed', async () => {
  const time = fakeTime();
  const seen = [];
  const sync = async (_target, defs) => { seen.push(defs.map(d => d.enabled)); return ['removed ha_apporo_odoo_ro']; };
  const result = await startManagedMcpSync({}, [definitions(false)[0], definitions(false)[1]],
    { ...collect(), sync, sleep: time.sleep, now: time.now }).done;
  assert.deepEqual(result, { status: 'applied-after-retry', changes: ['removed ha_apporo_odoo_ro'], retries: 1 });
  assert.deepEqual(seen, [[false, false]]);
});

test('connections turned on, server ready in time: applied in the first window as before', async () => {
  const time = fakeTime();
  let calls = 0;
  const sync = async () => { calls += 1; if (calls < 3) throw notReady(); return ['added ha_apporo_odoo_ro']; };
  const out = collect();
  const result = await startManagedMcpSync({}, definitions(true), { ...out, sync, sleep: time.sleep, now: time.now }).done;
  assert.deepEqual(result, { status: 'applied', changes: ['added ha_apporo_odoo_ro'], retries: 0 });
  assert.deepEqual(time.sleeps, [100, 100]);
  assert.deepEqual(out.lines.warn, []);
});

test('connections turned on, slow start past 60 s: a warning, not an exit, then applied on a background retry', async () => {
  const time = fakeTime();
  let ready = false;
  const sync = async () => {
    // The server answers only after 60 s plus the first two background delays.
    if (!ready && time.now() >= 60000 + RETRY_DELAYS_MS[0] + RETRY_DELAYS_MS[1]) ready = true;
    if (!ready) throw time.now() % 2 ? slowList() : notReady();
    return ['added ha_apporo_odoo_ro'];
  };
  const out = collect();
  const result = await startManagedMcpSync({}, definitions(true), { ...out, sync, sleep: time.sleep, now: time.now, firstWindowMs: 60000 }).done;
  assert.deepEqual(result, { status: 'applied-after-retry', changes: ['added ha_apporo_odoo_ro'], retries: 2 });
  assert.match(out.lines.warn[0], /not ready within 60 s .*keeps running with the MCP connections it already has and retries in the background/);
  assert.match(out.lines.warn[1], /background retry 1\/8 failed .*next in 10 s/);
  assert.equal(out.lines.warn.length, 2);
  assert.match(out.lines.log.at(-1), /applied the protected Odoo connections on background retry 2/);
});

test('connections turned on, server never ready: bounded retries with backoff, then gives up without stopping', async () => {
  const time = fakeTime();
  let calls = 0;
  const sync = async () => { calls += 1; throw notReady(); };
  const out = collect();
  const result = await startManagedMcpSync({}, definitions(true), { ...out, sync, sleep: time.sleep, now: time.now, firstWindowMs: 1000 }).done;
  assert.equal(result.status, 'gave-up');
  assert.deepEqual(time.sleeps.slice(-RETRY_DELAYS_MS.length), [...RETRY_DELAYS_MS]);
  for (let i = 1; i < RETRY_DELAYS_MS.length; i += 1) assert.ok(RETRY_DELAYS_MS[i] >= RETRY_DELAYS_MS[i - 1], 'delays never shrink');
  assert.ok(RETRY_DELAYS_MS.reduce((a, b) => a + b, 0) <= 20 * 60 * 1000, 'retries end within 20 minutes');
  assert.match(out.lines.warn.at(-1), /gave up after 8 background retries; the add-on keeps running/);
  assert.equal(calls, 10 + RETRY_DELAYS_MS.length);
});

test('a real problem keeps its original meaning: done rejects (the launcher exits 1), during the window or a retry', async () => {
  const conflict = new Error('MCP server ha_apporo_odoo_ro conflicts with an existing server');
  const time = fakeTime();
  await assert.rejects(startManagedMcpSync({}, definitions(true), { ...collect(), sync: async () => { throw conflict; },
    sleep: time.sleep, now: time.now }).done, /conflicts with an existing server/);
  assert.deepEqual(time.sleeps, [], 'no retry for a conflict');
  const later = fakeTime();
  let calls = 0;
  await assert.rejects(startManagedMcpSync({}, definitions(true), { ...collect(), firstWindowMs: 500,
    sync: async () => { calls += 1; if (later.now() < 500) throw notReady(); throw new Error('cannot add MCP server ha_apporo_odoo_ro (400)'); },
    sleep: later.sleep, now: later.now }).done, /cannot add MCP server/);
  assert.equal(later.sleeps.at(-1), RETRY_DELAYS_MS[0]);
});

test('cancel (add-on stopping) ends the background retries', async () => {
  const time = fakeTime();
  let run;
  const sync = async () => { run.cancel(); throw notReady(); };
  run = startManagedMcpSync({}, definitions(true), { ...collect(), sync, sleep: time.sleep, now: time.now, firstWindowMs: 0 });
  const result = await run.done;
  assert.equal(result.status, 'cancelled');
});

test('the default real clock: a server that answers after the window is applied by the background retry', async t => {
  // End to end over HTTP with short delays: refused first, then a real owner API.
  let up = false;
  const state = new Map();
  const server = http.createServer(async (req, res) => {
    const chunks = []; for await (const chunk of req) chunks.push(chunk);
    const body = chunks.length ? JSON.parse(Buffer.concat(chunks).toString('utf8')) : undefined;
    const send = (status, value) => { res.writeHead(status, { 'content-type': 'application/json' }); res.end(JSON.stringify(value)); };
    if (!up) return send(503, { error: 'starting' });
    if (req.method === 'GET') return send(200, { servers: [...state.entries()].map(([name, value]) => ({ name, ...value })) });
    if (req.method === 'POST') { const { name, ...value } = body; state.set(name, { ...value, enabled: false }); return send(201, {}); }
    if (req.method === 'PATCH') { const name = decodeURIComponent(req.url.split('/').pop()); state.set(name, { ...state.get(name), ...body }); return send(200, {}); }
    send(404, {});
  });
  await new Promise((resolve, reject) => { server.once('error', reject); server.listen(0, '127.0.0.1', resolve); });
  t.after(async () => { await new Promise(resolve => server.close(resolve)); });
  const target = { host: '127.0.0.1', port: server.address().port };
  setTimeout(() => { up = true; }, 300);
  const out = collect();
  const result = await startManagedMcpSync(target, definitions(true), { ...out, firstWindowMs: 100, intervalMs: 20,
    retryDelaysMs: [100, 100, 100, 100, 100, 100] }).done;
  assert.equal(result.status, 'applied-after-retry');
  assert.deepEqual(result.changes, ['added ha_apporo_odoo_ro']);
  assert.equal(state.get('ha_apporo_odoo_ro').enabled, true);
  assert.match(out.lines.warn[0], /not ready within 0 s \(cannot list MCP servers \(503\)\)/);
});
