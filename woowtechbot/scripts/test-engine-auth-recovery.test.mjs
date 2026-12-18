// Synthetic fixtures only: these tests perform no login or network/model request.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { mkdtemp, writeFile, chmod, rm, symlink } from 'node:fs/promises';
import { join } from 'node:path';
import { PIN, options, authState, modelResult, modelArgs, fileMetadata, makeReport } from './test-engine-auth-recovery.mjs';

const SECRET = 'CANARY_SYNTHETIC_TOKEN_DO_NOT_EXPORT';
const EMAIL = 'synthetic-private-account@example.invalid';
const ENDPOINT = 'https://synthetic-private-endpoint.example.invalid';
const nonce = 'HA_AUTH_fixture_nonce';
const run = (stdout, code = 0, stderr = '') => ({ stdout, code, stderr, failure: null });
const claudeSuccess = () => run(JSON.stringify({
  type: 'result', subtype: 'success', is_error: false, result: nonce, num_turns: 1,
  permission_denials: [], usage: { quota_warning: 'rate limit reached', token: SECRET },
  email: EMAIL, endpoint: ENDPOINT,
}), 0, `incidental quota metadata ${SECRET}`);
const codexSuccess = () => run([
  { type: 'thread.started', thread_id: SECRET }, { type: 'turn.started' },
  { type: 'item.completed', item: { type: 'agent_message', text: nonce } },
  { type: 'turn.completed', usage: { input_tokens: 20, output_tokens: 4, quota: SECRET } },
].map(v => JSON.stringify(v)).join('\n'));
const engineGood = () => ({
  version_matches: true, credential_metadata_ok: true, auth: 'subscription',
  model: { passed: true, nonce_match: true, tool_actions: false, reason: 'passed' },
});
const metadata = { claude_credentials: { present: true }, codex_credentials: { present: true } };
const before = (extra = {}) => makeReport({
  phase: 'before-restart', evidence: 'installed-cli', runtime: 'a'.repeat(64), metadata,
  engines: { claude: engineGood(), codex: engineGood() }, at: '2026-11-22T01:00:00.000Z', ...extra,
});
const after = (baseline, extra = {}) => makeReport({
  phase: 'after-restart', evidence: 'installed-cli', runtime: 'b'.repeat(64), metadata,
  engines: { claude: engineGood(), codex: engineGood() }, at: '2026-11-22T02:00:00.000Z', baseline, ...extra,
});
function noLeaks(value) {
  const serialized = JSON.stringify(value);
  for (const canary of [SECRET, EMAIL, ENDPOINT]) assert(!serialized.includes(canary));
}

test('CLI arguments require an explicit phase and the matching baseline rules', () => {
  for (const argv of [[], ['--fixture'], ['--phase', 'after-restart'],
    ['--phase', 'before-restart', '--baseline', '/tmp/before.json'],
    ['--phase', 'before-restore', '--engine', SECRET],
    ['--phase', 'before-restore', '--timeout-ms', '30001'],
    ['--phase', 'before-restore', '--codex-model', ENDPOINT]]) {
    assert.throws(() => options(argv), /invalid_arguments/);
  }
  assert.equal(options(['--phase', 'before-restore']).live, false);
  assert.deepEqual(options(['--phase', 'before-restart', '--engine', 'claude']).engines, ['claude']);
});

test('subscription status emits no identity or token fields', () => {
  const status = run(JSON.stringify({ loggedIn: true, authMethod: 'claude.ai', subscriptionType: 'max', email: EMAIL, token: SECRET }));
  assert.equal(authState('claude', status), 'subscription');
  assert.equal(authState('codex', run('', 0, `Logged in using ChatGPT\n${EMAIL} ${SECRET}`)), 'subscription');
  noLeaks(authState('claude', status));
});

test('API key, malformed, signed-out and nonzero status cannot pass as a subscription', () => {
  assert.equal(authState('claude', run('{"loggedIn":true,"authMethod":"api_key"}')), 'other-auth');
  assert.equal(authState('claude', run('{"loggedIn":false}')), 'signed-out');
  assert.equal(authState('claude', run(SECRET)), 'not-confirmed');
  assert.equal(authState('codex', run(`API key configured - ${SECRET}`)), 'other-auth');
  assert.equal(authState('codex', run('Logged in using ChatGPT', 1)), 'not-confirmed');
});

