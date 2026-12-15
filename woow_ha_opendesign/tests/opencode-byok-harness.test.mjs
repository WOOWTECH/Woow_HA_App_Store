import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { once } from 'node:events';
import { createServer } from 'node:http';
import test from 'node:test';
import { selectEngine, smoke } from './container-opencode-byok-e2e.mjs';

const fallback = {
  OD_BYOK_RUNTIME: 'opencode', OPENCODE_PURE: '1', OPENCODE_DISABLE_AUTOUPDATE: 'true',
  OPENCODE_DISABLE_MODELS_FETCH: 'true', OPENCODE_DISABLE_DEFAULT_PLUGINS: 'true',
};

test('the core selector and image default must agree before Pi checks run', () => {
  assert.equal(selectEngine({}, false, false), 'opencode');
  assert.equal(selectEngine({ OD_BYOK_RUNTIME: 'pi' }, true, false), 'pi');
  assert.throws(() => selectEngine({ OD_BYOK_RUNTIME: 'pi' }, false, false));
  for (const value of ['', 'opencode', 'unknown']) {
    assert.throws(() => selectEngine({ OD_BYOK_RUNTIME: value }, true, false));
  }
  assert.throws(() => selectEngine(fallback, false, true));
  assert.equal(selectEngine(fallback, true, true), 'opencode');
  for (const key of Object.keys(fallback)) {
    assert.throws(() => selectEngine({ ...fallback, [key]: undefined }, true, true));
  }
});

// The only stand-in is a loopback daemon. The harness owns the provider and
// disposable key. Exercise the same browser /api/runs path as the HA image.
async function exercise(engine, options = {}) {
  const version = engine === 'pi' ? '1.1.0' : '1.18.33';
  const streamFormat = engine === 'pi' ? 'pi-rpc' : 'json-event-stream';
  let output = '';
  let request;
  const daemon = createServer(async (req, res) => {
    if (req.url === '/api/agents') {
      const entry = { id: 'byok-opencode', available: true, version, streamFormat, ...options.entry };
      return res.end(JSON.stringify({ agents: options.missing ? [] : [entry] }));
    }
    if (req.url === '/api/projects') return res.end('{}');
    if (req.url === '/api/runs') {
      let body = '';
      for await (const chunk of req) body += chunk;
      const { agentId, model, byokProvider } = JSON.parse(body);
      request = { agentId, model, protocol: byokProvider.protocol, client: req.headers['x-od-client'] };
      const send = async (title) => {
        const result = await fetch(byokProvider.baseUrl + '/chat/completions', {
          method: 'POST',
          headers: { authorization: 'Bearer ' + (options.wrongKey ? 'wrong' : byokProvider.apiKey) },
          body: JSON.stringify({ model, stream: true, messages: [
            { content: title ? 'You are a title generator. Provide a title.' : 'Answer' },
          ] }),
        });
        if (!result.ok) return '';
        const frames = (await result.text()).split('\n').filter(line => line.startsWith('data: {'));
        return frames.map(line => JSON.parse(line.slice(6)).choices[0]?.delta.content ?? '').join('');
      };
      for (let i = 0; i < (options.titles ?? 0); i++) await send(true);
      output = await send(false);
      if (options.duplicate) await send(false);
      if (options.leak) output += byokProvider.apiKey;
      if (options.echo) output = 'Reply with a short confirmation.';
      return res.end(JSON.stringify({ runId: 'fixture', agentId: options.reported ?? agentId }));
    }
    if (req.url === '/api/runs/fixture/events') {
      res.writeHead(200, { 'content-type': 'text/event-stream' });
      const event = (type, data) => res.write(`event: ${type}\r\ndata: ${JSON.stringify(data)}\r\n\r\n`);
      event('start', { agentId: 'byok-opencode', streamFormat: options.startedAs ?? streamFormat });
      event('agent', { type: 'text_delta', delta: output.slice(0, 8) });
      event('agent', { type: 'text_delta', delta: output.slice(8) });
      event('end', { status: options.status ?? 'succeeded' });
      return res.end();
    }
    res.writeHead(404).end();
  });
  daemon.listen(0, '127.0.0.1');
  await once(daemon, 'listening');
  try {
    await smoke({ base: `http://127.0.0.1:${daemon.address().port}`, engine, version });
    return request;
  } finally {
    daemon.closeAllConnections();
    await new Promise(resolve => daemon.close(resolve));
  }
}

test('Pi and OpenCode keep the same browser agent ID and send the expected model', async () => {
  const common = { agentId: 'byok-opencode', client: 'web', protocol: 'openai' };
  assert.deepEqual(await exercise('pi'), { ...common, model: 'vendor/smoke-model:8b' });
  assert.deepEqual(await exercise('opencode', { titles: 1 }), { ...common, model: 'gpt-4.1-mini' });
});

