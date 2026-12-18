import assert from 'node:assert/strict';
import { createHash, randomUUID } from 'node:crypto';
import { chmod, mkdir, readFile, writeFile } from 'node:fs/promises';
import { setTimeout as delay } from 'node:timers/promises';

const phase = process.argv[2];
const statePath = process.argv[3] ?? '/fixture/state.json';
const base = 'http://127.0.0.1:8799';
const edge = 'http://127.0.0.1:8080';
const phases = new Set(['create', 'restart-checkpoint', 'restart-verify', 'cold-restore-verify']);

function hash(bytes) {
  return createHash('sha256').update(bytes).digest('hex');
}

async function api(method, path, body, token, contentType, endpoint = base) {
  const headers = {};
  if (body !== undefined && !Buffer.isBuffer(body)) headers['content-type'] = 'application/json';
  if (Buffer.isBuffer(body)) headers['content-type'] = contentType ?? 'application/octet-stream';
  if (token) headers.authorization = `Bearer ${token}`;
  const response = await fetch(`${endpoint}${path}`, {
    method,
    headers,
    ...(body === undefined ? {} : { body: Buffer.isBuffer(body) ? body : JSON.stringify(body) }),
    signal: AbortSignal.timeout(20_000),
  });
  const bytes = Buffer.from(await response.arrayBuffer());
  let value;
  try { value = JSON.parse(bytes.toString('utf8')); } catch { value = undefined; }
  return { status: response.status, bytes, value };
}

async function request(method, path, body, token, contentType, endpoint = base) {
  const result = await api(method, path, body, token, contentType, endpoint);
  assert(result.status >= 200 && result.status < 300, `api_${method.toLowerCase()}_${path.replace(/[^a-zA-Z0-9]+/g, '_')}_status_${result.status}`);
  return result.value;
}

async function waitHealthy() {
  for (let attempt = 0; attempt < 120; attempt += 1) {
    try {
      const response = await fetch(`${base}/api/health`, { signal: AbortSignal.timeout(1_500) });
      if (response.ok) {
        const health = await response.json();
        assert(typeof health.version === 'string' && health.version.length > 0, 'app_version_missing');
        return health.version;
      }
    } catch {}
    await delay(250);
  }
  throw new Error('health_timeout');
}

async function readState() {
  return JSON.parse(await readFile(statePath, 'utf8'));
}

async function saveState(state) {
  await writeFile(statePath, `${JSON.stringify(state)}\n`, { mode: 0o600 });
  await chmod(statePath, 0o600);
}

async function create() {
  const marker = `lifecycle-${randomUUID()}`;
  const botName = `Lifecycle ${marker.slice(-12)}`;
  const attachment = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/pZsAAAAASUVORK5CYII=', 'base64');
  const appFile = Buffer.from(`synthetic app file ${marker}\n`, 'utf8');
  const cfgValue = `synthetic lifecycle profile ${marker}`;

  await request('PATCH', '/api/config', { profile: { aboutMe: cfgValue } });
  const created = await request('POST', '/api/bots', { name: botName });
  const bot = created.bot;
  assert(bot && typeof bot.id === 'string' && typeof bot.threadId === 'string', 'bot_creation_shape');
  const roomName = `Archive ${marker.slice(-12)}`;
  const roomText = `synthetic persisted room message ${marker}`;
  const { group: room } = await request('POST', '/api/groups', {
    name: roomName, memberIds: [bot.id],
    setup: { bulletin: 'Isolated persistence fixture', defaultResponder: { kind: 'mentions' } },
  });
  assert(typeof room.id === 'string' && typeof room.threadId === 'string', 'room_creation_shape');
  // No mention means no bot is asked to run; this tests stored chat content, not AI.
  await request('POST', `/api/groups/${room.id}/messages`, { threadId: room.threadId, text: roomText });

  const uploaded = await request('POST', '/api/attachments', attachment, undefined, 'image/png');
  assert(typeof uploaded.path === 'string', 'attachment_upload_shape');
  const attachmentName = uploaded.path.split('/').at(-1);
  assert(attachmentName, 'attachment_filename');

  const file = await request('POST', `/api/files?name=${encodeURIComponent(`lifecycle-${marker.slice(-8)}.txt`)}`, appFile, undefined, 'text/plain');
  assert(typeof file.path === 'string', 'file_upload_shape');

  const pairing = await request('POST', '/api/auth/pairing', { label: 'Synthetic lifecycle session', scopes: ['client'] });
  assert(typeof pairing.code === 'string' && pairing.code.length > 0, 'pairing_code_shape');
  const paired = await request('POST', '/api/auth/pair', { code: pairing.code, label: 'Synthetic lifecycle fixture' });
  assert(typeof paired.token === 'string' && paired.token.startsWith('omb_sess_'), 'paired_session_shape');

  const fakeClaude = Buffer.from(`${JSON.stringify({ fixture: 'SYNTHETIC FIXTURE ONLY; NOT REAL AUTH', provider: 'claude' })}\n`);
  const fakeCodex = Buffer.from(`${JSON.stringify({ fixture: 'SYNTHETIC FIXTURE ONLY; NOT REAL AUTH', provider: 'codex' })}\n`);
  await mkdir('/data/.claude', { recursive: true, mode: 0o700 });
  await mkdir('/data/.codex', { recursive: true, mode: 0o700 });
  await writeFile('/data/.claude/credentials.json', fakeClaude, { mode: 0o600 });
  await writeFile('/data/.codex/auth.json', fakeCodex, { mode: 0o600 });

  const state = {
    botId: bot.id,
    botName,
    threadId: bot.threadId,
    roomId: room.id,
    roomThreadId: room.threadId,
    roomName,
    roomText,
    profileAboutMe: cfgValue,
    attachmentName,
    attachmentSha256: hash(attachment),
    attachmentBytes: attachment.byteLength,
    filePath: file.path,
    fileSha256: hash(appFile),
    fileBytes: appFile.byteLength,
    sessionToken: paired.token,
    sessionLabel: 'Synthetic lifecycle fixture',
    claudeFixtureSha256: hash(fakeClaude),
    codexFixtureSha256: hash(fakeCodex),
  };
  await saveState(state);
  await assertPersisted(state);
  return {
    ok: true,
    phase,
    records: { bot: true, thread: true, room: true, roomMessage: true, scalarConfig: true, pairedSession: true },
    files: { attachmentBytes: true, appFile: true, syntheticCredentialFixtures: true },
    ids: { botId: bot.id, threadId: bot.threadId },
  };
}

