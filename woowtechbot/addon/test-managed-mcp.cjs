'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const { parseManagedMcp, syncManagedMcp } = require('./managed-mcp.cjs');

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
