'use strict';
// 0.1.9: every add-on option is optional. Start the real launcher (as test-proxy.cjs does, with
// mock Unix-socket servers instead of the app) with options.json {} and with half-filled
// features, and check that it starts, serves HA Ingress with the automatic HA address and the
// pairing page, and leaves each incomplete feature off with one log line.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const { EventEmitter } = require('node:events');

const PREFIX = '/api/hassio_ingress/test-token';

async function startLauncher(options, env = {}) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'woowbot-options-'));
  const servers = [];
  const logs = [];
  let appEnv;
  function fakeSpawn(_cmd, _args, opts) {
    appEnv = opts.env;
    const child = new EventEmitter();
    child.kill = () => {};
    for (const socket of [opts.env.OMB_TUNNEL_SOCKET, opts.env.OMB_WEBHOOK_SOCKET]) {
      const server = http.createServer((req, res) => {
        if (req.url === '/') {
          res.writeHead(200, { 'content-type': 'text/html', 'content-security-policy': "frame-ancestors 'none'", 'x-frame-options': 'DENY' });
          res.end('<!doctype html>'); return;
        }
        res.setHeader('content-type', 'application/json');
        res.end(JSON.stringify({ url: req.url, headers: req.headers }));
      });
      server.listen(socket);
      servers.push(server);
    }
    return child;
  }
  let source = fs.readFileSync(path.join(__dirname, 'launcher.cjs'), 'utf8');
  const replacements = [
    ["const { parseManagedMcp, startManagedMcpSync } = require('./managed-mcp.cjs');",
      "const parseManagedMcp = () => []; const startManagedMcpSync = () => ({ done: Promise.resolve({ changes: [] }), cancel() {} });"],
    ["const { spawn, execFileSync } = require('node:child_process');", 'const spawn = fakeSpawn; const execFileSync = () => { throw new Error("unexpected ownership repair"); };'],
    ["JSON.parse(fs.readFileSync('/data/options.json', 'utf8'))", 'JSON.parse(testOptions)'],
    ["fs.readFileSync('/etc/passwd', 'utf8')", "'maus:x:1000:1000::/data:/bin/sh'"],
    ["  fs.chownSync('/data', Number(uid), Number(gid));", ''],
    ["const statePath = '/data/.openmausbot';", 'const statePath = testRoot + "/state";'],
    ["fs.mkdtempSync('/tmp/omb-edge-')", "fs.mkdtempSync(testRoot + '/edge-')"],
    ['  fs.chownSync(run, Number(uid), Number(gid));', ''],
    ['  process.setgid(Number(gid));', ''], ['  process.setuid(Number(uid));', ''],
    ["  edge.listen(8080, '0.0.0.0');", "  globalThis.testEdge = edge; edge.listen(0, '127.0.0.1');"],
    ["  ingress.listen(8099, '0.0.0.0');", "  globalThis.testIngress = ingress; ingress.listen(0, '127.0.0.1');"],
  ];
  for (const [from, to] of replacements) {
    assert.ok(source.includes(from), `launcher.cjs changed: ${from}`);
    source = source.replace(from, to);
  }
  source = source.replaceAll('172.30.32.2', '127.0.0.2');
  let exited = null;
  const fakeProcess = { env: { PATH: process.env.PATH, ...env }, on() {}, exit(code) { exited = code; }, exitCode: 0 };
  const record = level => (...parts) => logs.push(`${level} ${parts.join(' ')}`);
  const ctx = { require, process: fakeProcess, URL, setTimeout, fakeSpawn, testRoot: root, testOptions: JSON.stringify(options),
    console: { log: record('log'), warn: record('warn'), error: record('error') } };
  vm.runInNewContext(source, ctx);
  assert.equal(exited, null, `launcher exited: ${logs.join(' | ')}`);
  assert.ok(ctx.testEdge && ctx.testIngress, `launcher did not start: ${logs.join(' | ')}`);
  await Promise.all([ctx.testEdge, ctx.testIngress, ...servers].map(s => s.listening ? Promise.resolve() : new Promise(r => s.once('listening', r))));
  const ingress = (route, headers = {}, method = 'GET') => new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', localAddress: '127.0.0.2', port: ctx.testIngress.address().port, path: route, method,
      headers: { host: 'ha.local:8123', 'x-ingress-path': PREFIX, ...headers } }, res => {
      let body = ''; res.on('data', d => body += d); res.on('end', () => resolve({ status: res.statusCode, headers: res.headers, body }));
    });
    req.on('error', reject);
    req.end();
  });
  return {
    appEnv, logs, ingress,
    close() {
      for (const s of [ctx.testEdge, ctx.testIngress]) { s.closeAllConnections(); s.close(); }
      for (const s of servers) s.close();
      fs.rmSync(root, { recursive: true, force: true });
    },
  };
}

