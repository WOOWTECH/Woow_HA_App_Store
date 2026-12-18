import http from 'node:http';
import https from 'node:https';
import { randomUUID } from 'node:crypto';
import { open, rename, unlink, lstat, readFile } from 'node:fs/promises';
import { isAbsolute } from 'node:path';
import { pathToFileURL } from 'node:url';
import { performance } from 'node:perf_hooks';
import { setTimeout as delay } from 'node:timers/promises';

// Live mode talks to exactly one public origin: the bot under test, named by the caller in BOT_ORIGIN
// (an https origin with no path, query or credentials). No host is built in.
function publicOrigin() {
  try {
    const url = new URL(process.env.BOT_ORIGIN ?? '');
    const plain = url.protocol === 'https:' && !url.username && !url.password && url.pathname === '/' && !url.search && !url.hash;
    return plain ? url.origin : undefined;
  } catch { return undefined; }
}
const UPSTREAM = 'b832de78c43c8d76e92d6f50fb1a8d33be364480';
const REVOKED_ERROR = 'unauthorized: this session has expired or was revoked; pair this device again';
const LABEL = /^ha-phone-reconnect-[0-9a-f-]{36}$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const TOKEN = /^omb_sess_[A-Za-z0-9_-]{43}$/;
const CREDENTIAL = /^omb_pair_[A-Za-z0-9_-]{43}$/;
const MAX_BODY = 1_048_576;
const STAGES = [
  'public_health', 'anonymous_session_denied', 'anonymous_stream_denied', 'phone_pair_contract',
  'session_identity', 'connected_idle', 'disconnected_idle', 'session_retained',
  'header_resume', 'query_resume', 'foreign_cursor_snapshot_required',
];

class ProbeError extends Error {
  constructor(code) { super(code); this.code = code; }
}
const requireThat = (condition, code) => { if (!condition) throw new ProbeError(code); };
const record = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const errorCode = error => error instanceof ProbeError ? error.code : 'INTERNAL_ERROR';
const jsonType = headers => /^application\/json\b/i.test(headers['content-type'] || '');
const streamType = headers => /^text\/event-stream\b/i.test(headers['content-type'] || '');
const cancelled = signal => requireThat(!signal?.aborted, 'INTERRUPTED');

function integer(value, fallback, min, max) {
  const chosen = value === undefined ? fallback : value;
  requireThat(Number.isSafeInteger(chosen) && chosen >= min && chosen <= max, 'INPUT_DURATION_INVALID');
  return chosen;
}

function configuration(input) {
  requireThat(record(input), 'INPUT_JSON_OBJECT_REQUIRED');
  const mode = input.mode ?? 'live';
  requireThat(mode === 'live' || mode === 'synthetic', 'INPUT_MODE_INVALID');
  const synthetic = mode === 'synthetic';
  const publicTarget = synthetic ? undefined : publicOrigin();
  requireThat(synthetic || publicTarget !== undefined, 'INPUT_BOT_ORIGIN_REQUIRED');
  let target;
  try { target = new URL(input.target ?? publicTarget); } catch { throw new ProbeError('INPUT_TARGET_INVALID'); }
  requireThat(!target.username && !target.password && target.pathname === '/' && !target.search && !target.hash, 'INPUT_TARGET_INVALID');
  requireThat(synthetic
    ? target.protocol === 'http:' && target.hostname === '127.0.0.1' && Boolean(target.port)
    : target.origin === publicTarget, 'INPUT_TARGET_REFUSED');
  requireThat(typeof input.expectedEnvironmentId === 'string' && /^[A-Za-z0-9_.:-]{1,200}$/.test(input.expectedEnvironmentId), 'INPUT_HA_IDENTITY_REQUIRED');
  requireThat(typeof input.recoveryFile === 'string' && isAbsolute(input.recoveryFile), 'INPUT_RECOVERY_FILE_REQUIRED');
  const action = input.action ?? 'run';
  requireThat(action === 'run' || action === 'cleanup', 'INPUT_ACTION_INVALID');
  if (action === 'run') {
    requireThat(CREDENTIAL.test(input.pairingCredential ?? ''), 'INPUT_FRESH_PHONE_CREDENTIAL_REQUIRED');
    requireThat(input.sessionToken === undefined && input.testLabel === undefined && input.pairRequestId === undefined, 'INPUT_EXISTING_SESSION_REFUSED');
  } else {
    requireThat(LABEL.test(input.testLabel ?? '') && UUID.test(input.pairRequestId ?? ''), 'INPUT_TEST_SESSION_REQUIRED');
    requireThat(input.sessionToken === undefined || TOKEN.test(input.sessionToken), 'INPUT_TOKEN_INVALID');
    requireThat(CREDENTIAL.test(input.pairingCredential ?? ''), 'INPUT_FRESH_PHONE_CREDENTIAL_REQUIRED');
  }
  return {
    mode, synthetic, target: target.origin, action,
    expectedEnvironmentId: input.expectedEnvironmentId,
    pairingCredential: input.pairingCredential, recoveryFile: input.recoveryFile,
    testLabel: action === 'run' ? `ha-phone-reconnect-${randomUUID()}` : input.testLabel,
    pairRequestId: action === 'run' ? randomUUID() : input.pairRequestId,
    sessionToken: input.sessionToken,
    idleMs: integer(input.idleMs, 65_000, synthetic ? 1 : 45_000, 3_600_000),
    disconnectedMs: integer(input.disconnectedMs, 45_000, synthetic ? 1 : 40_000, 3_600_000),
    livenessMs: synthetic ? integer(input.livenessMs, 40_000, 10, 60_000) : 40_000,
    requestTimeoutMs: integer(input.requestTimeoutMs, 15_000, synthetic ? 10 : 1_000, 60_000),
  };
}

