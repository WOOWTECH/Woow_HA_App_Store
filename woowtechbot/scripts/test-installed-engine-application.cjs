'use strict';

// Run inside the authorized HA add-on as maus. Only a newly created test bot is
// touched; the server's settings and pre-existing bots are never changed.
const assert = require('node:assert/strict');
const { randomUUID } = require('node:crypto');
const { execFile } = require('node:child_process');
let stage = 'validate_phase';
let requestStage = '';

function applicationOptions(argv) {
  const phase = argv[0];
  if (!['before-restart', 'after-restart', 'before-restore', 'after-restore'].includes(phase)) {
    throw new Error('expected a named recovery phase');
  }
  let engine = 'claude', model;
  for (let i = 1; i < argv.length; i += 2) {
    const value = argv[i + 1];
    if (!value) throw new Error('missing argument');
    if (argv[i] === '--engine') engine = value;
    else if (argv[i] === '--model') model = value;
    else throw new Error('unknown argument');
  }
  if (!['claude', 'codex'].includes(engine)) throw new Error('unsupported engine');
  if (engine === 'codex' && (!model || !/^gpt-[a-z0-9][a-z0-9.-]{0,63}$/.test(model))) {
    throw new Error('Codex requires an explicit model ID');
  }
  model ??= 'claude-haiku-5-5';
  if (engine === 'claude' && model !== 'claude-haiku-5-5') throw new Error('unsupported Claude test model');
  // Both pinned adapters reject narrowing native tools through toolScope.
  // Keep their native category while excluding MCP; the observed turn must
  // still contain exactly one nonce reply and no tool events.
  return { phase, engine, model, allow: ['native:*'] };
}

function applicationThread(result, id) {
  assert.equal(result?.targetType, 'bot', 'CLI must target the new test bot');
  assert.equal(result.targetId, id, 'CLI must target the new test bot');
  assert.match(result.threadId, /^[0-9a-f-]{36}$/, 'CLI must identify its task thread');
  return result.threadId;
}

function inspectApplicationMessages(page, started, marker) {
  assert.equal(page.hasMore, false, 'a partial history cannot prove no tool events');
  const messages = page.messages;
  assert.ok(Array.isArray(messages));
  assert.ok(messages.every(message => typeof message.at === 'number'), 'message timestamps must be epoch milliseconds');
  const current = messages.filter(message => message.at >= started);
  return {
    toolEvents: current.filter(message => message.kind === 'tool' || message.tool).length,
    exactReplies: current.filter(message => message.role === 'bot' && message.kind === 'text' &&
      message.turnTerminal && message.text?.trim() === marker).length,
  };
}

function successfulApplicationRun(exitCode, result, { exactReplies, toolEvents }) {
  return exitCode === 0 && result.ok === true && result.exitCode === 0 &&
    result.status === 'settled' && result.state === 'completed' && exactReplies === 1 && toolEvents === 0;
}

