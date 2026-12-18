import http from 'node:http';
import https from 'node:https';
import { createInterface } from 'node:readline';
import { pathToFileURL } from 'node:url';
import { performance } from 'node:perf_hooks';

// Live mode talks to exactly one public origin: the bot under test, named by the caller in BOT_ORIGIN
// (an https origin with no path, query or credentials). No host is built in.
function publicOrigin() {
  try {
    const url = new URL(process.env.BOT_ORIGIN ?? '');
    const plain = url.protocol === 'https:' && !url.username && !url.password && url.pathname === '/' && !url.search && !url.hash;
    return plain ? url.origin : undefined;
  } catch { return undefined; }
}
const PROTOCOL = 'woowtechbot.phone-event-replay.control.v1';
const MAX_FRAME = 1_048_576;
const MARKER = /^ha-phone-replay-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
class ReplayError extends Error { constructor(code) { super(code); this.code = code; } }
const insist = (condition, code) => { if (!condition) throw new ReplayError(code); };
const safeError = error => error instanceof ReplayError ? error.code : 'INTERNAL_ERROR';
const active = signal => insist(!signal?.aborted, 'INTERRUPTED');

function duration(value, fallback, min) {
  const selected = value ?? fallback;
  insist(Number.isSafeInteger(selected) && selected >= min && selected <= 300_000, 'INPUT_DURATION_INVALID');
  return selected;
}

function configOf(input) {
  insist(object(input), 'INPUT_OBJECT_REQUIRED');
  const mode = input.mode ?? 'live';
  insist(mode === 'live' || mode === 'synthetic', 'INPUT_MODE_INVALID');
  const synthetic = mode === 'synthetic';
  const publicTarget = synthetic ? undefined : publicOrigin();
  insist(synthetic || publicTarget !== undefined, 'INPUT_BOT_ORIGIN_REQUIRED');
  let target;
  try { target = new URL(input.target ?? publicTarget); } catch { throw new ReplayError('INPUT_TARGET_INVALID'); }
  insist(!target.username && !target.password && target.pathname === '/' && !target.search && !target.hash, 'INPUT_TARGET_INVALID');
  insist(synthetic
    ? target.protocol === 'http:' && target.hostname === '127.0.0.1' && target.port
    : target.origin === publicTarget, 'INPUT_TARGET_REFUSED');
  insist(/^omb_sess_[A-Za-z0-9_-]{43}$/.test(input.sessionToken ?? ''), 'INPUT_DEDICATED_TOKEN_REQUIRED');
  insist(MARKER.test(input.marker ?? ''), 'INPUT_RANDOM_MARKER_REQUIRED');
  insist(typeof input.expectedEnvironmentId === 'string' && /^[A-Za-z0-9_.:-]{1,200}$/.test(input.expectedEnvironmentId), 'INPUT_HA_IDENTITY_REQUIRED');
  return {
    mode, synthetic, target: target.origin, marker: input.marker, token: input.sessionToken,
    environment: input.expectedEnvironmentId,
    requestTimeoutMs: duration(input.requestTimeoutMs, 15_000, synthetic ? 10 : 1000),
    eventTimeoutMs: duration(input.eventTimeoutMs, 40_000, synthetic ? 10 : 1000),
    controlTimeoutMs: duration(input.controlTimeoutMs, 120_000, synthetic ? 10 : 1000),
  };
}

function bounded(operation, timeoutMs, signal, timeoutCode) {
  active(signal);
  return new Promise((resolve, reject) => {
    let done = false;
    const finish = (settle, value) => {
      if (done) return; done = true;
      clearTimeout(timer); signal?.removeEventListener('abort', abort); settle(value);
    };
    const abort = () => finish(reject, new ReplayError('INTERRUPTED'));
    const timer = setTimeout(() => finish(reject, new ReplayError(timeoutCode)), timeoutMs);
    signal?.addEventListener('abort', abort, { once: true });
    Promise.resolve(operation).then(value => finish(resolve, value), error => finish(reject, error));
  });
}