function connect(config, path, { method = 'GET', token, body, lastEventId, signal } = {}) {
  cancelled(signal);
  const url = new URL(path, config.target);
  requireThat(url.origin === config.target && path.startsWith('/api/'), 'REQUEST_TARGET_REFUSED');
  return new Promise((resolve, reject) => {
    const payload = body === undefined ? undefined : JSON.stringify(body);
    const transport = config.synthetic ? http : https;
    const req = transport.request(url, {
      method, agent: false, rejectUnauthorized: true,
      headers: {
        accept: path.startsWith('/api/events') ? 'text/event-stream, application/json' : 'application/json',
        ...(token ? { authorization: `Bearer ${token}` } : {}),
        ...(lastEventId ? { 'last-event-id': lastEventId } : {}),
        ...(payload ? { 'content-type': 'application/json', 'content-length': Buffer.byteLength(payload) } : {}),
      },
    });
    const fail = code => req.destroy(new ProbeError(code));
    const timer = setTimeout(() => fail('REQUEST_TIMEOUT'), config.requestTimeoutMs);
    const onAbort = () => fail('INTERRUPTED');
    signal?.addEventListener('abort', onAbort, { once: true });
    const detach = () => { clearTimeout(timer); signal?.removeEventListener('abort', onAbort); };
    req.once('error', error => { detach(); reject(error instanceof ProbeError ? error : new ProbeError('TRANSPORT_ERROR')); });
    req.once('response', res => {
      detach();
      if (!config.synthetic && !res.socket.authorized) {
        res.destroy(); reject(new ProbeError('TLS_NOT_VERIFIED')); return;
      }
      if (res.statusCode >= 300 && res.statusCode < 400) {
        res.destroy(); reject(new ProbeError('REDIRECT_REFUSED')); return;
      }
      resolve(res);
    });
    req.end(payload);
  });
}

async function jsonResponse(config, path, options = {}) {
  const res = await connect(config, path, options);
  const timer = setTimeout(() => res.destroy(new ProbeError('RESPONSE_TIMEOUT')), config.requestTimeoutMs);
  const onAbort = () => res.destroy(new ProbeError('INTERRUPTED'));
  options.signal?.addEventListener('abort', onAbort, { once: true });
  let bytes = 0;
  const chunks = [];
  try {
    requireThat(jsonType(res.headers), 'JSON_CONTENT_TYPE_REQUIRED');
    for await (const chunk of res) {
      bytes += chunk.length;
      requireThat(bytes <= MAX_BODY, 'RESPONSE_TOO_LARGE');
      chunks.push(chunk);
    }
    let data;
    try { data = JSON.parse(Buffer.concat(chunks).toString('utf8')); } catch { throw new ProbeError('RESPONSE_JSON_INVALID'); }
    requireThat(record(data), 'RESPONSE_JSON_OBJECT_REQUIRED');
    return { status: res.statusCode, data };
  } catch (error) {
    throw error instanceof ProbeError ? error : new ProbeError('RESPONSE_INTERRUPTED');
  } finally {
    clearTimeout(timer);
    options.signal?.removeEventListener('abort', onAbort);
    res.destroy();
  }
}