test('Claude successful exact nonce wins over quota words in usage metadata/stderr', () => {
  const result = modelResult('claude', claudeSuccess(), nonce);
  assert.equal(result.passed, true);
  assert.equal(result.reason, 'passed');
  noLeaks(result);
});

test('Codex needs turn.completed and exact assistant text, with no error event', () => {
  assert.equal(modelResult('codex', codexSuccess(), nonce).passed, true);
  const incomplete = codexSuccess();
  incomplete.stdout = incomplete.stdout.split('\n').slice(0, -1).join('\n');
  assert.equal(modelResult('codex', incomplete, nonce).reason, 'turn_not_completed');
  const wrong = codexSuccess();
  wrong.stdout = wrong.stdout.replace(nonce, 'wrong');
  assert.equal(modelResult('codex', wrong, nonce).reason, 'nonce_mismatch');
  noLeaks(modelResult('codex', codexSuccess(), nonce));
});

test('provider failure preserves its known error code without exporting the message', () => {
  const failure = run(JSON.stringify({ type: 'turn.failed', error: {
    code: 'usage_limit_reached', message: `usage_limit_reached: ${SECRET} ${EMAIL} ${ENDPOINT}`,
  } }), 1);
  const result = modelResult('codex', failure, nonce);
  assert.equal(result.passed, false);
  assert.equal(result.reason, 'usage_limit_reached');
  noLeaks(result);
  assert.equal(modelResult('claude', run(JSON.stringify({
    type: 'result', subtype: 'error_during_execution', is_error: true,
    result: `refresh_token_reused ${SECRET}`, usage: { quota: 'ignored' },
  }), 1), nonce).reason, 'refresh_token_reused');
});

test('unknown errors, invalid JSON, timeout and output overflow never export raw text', () => {
  for (const engine of ['claude', 'codex']) {
    for (const result of [run(SECRET, 1, `${EMAIL} ${ENDPOINT}`),
      { ...run(SECRET), failure: 'timeout' }, { ...run(SECRET), failure: 'output_limit' }]) {
      const parsed = modelResult(engine, result, nonce);
      assert.equal(parsed.passed, false);
      noLeaks(parsed);
    }
  }
});

test('Codex tool events and Claude denied tools/extra turns fail even with a matching reply', () => {
  const tools = codexSuccess();
  tools.stdout += `\n${JSON.stringify({ type: 'item.started', item: { type: 'command_execution', command: SECRET } })}`;
  assert.equal(modelResult('codex', tools, nonce).reason, 'unexpected_tool_action');
  for (const extra of [{ num_turns: 2 }, { permission_denials: [{ tool: SECRET }] }]) {
    const frame = JSON.parse(claudeSuccess().stdout);
    assert.equal(modelResult('claude', run(JSON.stringify({ ...frame, ...extra })), nonce).passed, false);
  }
});

test('a successful-looking Codex reply followed by provider error is rejected', () => {
  const result = codexSuccess();
  result.stdout += '\n' + JSON.stringify({ type: 'error', message: 'usage_limit_reached' });
  assert.equal(modelResult('codex', result, nonce).reason, 'usage_limit_reached');
});

test('model commands disable persistence/tools/custom configuration without --bare or bypass', () => {
  const claude = modelArgs('claude', '/tmp/fixture', null);
  assert(claude.includes('--no-session-persistence'));
  assert.equal(claude[claude.indexOf('--tools') + 1], '');
  assert(claude.includes('--strict-mcp-config'));
  assert(claude.includes('{"mcpServers":{}}'));
  assert.equal(claude[claude.indexOf('--setting-sources') + 1], '');
  assert(!claude.includes('--bare'));
  const codex = modelArgs('codex', '/tmp/fixture', null);
  for (const flag of ['--ephemeral', '--ignore-user-config', 'features.shell_tool=false',
    'features.plugins=false', 'features.unified_exec=false', 'model_provider="openai"']) assert(codex.includes(flag));
  assert.equal(codex[codex.indexOf('--sandbox') + 1], 'read-only');
  assert(!codex.join(' ').includes('dangerously'));
});

