// Pipe into node in the disposable HA container as UID 1001. The HA browser
// always uses the same public ID. The image chooses the engine at daemon boot.
import { execFileSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { once } from 'node:events';
import { existsSync } from 'node:fs';
import { createServer } from 'node:http';

const AGENT = 'byok-opencode';
const RUNTIME = '/app/apps/daemon/dist/runtimes/byok-runtime.js';
const RUN_EVENTS_TIMEOUT_MS = Number(process.env.OD_BYOK_EVENTS_TIMEOUT_MS) || 600_000;
const PROVIDER_REQUEST_BUDGET_MS = Number(process.env.OD_BYOK_PROVIDER_REQUEST_BUDGET_MS) || 30_000;

// Only fixed messages and numeric status/timing data are safe to print. Never
// dump daemon responses, argv, provider headers, process lists or raw logs.
class SmokeFailure extends Error {}
function check(ok, message) {
  if (!ok) throw new SmokeFailure(message);
}

export function selectEngine(env, hasSelector, rollback) {
  const runtime = env.OD_BYOK_RUNTIME;
  if (rollback) {
    check(hasSelector && runtime === 'opencode' && env.OPENCODE_PURE === '1'
      && env.OPENCODE_DISABLE_AUTOUPDATE === 'true' && env.OPENCODE_DISABLE_MODELS_FETCH === 'true'
      && env.OPENCODE_DISABLE_DEFAULT_PLUGINS === 'true', 'missing OpenCode rollback settings');
    return 'opencode';
  }
  if (!hasSelector) {
    check(!runtime || runtime === 'opencode', 'image selects an unsupported BYOK engine');
    return 'opencode';
  }
  check(runtime === 'pi', 'Pi-capable image must default to Pi');
  return 'pi';
}

function verifyEvents(raw, format, completion) {
  let reply = '';
  let status;
  for (const frame of raw.replaceAll('\r\n', '\n').split('\n\n')) {
    const name = /^event:\s*(\S+)/m.exec(frame)?.[1];
    if (name === 'error') throw new SmokeFailure('daemon reported a run error');
    if (!['start', 'agent', 'end'].includes(name)) continue;
    const data = JSON.parse([...frame.matchAll(/^data: *(.*)$/gm)].map(match => match[1]).join('\n'));
    if (name === 'start') {
      check(data.agentId == null || data.agentId === AGENT, 'unexpected run agent');
      check(data.streamFormat == null || data.streamFormat === format, 'unexpected run stream format');
    }
    if (name === 'agent' && data.type === 'text_delta') reply += data.delta;
    if (name === 'end') status = data.status;
  }
  check(status === 'succeeded', 'BYOK run did not succeed');
  check(reply.trim() === completion, 'missing or incorrect mock completion');
}

export async function smoke({ base, engine, version }) {
  const format = engine === 'pi' ? 'pi-rpc' : 'json-event-stream';
  const model = engine === 'pi' ? 'vendor/smoke-model:8b' : 'gpt-4.1-mini';
  const key = 'sk-woow-ha-byok-' + randomUUID().replaceAll('-', '');
  const completion = 'OD_BYOK_STREAM_OK_' + randomUUID();
  const api = async (route, body, timeout = 180_000) => {
    const response = await fetch(base + route, {
      method: body ? 'POST' : 'GET', signal: AbortSignal.timeout(timeout), redirect: 'error',
      headers: { 'content-type': 'application/json', 'x-od-client': 'web', origin: base },
      body: body && JSON.stringify(body),
    });
    const text = await response.text();
    check(!text.includes(key) && ![...response.headers.values()].some(value => value.includes(key)),
      'BYOK key in daemon response');
    check(response.ok, `daemon returned HTTP ${response.status}`);
    return text;
  };

  const { agents } = JSON.parse(await api('/api/agents'));
  const matches = agents.filter(entry => entry.id === AGENT);
  check(matches.length === 1 && matches[0].available === true, 'missing or unavailable BYOK agent');
  check(matches[0].streamFormat === format, 'BYOK agent has the wrong stream format');
  check(version && matches[0].version === version, 'BYOK agent version differs from CLI on PATH');

  let answers = 0;
  let titles = 0;
  let invalid = false;
  let firstRequestMs;
  const provider = createServer((request, response) => {
    let raw = '';
    request.setEncoding('utf8');
    request.on('data', chunk => { raw += chunk; });
    request.on('end', () => {
      firstRequestMs ??= Date.now() - started;
      let body;
      try { body = JSON.parse(raw); } catch { /* rejected below */ }
      const title = body?.messages?.[0]?.content?.startsWith?.('You are a title generator.');
      if (request.method !== 'POST' || request.url !== '/v1/chat/completions'
        || request.headers.authorization !== `Bearer ${key}` || body?.model !== model || body.stream !== true
        || (title && (engine !== 'opencode' || body.tools?.length))) {
        invalid = true;
        response.writeHead(401, { 'content-type': 'application/json' }).end('{"error":{"message":"invalid request"}}');
        return;
      }
      if (title) titles++;
      else answers++;
      const chunk = (delta, finish = null) => ({
        id: 'chatcmpl-smoke', object: 'chat.completion.chunk', created: 1, model,
        choices: [{ index: 0, delta, finish_reason: finish }],
      });
      response.writeHead(200, { 'content-type': 'text/event-stream', 'cache-control': 'no-cache' });
      for (const frame of [chunk({ role: 'assistant', content: '' }),
        chunk({ content: title ? 'Smoke title' : completion }), chunk({}, 'stop')]) {
        response.write(`data: ${JSON.stringify(frame)}\n\n`);
      }
      response.end('data: [DONE]\n\n');
    });
  });
  const started = Date.now();
  provider.listen(0, '127.0.0.1');
  await once(provider, 'listening');
  try {
    const projectId = 'byok-smoke-' + randomUUID();
    await api('/api/projects', { id: projectId, name: 'HA BYOK smoke', skipDiscoveryBrief: true });
    const message = 'Reply with a short confirmation.';
    const created = JSON.parse(await api('/api/runs', {
      agentId: AGENT, projectId, message, currentPrompt: message, priorTranscript: '',
      conversationId: null, sessionMode: 'chat', model,
      byokProvider: {
        protocol: 'openai', apiKey: key, model, requiresApiKey: true,
        baseUrl: `http://127.0.0.1:${provider.address().port}/v1`,
      },
    }));
    check(typeof created.runId === 'string' && created.runId, 'missing run ID');
    check(created.agentId == null || created.agentId === AGENT, 'unexpected run agent');
    const events = await api(`/api/runs/${encodeURIComponent(created.runId)}/events`, undefined, RUN_EVENTS_TIMEOUT_MS);
    check(!invalid && answers === 1 && titles <= 1, 'unexpected provider request or count');
    check(firstRequestMs <= PROVIDER_REQUEST_BUDGET_MS, `cold provider request took ${firstRequestMs} ms`);
    verifyEvents(events, format, completion);
    return firstRequestMs;
  } finally {
    provider.closeAllConnections();
    await new Promise(resolve => provider.close(resolve));
  }
}

if (import.meta.main) {
  try {
    const rollback = process.argv[2] === '--rollback';
    check(process.argv.length === (rollback ? 3 : 2), 'unexpected smoke arguments');
    check(process.getuid() === 1001, 'expected UID 1001');
    const engine = selectEngine(process.env, existsSync(RUNTIME), rollback);
    const version = execFileSync(engine, ['--version'], {
      encoding: 'utf8', timeout: 60_000, stdio: ['ignore', 'pipe', 'ignore'],
    }).trim();
    const ms = await smoke({ base: 'http://127.0.0.1:8099', engine, version });
    console.error(`HA BYOK through ${engine} passed, first provider request in ${ms} ms`);
    console.log(engine);
  } catch (error) {
    const reason = error instanceof SmokeFailure ? error.message
      : error?.name === 'TimeoutError' ? 'timeout' : 'CLI, HTTP or stream failure';
    console.error(`HA BYOK smoke failed: ${reason}`);
    process.exitCode = 1;
  }
}