function cursor(value) {
  const match = typeof value === 'string' && /^([0-9a-f]{8}):(0|[1-9][0-9]*)$/.exec(value);
  requireThat(match && Number.isSafeInteger(Number(match[2])), 'SSE_CURSOR_INVALID');
  return { stream: match[1], seq: Number(match[2]), text: value };
}

async function observeStream(config, token, { since, querySince, expectedResume, durationMs = 0, minimumPings = 1, signal } = {}) {
  const params = new URLSearchParams({ screens: 'off', frames: 'thread' });
  if (querySince) params.set('since', querySince);
  const started = performance.now();
  const res = await connect(config, `/api/events?${params}`, { token, lastEventId: since, signal });
  try {
    requireThat(res.statusCode === 200, 'SSE_HTTP_STATUS');
    requireThat(streamType(res.headers), 'SSE_CONTENT_TYPE_REQUIRED');
    return await new Promise((resolve, reject) => {
      let pending = '', data = [], id, eventName = '', hello, last, pings = 0, events = 0;
      let ended = false, deadlineTimer, idleTimer;
      let openedAt, lastHeard = performance.now(), maxPingGapMs = 0;
      const requested = since ?? querySince;
      const finish = error => {
        if (ended) return;
        ended = true;
        clearTimeout(deadlineTimer); clearTimeout(idleTimer);
        signal?.removeEventListener('abort', onAbort);
        res.destroy();
        if (error) reject(error);
        else resolve({
          cursor: last?.text ?? (expectedResume ? requested : hello.cursor),
          helloCursor: hello.cursor,
          metrics: { observedMs: Math.floor(performance.now() - openedAt), handshakeMs: Math.ceil(openedAt - started), pings, sequencedEvents: events, maxPingGapMs: Math.ceil(maxPingGapMs), localDisconnect: true },
        });
      };
      const maybeFinish = () => {
        if (hello && pings >= minimumPings && performance.now() - openedAt >= durationMs) finish();
      };
      const watchdog = () => {
        clearTimeout(deadlineTimer);
        deadlineTimer = setTimeout(() => finish(new ProbeError(hello ? 'SSE_LIVENESS_TIMEOUT' : 'SSE_HELLO_TIMEOUT')), config.livenessMs);
      };
      const dispatch = () => {
        if (!data.length) { id = undefined; eventName = ''; return; }
        let frame;
        try { frame = JSON.parse(data.join('\n')); } catch { throw new ProbeError('SSE_JSON_INVALID'); }
        requireThat(record(frame) && typeof frame.kind === 'string', 'SSE_FRAME_INVALID');
        requireThat(!eventName || eventName === 'message', 'SSE_EVENT_TYPE_INVALID');
        if (!hello) {
          requireThat(frame.kind === 'hello', 'SSE_HELLO_REQUIRED');
          const boundary = cursor(frame.cursor);
          requireThat(typeof frame.resumed === 'boolean' && frame.resumed === expectedResume, 'SSE_RESUME_MISMATCH');
          requireThat(id === undefined && frame.seq === undefined, 'SSE_HELLO_HAS_EVENT_ID');
          if (expectedResume) {
            const prior = cursor(requested);
            requireThat(boundary.stream === prior.stream && boundary.seq >= prior.seq, 'SSE_RESUME_CURSOR_MISMATCH');
            last = prior;
          }
          hello = { cursor: boundary.text, stream: boundary.stream };
          openedAt = performance.now();
          lastHeard = performance.now();
          watchdog();
          idleTimer = setTimeout(maybeFinish, durationMs);
        } else if (frame.kind === 'hello') {
          throw new ProbeError('SSE_DUPLICATE_HELLO');
        } else if (frame.kind === 'ping') {
          requireThat(id === undefined && frame.seq === undefined, 'SSE_PING_HAS_EVENT_ID');
          const now = performance.now();
          requireThat(now - lastHeard <= config.livenessMs, 'SSE_LIVENESS_TIMEOUT');
          maxPingGapMs = Math.max(maxPingGapMs, now - lastHeard);
          lastHeard = now;
          pings += 1;
          watchdog();
        } else {
          requireThat(frame.kind !== 'screen', 'SSE_SCREEN_OPT_OUT_IGNORED');
          if (id !== undefined || frame.seq !== undefined) {
            const seen = cursor(id);
            requireThat(seen.stream === hello.stream && seen.seq === frame.seq && seen.seq > (last?.seq ?? cursor(hello.cursor).seq), 'SSE_EVENT_CURSOR_MISMATCH');
            last = seen;
            events += 1;
          }
        }
        data = []; id = undefined; eventName = '';
        maybeFinish();
      };
      const line = value => {
        if (value === '') { dispatch(); return; }
        if (value.startsWith(':')) return;
        const colon = value.indexOf(':');
        const field = colon < 0 ? value : value.slice(0, colon);
        const rest = colon < 0 ? '' : value.slice(colon + 1).replace(/^ /, '');
        if (field === 'data') data.push(rest);
        if (field === 'id') { requireThat(!rest.includes('\0'), 'SSE_CURSOR_INVALID'); id = rest; }
        if (field === 'event') eventName = rest;
      };
      const onAbort = () => finish(new ProbeError('INTERRUPTED'));
      signal?.addEventListener('abort', onAbort, { once: true });
      res.setEncoding('utf8');
      res.on('data', chunk => {
        if (ended) return;
        try {
          pending += chunk;
          requireThat(pending.length + data.reduce((n, part) => n + part.length, 0) <= MAX_BODY, 'SSE_FRAME_TOO_LARGE');
          let match;
          while (!ended && (match = /\r\n|\r(?!$)|\n/.exec(pending))) {
            const value = pending.slice(0, match.index);
            pending = pending.slice(match.index + match[0].length);
            line(value);
          }
        } catch (error) { finish(error instanceof ProbeError ? error : new ProbeError('SSE_PARSE_ERROR')); }
      });
      res.once('end', () => finish(new ProbeError('SSE_CLOSED_EARLY')));
      res.once('aborted', () => finish(new ProbeError('SSE_CLOSED_EARLY')));
      res.once('error', () => finish(new ProbeError('SSE_TRANSPORT_ERROR')));
      watchdog();
      if (signal?.aborted) onAbort();
    });
  } finally { res.destroy(); }
}

