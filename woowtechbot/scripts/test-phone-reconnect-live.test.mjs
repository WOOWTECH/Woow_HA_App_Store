import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { mkdtemp, readFile, lstat, rm, access } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { spawn } from 'node:child_process';
import { runPhoneReconnect } from './test-phone-reconnect-live.mjs';

// This server is an independent synthetic contract fixture, never a phone or HA.
const credential = `omb_pair_${'A'.repeat(43)}`;
const token = `omb_sess_${'B'.repeat(43)}`;
const environment = 'synthetic-environment-do-not-log';
const deviceId = 'synthetic-device-do-not-log';
const privateText = 'synthetic-private-event-do-not-log';
const revoked = 'unauthorized: this session has expired or was revoked; pair this device again';
const streamId = '1234abcd';
const botOrigin = 'https://bot.example.test';

// Live mode has no built-in host: its only allowed origin is BOT_ORIGIN, set per test here.
async function withBotOrigin(value, body) {
  const saved = process.env.BOT_ORIGIN;
  if (value === undefined) delete process.env.BOT_ORIGIN; else process.env.BOT_ORIGIN = value;
  try { return await body(); } finally {
    if (saved === undefined) delete process.env.BOT_ORIGIN; else process.env.BOT_ORIGIN = saved;
  }
}