function request(config, path, signal, since) {
  active(signal);
  insist(path === '/api/auth/session' || path === '/api/events?screens=off&frames=thread', 'REQUEST_PATH_REFUSED');
  return new Promise((resolve, reject) => {
    const req = (config.synthetic ? http : https).request(new URL(path, config.target), {
      method: 'GET', agent: false, rejectUnauthorized: true,
      headers: { authorization: `Bearer ${config.token}`, accept: path.startsWith('/api/events') ? 'text/event-stream' : 'application/json', ...(since ? { 'last-event-id': since } : {}) },
    });
    const stop = () => req.destroy(new ReplayError('INTERRUPTED'));
    signal?.addEventListener('abort', stop, { once: true });
    const timer = setTimeout(() => req.destroy(new ReplayError('REQUEST_TIMEOUT')), config.requestTimeoutMs);
    const detach = () => { clearTimeout(timer); signal?.removeEventListener('abort', stop); };
    req.once('error', error => { detach(); reject(error instanceof ReplayError ? error : new ReplayError('TRANSPORT_ERROR')); });
    req.once('response', res => {
      detach();
      if (!config.synthetic && !res.socket.authorized) { res.destroy(); reject(new ReplayError('TLS_NOT_VERIFIED')); return; }
      if (res.statusCode >= 300 && res.statusCode < 400) { res.destroy(); reject(new ReplayError('REDIRECT_REFUSED')); return; }
      resolve(res);
    });
    req.end();
  });
}

async function validateSession(config, signal) {
  const res = await request(config, '/api/auth/session', signal);
  const stop = () => res.destroy(new ReplayError('INTERRUPTED'));
  const timer = setTimeout(() => res.destroy(new ReplayError('RESPONSE_TIMEOUT')), config.requestTimeoutMs);
  signal?.addEventListener('abort', stop, { once: true });
  try {
    insist(res.statusCode === 200 && /^application\/json\b/i.test(res.headers['content-type'] ?? ''), 'SESSION_RESPONSE_INVALID');
    const chunks = []; let bytes = 0;
    for await (const chunk of res) { bytes += chunk.length; insist(bytes <= MAX_FRAME, 'SESSION_RESPONSE_TOO_LARGE'); chunks.push(chunk); }
    let session;
    try { session = JSON.parse(Buffer.concat(chunks).toString('utf8')); } catch { throw new ReplayError('SESSION_JSON_INVALID'); }
    insist(object(session) && session.kind === 'session' && session.via === 'bearer' && typeof session.id === 'string', 'BEARER_SESSION_REQUIRED');
    insist(session.label === config.marker, 'DEDICATED_SESSION_LABEL_REQUIRED');
    insist(Array.isArray(session.scopes) && session.scopes.includes('admin'), 'UNFILTERED_ADMIN_SESSION_REQUIRED');
    insist(session.environmentId === config.environment, 'HA_IDENTITY_MISMATCH');
    insist(Number.isFinite(session.expiresAt) && session.expiresAt > Date.now(), 'SESSION_EXPIRED');
  } catch (error) { throw error instanceof ReplayError ? error : new ReplayError('SESSION_RESPONSE_INTERRUPTED'); }
  finally { clearTimeout(timer); signal?.removeEventListener('abort', stop); res.destroy(); }
}

function cursor(raw) {
  const match = typeof raw === 'string' && /^([0-9a-f]{8}):(0|[1-9][0-9]*)$/.exec(raw);
  insist(match && Number.isSafeInteger(Number(match[2])), 'EVENT_CURSOR_INVALID');
  return { text: raw, stream: match[1], seq: Number(match[2]) };
}

