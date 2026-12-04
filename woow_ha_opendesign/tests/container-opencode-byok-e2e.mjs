import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { once } from 'node:events';
import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import { createServer } from 'node:http';

// This is deliberately not a credential. It exercises the native browser
// request shape without putting a usable key in an image, /data, or test logs.
const FAKE_API_KEY = 'od-byok-test-key-not-a-secret';
const MODEL = 'od-byok-stream-model';
const COMPLETION = 'OD_BYOK_OPENCODE_STREAM_OK';
const daemonUrl = process.env.OD_BYOK_DAEMON_URL || 'http://127.0.0.1:8099';
const projectId = `byok-opencode-${process.pid}`;
const requests = [];
const startedAt = Date.now();
// Project and run creation answer within seconds; this only bounds a dead daemon.
const REQUEST_TIMEOUT_MS = 180_000;
// The event stream ends when the run ends, and the first byok-opencode run on
// a fresh /data is slow before it reaches the provider: OpenCode 1.18.33 waits
// on its own dependency-install lock (~/.local/state/opencode/locks), which
// the daemon's `opencode models` probe leaves behind, until the lock goes
// stale. That took 170-465 s locally (issue release-gating/281); the old 180 s
// budget sat right on it. 600 s matches the daemon's own 10-minute inactivity
// watchdog, so a run the daemon would still let live is not cut off here.
// OD_BYOK_EVENTS_TIMEOUT_MS shortens it only to exercise the timeout diagnostics.
const RUN_EVENTS_TIMEOUT_MS = Number(process.env.OD_BYOK_EVENTS_TIMEOUT_MS) || 600_000;
// The image pre-installs those plugin dependencies (release-gating/298), so a
// cold first run reaches the provider in seconds. A first provider request
// later than this means the lock wait is back; the run is failed, not waited on.
const PROVIDER_REQUEST_BUDGET_MS = Number(process.env.OD_BYOK_PROVIDER_REQUEST_BUDGET_MS) || 30_000;
const OPENCODE_HOME = '/data/opendesign/home';

function fail(message) {
  throw new Error(message);
}

function seconds(ms) {
  return `${(ms / 1000).toFixed(1)}s`;
}

function redact(value) {
  return String(value).split(FAKE_API_KEY).join('<REDACTED>');
}

async function fetchWithTimeout(url, options, timeoutMs = REQUEST_TIMEOUT_MS) {
  const signal = AbortSignal.timeout(timeoutMs);
  return fetch(url, { ...options, signal });
}

// Reads the run's SSE stream to its end, keeping the last few events so a
// stall can be described. Throws the abort error at the deadline.
async function readRunEvents(url, progress) {
  const response = await fetchWithTimeout(url, {}, RUN_EVENTS_TIMEOUT_MS);
  progress.status = response.status;
  const decoder = new TextDecoder();
  let pending = '';
  for await (const chunk of response.body) {
    const text = decoder.decode(chunk, { stream: true });
    progress.output += text;
    pending += text;
    let boundary;
    while ((boundary = pending.indexOf('\n\n')) !== -1) {
      const frame = pending.slice(0, boundary);
      pending = pending.slice(boundary + 2);
      const data = /^data: (.*)$/m.exec(frame)?.[1] ?? '';
      const name = /^event: (.*)$/m.exec(frame)?.[1] ?? (frame.startsWith(':') ? 'keepalive' : 'message');
      const at = Date.now() - startedAt;
      // done_key is the daemon's own bookkeeping; the first other agent event
      // is OpenCode's session status, i.e. OpenCode finished starting.
      if (name === 'agent' && !data.includes('"done_key"') && progress.firstAgentEventAt === null) {
        progress.firstAgentEventAt = at;
      }
      progress.eventCount += 1;
      progress.lastEvents.push({ at: seconds(at), event: name, data: data.slice(0, 300) });
      if (progress.lastEvents.length > 5) progress.lastEvents.shift();
    }
  }
  return response;
}

function sh(command, args) {
  try {
    return execFileSync(command, args, { encoding: 'utf8', timeout: 10_000 }).trim();
  } catch (error) {
    return `(${command} failed: ${error.message.split('\n')[0]})`;
  }
}

