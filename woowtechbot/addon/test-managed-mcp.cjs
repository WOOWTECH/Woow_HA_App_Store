'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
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

// A real owner API whose individual steps can be made to hang (no answer, so
// the client's request timeout fires) or to refuse, for the edge cases below.
async function ownerApi(t, initial = []) {
  const state = new Map(initial);
  const behaviour = { hang: new Set(), refuse: new Set(), applyThenHang: new Set() };
  const calls = [];
  const held = [];
  const server = http.createServer(async (req, res) => {
    const chunks = []; for await (const chunk of req) chunks.push(chunk);
    const body = chunks.length ? JSON.parse(Buffer.concat(chunks).toString('utf8')) : undefined;
    calls.push(req.method);
    const send = (status, value) => { res.writeHead(status, { 'content-type': 'application/json' }); res.end(JSON.stringify(value)); };
    const name = decodeURIComponent((req.url || '').split('/').pop());
    const apply = () => {
      if (req.method === 'POST') { const { name: entryName, ...value } = body; state.set(entryName, { ...value, enabled: false }); }
      if (req.method === 'PATCH') state.set(name, { ...state.get(name), ...body });
      if (req.method === 'DELETE') state.delete(name);
    };
    if (behaviour.hang.has(req.method)) { held.push(res); return; }
    if (behaviour.applyThenHang.has(req.method)) { apply(); held.push(res); return; }
    if (behaviour.refuse.has(req.method)) return send(403, { error: 'refused' });
    if (req.method === 'GET') return send(200, { servers: [...state.entries()].map(([entryName, value]) => ({ name: entryName, ...value })) });
    apply();
    send(req.method === 'POST' ? 201 : 200, {});
  });
  await new Promise((resolve, reject) => { server.once('error', reject); server.listen(0, '127.0.0.1', resolve); });
  t.after(async () => {
    for (const res of held) res.destroy();
    server.closeAllConnections?.();
    await new Promise(resolve => server.close(resolve));
  });
  return { state, behaviour, calls, target: { host: '127.0.0.1', port: server.address().port } };
}
const tempFile = t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'managed-mcp-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return path.join(dir, 'pending.json');
};
const leftover = ['ha_apporo_odoo_ro', { type: 'http', url: 'http://127.0.0.1:8093/mcp', headers: {}, enabled: true, resultBudget: 16000, apps: true }];
const allOff = definitions(false);

test('no connection turned on: a clean-up DELETE that times out is a warning, the entry is kept and removed on the next start', async t => {
  const api = await ownerApi(t, [leftover]);
  api.behaviour.hang.add('DELETE');
  const out = collect();
  const result = await startManagedMcpSync(api.target, allOff, { ...out, retryDelaysMs: [10, 10], requestTimeoutMs: 150 }).done;
  assert.equal(result.status, 'cleanup-deferred');
  assert.equal(api.state.has('ha_apporo_odoo_ro'), true, 'the entry is kept');
  assert.match(out.lines.warn.at(-1), /could not remove .*request timed out.*keeps running, keeps that entry and removes it on a later start/);
  assert.equal(api.calls.filter(method => method === 'DELETE').length, 1, 'no retry loop on a change that may have been applied');

  api.behaviour.hang.clear();
  const next = await startManagedMcpSync(api.target, allOff, { ...collect(), retryDelaysMs: [10], requestTimeoutMs: 150 }).done;
  assert.deepEqual(next, { status: 'applied-after-retry', changes: ['removed ha_apporo_odoo_ro'], retries: 1 });
  assert.equal(api.state.has('ha_apporo_odoo_ro'), false);
});

test('no connection turned on: a refused clean-up or a foreign entry with the same name does not stop the add-on', async t => {
  const api = await ownerApi(t, [leftover]);
  api.behaviour.refuse.add('DELETE');
  const out = collect();
  const refused = await startManagedMcpSync(api.target, allOff, { ...out, retryDelaysMs: [10] }).done;
  assert.equal(refused.status, 'cleanup-deferred');
  assert.match(out.lines.warn.at(-1), /cannot remove MCP server ha_apporo_odoo_ro \(403\)/);
  assert.equal(api.state.has('ha_apporo_odoo_ro'), true);

  api.state.set('ha_apporo_odoo_ro', { ...leftover[1], url: 'https://other.example/mcp' });
  const foreign = await startManagedMcpSync(api.target, allOff, { ...collect(), retryDelaysMs: [10] }).done;
  assert.equal(foreign.status, 'cleanup-deferred');
  assert.equal(api.state.get('ha_apporo_odoo_ro').url, 'https://other.example/mcp', 'an entry the add-on does not manage is left alone');
});