function denied(response, revoked = false) {
  requireThat(revoked
    ? response.status === 401 && response.data.error === REVOKED_ERROR
    : [401, 403].includes(response.status) && typeof response.data.error === 'string' && response.data.error.length > 0,
  revoked ? 'REVOCATION_NOT_PROVEN' : 'ANONYMOUS_ACCESS_NOT_DENIED');
}

async function writeRecovery(config, state, create) {
  const value = {
    action: 'cleanup', mode: config.mode, ...(config.synthetic ? { target: config.target, livenessMs: config.livenessMs } : {}),
    expectedEnvironmentId: config.expectedEnvironmentId, recoveryFile: config.recoveryFile,
    pairingCredential: config.pairingCredential, pairRequestId: config.pairRequestId,
    testLabel: config.testLabel, requestTimeoutMs: config.requestTimeoutMs,
    ...(state.token ? { sessionToken: state.token } : {}),
  };
  const temp = create ? config.recoveryFile : `${config.recoveryFile}.pending-${randomUUID()}`;
  let file;
  try {
    file = await open(temp, 'wx', 0o600);
    await file.writeFile(`${JSON.stringify(value)}\n`);
    await file.sync();
    await file.close(); file = undefined;
    if (!create) await rename(temp, config.recoveryFile);
  } catch {
    if (file) await file.close().catch(() => {});
    if (!create) await unlink(temp).catch(() => {});
    throw new ProbeError('RECOVERY_WRITE_FAILED');
  }
}