// What the OpenCode child was doing: its processes, its dependency-install
// lock (holder pid and heartbeat age; a dead holder is waited out until the
// heartbeat is 60 s old) and whether the install finished.
function openCodeState() {
  const lockDir = `${OPENCODE_HOME}/.local/state/opencode/locks`;
  const locks = existsSync(lockDir) ? readdirSync(lockDir).map((name) => {
    const path = `${lockDir}/${name}`;
    let holder = null;
    let heartbeatAge = null;
    try { holder = JSON.parse(readFileSync(`${path}/meta.json`, 'utf8')).pid; } catch {}
    try { heartbeatAge = seconds(Date.now() - statSync(`${path}/heartbeat`).mtimeMs); } catch {}
    return { name, holder, heartbeatAge };
  }) : [];
  const logDir = `${OPENCODE_HOME}/.local/share/opencode/log`;
  const logs = existsSync(logDir) ? readdirSync(logDir).sort() : [];
  const logTail = logs.length
    ? readFileSync(`${logDir}/${logs.at(-1)}`, 'utf8').trim().split('\n').slice(-15).map((line) => line.slice(0, 240))
    : [];
  return {
    processes: sh('ps', ['-o', 'pid,etime,args']).split('\n').filter((line) => /opencode/.test(line) && !/ps -o/.test(line)),
    locks,
    pluginDependenciesInstalled: existsSync(`${OPENCODE_HOME}/.config/opencode/node_modules/@opencode-ai/plugin`),
    logTail,
  };
}

const RUN_STATE_FIELDS = [
  'status', 'childPid', 'childExited', 'exitCode', 'signal', 'error', 'errorCode',
  'failureCategory', 'failureDetail', 'retryable', 'manualResumeAttemptCount',
];

async function runState(runId) {
  if (!runId) return 'no run id';
  try {
    const response = await fetchWithTimeout(`${daemonUrl}/api/runs/${encodeURIComponent(runId)}`, {}, 10_000);
    const body = await response.json();
    return Object.fromEntries(RUN_STATE_FIELDS.filter((key) => key in body).map((key) => [key, body[key]]));
  } catch (error) {
    return `(GET /api/runs/<id> failed: ${error.message})`;
  }
}

async function printDiagnostics(reason, runId, progress) {
  const report = {
    reason,
    elapsed: seconds(Date.now() - startedAt),
    runId,
    runState: await runState(runId),
    eventStream: {
      httpStatus: progress.status,
      eventsReceived: progress.eventCount,
      firstAgentEventAt: progress.firstAgentEventAt === null ? null : seconds(progress.firstAgentEventAt),
      lastEvents: progress.lastEvents,
    },
    // The mock model server's view: zero requests means the run never reached
    // the provider (stuck before or during OpenCode startup).
    providerRequests: requests.map(({ authorization, ...request }) => ({
      ...request,
      authorizationMatches: authorization === `Bearer ${FAKE_API_KEY}`,
    })),
    openCode: openCodeState(),
  };
  console.error(`native byok-opencode diagnostics:\n${redact(JSON.stringify(report, null, 2))}`);
}

const provider = createServer((request, response) => {
  let body = '';
  request.setEncoding('utf8');
  request.on('data', (chunk) => { body += chunk; });
  request.on('end', () => {
    let parsedBody;
    try {
      parsedBody = JSON.parse(body);
    } catch {
      parsedBody = null;
    }
    const atMs = Date.now() - startedAt;
    requests.push({
      atMs,
      at: seconds(atMs),
      method: request.method,
      path: request.url,
      authorization: request.headers.authorization,
      model: parsedBody?.model,
      stream: parsedBody?.stream,
    });

    const authenticated = request.method === 'POST'
      && request.url === '/v1/chat/completions'
      && request.headers.authorization === `Bearer ${FAKE_API_KEY}`
      && parsedBody?.model === MODEL
      && parsedBody?.stream === true;
    if (!authenticated) {
      response.writeHead(401, { 'content-type': 'application/json' });
      response.end('{"error":{"message":"mock authentication or request mismatch"}}');
      return;
    }

    response.writeHead(200, {
      'cache-control': 'no-cache',
      connection: 'keep-alive',
      'content-type': 'text/event-stream; charset=utf-8',
    });
    const chunk = (delta, finishReason = null) => JSON.stringify({
      id: 'od-byok-mock-stream',
      object: 'chat.completion.chunk',
      created: 0,
      model: MODEL,
      choices: [{ index: 0, delta, finish_reason: finishReason }],
    });
    response.write(`data: ${chunk({ role: 'assistant', content: COMPLETION })}\n\n`);
    response.write(`data: ${chunk({}, 'stop')}\n\n`);
    response.end('data: [DONE]\n\n');
  });
});

