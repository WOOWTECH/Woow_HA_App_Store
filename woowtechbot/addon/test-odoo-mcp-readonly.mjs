import { test } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import net from 'node:net';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const allowed = [
  'data_quality_report', 'diagnose_odoo_call', 'generate_json2_payload', 'inspect_model_relationships',
  'diagnose_access', 'upgrade_risk_report', 'analyze_upgrade_log', 'lookup_model_history', 'fit_gap_report',
  'health_check', 'list_instances', 'get_odoo_profile', 'list_models', 'get_model_fields', 'search_records',
  'read_record', 'read_attachment', 'aggregate_records', 'search_employee', 'search_holidays',
];

const listen = server => new Promise((resolve, reject) => {
  server.once('error', reject); server.listen(0, '127.0.0.1', () => resolve(server.address().port));
});
const close = server => new Promise(resolve => server.close(resolve));
async function freePort() { const server = net.createServer(); const port = await listen(server); await close(server); return port; }

test('read-only gateway filters discovery and blocks writes before upstream network I/O', async t => {
  const upstreamCalls = [];
  const upstream = http.createServer(async (req, res) => {
    const chunks = []; for await (const chunk of req) chunks.push(chunk);
    const body = chunks.length ? JSON.parse(Buffer.concat(chunks).toString('utf8')) : {};
    upstreamCalls.push({ method: req.method, path: req.url, body, session: req.headers['mcp-session-id'], authorization: req.headers.authorization });
    if (body.method === 'initialize') {
      res.writeHead(200, { 'content-type': 'application/json', 'mcp-session-id': 'fixture-session' });
      res.end(JSON.stringify({ jsonrpc: '2.0', id: body.id, result: { protocolVersion: '2024-11-05', capabilities: {}, serverInfo: { name: 'fixture', version: '1' } } }));
    } else if (body.method === 'tools/list') {
      const tools = [...allowed, 'execute_approved_write', 'execute_method', 'chatter_post', 'unknown_method'].map(name => ({ name, description: `${name} description`, inputSchema: { type: 'object' } }));
      res.writeHead(200, { 'content-type': 'text/event-stream', 'mcp-session-id': 'fixture-session' });
      res.end(`event: message\ndata: ${JSON.stringify({ jsonrpc: '2.0', id: body.id, result: { tools } })}\n\n`);
    } else {
      res.writeHead(200, { 'content-type': 'application/json', 'mcp-session-id': 'fixture-session' });
      res.end(JSON.stringify({ jsonrpc: '2.0', id: body.id, result: { content: [{ type: 'text', text: 'read result' }] } }));
    }
  });
  const upstreamPort = await listen(upstream);
  const gatewayPort = await freePort();
  let stdout = '', stderr = '';
  const child = spawn(process.execPath, [path.join(here, 'odoo-mcp-readonly.mjs')], { env: {
    ...process.env,
    UPSTREAM_MCP_URL: `http://127.0.0.1:${upstreamPort}/private_DO_NOT_LOG_THIS/mcp`,
    PORT: String(gatewayPort), EXPECTED_HOST: '127.0.0.1', ALLOW_HTTP_LOOPBACK: '1', SERVER_LABEL: 'Fixture Odoo',
  }, stdio: ['ignore', 'pipe', 'pipe'] });
  child.stdout.on('data', chunk => { stdout += chunk; }); child.stderr.on('data', chunk => { stderr += chunk; });
  t.after(async () => {
    if (child.exitCode === null) child.kill('SIGTERM');
    await Promise.race([new Promise(resolve => child.once('exit', resolve)), new Promise(resolve => setTimeout(resolve, 3000))]);
    await close(upstream);
  });
  const base = `http://127.0.0.1:${gatewayPort}`;
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(base + '/healthz')).status === 200) break; } catch {}
    if (i === 99) assert.fail(`gateway did not start: ${stderr}`);
    await new Promise(resolve => setTimeout(resolve, 25));
  }
  const rpc = async (body, headers = {}) => {
    const response = await fetch(base + '/mcp', { method: 'POST', headers: { 'content-type': 'application/json', ...headers }, body: JSON.stringify(body) });
    return { response, text: await response.text() };
  };

  const initialized = await rpc({ jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2024-11-05', capabilities: {}, clientInfo: { name: 'test', version: '1' } } },
    { authorization: 'Bearer MUST_NOT_REACH_UPSTREAM' });
  assert.equal(initialized.response.status, 200);
  assert.equal(initialized.response.headers.get('mcp-session-id'), 'fixture-session');
  assert.equal(upstreamCalls[0].authorization, undefined);
  const listed = await rpc({ jsonrpc: '2.0', id: 2, method: 'tools/list', params: {} }, { accept: 'application/json, text/event-stream', 'mcp-session-id': 'fixture-session' });
  const data = listed.text.split('\n').find(line => line.startsWith('data: '));
  assert.ok(data);
  assert.deepEqual(JSON.parse(data.slice(6)).result.tools.map(tool => tool.name), allowed);

  const read = await rpc({ jsonrpc: '2.0', id: 3, method: 'tools/call', params: { name: 'search_records', arguments: { model: 'res.company', domain: [], fields: ['id'], limit: 1 } } }, { 'mcp-session-id': 'fixture-session' });
  assert.equal(JSON.parse(read.text).result.content[0].text, 'read result');
  const beforeBlocks = upstreamCalls.length;
  for (const body of [
    { jsonrpc: '2.0', id: 4, method: 'tools/call', params: { name: 'execute_approved_write', arguments: {} } },
    { jsonrpc: '2.0', id: 5, method: 'tools/call', params: { name: 'execute_method\nDO_NOT_LOG_TOOL', arguments: {} } },
    { jsonrpc: '2.0', id: 6, method: 'resources/list', params: {} },
    [{ jsonrpc: '2.0', id: 7, method: 'tools/call', params: { name: 'search_records', arguments: {} } },
      { jsonrpc: '2.0', id: 8, method: 'tools/call', params: { name: 'chatter_post', arguments: {} } }],
  ]) {
    const blocked = await rpc(body, { 'mcp-session-id': 'fixture-session' });
    assert.equal(JSON.parse(blocked.text).error.code, -32601);
  }
  assert.equal(upstreamCalls.length, beforeBlocks, 'blocked requests never reach the credential-bearing upstream');
  child.kill('SIGTERM');
  await new Promise(resolve => child.once('exit', resolve));
  assert.doesNotMatch(stdout + stderr, /DO_NOT_LOG_THIS|DO_NOT_LOG_TOOL/);
  assert.match(stdout, /blocked a tool request/);
});