test('metadata uses stat/realpath even for unreadable synthetic credential files', async () => {
  const root = await mkdtemp('/tmp/engine-auth-fixture-');
  try {
    const file = join(root, 'synthetic-credentials.json');
    await writeFile(file, JSON.stringify({ fixture: 'SYNTHETIC', token: SECRET, email: EMAIL }));
    await chmod(file, 0o000);
    const meta = await fileMetadata(file, root);
    assert.equal(meta.present, true);
    assert.equal(meta.nonempty, true);
    assert.equal(meta.mode, '0');
    assert.equal(meta.in_data, true);
    noLeaks(meta);
    assert.deepEqual(await fileMetadata(join(root, 'absent'), root), { present: false, reason: 'missing' });
    await symlink('/etc/hostname', join(root, 'outside'));
    assert.equal((await fileMetadata(join(root, 'outside'), root)).in_data, false);
  } finally { await rm(root, { recursive: true, force: true }); }
});

test('metadata alone and status alone cannot pass; missing credentials fails despite forged positive status', () => {
  for (const patch of [{ model: undefined }, { credential_metadata_ok: false }, { auth: 'other-auth' }, { version_matches: false }]) {
    const report = before({ engines: { claude: { ...engineGood(), ...patch }, codex: engineGood() } });
    assert.equal(report.engines.claude.phase_passed, false);
    assert.equal(report.complete, false);
    assert.equal(report.all_engines_passed, false);
  }
});

test('synthetic fixtures can never claim real model completion or acceptance', () => {
  const report = before({ evidence: 'synthetic-fixture' });
  assert.equal(report.complete, false);
  assert.equal(report.all_engines_passed, false);
  for (const result of Object.values(report.engines)) {
    assert.equal(result.phase_passed, false);
    assert.equal(result.real_model_completed, false);
    assert.equal(result.reason, 'synthetic_evidence_rejected');
  }
  assert.equal(after(report).complete, false);
});

test('before cannot complete recovery and matching before/after requires a new container runtime', () => {
  const baseline = before();
  assert.equal(baseline.complete, false);
  assert.equal(baseline.all_engines_passed, true);
  assert.equal(after(baseline).complete, true);
  assert.equal(after(baseline).supervisor_action_verified, false);
  const sameRuntime = after(baseline, { runtime: baseline.runtime });
  assert.equal(sameRuntime.complete, false);
  assert.equal(sameRuntime.transition_reason, 'container_transition_not_observed');
});

test('restart/restore phases cannot substitute for one another; bad/future baselines fail', () => {
  const baseline = before();
  for (const changed of [null, { ...baseline, phase: 'before-restore' }, { ...baseline, evidence: 'synthetic-fixture' },
    { ...baseline, pin: { ...PIN, codex: '0.0.0' } }, { ...baseline, at: '2099-01-01T00:00:00Z' },
    { ...baseline, runtime: SECRET }]) assert.equal(after(changed).complete, false);
  assert.equal(after(before({ phase: 'before-restore' }), { phase: 'after-restore' }).complete, true);
});

test('Claude remains independently passed while Codex provider failure keeps aggregate incomplete', () => {
  const engines = { claude: engineGood(), codex: { ...engineGood(), model: {
    passed: false, nonce_match: false, tool_actions: false, reason: 'usage_limit_reached',
  } } };
  const baseline = before({ engines });
  const report = after(baseline, { engines });
  assert.equal(report.engines.claude.recovery_passed, true);
  assert.equal(report.engines.codex.auth, 'subscription');
  assert.equal(report.engines.codex.reason, 'usage_limit_reached');
  assert.equal(report.engines.codex.recovery_passed, false);
  assert.equal(report.complete, false);
  noLeaks(report);
});

test('one selected engine never completes the two-engine acceptance', () => {
  const engines = { claude: engineGood() };
  const report = after(before({ engines }), { engines });
  assert.equal(report.engines.claude.recovery_passed, true);
  assert.equal(report.engines.codex.reason, 'not-selected');
  assert.equal(report.complete, false);
});
