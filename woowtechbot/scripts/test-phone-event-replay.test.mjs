import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { randomUUID } from 'node:crypto';
import { spawn } from 'node:child_process';
import { runPhoneEventReplay } from './test-phone-event-replay.mjs';

const token = `omb_sess_${'R'.repeat(43)}`;
const environment = 'synthetic-ha-id-do-not-log';
const privateText = 'SYNTHETIC-OTHER-BOT-TEXT-DO-NOT-LOG';
const privateDevice = 'synthetic-session-id-do-not-log';
const protocol = 'woowtechbot.phone-event-replay.control.v1';
const streamId = 'abcddcba';
const botOrigin = 'https://bot.example.test';

// Live mode has no built-in host: its only allowed origin is BOT_ORIGIN, set per test here.
async function withBotOrigin(value, body) {
  const saved = process.env.BOT_ORIGIN;
  if (value === undefined) delete process.env.BOT_ORIGIN; else process.env.BOT_ORIGIN = value;
  try { return await body(); } finally {
    if (saved === undefined) delete process.env.BOT_ORIGIN; else process.env.BOT_ORIGIN = saved;
  }
}

async function fixture(t, variant = '') {
  const marker = `ha-phone-replay-${randomUUID()}`;
  const state = { connections: 0, peerClosed: false, mutationsComplete: false, requests: [], controls: 0 };
  let closedPeer;
  const peerClosed = new Promise(resolve => { closedPeer = resolve; });
  const timers = new Set();
  const server = http.createServer((req, res) => {
    state.requests.push({ method: req.method, path: req.url, auth: req.headers.authorization, cookie: req.headers.cookie, origin: req.headers.origin });
    assert.equal(req.method, 'GET'); assert.equal(req.headers.authorization, `Bearer ${token}`);
    const json = body => { res.writeHead(200, { 'content-type': 'application/json' }); res.end(JSON.stringify(body)); };
    if (req.url === '/api/auth/session') return json({
      kind: 'session', via: 'bearer', id: privateDevice, label: variant === 'wrongSessionLabel' ? 'other-session' : marker,
      scopes: variant === 'clientOnlySession' ? ['client'] : ['admin', 'client'],
      environmentId: variant === 'wrongEnvironment' ? 'other' : environment, expiresAt: Date.now() + 60_000,
      privateText,
    });
    assert.equal(req.url, '/api/events?screens=off&frames=thread');
    const count = state.connections++;
    if (variant === 'redirect' && count === 1) { res.writeHead(302, { location: `https://invalid.example/${privateText}` }); res.end(); return; }
    if (variant === 'html' && count === 1) { res.writeHead(200, { 'content-type': 'text/html' }); res.end(privateText); return; }
    res.writeHead(200, { 'content-type': 'text/event-stream' });
    if (count === 0) {
      assert.equal(req.headers['last-event-id'], undefined);
      res.write(`data: ${JSON.stringify({ kind: 'hello', cursor: `${streamId}:100`, resumed: false })}\n\n`);
      res.on('close', () => { state.peerClosed = true; closedPeer(); });
      return;
    }
    assert(state.mutationsComplete);
    assert.equal(req.headers['last-event-id'], `${streamId}:100`);
    const boundary = variant === 'boundaryRegression' ? 100 : 104;
    res.write(`data: ${JSON.stringify({ kind: 'hello', cursor: `${streamId}:${boundary}`, resumed: variant !== 'notResumed' })}\n\n`);
    const own = (seq, name) => ({ id: `${streamId}:${seq}`, data: { kind: 'bot', seq, bot: { id: marker, name, busy: false, messages: [{ text: privateText }], deep: [null, false, 1.23e-5, { key: 'quote"\\\t中文' }] } } });
    let events = [own(101, `${marker}-created`), own(102, `${marker}-created`), own(103, `${marker}-renamed`), { id: `${streamId}:104`, data: { kind: 'bot.deleted', botId: marker, seq: 104 } }];
    if (variant === 'noControlledEvents') events = [];
    if (variant === 'missingRename') events.splice(2, 1);
    if (variant === 'missingDelete') events.pop();
    if (variant === 'wrongBotId') for (const event of events) { if (event.data.bot) event.data.bot.id = 'other'; else event.data.botId = 'other'; }
    if (variant === 'wrongMarkerName') events[0].data.bot.name = `${marker}-uncontrolled`;
    if (variant === 'missingId') events[0].id = undefined;
    if (variant === 'wrongSeq') events[0].data.seq = 999;
    if (variant === 'wrongStream') events[0].id = '11223344:101';
    if (variant === 'beforeSavedCursor') { events[0].id = `${streamId}:100`; events[0].data.seq = 100; }
    if (variant === 'afterReconnectBoundary') { events[0].id = `${streamId}:105`; events[0].data.seq = 105; }
    if (variant === 'duplicateEventId') events.splice(1, 0, events[0]);
    if (variant === 'outOfOrderSeq') {
      events[0].id = `${streamId}:102`; events[0].data.seq = 102;
      events[1].id = `${streamId}:101`; events[1].data.seq = 101;
    }
    if (variant === 'renameBeforeCreate') events = [own(101, `${marker}-renamed`), ...events.slice(1)];
    if (variant === 'busyBot') events[0].data.bot.busy = true;
    if (variant === 'ownRuntime') events.unshift({ data: { kind: 'runtime', event: { botId: marker, text: privateText } } });
    const unrelated = [
      { data: { kind: 'bot', bot: { id: 'unrelated-bot', name: privateText, credentials: { token }, description: privateText }, seq: 101 } },
      { data: { kind: 'message', threadId: privateDevice, message: { text: privateText, token } } },
      { data: { kind: 'runtime', event: { botId: 'unrelated-bot', text: privateText } } },
      { data: { kind: 'bot.deleted', botId: 'unrelated-bot', seq: 102 } },
    ];
    if (variant === 'malformedJson') res.write('data: {"kind":"bot",broken}\n\n');
    if (variant === 'invalidSkippedString') res.write('data: {"kind":"message","private":"\\q"}\n\n');
    if (variant === 'invalidSkippedNumber') res.write('data: {"kind":"message","private":01}\n\n');
    for (const event of [...unrelated, ...events]) {
      const frame = `${event.id ? `id: ${event.id}\r\n` : ''}data: ${JSON.stringify(event.data)}\r\n\r\n`;
      if (variant === 'fragmented') for (let i = 0; i < frame.length; i += 13) res.write(frame.slice(i, i + 13));
      else res.write(frame);
    }
    if (variant === 'earlyClose') { res.end(); return; }
    const timer = setInterval(() => {
      if (variant === 'commentsOnly') res.write(': keepalive\n\n');
      else if (variant === 'pingWithId') res.write(`id: ${streamId}:104\ndata: {"kind":"ping"}\n\n`);
      else res.write('data: {"kind":"ping"}\n\n');
    }, 8);
    timers.add(timer); res.on('close', () => { clearInterval(timer); timers.delete(timer); });
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  t.after(async () => { for (const timer of timers) clearInterval(timer); server.closeAllConnections(); await new Promise(resolve => server.close(resolve)); });
  const config = { mode: 'synthetic', target: `http://127.0.0.1:${server.address().port}`, sessionToken: token, expectedEnvironmentId: environment, marker, requestTimeoutMs: 300, eventTimeoutMs: 100, controlTimeoutMs: 100 };
  const control = async contract => {
    await peerClosed;
    assert.equal(contract.phase, 'disconnected'); assert.equal(contract.protocol, protocol);
    assert(state.peerClosed); assert.equal(contract.marker, marker); assert.equal(contract.botId, marker);
    assert.equal(contract.create.id, marker); assert.equal(contract.create.useDefaults, false);
    assert.equal(contract.create.settings.helperModel, false); assert.equal(contract.create.settings.computer, 'off');
    assert(!Object.hasOwn(contract.create, 'preset')); assert(!Object.hasOwn(contract.create, 'routines'));
    assert.equal(contract.rename.name, `${marker}-renamed`);
    state.controls++; state.mutationsComplete = true;
    return { type: 'mutations_complete', protocol, marker, created: true, renamed: true, deleted: true, botAbsentConfirmed: true, noModelRequested: true };
  };
  return { config, control, state };
}

function sanitized(report) {
  const serialized = JSON.stringify(report);
  for (const privateValue of [token, environment, privateText, privateDevice]) assert(!serialized.includes(privateValue));
  assert.equal(report.result, 'protocol_only'); assert.equal(report.nativeMobileAcceptance, 'NOT_TESTED');
  assert.equal(report.sessionCleanup, 'PARENT_REQUIRED');
  assert.equal(report.evidenceClass, 'synthetic/protocol-fixture');
}

for (const variant of ['', 'fragmented']) test(`synthetic controlled replay: ${variant || 'complete'}; receiver GETs only`, async t => {
  const f = await fixture(t, variant);
  const report = await runPhoneEventReplay(f.config, { control: f.control });
  assert.equal(report.status, 'PASS', JSON.stringify(report));
  assert.deepEqual(report.replayedEvents.map(event => event.transition), ['created', 'created', 'renamed', 'deleted']);
  assert.deepEqual(report.replayedEvents.map(event => event.seq), [101, 102, 103, 104]);
  assert.equal(f.state.connections, 2); assert.equal(f.state.controls, 1);
  assert.equal(report.botCleanup, 'CONTROLLER_CONFIRMED_AND_DELETION_REPLAYED');
  assert(f.state.requests.every(req => req.method === 'GET' && !req.path.includes(token) && !req.cookie && !req.origin));
  sanitized(report);
});

const failures = [
  ['wrongSessionLabel', 'DEDICATED_SESSION_LABEL_REQUIRED'], ['wrongEnvironment', 'HA_IDENTITY_MISMATCH'],
  ['clientOnlySession', 'UNFILTERED_ADMIN_SESSION_REQUIRED'],
  ['redirect', 'REDIRECT_REFUSED'], ['html', 'SSE_RESPONSE_INVALID'],
  ['notResumed', 'REPLAY_NOT_RESUMED'], ['boundaryRegression', 'REPLAY_BOUNDARY_INVALID'],
  ['noControlledEvents', 'REPLAY_EVIDENCE_TIMEOUT'], ['missingRename', 'BOT_TRANSITION_OUT_OF_ORDER'],
  ['missingDelete', 'REPLAY_EVIDENCE_TIMEOUT'], ['wrongBotId', 'REPLAY_EVIDENCE_TIMEOUT'],
  ['wrongMarkerName', 'OWN_MARKER_STATE_MISMATCH'], ['missingId', 'EVENT_CURSOR_INVALID'],
  ['wrongSeq', 'REPLAY_EVENT_ID_INVALID'], ['wrongStream', 'REPLAY_EVENT_ID_INVALID'],
  ['beforeSavedCursor', 'REPLAY_EVENT_ID_INVALID'], ['afterReconnectBoundary', 'EVENT_CREATED_AFTER_RECONNECT'],
  ['duplicateEventId', 'DUPLICATE_REPLAY_EVENT_ID'], ['outOfOrderSeq', 'REPLAY_OUT_OF_ORDER'],
  ['renameBeforeCreate', 'BOT_TRANSITION_OUT_OF_ORDER'], ['busyBot', 'TEST_BOT_MODEL_ACTIVITY'],
  ['ownRuntime', 'TEST_BOT_MODEL_ACTIVITY'], ['malformedJson', 'SSE_JSON_INVALID'],
  ['invalidSkippedString', 'SSE_JSON_INVALID'], ['invalidSkippedNumber', 'SSE_JSON_INVALID'],
  ['earlyClose', 'SSE_CLOSED_EARLY'], ['commentsOnly', 'REPLAY_EVIDENCE_TIMEOUT'], ['pingWithId', 'PING_HAS_EVENT_ID'],
];

for (const [variant, code] of failures) test(`rejects insufficient or false replay: ${variant}`, async t => {
  const f = await fixture(t, variant);
  const report = await runPhoneEventReplay(f.config, { control: f.control });
  assert.equal(report.status, 'FAIL'); assert.equal(report.failure.code, code, JSON.stringify(report));
  sanitized(report);
});

test('wrong or incomplete controller acknowledgement never reconnects', async t => {
  const f = await fixture(t);
  for (const change of [{ marker: 'other' }, { botAbsentConfirmed: false }, { noModelRequested: false }]) {
    const local = await fixture(t);
    const report = await runPhoneEventReplay(local.config, { control: async contract => ({ ...await local.control(contract), ...change }) });
    assert.equal(report.status, 'FAIL'); assert.equal(report.failure.code, 'CONTROL_ACK_INVALID');
    assert.equal(local.state.connections, 1); sanitized(report);
  }
  assert.equal(f.state.connections, 0);
});

test('controller failure is sanitized and leaves cleanup with parent', async t => {
  const f = await fixture(t);
  const report = await runPhoneEventReplay(f.config, { control: () => { throw new Error(privateText); } });
  assert.equal(report.status, 'FAIL'); assert.equal(report.failure.code, 'INTERNAL_ERROR');
  assert.equal(report.botCleanup, 'PARENT_MUST_VERIFY'); sanitized(report);
});

test('controller timeout and cancellation cannot become replay pass', async t => {
  const f = await fixture(t);
  const timed = await runPhoneEventReplay(f.config, { control: () => new Promise(() => {}) });
  assert.equal(timed.failure.code, 'CONTROL_TIMEOUT'); assert.equal(timed.status, 'FAIL'); sanitized(timed);
  const next = await fixture(t), abort = new AbortController();
  const cancelled = await runPhoneEventReplay(next.config, { signal: abort.signal, control: () => { abort.abort(); return new Promise(() => {}); } });
  assert.equal(cancelled.failure.code, 'INTERRUPTED'); assert.equal(cancelled.status, 'FAIL'); sanitized(cancelled);
});

test('rejects arbitrary origins, weak markers and missing dedicated session inputs before networking', () => withBotOrigin(botOrigin, async () => {
  const base = { marker: `ha-phone-replay-${randomUUID()}`, sessionToken: token, expectedEnvironmentId: environment };
  for (const input of [{ ...base, target: 'http://127.0.0.1:1' }, { ...base, target: 'https://invalid.example' }, { ...base, marker: 'my-bot' }, { ...base, sessionToken: '' }, { ...base, expectedEnvironmentId: undefined }]) {
    const report = await runPhoneEventReplay(input, { control: () => { throw new Error('must not run'); } });
    assert.equal(report.status, 'FAIL'); assert.equal(report.failure.stage, 'input');
    assert(!JSON.stringify(report).includes(token));
  }
}));

test('live mode takes its only allowed origin from BOT_ORIGIN and has no built-in host', async () => {
  const base = { marker: `ha-phone-replay-${randomUUID()}`, sessionToken: token, expectedEnvironmentId: environment };
  const refuse = async (input, code) => {
    const report = await runPhoneEventReplay(input, { control: () => { throw new Error('must not run'); } });
    assert.equal(report.status, 'FAIL'); assert.deepEqual(report.failure, { stage: 'input', code });
  };
  for (const value of [undefined, '', 'not a url', 'http://bot.example.test', 'https://user:pw@bot.example.test', 'https://bot.example.test/path']) {
    await withBotOrigin(value, () => refuse(base, 'INPUT_BOT_ORIGIN_REQUIRED'));
  }
  await withBotOrigin(botOrigin, async () => {
    for (const target of ['https://other.example.test', 'https://bot.example.test:8443', 'http://127.0.0.1:1234']) await refuse({ ...base, target }, 'INPUT_TARGET_REFUSED');
  });
});

test('CLI consumes stdin NDJSON config/ack and emits only own control plus sanitized result', async t => {
  const f = await fixture(t);
  const child = spawn(process.execPath, [new URL('./test-phone-event-replay.mjs', import.meta.url).pathname], { stdio: ['pipe', 'pipe', 'pipe'], env: { PATH: process.env.PATH } });
  let pending = '', stderr = ''; const messages = [];
  const completed = new Promise((resolve, reject) => { child.on('error', reject); child.on('exit', code => resolve(code)); });
  child.stdout.on('data', chunk => {
    pending += chunk;
    let line;
    while ((line = pending.indexOf('\n')) >= 0) {
      const message = JSON.parse(pending.slice(0, line)); pending = pending.slice(line + 1); messages.push(message);
      if (message.type === 'control') f.control(message).then(ack => child.stdin.end(`${JSON.stringify(ack)}\n`));
    }
  });
  child.stderr.on('data', chunk => { stderr += chunk; });
  child.stdin.write(`${JSON.stringify(f.config)}\n`);
  assert.equal(await completed, 0, stderr);
  assert.equal(messages.length, 2); assert.equal(messages[0].type, 'control'); assert.equal(messages[1].status, 'PASS');
  assert.equal(stderr, ''); sanitized(messages[1]);
  for (const secret of [token, environment, privateText, privateDevice]) assert(!JSON.stringify(messages).includes(secret));
});
