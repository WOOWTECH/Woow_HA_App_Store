'use strict';
// Exercise the actual edge against mock Unix-socket servers without HAOS.
const fs = require('node:fs');
const http = require('node:http');
const net = require('node:net');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const path = require('node:path');
// Unix socket paths are limited to about 108 bytes, including the filename.
const runRoot = fs.mkdtempSync(path.join(require('node:os').tmpdir(), 'woowbot-proxy-'));
const servers = [];
let child, appEnv;
function fakeSpawn(_cmd, _args, opts) {
  appEnv = opts.env;
  child = new EventEmitter();
  child.kill = () => {};
  for (const [type, socket] of [['main', opts.env.OMB_TUNNEL_SOCKET], ['hooks', opts.env.OMB_WEBHOOK_SOCKET]]) {
    const server = http.createServer((req, res) => {
      if (req.url === '/' && req.headers['if-none-match'] === 'W/"page"') { res.writeHead(304, { 'content-type': 'text/html', etag: 'W/"page"', 'content-security-policy': "frame-ancestors 'none'", 'x-frame-options': 'DENY', 'referrer-policy': 'no-referrer' }); res.end(); return; }
      if (['/', '/pair', '/desktop-viewer'].includes(req.url)) { res.writeHead(200, { 'content-type': 'text/html', 'content-security-policy': "frame-ancestors 'none'", 'x-frame-options': 'DENY', 'referrer-policy': 'no-referrer' }); res.end('<!doctype html>'); return; }
      if (req.url === '/error') { res.writeHead(500, { 'content-type': 'text/html', 'content-security-policy': "frame-ancestors 'none'", 'x-frame-options': 'DENY' }); res.end('error'); return; }
      if (req.url === '/download') { res.writeHead(200, { 'content-type': 'application/octet-stream', 'content-security-policy': "frame-ancestors 'none'", 'x-frame-options': 'DENY' }); res.end('file'); return; }
      if (req.url === '/other-app') { res.writeHead(200, { 'content-type': 'text/html', 'content-security-policy': "frame-ancestors 'none'", 'x-frame-options': 'DENY' }); res.end('other'); return; }
      if (req.url === '/redirect') { res.writeHead(302, { location: '/pair?next=1', 'set-cookie': ['omb=secret; Path=/; HttpOnly'] }); res.end(); return; }
      res.setHeader('content-type', 'application/json');
      res.end(JSON.stringify({ type, url: req.url, headers: req.headers }));
    });
    server.on('upgrade', (req, sock) => {
      sock.write('HTTP/1.1 101 Switching Protocols\r\nUpgrade: test\r\nConnection: Upgrade\r\n\r\n');
      sock.on('data', data => sock.write(data));
      sock.on('end', () => sock.destroy());
    });
    server.listen(socket);
    servers.push(server);
  }
  return child;
}
async function main() {
  const hosting = http.createServer((req, res) => {
    res.writeHead(200, { 'content-type': req.url.endsWith('.js') ? 'text/javascript' : 'text/html; charset=UTF-8' });
    res.end(`published:${req.url}`);
  });
  await new Promise((resolve, reject) => { hosting.once('error', reject); hosting.listen(8788, '127.0.0.1', resolve); });
  servers.push(hosting);
  let source = fs.readFileSync(path.join(__dirname, 'launcher.cjs'), 'utf8');
  assert.ok(source.includes("req.socket.remoteAddress === '172.30.32.2'"));
  const managedRequire = "const { parseManagedMcp, startManagedMcpSync } = require('./managed-mcp.cjs');";
  assert.ok(source.includes(managedRequire), 'launcher imports the managed MCP sync');
  source = source.replace(managedRequire,
      "const parseManagedMcp = () => []; const startManagedMcpSync = () => ({ done: Promise.resolve({ changes: [] }), cancel() {} });")
    .replace("  ingress.listen(8099, '0.0.0.0');", "  globalThis.testIngress = ingress; ingress.listen(0, '127.0.0.1');")
    .replace("const { spawn, execFileSync } = require('node:child_process');", 'const spawn = fakeSpawn; const execFileSync = () => { throw new Error("unexpected ownership repair in mock test"); };')
    .replace("JSON.parse(fs.readFileSync('/data/options.json', 'utf8'))", "({public_url: 'https://example.test', ingress_origin: 'https://ha.example.test'})")
    .replace("fs.readFileSync('/etc/passwd', 'utf8')", "'maus:x:1000:1000::/data:/bin/sh'")
    .replace("  fs.chownSync('/data', Number(uid), Number(gid));", '')
    .replace("fs.mkdtempSync('/tmp/omb-edge-')", "fs.mkdtempSync(testRoot + '/edge-')")
    .replace('  fs.chownSync(run, Number(uid), Number(gid));', '')
    .replace('  process.setgid(Number(gid));', '').replace('  process.setuid(Number(uid));', '')
    .replace("  edge.listen(8080, '0.0.0.0');", "  globalThis.testEdge = edge; edge.listen(0, '127.0.0.1');");
  source = source.replace("  ingress.listen(8099, '0.0.0.0');", "  globalThis.testIngress = ingress; ingress.listen(0, '127.0.0.1');");
  // Map the Supervisor address to a distinct loopback address for this local test.
  source = source.replaceAll('172.30.32.2', '127.0.0.2');
  const fakeProcess = { env: { ...process.env,
    OMB_CLOUD_HOSTING_URL: 'http://127.0.0.1:8788/api/cloud/services/hosting/v1',
    OMB_CLOUD_HOSTING_TOKEN: 'fixture-token',
    WOOWTECHBOT_HOSTING_INTERNAL_URL: 'http://127.0.0.1:8788' }, on() {}, exit() {}, exitCode: 0 };
  const ctx = { require, process: fakeProcess, console, URL, setTimeout, fakeSpawn, testRoot: runRoot };
  vm.runInNewContext(source, ctx);
  assert.ok(ctx.testEdge && ctx.testIngress, "launcher must start both test servers");
  assert.equal(appEnv.OMB_CLOUD_HOSTING_URL, 'http://127.0.0.1:8788/api/cloud/services/hosting/v1');
  assert.equal(appEnv.OMB_CLOUD_HOSTING_TOKEN, 'fixture-token');
  assert.equal(appEnv.OMB_OPENAI_COMPAT_MAX_TOKENS, '32000');
  await Promise.all([ctx.testEdge, ctx.testIngress, ...servers].map(s => s.listening ? Promise.resolve() : new Promise(r => s.once('listening', r))));
  const port = ctx.testEdge.address().port;
  const get = route => new Promise((resolve, reject) => {
    http.get({ host: '127.0.0.1', port, path: route, headers: { authorization: 'Bearer phone-token', 'x-forwarded-for': 'spoofed', 'x-woow-ha-authorization': 'Bearer ha-secret', 'x-remote-user-id': 'spoofed' } }, res => {
      let body = ''; res.on('data', d => body += d); res.on('end', () => resolve(JSON.parse(body)));
    }).on('error', reject);
  });
  const mainResponse = await get('/api/check?q=1');
  assert.equal(mainResponse.type, 'main');
  assert.equal(mainResponse.url, '/api/check?q=1');
  assert.equal(mainResponse.headers.authorization, 'Bearer phone-token');
  assert.notEqual(mainResponse.headers['x-forwarded-for'], 'spoofed');
  assert.equal(mainResponse.headers['x-woow-ha-authorization'], undefined);
  assert.equal(mainResponse.headers['x-remote-user-id'], undefined);
  assert.equal(mainResponse.headers['x-forwarded-proto'], 'https');
  assert.equal((await get('/hooks/test')).type, 'hooks');
  const raw = (port, route, headers = {}, localAddress) => new Promise((resolve, reject) => {
    http.get({ host: '127.0.0.1', port, path: route, headers, ...(localAddress ? { localAddress } : {}) }, res => {
      let body = ''; res.on('data', d => body += d); res.on('end', () => resolve({ status: res.statusCode, headers: res.headers, body }));
    }).on('error', reject);
  });
  const published = await raw(port, '/published/site/index.html?q=1');
  assert.equal(published.status, 200);
  assert.equal(published.body, 'published:/published/site/index.html?q=1');
  await new Promise((resolve, reject) => {
    const c = net.connect(port, '127.0.0.1', () => c.write('GET /ws HTTP/1.1\r\nHost: example.test\r\nConnection: Upgrade\r\nUpgrade: test\r\n\r\n'));
    let received = '';
    c.on('data', d => { received += d; if (received.includes('101 Switching Protocols') && !received.includes('pong')) c.write('pong'); if (received.includes('pong')) { c.destroy(); resolve(); } });
    c.on('error', reject);
  });
  const ingressReply = await new Promise((resolve, reject) => {
    http.get({ host: '127.0.0.1', localAddress: '127.0.0.2', port: ctx.testIngress.address().port, path: '/api/check?q=1', headers: { host: 'ha.example.test', origin: 'https://ha.example.test', authorization: 'Bearer phone-token', 'x-ingress-path': '/api/hassio_ingress/test-token', 'x-hass-user': 'admin', 'x-forwarded-for': 'spoofed', 'x-forwarded-proto': 'http', 'x-forwarded-host': 'evil.test' } }, res => {
      let body = ''; res.on('data', d => body += d); res.on('end', () => resolve(JSON.parse(body)));
    }).on('error', reject);
  });
  assert.equal(ingressReply.type, 'main');
  assert.equal(ingressReply.url, '/api/check?q=1');
  assert.equal(ingressReply.headers.authorization, 'Bearer phone-token');
  assert.equal(ingressReply.headers.origin, 'https://ha.example.test');
  assert.equal(ingressReply.headers['x-ingress-path'], undefined);
  assert.equal(ingressReply.headers['x-hass-user'], undefined);
  assert.equal(ingressReply.headers['x-forwarded-for'], '127.0.0.2');
  assert.equal(ingressReply.headers['x-forwarded-proto'], 'https');
  assert.equal(ingressReply.headers['x-forwarded-host'], 'ha.example.test');
  const ingressPublished = await raw(ctx.testIngress.address().port, '/published/site/app.js',
    { host: 'ha.example.test', 'x-ingress-path': '/api/hassio_ingress/test-token' }, '127.0.0.2');
  assert.equal(ingressPublished.status, 200);
  assert.equal(ingressPublished.body, 'published:/published/site/app.js');
  assert.equal(ingressPublished.headers['content-type'], 'text/javascript');
  const redirect = await new Promise((resolve, reject) => {
    http.get({host: '127.0.0.1', localAddress: '127.0.0.2', port: ctx.testIngress.address().port, path: '/redirect', headers: {host: 'ha.example.test', 'x-ingress-path': '/api/hassio_ingress/test-token'}}, res => { res.resume(); res.on('end', () => resolve(res)); }).on('error', reject);
  });
  assert.equal(redirect.headers.location, '/api/hassio_ingress/test-token/pair?next=1');
  assert.deepEqual(redirect.headers['set-cookie'], ['omb=secret; Path=/api/hassio_ingress/test-token/; HttpOnly']);
  assert.equal(redirect.headers['content-security-policy'], undefined);
  const ingressResponse = route => new Promise((resolve, reject) => {
    http.get({ host: '127.0.0.1', localAddress: '127.0.0.2', port: ctx.testIngress.address().port, path: route, headers: {host: 'ha.example.test', 'x-ingress-path': '/api/hassio_ingress/test-token'} }, res => { res.resume(); res.on('end', () => resolve(res)); }).on('error', reject);
  });
  for (const route of ['/', '/pair', '/desktop-viewer']) {
    const spa = await ingressResponse(route);
    assert.equal(spa.headers['content-security-policy'], 'frame-ancestors https://ha.example.test');
    assert.equal(spa.headers['x-frame-options'], undefined);
  }
  const revalidated = await new Promise((resolve, reject) => {
    http.get({ host: '127.0.0.1', localAddress: '127.0.0.2', port: ctx.testIngress.address().port, path: '/', headers: { host: 'ha.example.test', 'x-ingress-path': '/api/hassio_ingress/test-token', 'if-none-match': 'W/"page"' } }, res => { res.resume(); res.on('end', () => resolve(res)); }).on('error', reject);
  });
  assert.equal(revalidated.statusCode, 304);
  assert.equal(revalidated.headers['content-security-policy'], 'frame-ancestors https://ha.example.test');
  assert.equal(revalidated.headers['x-frame-options'], undefined);
  for (const route of ['/error', '/download', '/other-app']) {
    const response = await ingressResponse(route);
    assert.equal(response.headers['content-security-policy'], "frame-ancestors 'none'");
    assert.equal(response.headers['x-frame-options'], 'DENY');
  }
  const hookReply = await new Promise((resolve, reject) => {
    http.get({ host: '127.0.0.1', localAddress: '127.0.0.2', port: ctx.testIngress.address().port, path: '/hooks/test', headers: {host: 'ha.example.test', 'x-ingress-path': '/api/hassio_ingress/test-token'} }, res => { let body = ''; res.on('data', d => body += d); res.on('end', () => resolve(JSON.parse(body))); }).on('error', reject);
  });
  assert.equal(hookReply.type, 'hooks');
  await new Promise((resolve, reject) => {
    const c = net.connect({port: ctx.testIngress.address().port, host: '127.0.0.1', localAddress: '127.0.0.2'}, () => c.write('GET /ws HTTP/1.1\r\nHost: ha.example.test\r\nX-Ingress-Path: /api/hassio_ingress/test-token\r\nOrigin: https://ha.example.test\r\nConnection: Upgrade\r\nUpgrade: test\r\n\r\n'));
    let data = ''; c.on('data', d => { data += d; if (data.includes('101 Switching Protocols') && !data.includes('pong')) c.write('pong'); if (data.includes('pong')) { c.destroy(); resolve(); } }); c.on('error', reject);
  });
  for (const headers of [
    { host: 'evil.test', 'x-ingress-path': '/api/hassio_ingress/test-token' },
    { host: 'ha.example.test', origin: 'http://ha.example.test', 'x-ingress-path': '/api/hassio_ingress/test-token' },
    { host: 'ha.example.test', 'x-ingress-path': '/fake' },
  ]) await new Promise((resolve, reject) => {
    http.get({ host: '127.0.0.1', localAddress: '127.0.0.2', port: ctx.testIngress.address().port, path: '/api/check', headers }, res => {
      try { assert.equal(res.statusCode, 403); res.resume(); res.on('end', resolve); } catch (e) { reject(e); }
    }).on('error', reject);
  });
  await new Promise((resolve, reject) => {
    http.get({ host: '127.0.0.1', port: ctx.testIngress.address().port, path: '/api/check', headers: { 'x-forwarded-for': '172.30.32.2', 'x-ingress-path': '/fake', authorization: 'Bearer phone-token' } }, res => {
      try { assert.equal(res.statusCode, 403); res.resume(); res.on('end', resolve); } catch (e) { reject(e); }
    }).on('error', reject);
  });
  await new Promise((resolve, reject) => {
    const c = net.connect(ctx.testIngress.address().port, '127.0.0.1', () => c.write('GET /ws HTTP/1.1\r\nHost: example.test\r\nConnection: Upgrade\r\nUpgrade: test\r\nX-Forwarded-For: 172.30.32.2\r\n\r\n'));
    let data = ''; c.on('data', d => data += d); c.on('end', () => { try { assert.match(data, /^HTTP\/1\.1 403/); resolve(); } catch (e) { reject(e); } }); c.on('error', reject);
  });
  console.log('PASS: main and webhook sockets, bearer and header handling, WebSocket, ingress allow/deny');
  ctx.testIngress.closeAllConnections();
  ctx.testIngress.close();
  ctx.testEdge.closeAllConnections();
  ctx.testEdge.close();
  for (const s of servers) s.close();
}
main().catch(e => { console.error(e); process.exitCode = 1; }).finally(() => fs.rmSync(runRoot, { recursive: true, force: true }));