// Shared SSE has no bot filter. Skip JSON values without decoding unrelated bot text, messages or credentials.
function projection(source, marker) {
  let at = 0;
  const white = () => { while (/[\x20\t\r\n]/.test(source[at] ?? '\0')) at++; };
  const string = () => {
    insist(source[at++] === '"', 'SSE_JSON_INVALID');
    while (at < source.length) {
      const char = source[at++];
      if (char === '"') return;
      insist(char.charCodeAt(0) >= 32, 'SSE_JSON_INVALID');
      if (char === '\\') {
        const escape = source[at++];
        if (escape === 'u') { insist(/^[0-9a-fA-F]{4}$/.test(source.slice(at, at + 4)), 'SSE_JSON_INVALID'); at += 4; }
        else insist(typeof escape === 'string' && '"\\/bfnrt'.includes(escape), 'SSE_JSON_INVALID');
      }
    }
    throw new ReplayError('SSE_JSON_INVALID');
  };
  const value = depth => {
    insist(depth < 80, 'SSE_JSON_TOO_DEEP'); white();
    if (source[at] === '"') { string(); return; }
    if (source[at] === '{') { fields(depth + 1); return; }
    if (source[at] === '[') {
      at++; white(); if (source[at] === ']') { at++; return; }
      while (true) { value(depth + 1); white(); if (source[at] === ']') { at++; return; } insist(source[at++] === ',', 'SSE_JSON_INVALID'); }
    }
    const primitive = /^(?:true|false|null|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)/.exec(source.slice(at));
    insist(primitive, 'SSE_JSON_INVALID'); at += primitive[0].length;
  };
  const fields = (depth, wanted) => {
    insist(source[at++] === '{', 'SSE_JSON_OBJECT_REQUIRED'); white();
    const found = new Map();
    if (source[at] === '}') { at++; return found; }
    while (true) {
      white(); const keyStart = at; string();
      const key = JSON.parse(source.slice(keyStart, at));
      white(); insist(source[at++] === ':', 'SSE_JSON_INVALID'); white();
      const start = at; value(depth + 1);
      if (wanted?.has(key)) found.set(key, [start, at]);
      white(); if (source[at] === '}') { at++; return found; }
      insist(source[at++] === ',', 'SSE_JSON_INVALID');
    }
  };
  const decode = (found, key, type) => {
    const span = found.get(key); if (!span) return undefined;
    const first = source[span[0]];
    insist(type === 'string' ? first === '"' : type === 'number' ? /[0-9-]/.test(first) : first === 't' || first === 'f', 'SSE_FIELD_INVALID');
    const decoded = JSON.parse(source.slice(...span));
    insist(typeof decoded === type, 'SSE_FIELD_INVALID'); return decoded;
  };
  white(); const root = fields(0, new Set(['kind', 'seq', 'cursor', 'resumed', 'bot', 'botId', 'event']));
  white(); insist(at === source.length, 'SSE_JSON_INVALID');
  const kind = decode(root, 'kind', 'string');
  insist(typeof kind === 'string', 'SSE_KIND_REQUIRED');
  if (kind === 'hello') return { kind, cursor: decode(root, 'cursor', 'string'), resumed: decode(root, 'resumed', 'boolean'), seq: decode(root, 'seq', 'number') };
  if (kind === 'ping') return { kind, seq: decode(root, 'seq', 'number') };
  if (kind === 'bot.deleted') return decode(root, 'botId', 'string') === marker ? { kind, seq: decode(root, 'seq', 'number') } : null;
  if (kind === 'bot' || kind === 'runtime') {
    const span = root.get(kind === 'bot' ? 'bot' : 'event');
    insist(span && source[span[0]] === '{', 'SSE_ROUTING_INVALID');
    at = span[0];
    const nested = fields(0, new Set(kind === 'bot' ? ['id', 'name', 'busy'] : ['botId']));
    if (decode(nested, kind === 'bot' ? 'id' : 'botId', 'string') !== marker) return null;
    if (kind === 'runtime') return { kind: 'own_runtime' };
    return { kind, name: decode(nested, 'name', 'string'), busy: decode(nested, 'busy', 'boolean'), seq: decode(root, 'seq', 'number') };
  }
  return null;
}