provider.listen(0, '127.0.0.1');
await once(provider, 'listening');
const address = provider.address();
if (!address || typeof address === 'string') fail('mock provider did not bind a TCP port');

let runId = null;
const progress = { status: null, output: '', eventCount: 0, firstAgentEventAt: null, lastEvents: [] };
try {
  const projectResponse = await fetchWithTimeout(`${daemonUrl}/api/projects`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({
      id: projectId,
      name: 'Native OpenCode BYOK streaming smoke',
      skipDiscoveryBrief: true,
    }),
  });
  if (!projectResponse.ok) fail(`could not create native BYOK smoke project (HTTP ${projectResponse.status})`);

  // This is the upstream browser-local API BYOK request contract. The provider
  // object is sent only for this run; the launcher/add-on never persists it.
  const runResponse = await fetchWithTimeout(`${daemonUrl}/api/runs`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', 'x-od-client': 'web' },
    body: JSON.stringify({
      agentId: 'byok-opencode',
      projectId,
      message: `Reply with exactly ${COMPLETION}.`,
      currentPrompt: `Reply with exactly ${COMPLETION}.`,
      priorTranscript: '',
      conversationId: null,
      sessionMode: 'chat',
      model: MODEL,
      byokProvider: {
        protocol: 'openai',
        apiKey: FAKE_API_KEY,
        baseUrl: `http://127.0.0.1:${address.port}/v1`,
        model: MODEL,
        requiresApiKey: true,
      },
    }),
  });
  if (!runResponse.ok) fail(`native byok-opencode run creation failed (HTTP ${runResponse.status})`);
  const created = await runResponse.json();
  if (typeof created?.runId !== 'string' || !created.runId) fail('native byok-opencode did not create a run');
  runId = created.runId;

  const streamResponse = await readRunEvents(
    `${daemonUrl}/api/runs/${encodeURIComponent(created.runId)}/events`,
    progress,
  );
  const runOutput = progress.output;
  if (!streamResponse.ok) fail(`native byok-opencode event stream failed (HTTP ${streamResponse.status})`);
  if (!runOutput.includes(COMPLETION)) fail('native byok-opencode stream did not contain the mock completion');

  // OpenCode may issue one preliminary capability probe before the actual
  // completion. Assert the credential-bearing streaming request itself rather
  // than incorrectly treating that probe as a duplicate generation.
  const completionRequests = requests.filter((request) => (
    request.method === 'POST'
    && request.path === '/v1/chat/completions'
    && request.authorization === `Bearer ${FAKE_API_KEY}`
    && request.model === MODEL
    && request.stream === true
  ));
  assert.ok(completionRequests.length >= 1, 'the selected provider must receive a streaming completion request');
  const firstProviderRequestMs = requests[0].atMs;
  if (firstProviderRequestMs > PROVIDER_REQUEST_BUDGET_MS) {
    fail(`first provider request after ${seconds(firstProviderRequestMs)}, over the ${seconds(PROVIDER_REQUEST_BUDGET_MS)} cold-start budget`);
  }
  console.log(
    `native byok-opencode mock stream passed (first agent event ${seconds(progress.firstAgentEventAt ?? 0)}, `
    + `first provider request ${seconds(firstProviderRequestMs)}, `
    + `total ${seconds(Date.now() - startedAt)}, ${requests.length} provider request(s))`,
  );
} catch (error) {
  const reason = error?.name === 'TimeoutError'
    ? `no end of the run event stream within ${seconds(RUN_EVENTS_TIMEOUT_MS)}`
    : redact(error?.message ?? error);
  await printDiagnostics(reason, runId, progress);
  throw error;
} finally {
  await new Promise((resolve) => provider.close(resolve));
}