async function verifyRecovery(config) {
  try {
    const meta = await lstat(config.recoveryFile);
    requireThat(meta.isFile() && !meta.isSymbolicLink() && meta.nlink === 1 && (meta.mode & 0o777) === 0o600 && meta.uid === process.getuid() && meta.size <= MAX_BODY, 'RECOVERY_FILE_UNSAFE');
    const saved = JSON.parse(await readFile(config.recoveryFile, 'utf8'));
    requireThat(saved.action === 'cleanup' && saved.testLabel === config.testLabel && saved.pairRequestId === config.pairRequestId && saved.pairingCredential === config.pairingCredential && saved.sessionToken === config.sessionToken && saved.expectedEnvironmentId === config.expectedEnvironmentId && (saved.mode ?? 'live') === config.mode && (saved.target ?? PUBLIC_ORIGIN) === config.target, 'RECOVERY_FILE_MISMATCH');
  } catch (error) { throw error instanceof ProbeError ? error : new ProbeError('RECOVERY_FILE_INVALID'); }
}

async function pair(config, state, signal) {
  state.pairingAttempted = true;
  const response = await jsonResponse(config, '/api/pair', {
    method: 'POST', signal,
    body: { credential: config.pairingCredential, deviceName: config.testLabel, pairRequestId: config.pairRequestId },
  });
  if (TOKEN.test(response.data.token ?? '')) {
    state.token = response.data.token;
    await writeRecovery(config, state, false);
  }
  if ([400, 401, 403, 429].includes(response.status)) state.explicitPairRefusal = true;
  requireThat(response.status === 200, 'PAIR_HTTP_STATUS');
  requireThat(state.token && record(response.data.device) && typeof response.data.device.id === 'string' && response.data.device.id.length > 0 && response.data.device.name === config.testLabel && typeof response.data.serverName === 'string' && response.data.serverName.length > 0, 'PAIR_NATIVE_CONTRACT_INVALID');
  state.deviceId = response.data.device.id;
}

function sessionIdentity(config, response, expectedId) {
  requireThat(response.status === 200, 'SESSION_HTTP_STATUS');
  const session = response.data;
  requireThat(session.kind === 'session' && session.via === 'bearer', 'NATIVE_BEARER_SESSION_REQUIRED');
  requireThat(session.id === expectedId && session.label === config.testLabel, 'SESSION_IDENTITY_CHANGED');
  requireThat(session.environmentId === config.expectedEnvironmentId, 'HA_ENVIRONMENT_MISMATCH');
  requireThat(Number.isFinite(session.expiresAt) && session.expiresAt > Date.now(), 'SESSION_EXPIRY_INVALID');
  requireThat(Array.isArray(session.scopes) && session.scopes.length > 0 && session.scopes.every(scope => scope === 'admin' || scope === 'client'), 'SESSION_SCOPES_INVALID');
  return { id: session.id, scopes: [...session.scopes].sort().join(',') };
}

async function cleanup(config, state, result) {
  result.required = Boolean(state.pairingAttempted || state.token);
  if (!result.required) { result.status = 'NOT_NEEDED'; return; }
  if (!state.token && state.explicitPairRefusal) { result.status = 'NO_SESSION_ISSUED'; return; }
  try {
    if (!state.token) await pair(config, state);
    const before = await jsonResponse(config, '/api/auth/session', { token: state.token });
    if (before.status === 200) {
      requireThat(before.data.kind === 'session' && before.data.via === 'bearer' && before.data.label === config.testLabel && typeof before.data.id === 'string', 'CLEANUP_OWNERSHIP_NOT_PROVEN');
      try {
        const logout = await jsonResponse(config, '/api/auth/logout', { method: 'POST', token: state.token, body: {} });
        result.logoutAcknowledged = logout.status === 200 && logout.data.ok === true;
      } catch { result.logoutAcknowledged = false; }
    } else denied(before, true);
    denied(await jsonResponse(config, '/api/auth/session', { token: state.token }), true);
    result.bearerRejected = true;
    denied(await jsonResponse(config, '/api/events?screens=off', { token: state.token }), true);
    result.streamRejected = true;
    result.status = 'CONFIRMED_REVOKED';
  } catch (error) {
    result.status = 'UNCONFIRMED_PARENT_ACTION_REQUIRED';
    result.code = errorCode(error);
  }
}

