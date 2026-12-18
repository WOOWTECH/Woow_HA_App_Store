'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const net = require('node:net');
const { once } = require('node:events');
const { publicationSettings } = require('./publication-settings.cjs');
const { createPublishedEdge } = require('./published-edge.cjs');

const settings = publicationSettings({
  published_url: 'https://apps.published.test',
  public_url: 'https://bot.example.test',
  ingress_origin: 'https://ha.home.test',
});
const sitePath = '/published/0123456789abcdef01234567/index.html';

async function listen(server) {
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  return server.address().port;
}

async function close(server) {
  server.closeAllConnections?.();
  if (server.listening) await new Promise(resolve => server.close(resolve));
}

function request(port, path, { method = 'GET', headers = {} } = {}) {
  return new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', port, path, method, headers, agent: false }, res => {
      const chunks = [];
      res.on('data', chunk => chunks.push(chunk));
      res.on('end', () => resolve({ status: res.statusCode, headers: res.headers, rawHeaders: res.rawHeaders,
        body: Buffer.concat(chunks).toString() }));
    });
    req.on('error', reject);
    req.end();
  });
}

function rawUpgrade(port) {
  return new Promise((resolve, reject) => {
    const socket = net.connect(port, '127.0.0.1', () => socket.write(
      `GET ${sitePath} HTTP/1.1\r\nHost: ${settings.host}\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n`));
    let response = '';
    const timer = setTimeout(() => { socket.destroy(); reject(new Error('upgrade response timed out')); }, 2000);
    socket.on('data', chunk => {
      response += chunk.toString('latin1');
      if (response.includes('\r\n\r\n')) { clearTimeout(timer); socket.destroy(); resolve(response); }
    });
    socket.on('error', error => { clearTimeout(timer); reject(error); });
  });
}

test('published HTTP edge serves only GET/HEAD files and strips request and response credentials', async t => {
  const seen = [];
  const upstream = http.createServer((req, res) => {
    seen.push({ method: req.method, url: req.url, headers: req.headers });
    res.writeHead(200, {
      'content-type': 'text/html; charset=utf-8', 'content-length': '19',
      'set-cookie': ['session=secret; Path=/; HttpOnly', 'token=secret2; Secure'],
      'access-control-allow-credentials': 'true',
    });
    res.end(req.method === 'HEAD' ? undefined : '<h1>public app</h1>');
  });
  const upstreamPort = await listen(upstream);
  t.after(() => close(upstream));

  const edge = createPublishedEdge(settings, { host: '127.0.0.1', port: upstreamPort });
  const edgePort = await listen(edge);
  t.after(() => close(edge));

  const sensitiveHeaders = {
    host: settings.host,
    cookie: 'session=browser-secret',
    authorization: 'Bearer browser-secret',
    forwarded: 'for=192.0.2.10;proto=http;host=spoofed.invalid',
    'x-forwarded-for': '192.0.2.11',
    'x-forwarded-host': 'spoofed.invalid',
    'x-forwarded-proto': 'http',
    'x-real-ip': '192.0.2.12',
  };
  const get = await request(edgePort, `${sitePath}?view=1`, { headers: sensitiveHeaders });
  assert.equal(get.status, 200);
  assert.equal(get.body, '<h1>public app</h1>');
  assert.equal(get.headers['set-cookie'], undefined);
  assert.equal(get.headers['access-control-allow-credentials'], undefined);
  assert.deepEqual(seen[0], {
    method: 'GET', url: `${sitePath}?view=1`,
    headers: { host: settings.host, 'accept-encoding': 'identity', connection: 'keep-alive' },
  });

  const head = await request(edgePort, sitePath, { method: 'HEAD', headers: sensitiveHeaders });
  assert.equal(head.status, 200);
  assert.equal(head.body, '');
  assert.equal(head.headers['set-cookie'], undefined);
  assert.equal(seen[1].method, 'HEAD');
  assert.equal(seen[1].headers.cookie, undefined);
  assert.equal(seen[1].headers.authorization, undefined);
  assert.equal(seen[1].headers['x-forwarded-host'], undefined);

  const api = await request(edgePort, '/api/cloud/services/hosting/v1/apps', { headers: sensitiveHeaders });
  assert.equal(api.status, 404);
  assert.equal(api.headers['set-cookie'], undefined);
  const mutation = await request(edgePort, sitePath, { method: 'POST', headers: sensitiveHeaders });
  assert.equal(mutation.status, 405);
  assert.equal(mutation.headers.allow, 'GET, HEAD');
  const wrongHost = await request(edgePort, sitePath, { headers: { ...sensitiveHeaders, host: 'spoofed.invalid', 'x-forwarded-host': settings.host } });
  assert.equal(wrongHost.status, 421);
  assert.equal(wrongHost.headers['set-cookie'], undefined);
  assert.equal(seen.length, 2, 'API, mutation, and wrong-host requests must not reach the private relay');
});

test('published edge refuses WebSocket upgrades without contacting the relay', async t => {
  let upstreamRequests = 0;
  const upstream = http.createServer((req, res) => { upstreamRequests++; res.end('unexpected'); });
  const upstreamPort = await listen(upstream);
  t.after(() => close(upstream));
  const edge = createPublishedEdge(settings, { host: '127.0.0.1', port: upstreamPort });
  const edgePort = await listen(edge);
  t.after(() => close(edge));

  const response = await rawUpgrade(edgePort);
  assert.match(response, /^HTTP\/1\.1 404 Not Found\r\n/);
  assert.equal(upstreamRequests, 0);
});