test('connection turned on: POST 201 but the PATCH times out, the next start enables the entry the add-on created', async t => {
  const api = await ownerApi(t);
  const pendingPath = tempFile(t);
  api.behaviour.hang.add('PATCH');
  await assert.rejects(startManagedMcpSync(api.target, definitions(true), { ...collect(), firstWindowMs: 2000, pendingPath,
    requestTimeoutMs: 150 }).done, /request timed out/);
  assert.equal(api.state.get('ha_apporo_odoo_ro').enabled, false, 'created disabled, never enabled');
  assert.deepEqual(JSON.parse(fs.readFileSync(pendingPath, 'utf8')), { pending: ['ha_apporo_odoo_ro'] });

  api.behaviour.hang.clear();
  const out = collect();
  const next = await startManagedMcpSync(api.target, definitions(true), { ...out, firstWindowMs: 2000, pendingPath,
    requestTimeoutMs: 150 }).done;
  assert.deepEqual(next, { status: 'applied', changes: ['enabled ha_apporo_odoo_ro'], retries: 0 });
  assert.equal(api.state.get('ha_apporo_odoo_ro').enabled, true);
  assert.deepEqual(JSON.parse(fs.readFileSync(pendingPath, 'utf8')), { pending: [] });
  assert.equal(api.calls.filter(method => method === 'POST').length, 1, 'not created twice');

  // From now on a disabled entry is the owner's decision again.
  api.state.set('ha_apporo_odoo_ro', { ...api.state.get('ha_apporo_odoo_ro'), enabled: false });
  const owner = await startManagedMcpSync(api.target, definitions(true), { ...collect(), pendingPath }).done;
  assert.deepEqual(owner.changes, []);
  assert.equal(api.state.get('ha_apporo_odoo_ro').enabled, false);
});

test('connection turned on: a PATCH applied but answered too late clears the record, so a later owner switch-off is kept', async t => {
  const api = await ownerApi(t);
  const pendingPath = tempFile(t);
  api.behaviour.applyThenHang.add('PATCH');
  await assert.rejects(startManagedMcpSync(api.target, definitions(true), { ...collect(), pendingPath, requestTimeoutMs: 150 }).done,
    /request timed out/);
  assert.equal(api.state.get('ha_apporo_odoo_ro').enabled, true);
  api.behaviour.applyThenHang.clear();
  const seen = await startManagedMcpSync(api.target, definitions(true), { ...collect(), pendingPath }).done;
  assert.deepEqual(seen.changes, []);
  assert.deepEqual(JSON.parse(fs.readFileSync(pendingPath, 'utf8')), { pending: [] });
  api.state.set('ha_apporo_odoo_ro', { ...api.state.get('ha_apporo_odoo_ro'), enabled: false });
  assert.deepEqual((await startManagedMcpSync(api.target, definitions(true), { ...collect(), pendingPath }).done).changes, []);
  assert.equal(api.state.get('ha_apporo_odoo_ro').enabled, false);
});

test('the pending record: an owner-disabled entry without it stays off; an unreadable or foreign record is ignored', async t => {
  const pendingPath = tempFile(t);
  const disabled = ['ha_apporo_odoo_ro', { ...leftover[1], enabled: false }];
  for (const content of [null, 'not json', JSON.stringify({ pending: ['someone_else'] }), JSON.stringify({ pending: 'x' })]) {
    const api = await ownerApi(t, [disabled]);
    if (content === null) fs.rmSync(pendingPath, { force: true }); else fs.writeFileSync(pendingPath, content);
    const result = await startManagedMcpSync(api.target, definitions(true), { ...collect(), pendingPath }).done;
    assert.deepEqual(result.changes, [], `record ${content}`);
    assert.equal(api.state.get('ha_apporo_odoo_ro').enabled, false);
    assert.deepEqual(api.calls, ['GET']);
  }
  // Turning the connection off removes the entry and the record with it.
  const api = await ownerApi(t, [disabled]);
  fs.writeFileSync(pendingPath, JSON.stringify({ pending: ['ha_apporo_odoo_ro'] }));
  const removed = await startManagedMcpSync(api.target, allOff, { ...collect(), retryDelaysMs: [10], pendingPath }).done;
  assert.deepEqual(removed.changes, ['removed ha_apporo_odoo_ro']);
  assert.deepEqual(JSON.parse(fs.readFileSync(pendingPath, 'utf8')), { pending: [] });
});

test('the pending record cannot be written: the add still works as before', async t => {
  const api = await ownerApi(t);
  const pendingPath = path.join(tempFile(t), 'missing-dir', 'pending.json');
  const result = await startManagedMcpSync(api.target, definitions(true), { ...collect(), pendingPath }).done;
  assert.deepEqual(result.changes, ['added ha_apporo_odoo_ro']);
  assert.equal(api.state.get('ha_apporo_odoo_ro').enabled, true);
});