function newReport() {
  return {
    schema: 'woowtechbot.phone-reconnect.v1', result: 'FAIL', evidenceClass: 'protocol/server-side',
    upstreamCommit: UPSTREAM, nativeMobileAcceptance: 'NOT_TESTED',
    checks: Object.fromEntries(STAGES.map(stage => [stage, { result: 'NOT_RUN' }])),
    cleanup: { status: 'NOT_NEEDED', required: false, recoveryRetained: false },
    unproven: ['native_app_pairing', 'physical_phone_idle_and_wake', 'os_background_network_recovery', 'native_secure_storage', 'controlled_missed_event_replay', 'client_snapshot_hydration'],
  };
}

export async function runPhoneReconnect(input, { signal, onStage = () => {} } = {}) {
  const report = newReport(), state = {};
  let config, stage = 'input', recoveryOwned = false;
  const step = async (name, operation) => {
    stage = name;
    cancelled(signal);
    onStage(name);
    const value = await operation();
    report.checks[name] = { result: 'PASS', ...(value ? { metrics: value } : {}) };
    return value;
  };
  try {
    config = configuration(input);
    report.mode = config.mode;
    report.evidenceClass = config.synthetic ? 'synthetic/protocol-fixture' : 'protocol/server-side';
    report.testLabel = config.testLabel;
    report.target = config.synthetic ? 'loopback_synthetic_fixture' : config.target;
    report.requested = { connectedIdleMs: config.idleMs, disconnectedIdleMs: config.disconnectedMs, livenessMs: config.livenessMs };
    if (config.action === 'cleanup') {
      stage = 'recovery_validation';
      await verifyRecovery(config);
      recoveryOwned = true;
      state.token = config.sessionToken;
      state.pairingAttempted = true;
      report.action = 'cleanup';
    } else {
      await step('public_health', async () => {
        const response = await jsonResponse(config, '/api/health', { signal });
        requireThat(response.status === 200 && response.data.app === 'openmausbot', 'PUBLIC_APP_HEALTH_INVALID');
      });
      await step('anonymous_session_denied', async () => denied(await jsonResponse(config, '/api/auth/session', { signal })));
      await step('anonymous_stream_denied', async () => denied(await jsonResponse(config, '/api/events?screens=off', { signal })));
      stage = 'recovery_creation';
      await writeRecovery(config, state, true);
      recoveryOwned = true;
      await step('phone_pair_contract', () => pair(config, state, signal));
      let initial;
      await step('session_identity', async () => {
        initial = sessionIdentity(config, await jsonResponse(config, '/api/auth/session', { token: state.token, signal }), state.deviceId);
        return { expectedHaEnvironmentMatched: true, tlsCertificateVerified: !config.synthetic, nativeBearer: true };
      });
      let first;
      await step('connected_idle', async () => {
        first = await observeStream(config, state.token, { expectedResume: false, durationMs: config.idleMs, minimumPings: 2, signal });
        return first.metrics;
      });
      await step('disconnected_idle', async () => {
        const started = performance.now();
        try {
          while (performance.now() - started < config.disconnectedMs) {
            await delay(Math.ceil(config.disconnectedMs - (performance.now() - started)), undefined, { signal });
          }
        } catch { throw new ProbeError('INTERRUPTED'); }
        const observedMs = performance.now() - started;
        requireThat(observedMs >= config.disconnectedMs, 'DISCONNECTED_INTERVAL_TOO_SHORT');
        return { observedMs: Math.floor(observedMs), clientSocketDestroyed: true, requestsDuringInterval: 0 };
      });
      await step('session_retained', async () => {
        const after = sessionIdentity(config, await jsonResponse(config, '/api/auth/session', { token: state.token, signal }), initial.id);
        requireThat(after.scopes === initial.scopes, 'SESSION_SCOPES_CHANGED');
        return { sameSessionId: true, sameCredential: true, sameScopes: true, expectedHaEnvironmentMatched: true };
      });
      const prior = cursor(first.cursor);
      const foreign = `${prior.stream === '00000000' ? 'ffffffff' : '00000000'}:0`;
      let resumed;
      await step('header_resume', async () => {
        resumed = await observeStream(config, state.token, { since: first.cursor, querySince: foreign, expectedResume: true, signal });
        return { ...resumed.metrics, resumed: true, headerPreferredOverConflictingQuery: true };
      });
      await step('query_resume', async () => {
        const stream = await observeStream(config, state.token, { querySince: resumed.cursor, expectedResume: true, signal });
        return { ...stream.metrics, resumed: true };
      });
      await step('foreign_cursor_snapshot_required', async () => {
        const stream = await observeStream(config, state.token, { since: foreign, expectedResume: false, signal });
        return { ...stream.metrics, resumed: false, clientSnapshotHydrationTested: false };
      });
    }
  } catch (error) {
    report.failure = { stage, code: errorCode(error) };
    if (report.checks[stage]) report.checks[stage] = { result: 'FAIL', code: errorCode(error) };
  } finally {
    if (config && recoveryOwned) {
      onStage('cleanup');
      await cleanup(config, state, report.cleanup);
      const cleaned = ['NOT_NEEDED', 'NO_SESSION_ISSUED', 'CONFIRMED_REVOKED'].includes(report.cleanup.status);
      if (cleaned) {
        try { await unlink(config.recoveryFile); } catch { report.cleanup.status = 'RECOVERY_REMOVE_FAILED'; }
      }
      report.cleanup.recoveryRetained = !cleaned || report.cleanup.status === 'RECOVERY_REMOVE_FAILED';
      if (report.cleanup.recoveryRetained && !report.failure) report.failure = { stage: 'cleanup', code: report.cleanup.code ?? report.cleanup.status };
    }
  }
  if (!report.failure) report.result = config.action === 'cleanup'
    ? 'PASS_CLEANUP_ONLY'
    : config.synthetic ? 'PASS_SYNTHETIC_ONLY' : 'PASS_PROTOCOL_ONLY';
  return report;
}