async function stream(config, signal, since) {
  const res = await request(config, '/api/events?screens=off&frames=thread', signal, since);
  if (res.statusCode !== 200 || !/^text\/event-stream\b/i.test(res.headers['content-type'] ?? '')) { res.destroy(); throw new ReplayError('SSE_RESPONSE_INVALID'); }
  let pending = '', lines = [], id, eventName = '', problem, waiter, stopping = false;
  const queue = [];
  const closed = new Promise(resolve => res.once('close', resolve));
  const fail = code => { if (!problem) problem = new ReplayError(code); waiter?.(); res.destroy(); };
  const stop = () => fail('INTERRUPTED');
  signal?.addEventListener('abort', stop, { once: true });
  const dispatch = () => {
    if (lines.length) {
      insist(!eventName || eventName === 'message', 'SSE_EVENT_TYPE_INVALID');
      const projected = projection(lines.join('\n'), config.marker);
      if (projected) { insist(queue.length < 256, 'SSE_QUEUE_LIMIT'); queue.push({ ...projected, id }); waiter?.(); }
    }
    lines = []; id = undefined; eventName = '';
  };
  res.setEncoding('utf8');
  res.on('data', chunk => {
    if (problem || stopping) return;
    try {
      pending += chunk;
      insist(pending.length + lines.reduce((size, line) => size + line.length, 0) <= MAX_FRAME, 'SSE_FRAME_TOO_LARGE');
      let match;
      while ((match = /\r\n|\r(?!$)|\n/.exec(pending))) {
        const line = pending.slice(0, match.index); pending = pending.slice(match.index + match[0].length);
        if (!line) { dispatch(); continue; }
        if (line.startsWith(':')) continue;
        const colon = line.indexOf(':');
        const field = colon < 0 ? line : line.slice(0, colon);
        const content = colon < 0 ? '' : line.slice(colon + 1).replace(/^ /, '');
        if (field === 'data') lines.push(content);
        if (field === 'id') { insist(!content.includes('\0'), 'EVENT_CURSOR_INVALID'); id = content; }
        if (field === 'event') eventName = content;
      }
    } catch (error) { fail(safeError(error)); }
  });
  res.on('error', () => { if (!stopping) fail('SSE_TRANSPORT_ERROR'); });
  res.once('end', () => { if (!stopping) fail('SSE_CLOSED_EARLY'); });
  res.once('aborted', () => { if (!stopping) fail('SSE_CLOSED_EARLY'); });
  return {
    async next(timeoutMs) {
      if (problem) throw problem;
      if (!queue.length) {
        const waiting = new Promise(resolve => { waiter = resolve; });
        try { await bounded(waiting, timeoutMs, signal, 'REPLAY_EVIDENCE_TIMEOUT'); } finally { waiter = undefined; }
      }
      if (problem) throw problem;
      insist(queue.length > 0, 'SSE_CLOSED_EARLY'); return queue.shift();
    },
    async close() { stopping = true; signal?.removeEventListener('abort', stop); res.destroy(); await closed; },
  };
}

function blankReport() {
  return {
    type: 'result', schema: 'woowtechbot.phone-event-replay.v1', result: 'protocol_only', status: 'FAIL',
    evidenceClass: 'protocol/server-side', nativeMobileAcceptance: 'NOT_TESTED',
    sessionCleanup: 'PARENT_REQUIRED', botCleanup: 'PARENT_MUST_VERIFY', replayedEvents: [],
    unproven: ['physical_phone_lifecycle', 'native_app_rendering', 'unbounded_exactly_once', 'independent_model_usage_audit'],
  };
}

