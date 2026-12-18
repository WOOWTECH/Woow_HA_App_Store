import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import net from 'node:net';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { fileURLToPath } from 'node:url';

const children = new Set(), servers = new Set();
after(() => { for (const c of children) c.kill('SIGKILL'); for (const s of servers) { s.closeAllConnections(); s.close(); } });
async function listen(handler) { const s = http.createServer(handler); servers.add(s); s.listen(0, '127.0.0.1'); await once(s, 'listening'); return s; }
async function port() { const s = net.createServer(); s.listen(0, '127.0.0.1'); await once(s, 'listening'); const p = s.address().port; await new Promise(r => s.close(r)); return p; }
async function gateway(upstream, p) {
  p ??= await port();
  const c = spawn(process.execPath, [fileURLToPath(new URL('./llm-gw.mjs', import.meta.url))], { env: { ...process.env, UPSTREAM_BASE: upstream, DEFAULT_MAX_TOKENS: '1234', PORT: String(p) }, stdio: ['ignore', 'pipe', 'pipe'] });
  children.add(c); let output = ''; c.stdout.on('data', d => output += d); c.stderr.on('data', d => output += d);
  for (let i = 0; i < 100 && !output.includes('listening'); i++) { if (c.exitCode !== null) throw new Error(output); await new Promise(r => setTimeout(r, 20)); }
  assert.match(output, /listening/); return { c, p, output: () => output };
}
function request(p, path, body, headers = {}) { return new Promise((resolve, reject) => { const req = http.request({ host: '127.0.0.1', port: p, path, method: 'POST', headers }, res => { const chunks = []; res.on('data', c => chunks.push(c)); res.on('end', () => resolve({ status: res.statusCode, body: Buffer.concat(chunks).toString(), headers: res.headers })); }); req.on('error', reject); req.end(body); }); }

test('injects limits, preserves explicit bodies, paths, auth and streaming', async () => {
  const seen = [];
  const upstream = await listen((req, res) => { const chunks = []; req.on('data', c => chunks.push(c)); req.on('end', () => { seen.push({ path: req.url, body: Buffer.concat(chunks).toString(), auth: req.headers.authorization }); res.writeHead(201, { 'content-type': 'text/event-stream' }); res.write('data: one\n\n'); setTimeout(() => res.end('data: two\n\n'), 10); }); });
  const g = await gateway(`http://127.0.0.1:${upstream.address().port}/prefix`);
  const h = { 'content-type': 'application/json', authorization: 'Bearer synthetic-key' };
  const a = await request(g.p, '/v1/chat/completions?q=1', '{"model":"test","stream":true}', h);
  assert.equal(a.status, 201); assert.equal(a.body, 'data: one\n\ndata: two\n\n'); assert.equal(seen[0].path, '/prefix/v1/chat/completions?q=1'); assert.equal(JSON.parse(seen[0].body).max_tokens, 1234); assert.equal(seen[0].auth, h.authorization);
  await request(g.p, '/v1/responses', '{"model":"test"}', h); assert.equal(JSON.parse(seen[1].body).max_output_tokens, 1234);
  const original = '{ "max_completion_tokens": 7, "model": "test" }'; await request(g.p, '/v1/chat/completions', original, h); assert.equal(seen[2].body, original);
  await request(g.p, '/v1/other', 'not json', h); assert.equal(seen[3].body, 'not json');
  assert.ok(!g.output().includes('synthetic-key'));
});
test('passes a redirect on without following it, and says so in the log without the address it names', async () => {
  const hits = [];
  const upstream = await listen((req, res) => { hits.push(req.url); res.writeHead(307, { location: 'http://elsewhere.invalid/secret-path?token=synthetic' }); res.end(); });
  const g = await gateway(`http://127.0.0.1:${upstream.address().port}`);
  const answer = await request(g.p, '/v1/chat/completions', '{"model":"test"}', { 'content-type': 'application/json', authorization: 'Bearer synthetic-key' });
  assert.equal(answer.status, 307);
  for (let i = 0; i < 100 && !/redirect passed on/.test(g.output()); i++) await new Promise(r => setTimeout(r, 20));
  assert.match(g.output(), /-> 307 in [\d.]+s; redirect passed on, not followed/);
  assert.deepEqual(hits, ['/v1/chat/completions']);
  assert.doesNotMatch(g.output(), /elsewhere|secret-path|synthetic/);
});
test('rejects direct, DNS and marked loops', async () => {
  const p = await port();
  const c = spawn(process.execPath, [fileURLToPath(new URL('./llm-gw.mjs', import.meta.url))], { env: { ...process.env, UPSTREAM_BASE: `http://127.0.0.1:${p}`, PORT: String(p) }, stdio: 'ignore' }); await once(c, 'exit'); assert.notEqual(c.exitCode, 0);
  const g = await gateway(`http://localhost:${p}`, p);
  assert.equal((await request(p, '/v1/chat/completions', '{}', { 'content-type': 'application/json' })).status, 502);
  assert.equal((await request(p, '/', '', { 'x-llm-gw-hop': '1' })).status, 508);
});
test('client disconnect cancels upstream', async () => {
  let closed; const closedPromise = new Promise(r => closed = r);
  const upstream = await listen((req, res) => { res.writeHead(200); res.write('data: first\n\n'); res.on('close', closed); });
  const g = await gateway(`http://127.0.0.1:${upstream.address().port}`);
  await new Promise((resolve, reject) => { const req = http.request({ host: '127.0.0.1', port: g.p, path: '/v1/responses', method: 'POST', headers: { 'content-type': 'application/json' } }, res => res.once('data', () => { res.destroy(); resolve(); })); req.on('error', reject); req.end('{}'); });
  await Promise.race([closedPromise, new Promise((_, reject) => setTimeout(() => reject(new Error('not cancelled')), 2000))]);
});