test('wrong format, CLI version, unavailable or missing BYOK entry fail before generation', async () => {
  await assert.rejects(exercise('pi', { missing: true }), /agent/);
  for (const entry of [{ available: false }, { version: 'wrong' }, { streamFormat: 'json-event-stream' }]) {
    await assert.rejects(exercise('pi', { entry }), /agent/);
  }
  await assert.rejects(exercise('opencode', { entry: { streamFormat: 'pi-rpc' } }), /agent/);
  await assert.rejects(exercise('pi', { reported: 'pi' }), /agent/);
  await assert.rejects(exercise('pi', { startedAs: 'json-event-stream' }), /format/);
});

test('the provider receives exactly one answer request and at most one OpenCode title', async () => {
  for (const [engine, options] of [['pi', { titles: 1 }], ['opencode', { titles: 2 }],
    ['opencode', { duplicate: true }], ['pi', { duplicate: true }], ['pi', { wrongKey: true }]]) {
    await assert.rejects(exercise(engine, options), /provider/);
  }
});

test('a failed run, a prompt echo or a key in the stream cannot pass or reveal the key', async () => {
  await assert.rejects(exercise('pi', { status: 'failed' }), /succeed/);
  await assert.rejects(exercise('pi', { echo: true }), /completion/);
  await assert.rejects(exercise('pi', { leak: true }), error => {
    assert.match(error.message, /key/);
    assert.doesNotMatch(error.stack, /sk-|Bearer /);
    return true;
  });
});

// Exercise orchestration without Docker. The stand-in reports only container
// lifecycle events, never environment dumps, simulated logs or test keys.
function runGate(engine, failure = '') {
  const commands = `
    docker() {
      local command=$1
      shift
      case "$command" in
        inspect) echo sha256:fixture ;;
        run)
          [[ " $* " == *" --network none "* && " $* " == *" -v /data "* ]] || exit 20
          for arg in OD_BYOK_RUNTIME=opencode OPENCODE_PURE=1 OPENCODE_DISABLE_AUTOUPDATE=true \\
            OPENCODE_DISABLE_MODELS_FETCH=true OPENCODE_DISABLE_DEFAULT_PLUGINS=true; do
            [[ " $* " == *" -e $arg "* ]] || exit 21
          done
          [[ \${!#} == sha256:fixture ]] || exit 22
          echo rollback
          ;;
        exec)
          case "$*" in
            *'node --input-type=module'*)
              cat >/dev/null
              [[ "$*" == *1001:1001* ]] || exit 23
              if [[ "$*" == *--rollback* ]]; then
                [[ "$*" == *'rollback '* ]] || exit 24
                echo rollback-tested >&2
                [[ $FAIL != rollback ]] || return 25
                echo opencode
              else
                [[ "$*" == *'primary '* ]] || exit 26
                echo primary-tested >&2
                echo "$ENGINE"
              fi ;;
            *'/api/health'*) return 0 ;;
            *'rg '*)
              [[ "$*" == *'/data /tmp'* ]] || exit 27
              echo scanned >&2
              [[ $FAIL != files ]] ;;
            *) exit 28 ;;
          esac ;;
        logs)
          echo 'untrusted diagnostic'
          if [[ $FAIL == logs || ($FAIL == fallback-logs && $1 == rollback) ]]; then
            echo 'sk-woow-ha-byok-fixture'
          fi
          if [[ $FAIL == unreadable ]]; then return 29; fi ;;
        rm) [[ "$*" == *rollback* ]] || exit 30; echo cleaned >&2 ;;
        *) exit 31 ;;
      esac
    }
    source tests/container-byok-smoke.sh primary
  `;
  const result = spawnSync('bash', ['-c', commands], {
    cwd: new URL('../', import.meta.url), encoding: 'utf8', timeout: 5000,
    env: { PATH: '/usr/bin:/bin', ENGINE: engine, FAIL: failure },
  });
  const log = result.stdout + result.stderr;
  assert.doesNotMatch(log, /sk-woow-ha-byok-|untrusted diagnostic/);
  return { status: result.status, log };
}

test('only a verified Pi image gets an independent offline OpenCode rollback container', () => {
  const legacy = runGate('opencode');
  assert.equal(legacy.status, 0, legacy.log);
  assert.match(legacy.log, /primary-tested/);
  assert.doesNotMatch(legacy.log, /rollback-tested|cleaned/);
  const pi = runGate('pi');
  assert.equal(pi.status, 0, pi.log);
  assert.match(pi.log, /primary-tested[\s\S]+rollback-tested[\s\S]+cleaned/);
  assert.equal(pi.log.match(/scanned/g)?.length, 2);
});

test('log and file leaks, unreadable logs and failed rollback block the gate without raw output', () => {
  for (const failure of ['logs', 'files', 'unreadable', 'rollback', 'fallback-logs']) {
    const result = runGate('pi', failure);
    assert.notEqual(result.status, 0, failure);
    if (failure === 'rollback' || failure === 'fallback-logs') assert.match(result.log, /cleaned/);
  }
});
