'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { ingressOrigin, ingressOriginOption, ingressPath, requestIngressOrigin, rewriteHeaders, trustedIngressRequest } = require('./ingress-path.cjs');

test('published HA manifest: ingress_origin is optional (0.1.9), shown empty, never null', () => {
  for (const name of ['../config.yaml']) {
    const manifest = fs.readFileSync(path.join(__dirname, name), 'utf8');
    // Supervisor rejects a null option value even with "?" ("Missing required option") and a
    // url? type rejects "", so the optional field is str? with an empty default.
    assert.match(manifest, /options:\n(?:.|\n)*?  ingress_origin: ""\n/);
    assert.match(manifest, /schema:\n(?:.|\n)*?  ingress_origin: str\?(?:\n|$)/);
    assert.doesNotMatch(manifest, /ingress_origin: null/);
  }
});

test('ingress_origin option: empty is automatic, malformed is automatic with a notice', () => {
  for (const value of [undefined, null, '', '  ']) assert.deepEqual(ingressOriginOption(value), { origin: null, notice: null });
  assert.equal(ingressOriginOption('https://ha.example.test').origin.host, 'ha.example.test');
  for (const value of ['ha.example.test', 'https://ha.example.test/', 'https://u:secret@ha.example.test']) {
    const result = ingressOriginOption(value);
    assert.equal(result.origin, null);
    assert.equal(result.notice.key, 'ingress_origin');
    assert.equal(JSON.stringify(result.notice).includes('secret'), false);
  }
});

test('automatic HA origin: the request Host names it and a browser Origin must be that same host', () => {
  const request = headers => ({ headers });
  const prefix = '/api/hassio_ingress/token';
  assert.deepEqual(requestIngressOrigin(request({ host: 'ha.local:8123', origin: 'http://ha.local:8123' }), null),
    { origin: 'http://ha.local:8123', host: 'ha.local:8123', scheme: 'http', frame: "'self'" });
  assert.equal(requestIngressOrigin(request({ host: 'ha.example.test', origin: 'https://ha.example.test' }), null).scheme, 'https');
  assert.equal(requestIngressOrigin(request({ host: 'ha.example.test', 'x-forwarded-proto': 'https' }), null).origin, 'https://ha.example.test');
  assert.equal(requestIngressOrigin(request({ host: 'ha.example.test' }), null).origin, 'http://ha.example.test');
  assert.equal(trustedIngressRequest(request({ host: 'ha.example.test', 'x-ingress-path': prefix }), null), prefix);
  assert.equal(trustedIngressRequest(request({ host: 'ha.example.test', origin: 'https://ha.example.test', 'x-ingress-path': prefix }), null), prefix);
  for (const headers of [
    { host: 'ha.example.test', origin: 'https://evil.test', 'x-ingress-path': prefix },
    { host: 'ha.example.test', origin: 'https://ha.example.test:8443', 'x-ingress-path': prefix },
    { host: 'ha.example.test', origin: 'null', 'x-ingress-path': prefix },
    { host: 'ha.example.test', origin: 'https://ha.example.test/', 'x-ingress-path': prefix },
    { origin: 'https://ha.example.test', 'x-ingress-path': prefix },
    { host: 'bad host/x', 'x-ingress-path': prefix },
    { host: 'ha.example.test', 'x-ingress-path': '/fake' },
  ]) assert.equal(trustedIngressRequest(request(headers), null), null, JSON.stringify(headers));
  // A configured origin still wins over the request.
  const configured = ingressOrigin('https://ha.example.test');
  assert.equal(requestIngressOrigin(request({ host: 'evil.test' }), configured).origin, 'https://ha.example.test');
  assert.equal(requestIngressOrigin(request({}), configured).frame, 'https://ha.example.test');
});

test('require one exact canonical HA origin', () => {
  assert.deepEqual({ ...ingressOrigin('https://ha.example.test:8443') }, { origin: 'https://ha.example.test:8443', host: 'ha.example.test:8443', scheme: 'https' });
  for (const value of [undefined, '', 'ftp://ha.example.test', 'https://u:p@ha.example.test', 'https://ha.example.test/', 'https://ha.example.test/path', 'https://ha.example.test?q=1', 'https://ha.example.test/#x', 'HTTPS://ha.example.test']) {
    assert.throws(() => ingressOrigin(value), /ingress_origin/);
  }
});

test('trust ingress path but require configured Host and matching Origin when supplied', () => {
  const configured = ingressOrigin('https://ha.example.test');
  const request = headers => ({ headers });
  assert.equal(trustedIngressRequest(request({ host: 'ha.example.test', 'x-ingress-path': '/api/hassio_ingress/token' }), configured), '/api/hassio_ingress/token');
  assert.equal(trustedIngressRequest(request({ host: 'ha.example.test', origin: 'https://ha.example.test', 'x-ingress-path': '/api/hassio_ingress/token' }), configured), '/api/hassio_ingress/token');
  for (const headers of [
    { host: 'evil.test', 'x-ingress-path': '/api/hassio_ingress/token' },
    { host: 'ha.example.test', origin: 'http://ha.example.test', 'x-ingress-path': '/api/hassio_ingress/token' },
    { host: 'ha.example.test', origin: 'https://evil.test', 'x-ingress-path': '/api/hassio_ingress/token' },
    { host: 'ha.example.test' },
  ]) assert.equal(trustedIngressRequest(request(headers), configured), null);
});