export async function runPhoneEventReplay(input, { control, signal } = {}) {
  const report = blankReport(); let config, connection, stage = 'input';
  try {
    config = configOf(input);
    insist(typeof control === 'function', 'CONTROL_CHANNEL_REQUIRED');
    report.mode = config.mode; report.marker = config.marker;
    report.evidenceClass = config.synthetic ? 'synthetic/protocol-fixture' : 'protocol/server-side';
    report.target = config.synthetic ? 'loopback_synthetic_fixture' : config.target;
    stage = 'dedicated_session'; await validateSession(config, signal);
    report.session = { dedicatedLabelMatched: true, adminScopeConfirmed: true, expectedHaIdentityMatched: true, tlsVerified: !config.synthetic };
    stage = 'baseline'; connection = await stream(config, signal);
    const initial = await connection.next(config.eventTimeoutMs);
    insist(initial.kind === 'hello' && initial.resumed === false && initial.id === undefined && initial.seq === undefined, 'BASELINE_HELLO_INVALID');
    const baseline = cursor(initial.cursor);
    await connection.close(); connection = undefined;
    report.baselineCursor = baseline.text;
    const disconnectedAt = performance.now();
    const createdName = `${config.marker}-created`, renamedName = `${config.marker}-renamed`;
    stage = 'parent_mutations';
    const contract = {
      type: 'control', protocol: PROTOCOL, phase: 'disconnected', marker: config.marker, botId: config.marker,
      create: { id: config.marker, name: createdName, useDefaults: false, settings: { helperModel: false, computer: 'off', approvalMode: 'ask', mcpServers: [], browser: false, composio: false } },
      rename: { name: renamedName }, requiredOrder: ['create', 'rename', 'delete', 'confirm_absent'],
      cleanupOwner: 'parent',
    };
    const ack = await bounded(Promise.resolve().then(() => { active(signal); return control(contract); }), config.controlTimeoutMs, signal, 'CONTROL_TIMEOUT');
    insist(object(ack) && ack.type === 'mutations_complete' && ack.protocol === PROTOCOL && ack.marker === config.marker && ['created', 'renamed', 'deleted', 'botAbsentConfirmed', 'noModelRequested'].every(key => ack[key] === true), 'CONTROL_ACK_INVALID');
    report.disconnectedMs = Math.floor(performance.now() - disconnectedAt);
    report.controllerAttestation = { created: true, renamed: true, deleted: true, botAbsentConfirmed: true, noModelRequested: true };
    stage = 'replay'; connection = await stream(config, signal, baseline.text);
    const hello = await connection.next(config.eventTimeoutMs);
    insist(hello.kind === 'hello' && hello.resumed === true && hello.id === undefined && hello.seq === undefined, 'REPLAY_NOT_RESUMED');
    const boundary = cursor(hello.cursor);
    insist(boundary.stream === baseline.stream && boundary.seq > baseline.seq, 'REPLAY_BOUNDARY_INVALID');
    report.reconnectBoundary = boundary.text;
    const deadline = performance.now() + config.eventTimeoutMs, seen = new Set();
    let state = 'missing', lastSeq = baseline.seq;
    while (true) {
      const remaining = Math.ceil(deadline - performance.now());
      insist(remaining > 0, 'REPLAY_EVIDENCE_TIMEOUT');
      const frame = await connection.next(remaining);
      insist(frame.kind !== 'hello', 'DUPLICATE_HELLO');
      if (frame.kind === 'ping') {
        insist(frame.id === undefined && frame.seq === undefined, 'PING_HAS_EVENT_ID');
        if (state === 'deleted') break;
        continue;
      }
      insist(frame.kind !== 'own_runtime' && frame.busy !== true, 'TEST_BOT_MODEL_ACTIVITY');
      const event = cursor(frame.id);
      insist(event.stream === baseline.stream && event.seq === frame.seq && event.seq > baseline.seq, 'REPLAY_EVENT_ID_INVALID');
      insist(event.seq <= boundary.seq, 'EVENT_CREATED_AFTER_RECONNECT');
      insist(!seen.has(event.text), 'DUPLICATE_REPLAY_EVENT_ID');
      insist(event.seq > lastSeq, 'REPLAY_OUT_OF_ORDER');
      seen.add(event.text); lastSeq = event.seq;
      let transition;
      if (frame.kind === 'bot' && frame.name === createdName) {
        insist(state === 'missing' || state === 'created', 'BOT_TRANSITION_OUT_OF_ORDER');
        state = 'created'; transition = 'created';
      } else if (frame.kind === 'bot' && frame.name === renamedName) {
        insist(state === 'created' || state === 'renamed', 'BOT_TRANSITION_OUT_OF_ORDER');
        state = 'renamed'; transition = 'renamed';
      } else if (frame.kind === 'bot.deleted') {
        insist(state === 'renamed', 'BOT_TRANSITION_OUT_OF_ORDER');
        state = 'deleted'; transition = 'deleted';
      } else throw new ReplayError('OWN_MARKER_STATE_MISMATCH');
      report.replayedEvents.push({ transition, kind: frame.kind, id: event.text, seq: event.seq });
    }
    report.botCleanup = 'CONTROLLER_CONFIRMED_AND_DELETION_REPLAYED';
    report.checks = { controlledCreateReplayed: true, controlledRenameReplayed: true, controlledDeleteReplayed: true, allEventsAfterSavedCursor: true, allEventsAtOrBeforeReconnectBoundary: true, uniqueObservedEventIds: true, orderedOwnTransitions: true, replayDrainPingReceived: true };
    report.status = 'PASS';
  } catch (error) { report.failure = { stage, code: safeError(error) }; }
  finally { if (connection) await connection.close(); }
  return report;
}