async function fixture(t, options = {}) {
  const directory = await mkdtemp(join(tmpdir(), 'phone-reconnect-fixture-'));
  const recoveryFile = join(directory, 'recovery.json');
  const state = { alive: false, label: '', sessionReads: 0, streams: 0, pairs: 0, logouts: 0, requests: [], closedStreams: 0 };
  const timers = new Set();
  const server = http.createServer(async (req, res) => {
    const url = new URL(req.url, 'http://127.0.0.1');
    state.requests.push({ method: req.method, path: req.url, auth: req.headers.authorization, origin: req.headers.origin, cookie: req.headers.cookie, cursor: req.headers['last-event-id'] });
    const json = (status, body) => { res.writeHead(status, { 'content-type': 'application/json' }); res.end(JSON.stringify(body)); };
    const signed = req.headers.authorization === `Bearer ${token}`;
    if (url.pathname === '/api/health') {
      if (options.redirect) { res.writeHead(302, { location: `https://invalid.example/${privateText}` }); res.end(); return; }
      return json(200, { app: options.wrongHealth ? 'other' : 'openmausbot', privateText });
    }
    if (url.pathname === '/api/pair') {
      const chunks = []; for await (const chunk of req) chunks.push(chunk);
      const body = JSON.parse(Buffer.concat(chunks).toString());
      assert.equal(body.credential, credential);
      assert.equal(req.headers.origin, undefined);
      if (state.label) assert.equal(body.deviceName, state.label);
      state.label = body.deviceName; state.alive = true; state.pairs += 1;
      if (options.dropPairResponse && state.pairs === 1) { res.destroy(); return; }
      return json(200, { ...(options.missingPairToken ? {} : { token }), device: { id: deviceId, name: state.label }, serverName: 'synthetic' });
    }
    if (!signed || !state.alive) {
      if (!signed && url.pathname === '/api/auth/session' && options.anonymousAllowed) return json(200, { kind: 'loopback' });
      if (signed && !state.alive && options.gatewayAfterLogout) {
        res.writeHead(403, { 'content-type': 'text/html' }); res.end(privateText); return;
      }
      if (signed && !state.alive && url.pathname === '/api/events' && options.streamAfterLogout) {
        res.writeHead(200, { 'content-type': 'text/event-stream' }); res.end('data: {"kind":"ping"}\n\n'); return;
      }
      return json(signed ? 401 : 403, { error: signed ? revoked : 'forbidden: pair this device', privateText });
    }
    if (url.pathname === '/api/auth/session') {
      state.sessionReads += 1;
      return json(200, {
        kind: options.loopback ? 'loopback' : 'session', via: options.cookieSession ? 'cookie' : 'bearer',
        id: options.sessionDrift && state.sessionReads === 2 ? 'different' : deviceId,
        label: state.label, environmentId: options.wrongEnvironment ? 'other' : environment,
        scopes: ['client'], expiresAt: options.expired ? 1 : Date.now() + 86_400_000, privateText,
      });
    }
    if (url.pathname === '/api/auth/logout') {
      state.logouts += 1;
      if (!options.noopLogout) state.alive = false;
      if (options.dropLogoutResponse) { res.destroy(); return; }
      return json(200, { ok: true });
    }
    if (url.pathname === '/api/events') {
      const number = state.streams++;
      const supplied = options.ignoreHeader ? url.searchParams.get('since') : req.headers['last-event-id'] ?? url.searchParams.get('since');
      let resumed = typeof supplied === 'string' && supplied.startsWith(`${streamId}:`);
      if (number === 1 && options.resumeFalse) resumed = false;
      if (number === 2 && options.queryResumeFalse) resumed = false;
      if (number === 3 && options.foreignResumeTrue) resumed = true;
      if (options.sseHtml) { res.writeHead(200, { 'content-type': 'text/html' }); res.end(privateText); return; }
      res.writeHead(200, { 'content-type': 'text/event-stream' });
      const hello = { kind: 'hello', cursor: options.invalidCursor ? 'invalid' : `${streamId}:7`, resumed };
      if (options.malformedFrame) res.write('data: {broken\n\n');
      else if (!options.missingHello) res.write(`data: ${JSON.stringify(hello)}\n\n`);
      if (options.closeEarly) { res.end(); return; }
      const timer = setInterval(() => {
        if (options.commentsOnly || (options.noReconnectPing && number === 1)) res.write(': keepalive\n\n');
        else res.write('data: {"kind":"ping"}\r\n\r\n');
      }, 8);
      timers.add(timer);
      res.on('close', () => { clearInterval(timer); timers.delete(timer); state.closedStreams += 1; });
      return;
    }
    json(404, { error: 'not found', privateText });
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const config = {
    mode: 'synthetic', target: `http://127.0.0.1:${server.address().port}`,
    expectedEnvironmentId: environment, pairingCredential: credential, recoveryFile,
    idleMs: 40, disconnectedMs: 25, livenessMs: 70, requestTimeoutMs: 150,
  };
  t.after(async () => {
    for (const timer of timers) clearInterval(timer);
    server.closeAllConnections();
    await new Promise(resolve => server.close(resolve));
    await rm(directory, { recursive: true, force: true });
  });
  return { config, state, options, recoveryFile };
}

function redacted(report) {
  const serialized = JSON.stringify(report);
  for (const secret of [credential, token, environment, deviceId, privateText]) assert(!serialized.includes(secret));
  assert.equal(report.nativeMobileAcceptance, 'NOT_TESTED');
  assert.notEqual(report.result, 'PASS_PROTOCOL_ONLY');
}

test('synthetic only: endpoint, retained session, real socket disconnect/resume and revoked bearer/SSE', async t => {
  const f = await fixture(t);
  const report = await runPhoneReconnect(f.config);
  assert.equal(report.result, 'PASS_SYNTHETIC_ONLY', JSON.stringify(report));
  assert.equal(report.evidenceClass, 'synthetic/protocol-fixture');
  assert.equal(report.cleanup.status, 'CONFIRMED_REVOKED');
  assert.equal(report.cleanup.bearerRejected, true);
  assert.equal(report.cleanup.streamRejected, true);
  assert.equal(report.checks.header_resume.metrics.headerPreferredOverConflictingQuery, true);
  assert(report.checks.connected_idle.metrics.observedMs >= f.config.idleMs);
  assert(report.checks.disconnected_idle.metrics.observedMs >= f.config.disconnectedMs);
  assert.equal(f.state.pairs, 1);
  assert.equal(f.state.logouts, 1);
  assert.equal(f.state.alive, false);
  assert.equal(f.state.streams, 4);
  assert(f.state.closedStreams >= 3);
  assert(f.state.requests.every(req => !req.path.includes(token) && !req.path.includes(credential) && !req.cookie && !req.origin));
  assert(f.state.requests.every(req => ['/api/health', '/api/auth/session', '/api/events', '/api/pair', '/api/auth/logout'].some(path => req.path.split('?')[0] === path)));
  await assert.rejects(access(f.recoveryFile));
  redacted(report);
});

const cases = [
  ['wrongHealth', 'PUBLIC_APP_HEALTH_INVALID'],
  ['redirect', 'REDIRECT_REFUSED'],
  ['anonymousAllowed', 'ANONYMOUS_ACCESS_NOT_DENIED'],
  ['wrongEnvironment', 'HA_ENVIRONMENT_MISMATCH'],
  ['loopback', 'NATIVE_BEARER_SESSION_REQUIRED'],
  ['cookieSession', 'NATIVE_BEARER_SESSION_REQUIRED'],
  ['expired', 'SESSION_EXPIRY_INVALID'],
  ['sessionDrift', 'SESSION_IDENTITY_CHANGED'],
  ['sseHtml', 'SSE_CONTENT_TYPE_REQUIRED'],
  ['missingHello', 'SSE_HELLO_REQUIRED'],
  ['malformedFrame', 'SSE_JSON_INVALID'],
  ['invalidCursor', 'SSE_CURSOR_INVALID'],
  ['closeEarly', 'SSE_CLOSED_EARLY'],
  ['commentsOnly', 'SSE_LIVENESS_TIMEOUT'],
  ['resumeFalse', 'SSE_RESUME_MISMATCH'],
  ['ignoreHeader', 'SSE_RESUME_MISMATCH'],
  ['queryResumeFalse', 'SSE_RESUME_MISMATCH'],
  ['foreignResumeTrue', 'SSE_RESUME_MISMATCH'],
  ['noReconnectPing', 'SSE_LIVENESS_TIMEOUT'],
  ['noopLogout', 'REVOCATION_NOT_PROVEN'],
  ['gatewayAfterLogout', 'JSON_CONTENT_TYPE_REQUIRED'],
  ['streamAfterLogout', 'JSON_CONTENT_TYPE_REQUIRED'],
];

for (const [option, code] of cases) test(`rejects synthetic failure: ${option}`, async t => {
  const f = await fixture(t, { [option]: true });
  const report = await runPhoneReconnect(f.config);
  assert.equal(report.result, 'FAIL');
  assert.equal(report.failure.code, code, JSON.stringify(report));
  if (['noopLogout', 'gatewayAfterLogout', 'streamAfterLogout', 'loopback', 'cookieSession'].includes(option)) {
    assert.equal(report.cleanup.recoveryRetained, true);
    assert.equal((await lstat(f.recoveryFile)).mode & 0o777, 0o600);
  } else if (f.state.pairs) assert.equal(report.cleanup.status, 'CONFIRMED_REVOKED', JSON.stringify(report));
  redacted(report);
});

test('pair response loss is a failure; same attempt is recovered only to revoke its test session', async t => {
  const f = await fixture(t, { dropPairResponse: true });
  const report = await runPhoneReconnect(f.config);
  assert.equal(report.result, 'FAIL');
  assert.equal(report.cleanup.status, 'CONFIRMED_REVOKED', JSON.stringify(report));
  assert.equal(f.state.pairs, 2);
  assert.equal(f.state.alive, false);
  redacted(report);
});

test('logout response loss needs rejection evidence, not an acknowledgement', async t => {
  const f = await fixture(t, { dropLogoutResponse: true });
  const report = await runPhoneReconnect(f.config);
  assert.equal(report.result, 'PASS_SYNTHETIC_ONLY', JSON.stringify(report));
  assert.equal(report.cleanup.logoutAcknowledged, false);
  assert.equal(report.cleanup.status, 'CONFIRMED_REVOKED');
  redacted(report);
});

test('missing native token cannot pass; recovery file supports a separate cleanup invocation', async t => {
  const f = await fixture(t, { missingPairToken: true });
  const failed = await runPhoneReconnect(f.config);
  assert.equal(failed.result, 'FAIL');
  assert.equal(failed.cleanup.status, 'UNCONFIRMED_PARENT_ACTION_REQUIRED');
  const recovery = JSON.parse(await readFile(f.recoveryFile, 'utf8'));
  f.options.missingPairToken = false;
  const cleaned = await runPhoneReconnect(recovery);
  assert.equal(cleaned.result, 'PASS_CLEANUP_ONLY', JSON.stringify(cleaned));
  assert.equal(f.state.alive, false);
  await assert.rejects(access(f.recoveryFile));
  redacted(failed); redacted(cleaned);
});

test('SIGTERM-style abort still revokes only its newly issued session', async t => {
  const f = await fixture(t);
  const controller = new AbortController();
  const report = await runPhoneReconnect(f.config, { signal: controller.signal, onStage: stage => { if (stage === 'connected_idle') controller.abort(); } });
  assert.equal(report.result, 'FAIL');
  assert.equal(report.failure.code, 'INTERRUPTED');
  assert.equal(report.cleanup.status, 'CONFIRMED_REVOKED');
  redacted(report);
});

test('live requires public TLS origin, independent HA identity, new credential and sufficient idle duration', () => withBotOrigin(botOrigin, async () => {
  const base = { expectedEnvironmentId: environment, pairingCredential: credential, recoveryFile: '/tmp/not-created-phone-test.json' };
  for (const input of [
    { ...base, target: 'http://127.0.0.1:1234' },
    { ...base, target: 'https://invalid.example' },
    { ...base, expectedEnvironmentId: undefined },
    { ...base, pairingCredential: undefined, sessionToken: token },
    { ...base, idleMs: 1 },
    { ...base, disconnectedMs: 1 },
    { ...base, mode: 'synthetic', target: botOrigin },
  ]) {
    const report = await runPhoneReconnect(input);
    assert.equal(report.result, 'FAIL');
    assert.equal(report.failure.stage, 'input');
    redacted(report);
  }
}));

test('live mode takes its only allowed origin from BOT_ORIGIN and has no built-in host', async () => {
  const base = { expectedEnvironmentId: environment, pairingCredential: credential, recoveryFile: '/tmp/not-created-phone-test.json' };
  for (const value of [undefined, '', 'not a url', 'http://bot.example.test', 'https://user:pw@bot.example.test', 'https://bot.example.test/path']) {
    await withBotOrigin(value, async () => {
      const report = await runPhoneReconnect(base);
      assert.equal(report.result, 'FAIL');
      assert.deepEqual(report.failure, { stage: 'input', code: 'INPUT_BOT_ORIGIN_REQUIRED' });
    });
  }
  await withBotOrigin(botOrigin, async () => {
    for (const target of ['https://other.example.test', 'https://bot.example.test:8443', 'http://127.0.0.1:1234']) {
      const report = await runPhoneReconnect({ ...base, target });
      assert.equal(report.result, 'FAIL');
      assert.deepEqual(report.failure, { stage: 'input', code: 'INPUT_TARGET_REFUSED' });
    }
  });
});

test('CLI never echoes secret argv or malformed input', async () => {
  const script = new URL('./test-phone-reconnect-live.mjs', import.meta.url).pathname;
  const run = args => new Promise((resolve, reject) => {
    const child = spawn(process.execPath, [script, ...args], { stdio: ['pipe', 'pipe', 'pipe'], env: { PATH: process.env.PATH } });
    let out = '', err = '';
    child.stdout.on('data', chunk => { out += chunk; }); child.stderr.on('data', chunk => { err += chunk; });
    child.on('error', reject); child.on('exit', code => resolve({ code, out, err }));
    child.stdin.end(privateText);
  });
  for (const args of [[token], []]) {
    const result = await run(args);
    assert.equal(result.code, 1);
    assert(!result.out.includes(token) && !result.err.includes(token));
    assert(!result.out.includes(privateText) && !result.err.includes(privateText));
    assert.equal(JSON.parse(result.out).result, 'FAIL');
  }
});
