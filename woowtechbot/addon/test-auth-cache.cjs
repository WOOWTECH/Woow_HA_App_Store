'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const { once } = require('node:events');
const { isAuthCachePath, rewriteAuthCacheHeaders } = require('./auth-cache.cjs');

async function listen(server) {
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  return server.address().port;
}

function get(port, path) {
  return new Promise((resolve, reject) => {
    const request = http.get({ host: '127.0.0.1', port, path }, response => {
      response.resume();
      response.on('end', () => resolve(response));
    });
    request.on('error', reject);
  });
}

test('identifies auth descendants and exact pair route while excluding lookalikes', () => {
  for (const path of ['/api/auth', '/api/auth?next=1', '/api/auth/session', '/api/auth/email/code?x=1', '/api/pair', '/api/pair?from=login']) {
    assert.equal(isAuthCachePath(path), true, path);
  }
  for (const path of ['/api/authentic', '/api/authentic/session', '/api/pairing', '/api/pairing?x=1', '/api/pairs', '/other/api/auth/session', undefined]) {
    assert.equal(isAuthCachePath(path), false, String(path));
  }
});

test('rewrites cache-control case-insensitively without mutating headers', () => {
  const upstream = { 'Cache-Control': 'private, max-age=600', 'cAcHe-CoNtRoL': 'public', vary: 'accept' };
  const rewritten = rewriteAuthCacheHeaders(upstream, '/api/auth/session?x=1');
  assert.deepEqual(rewritten, { vary: 'accept', 'cache-control': 'no-store' });
  assert.deepEqual(upstream, { 'Cache-Control': 'private, max-age=600', 'cAcHe-CoNtRoL': 'public', vary: 'accept' });
  assert.equal(rewriteAuthCacheHeaders(upstream, '/api/authentic'), upstream);
});

test('local proxy applies no-store across success, errors, and redirects, preserving lookalikes', async t => {
  const upstream = http.createServer((req, res) => {
    const status = Number(new URL(req.url, 'http://upstream.test').searchParams.get('status') || 200);
    const headers = { 'Cache-Control': 'private, max-age=600', 'Content-Type': 'text/plain' };
    if (status >= 300 && status < 400) headers.Location = '/login-destination';
    res.writeHead(status, headers);
    res.end(`upstream ${status}`);
  });
  const upstreamPort = await listen(upstream);
  t.after(() => new Promise(resolve => upstream.close(resolve)));

  const proxy = http.createServer((req, res) => {
    const forward = http.request({ host: '127.0.0.1', port: upstreamPort, path: req.url, method: req.method }, response => {
      res.writeHead(response.statusCode, rewriteAuthCacheHeaders(response.headers, req.url));
      response.pipe(res);
    });
    forward.on('error', () => { res.writeHead(502); res.end(); });
    req.pipe(forward);
  });
  const proxyPort = await listen(proxy);
  t.after(() => new Promise(resolve => proxy.close(resolve)));

  for (const route of ['/api/auth?status=200', '/api/auth/session?status=400', '/api/auth/email/verify?status=500', '/api/pair?status=302']) {
    const response = await get(proxyPort, route);
    assert.equal(response.statusCode, Number(new URL(route, 'http://proxy.test').searchParams.get('status')));
    assert.equal(response.headers['cache-control'], 'no-store', route);
    assert.equal(response.rawHeaders.filter((value, index) => index % 2 === 0 && value.toLowerCase() === 'cache-control').length, 1, route);
    if (response.statusCode === 302) assert.equal(response.headers.location, '/login-destination');
  }

  for (const route of ['/api/authentic?status=200', '/api/pairing?status=404']) {
    const response = await get(proxyPort, route);
    assert.equal(response.statusCode, Number(new URL(route, 'http://proxy.test').searchParams.get('status')));
    assert.equal(response.headers['cache-control'], 'private, max-age=600', route);
  }
});