test('options.json {}: the add-on starts, HA Ingress uses the automatic HA address, the pairing page loads', async () => {
  const run = await startLauncher({});
  try {
    assert.equal(run.appEnv.OMB_PUBLIC_URL, '');
    assert.equal(run.appEnv.OMB_OPENAI_COMPAT_MAX_TOKENS, '32000');
    assert.equal(run.appEnv.WOOWTECH_ANDROID_PUSH, '0');
    assert.equal(run.appEnv.OMB_SIGNIN_RELAY_URL, '');
    assert.equal(Object.hasOwn(run.appEnv, 'WOOWTECHBOT_OPTION_NOTICES'), false);
    assert.deepEqual(run.logs.filter(line => line.startsWith('warn') || line.startsWith('error')), []);
    assert.ok(run.logs.includes('log settings: ingress_origin is empty; the HA address is taken from each Ingress request'));

    const api = await run.ingress('/api/check');
    assert.equal(api.status, 200);
    const forwarded = JSON.parse(api.body).headers;
    assert.equal(forwarded['x-forwarded-host'], 'ha.local:8123');
    assert.equal(forwarded['x-forwarded-proto'], 'http');
    const viaHttps = JSON.parse((await run.ingress('/api/check', { origin: 'https://ha.local:8123' })).body).headers;
    assert.equal(viaHttps['x-forwarded-proto'], 'https');
    assert.equal((await run.ingress('/api/check', { origin: 'https://evil.test' })).status, 403);
    assert.equal((await run.ingress('/api/check', { 'x-ingress-path': '/fake' })).status, 403);

    const page = await run.ingress('/');
    assert.equal(page.status, 200);
    assert.equal(page.headers['content-security-policy'], "frame-ancestors 'self'");
    assert.equal(page.headers['x-frame-options'], undefined);

    const portal = await run.ingress('/_woowtechbot/');
    assert.equal(portal.status, 200);
    assert.match(portal.headers['content-security-policy'], /frame-ancestors 'self'$/);
    assert.match(portal.body, /未啟用的選用功能/);
    const status = await run.ingress('/_woowtechbot/api/status', { 'x-woow-action': 'pairing' });
    assert.equal(status.status, 401);
  } finally { run.close(); }
});

test('the shipped defaults start the same way', async () => {
  const manifest = fs.readFileSync(path.join(__dirname, '..', 'config.yaml'), 'utf8');
  const defaults = {};
  for (const line of manifest.slice(manifest.indexOf('\noptions:\n') + 10, manifest.indexOf('\nschema:\n')).split('\n')) {
    const match = /^  ([a-z_]+): (.*)$/.exec(line);
    if (match) defaults[match[1]] = JSON.parse(match[2]);
  }
  const run = await startLauncher(defaults);
  try {
    assert.deepEqual(run.logs.filter(line => line.startsWith('warn') || line.startsWith('error')), []);
    assert.equal((await run.ingress('/api/check')).status, 200);
  } finally { run.close(); }
});

test('switched on but half-filled: the add-on starts, each feature is off with one line, no value is logged', async () => {
  const inherited = JSON.stringify([{ key: 'public_url', feature: '手機可連線的服務網址', reason: 'r', log: 'logged by supervisor.cjs' }]);
  const secrets = ['sk-secret-token', 'private-relay.example', 'not-an-email-secret'];
  const run = await startLauncher({
    public_url: 'https://bot.example.test/path?key=sk-secret-token',
    ingress_origin: 'https://ha.local:8123/',
    android_push_enabled: true, android_push_relay_url: '',
    signin_relay_url: 'https://private-relay.example/api/woowtechbot/signin-mail',
    llm_gw_enabled: true,
    first_admin_email: 'not-an-email-secret',
  }, { WOOWTECHBOT_OPTION_NOTICES: inherited });
  try {
    const warned = run.logs.filter(line => line.startsWith('warn'));
    assert.deepEqual(warned.map(line => /^warn settings: ([a-z_]+) is off: /.exec(line)?.[1]).sort(),
      ['android_push', 'first_admin_email', 'ingress_origin', 'llm_gw', 'signin_relay']);
    for (const secret of secrets) assert.equal(run.logs.join('\n').includes(secret), false, secret);
    assert.equal(run.appEnv.OMB_PUBLIC_URL, '');
    assert.equal(run.appEnv.WOOWTECH_ANDROID_PUSH, '0');
    assert.equal(run.appEnv.OMB_SIGNIN_RELAY_URL, '');
    assert.equal(Object.hasOwn(run.appEnv, 'WOOWTECHBOT_OPTION_NOTICES'), false);
    // A malformed ingress_origin falls back to the automatic HA address.
    assert.equal((await run.ingress('/api/check')).status, 200);
  } finally { run.close(); }
});