test('accept only canonical HA ingress prefixes', () => {
  assert.equal(ingressPath('/api/hassio_ingress/abc-_123'), '/api/hassio_ingress/abc-_123');
  for (const value of [undefined, '', '//evil', '/api/hassio_ingress/a/../b', '/api/hassio_ingress/a%2Fb', '/api/hassio_ingress/a?x', ['/api/hassio_ingress/a']]) assert.equal(ingressPath(value), null);
});
test('scope session cookies and local redirects without rewriting external redirects', () => {
  const prefix = '/api/hassio_ingress/abc';
  const headers = { location: '/pair?next=%2F', 'set-cookie': ['omb=secret; Path=/; HttpOnly; SameSite=Lax', 'other=x; path=/; Secure', 'third=x; Path=/api'] };
  const result = rewriteHeaders(headers, prefix);
  assert.equal(result.location, prefix + '/pair?next=%2F');
  assert.deepEqual(result['set-cookie'], ['omb=secret; Path=/api/hassio_ingress/abc/; HttpOnly; SameSite=Lax', 'other=x; path=/api/hassio_ingress/abc/; Secure', 'third=x; Path=/api/hassio_ingress/abc/api']);
  assert.equal(headers.location, '/pair?next=%2F');
  for (const location of ['//evil.example/x', 'https://evil.example/x', 'relative']) assert.equal(rewriteHeaders({location}, prefix).location, location);
  assert.equal(rewriteHeaders(headers, null), headers);
  assert.deepEqual(rewriteHeaders(result, prefix), result);
});

test('replace only the exact known upstream framing policy on known SPA documents', () => {
  const upstream = { 'content-type': 'text/html; charset=utf-8', 'content-security-policy': "frame-ancestors 'none'", 'x-frame-options': 'DENY', 'referrer-policy': 'no-referrer' };
  const frame = { origin: 'https://ha.example.test', method: 'GET', path: '/', status: 200 };
  const result = rewriteHeaders(upstream, '/api/hassio_ingress/t', frame);
  assert.equal(result['content-security-policy'], 'frame-ancestors https://ha.example.test');
  assert.equal(result['x-frame-options'], undefined);
  assert.equal(result['referrer-policy'], 'no-referrer');
  assert.equal(upstream['content-security-policy'], "frame-ancestors 'none'");
  for (const path of ['/', '/index.html', '/pair', '/desktop-viewer']) {
    assert.equal(rewriteHeaders(upstream, '/api/hassio_ingress/t', { ...frame, path })['content-security-policy'], 'frame-ancestors https://ha.example.test');
  }

  for (const changed of [
    { ...frame, path: '/download' }, { ...frame, path: '/other-app' },
    { ...frame, status: 404 }, { ...frame, status: 301 }, { ...frame, status: 206 }, { ...frame, method: 'POST' },
  ]) assert.deepEqual(rewriteHeaders(upstream, '/api/hassio_ingress/t', changed), upstream);
  for (const headers of [
    { ...upstream, 'content-type': 'application/octet-stream' },
    { ...upstream, 'content-security-policy': "default-src 'self'; frame-ancestors 'none'" },
    { ...upstream, 'content-security-policy': ["frame-ancestors 'none'", "default-src 'self'"] },
    { ...upstream, 'x-frame-options': 'SAMEORIGIN' },
  ]) assert.deepEqual(rewriteHeaders(headers, '/api/hassio_ingress/t', frame), headers);
});

test('give the answer to a page revalidation the same framing policy as the page', () => {
  const { 'content-type': _type, ...untyped } = { 'content-type': 'text/html', 'content-security-policy': "frame-ancestors 'none'", 'x-frame-options': 'DENY', etag: 'W/"1-2"' };
  const revalidation = { origin: 'https://ha.example.test', method: 'GET', path: '/', status: 304 };
  for (const headers of [{ ...untyped, 'content-type': 'text/html' }, untyped]) {
    const result = rewriteHeaders(headers, '/api/hassio_ingress/t', revalidation);
    assert.equal(result['content-security-policy'], 'frame-ancestors https://ha.example.test');
    assert.equal(result['x-frame-options'], undefined);
    assert.equal(result.etag, 'W/"1-2"');
  }
  for (const [headers, frame] of [
    [{ ...untyped, 'content-type': 'application/octet-stream' }, revalidation],
    [untyped, { ...revalidation, path: '/download' }],
    [untyped, { ...revalidation, method: 'POST' }],
    [{ ...untyped, 'x-frame-options': 'SAMEORIGIN' }, revalidation],
    [untyped, { ...revalidation, status: 200 }],
  ]) assert.deepEqual(rewriteHeaders(headers, '/api/hassio_ingress/t', frame), headers);
});