async function main() {
  if (process.argv.length === 3 && process.argv[2] === '--help') {
    process.stdout.write('Config JSON first on stdin (or PHONE_EVENT_REPLAY_INPUT_JSON); live mode needs BOT_ORIGIN (the public https origin of the bot under test); then mutations_complete NDJSON after disconnected control. Dedicated session label and bot id must equal marker ha-phone-replay-<UUID>. Receiver only GETs; parent creates, renames, deletes bot and revokes session. See docs/native-mobile-acceptance.md.\n'); return;
  }
  let result; const controller = new AbortController();
  const stop = () => controller.abort();
  process.once('SIGINT', stop); process.once('SIGTERM', stop);
  const lines = createInterface({ input: process.stdin, crlfDelay: Infinity, terminal: false });
  const input = lines[Symbol.asyncIterator]();
  const read = async timeoutMs => {
    const row = await bounded(input.next(), timeoutMs, controller.signal, 'CONTROL_INPUT_TIMEOUT');
    insist(!row.done && Buffer.byteLength(row.value) <= MAX_FRAME, 'CONTROL_INPUT_REQUIRED');
    try { return JSON.parse(row.value); } catch { throw new ReplayError('INPUT_JSON_INVALID'); }
  };
  try {
    insist(process.argv.length === 2, 'ARGV_REFUSED_USE_STDIN_OR_ENV');
    let config;
    if (process.env.PHONE_EVENT_REPLAY_INPUT_JSON !== undefined) {
      const raw = process.env.PHONE_EVENT_REPLAY_INPUT_JSON;
      insist(Buffer.byteLength(raw) <= MAX_FRAME, 'INPUT_TOO_LARGE');
      try { config = JSON.parse(raw); } catch { throw new ReplayError('INPUT_JSON_INVALID'); }
    } else config = await read(60_000);
    result = await runPhoneEventReplay(config, { signal: controller.signal, control: async contract => {
      process.stdout.write(`${JSON.stringify(contract)}\n`);
      return read(config.controlTimeoutMs ?? 120_000);
    } });
  } catch (error) { result = blankReport(); result.failure = { stage: 'input', code: safeError(error) }; }
  finally { lines.close(); process.stdin.destroy(); process.removeListener('SIGINT', stop); process.removeListener('SIGTERM', stop); }
  if (result.failure?.code === 'INPUT_BOT_ORIGIN_REQUIRED') {
    process.stderr.write('BOT_ORIGIN is not set (or is not a plain https origin). Export BOT_ORIGIN=<public origin of the bot under test>, for example https://bot.example.com\n');
  }
  process.stdout.write(`${JSON.stringify(result)}\n`);
  if (result.status !== 'PASS') process.exitCode = 1;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) await main();