async function main() {
  if (process.argv.length === 3 && process.argv[2] === '--help') {
    process.stdout.write('Read JSON from stdin or PHONE_RECONNECT_INPUT_JSON. Live mode needs BOT_ORIGIN (the public https origin of the bot under test). See docs/native-mobile-acceptance.md. No credentials in argv.\n');
    return;
  }
  let report;
  const controller = new AbortController();
  const stop = () => controller.abort();
  process.once('SIGINT', stop); process.once('SIGTERM', stop);
  let stage = 'input';
  const progress = setInterval(() => process.stderr.write(`${JSON.stringify({ kind: 'phone_reconnect_progress', stage })}\n`), 30_000);
  progress.unref();
  try {
    requireThat(process.argv.length === 2, 'ARGV_REFUSED_USE_STDIN_OR_ENV');
    let source = process.env.PHONE_RECONNECT_INPUT_JSON;
    if (source === undefined) {
      requireThat(!process.stdin.isTTY, 'INPUT_STDIN_OR_ENV_REQUIRED');
      const chunks = []; let bytes = 0;
      for await (const chunk of process.stdin) {
        bytes += Buffer.byteLength(chunk);
        requireThat(bytes <= MAX_BODY, 'INPUT_TOO_LARGE');
        chunks.push(chunk);
      }
      source = Buffer.concat(chunks).toString('utf8');
    }
    requireThat(Buffer.byteLength(source) <= MAX_BODY, 'INPUT_TOO_LARGE');
    let input;
    try { input = JSON.parse(source); } catch { throw new ProbeError('INPUT_JSON_INVALID'); }
    report = await runPhoneReconnect(input, { signal: controller.signal, onStage: name => { stage = name; } });
  } catch (error) {
    report = newReport();
    report.failure = { stage: 'input', code: errorCode(error) };
  } finally {
    clearInterval(progress);
    process.removeListener('SIGINT', stop); process.removeListener('SIGTERM', stop);
  }
  if (report.failure?.code === 'INPUT_BOT_ORIGIN_REQUIRED') {
    process.stderr.write('BOT_ORIGIN is not set (or is not a plain https origin). Export BOT_ORIGIN=<public origin of the bot under test>, for example https://bot.example.com\n');
  }
  process.stdout.write(`${JSON.stringify(report)}\n`);
  if (report.result === 'FAIL') process.exitCode = 1;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) await main();