async function assertPersisted(state) {
  const config = await request('GET', '/api/config');
  assert.equal(config.profile?.aboutMe, state.profileAboutMe, 'profile_scalar_preserved');

  const listing = await request('GET', '/api/bots');
  const bot = listing.bots?.find((candidate) => candidate.id === state.botId);
  assert(bot, 'bot_record_preserved');
  assert.equal(bot.name, state.botName, 'bot_name_preserved');
  const task = bot.tasks?.find((candidate) => candidate.threadId === state.threadId);
  assert(task, 'thread_record_preserved');
  const room = listing.groups?.find((candidate) => candidate.id === state.roomId);
  assert(room, 'room_record_preserved');
  assert.equal(room.name, state.roomName, 'room_name_preserved');
  const { messages } = await request('GET', `/api/threads/${state.roomThreadId}/messages`);
  assert(messages.some((message) => message.role === 'user' && message.text === state.roomText), 'room_message_content_preserved');

  const session = await request('GET', '/api/auth/session', undefined, state.sessionToken, undefined, edge);
  assert.equal(session.kind, 'session', 'paired_session_kind');
  assert.equal(session.label, state.sessionLabel, 'paired_session_preserved');

  const attachment = await api('GET', `/api/attachments/${encodeURIComponent(state.attachmentName)}`);
  assert.equal(attachment.status, 200, 'attachment_read_status');
  assert.equal(attachment.bytes.byteLength, state.attachmentBytes, 'attachment_byte_count');
  assert.equal(hash(attachment.bytes), state.attachmentSha256, 'attachment_bytes_preserved');

  const fileBytes = await readFile(state.filePath);
  assert.equal(fileBytes.byteLength, state.fileBytes, 'app_file_byte_count');
  assert.equal(hash(fileBytes), state.fileSha256, 'app_file_bytes_preserved');

  const claudeBytes = await readFile('/data/.claude/credentials.json');
  const codexBytes = await readFile('/data/.codex/auth.json');
  assert.equal(hash(claudeBytes), state.claudeFixtureSha256, 'synthetic_claude_fixture_preserved');
  assert.equal(hash(codexBytes), state.codexFixtureSha256, 'synthetic_codex_fixture_preserved');
  assert.match(claudeBytes.toString('utf8'), /SYNTHETIC FIXTURE ONLY; NOT REAL AUTH/);
  assert.match(codexBytes.toString('utf8'), /SYNTHETIC FIXTURE ONLY; NOT REAL AUTH/);
}

async function verify() {
  const state = await readState();
  await assertPersisted(state);
  return {
    ok: true,
    phase,
    records: { bot: true, thread: true, room: true, roomMessage: true, scalarConfig: true, pairedSession: true },
    files: { attachmentBytes: true, appFile: true, syntheticCredentialFixtures: true },
    ids: { botId: state.botId, threadId: state.threadId },
  };
}

try {
  assert(phases.has(phase), 'unknown_phase');
  const appVersion = await waitHealthy();
  let result;
  if (phase === 'create') result = await create();
  else if (phase === 'restart-checkpoint') {
    const state = await readState();
    await assertPersisted(state);
    result = { ok: true, phase, checkpoint: 'api-state-verified-before-container-stop' };
  } else result = await verify();
  process.stdout.write(`${JSON.stringify({ ...result, appVersion })}\n`);
} catch (error) {
  const reason = error instanceof Error ? error.message : 'unknown_failure';
  process.stdout.write(`${JSON.stringify({ ok: false, phase, error: /^[a-z0-9_-]+$/i.test(reason) ? reason : 'lifecycle_assertion_failed' })}\n`);
  process.exitCode = 1;
}