async function cleanupTestBot(api, { id, name, originalIds }) {
  assert.match(name, /^HA credential recovery [0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/);
  assert.ok(!id || !originalIds.includes(id), 'cleanup cannot select an original bot');
  const current = (await api('GET', '/api/bots?messages=0')).bots;
  assert.ok(Array.isArray(current));
  const matches = current.filter(bot => bot.name === name);
  assert.ok(matches.length <= 1, 'ambiguous test identity requires manual cleanup');
  const target = id ? current.find(bot => bot.id === id) : matches[0];
  if (target) {
    assert.ok(!originalIds.includes(target.id), 'cleanup cannot select an original bot');
    assert.equal(target.name, name, 'cleanup may only delete its own test bot');
    const path = `/api/bots/${encodeURIComponent(target.id)}`;
    const confirmed = (await api('GET', `${path}?messages=0`)).bot;
    assert.equal(confirmed?.id, target.id);
    assert.equal(confirmed?.name, name, 'test identity changed before deletion');
    await api('DELETE', path);
  }
  const after = (await api('GET', '/api/bots?messages=0')).bots.map(bot => bot.id).sort();
  assert.deepEqual(after, originalIds, 'pre-existing bot identities must be preserved');
  return true;
}

async function run() {
  const { phase, engine, model, allow } = applicationOptions(process.argv.slice(2));
  const base = 'http://127.0.0.1:8799';
  async function api(method, path, body) {
    requestStage = `${method} ${path.includes('/api/bots/') ? '/api/bots/:test-id' : path}`;
    const response = await fetch(base + path, {
      method,
      signal: AbortSignal.timeout(15000),
      headers: { 'content-type': 'application/json', connection: 'close' },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
    const text = await response.text();
    let value = {};
    if (text && method !== 'DELETE') value = JSON.parse(text);
    assert.ok(response.ok, `local application request failed (${response.status})`);
    return value;
  }

  stage = 'existing_bots';
  const original = (await api('GET', '/api/bots?messages=0')).bots;
  assert.ok(Array.isArray(original));
  assert.equal(original.some(bot => bot.busy || bot.waitingForTeammates), false,
    'defer recovery acceptance while an existing bot is working');
  const originalIds = original.map(bot => bot.id).sort();
  const name = `HA credential recovery ${randomUUID()}`;
  const marker = `HA_${engine.toUpperCase()}_OK_${randomUUID().replaceAll('-', '')}`;
  let id, passed = false, cleaned = false, exitCode = null, error = 'not_run', toolEvents = null, historyComplete = false;
  try {
    stage = 'create_test_bot';
    const made = await api('POST', '/api/bots', {
      name, useDefaults: false,
      settings: { helperModel: false, computer: 'off', approvalMode: 'ask',
        browser: false, composio: false, mcpServers: [], toolScope: { allow } },
      modelSelection: { instanceId: engine, model },
    });
    id = made.bot?.id;
    assert.ok(id && !originalIds.includes(id), 'test bot must be new');
    assert.equal(made.bot.modelSelection.instanceId, engine);
    assert.equal(made.bot.modelSelection.model, model);
    assert.deepEqual(made.bot.toolScope, { allow });
    stage = 'application_turn';
    const started = Date.now();
    const commandArgs = [
      'run', id, `Reply with exactly ${marker}. Do not use tools or change anything.`,
      '--timeout', '90s', '--on-timeout', 'stop', '--json', '--url', base,
    ];
    const commandOptions = {
      env: { HOME: '/data', PATH: '/usr/local/bin:/usr/bin:/bin', LANG: 'C.UTF-8' },
      cwd: '/tmp', encoding: 'utf8', timeout: 110000, maxBuffer: 4 * 1024 * 1024,
    };
    const response = await new Promise(resolve => {
      execFile('openmausbot', commandArgs, commandOptions, (error, stdout, stderr) => {
        resolve({ status: error ? (typeof error.code === 'number' ? error.code : null) : 0,
          error, stdout, stderr });
      });
    });
    exitCode = response.status;
    let result;
    try { result = JSON.parse(response.stdout); } catch {}
    const thread = applicationThread(result, id);
    // `run` creates a task thread; the bot's initial thread has no turn messages.
    const page = await api('GET', `/api/threads/${encodeURIComponent(thread)}/messages`);
    const { exactReplies, toolEvents: observedTools } = inspectApplicationMessages(page, started, marker);
    toolEvents = observedTools;
    historyComplete = true;
    passed = successfulApplicationRun(response.status, result, { exactReplies, toolEvents });
    const raw = `${response.stdout || ''}\n${response.stderr || ''}`;
    error = passed ? 'none' : /native tool selection is not supported/i.test(raw)
      ? 'native_tool_selection_unsupported' : /selected MCP configuration/i.test(raw)
      ? 'selected_mcp_configuration_unconfirmed' : /shell environment policy/i.test(raw)
        ? 'shell_environment_policy_unconfirmed' : /usage.limit.reached|hit your.*limit|quota/i.test(raw)
      ? 'provider_usage_limit' : /invalid.credentials|unauthorized|401/i.test(raw)
        ? 'invalid_credentials' : response.error?.code === 'ETIMEDOUT'
          ? 'timeout' : response.status === 0 ? 'unexpected_reply' : 'application_turn_failed';
  } finally {
    stage = 'cleanup_test_bot';
    cleaned = await cleanupTestBot(api, { id, name, originalIds });
  }
  console.log(JSON.stringify({
    scope: 'real installed HA application with its configured subscription',
    phase, engine, model, exit_code: exitCode,
    live_reply_exact: passed, tool_allow_list_requested: allow,
    tool_event_history_checked: toolEvents !== null, tool_events: toolEvents,
    history_complete_checked: historyComplete,
    existing_bot_ids_preserved: cleaned,
    test_bot_removed: cleaned, error_class: error,
  }));
  if (!passed) process.exitCode = 1;
}

module.exports = { cleanupTestBot, applicationOptions, applicationThread, inspectApplicationMessages, successfulApplicationRun };
if (require.main === module || process.argv[1] === '-') run().catch(error => {
  console.error(JSON.stringify({ result: 'FAIL', stage,
    request_stage: requestStage, error_name: error?.name || 'unknown',
    error_class: error?.code === 'ERR_ASSERTION' ? 'assertion' : 'harness_request',
    local_http_status: /local application request failed \((\d+)\)/.exec(error?.message || '')?.[1] || null }));
  process.exitCode = 1;
});
