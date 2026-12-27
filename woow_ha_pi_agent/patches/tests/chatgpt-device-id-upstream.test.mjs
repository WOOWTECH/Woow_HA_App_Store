// Sign in with ChatGPT needs this installation's device ID. Up to Pi Web 0.12.0
// the containers patched the compiled login route (patch-chatgpt-device-id.mjs)
// because the route passed none. Pi Web 0.25.0 passes it itself:
// app/api/auth/login/[provider]/route.ts calls
// modelRuntime.login(provider, "oauth", {...}, createLoginOptions().options) and
// lib/model-runtime.ts createLoginOptions() returns
// { getDeviceId: () => settingsManager.getOrCreateDeviceId() } for the global
// settings.json, as pi's TUI does. So the containers carry no patch any more;
// this test fails the build if a later Pi Web drops that wiring, and proves on
// the real SDK and OAuth provider that the ID is durable and reaches the
// authorization URL. It stops at that URL: no code is exchanged, no account
// signs in, nothing leaves the machine.
//
// PI_WEB_ROOT is the built Pi Web package (.next and node_modules).
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';

const root = process.env.PI_WEB_ROOT;
assert.ok(root, 'PI_WEB_ROOT must point at the built pi-web package');
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

function serverFiles() {
  const out = [];
  const walk = (dir) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const file = path.join(dir, entry.name);
      if (entry.isDirectory()) walk(file);
      else if (entry.name.endsWith('.js')) out.push(file);
    }
  };
  walk(path.join(root, '.next/server'));
  return out;
}

test('the compiled login route hands the SDK login options that carry the installation device ID', () => {
  const route = fs.readFileSync(path.join(root, '.next/server/app/api/auth/login/[provider]/route.js'), 'utf8');
  // await d.login(c,"oauth",{prompt:...,signal:o.signal},s.options) -- the fourth argument is createLoginOptions().options.
  assert.match(route, /\.login\(\w+,"oauth",\{/, 'the OAuth login call changed shape');
  assert.match(route, /signal:\w+\.signal\},\w+\.options\)/, 'the OAuth login no longer passes login options');
  const factory = /options:\{getDeviceId:\(\)=>\w+\.getOrCreateDeviceId\(\)\}/;
  assert.ok(serverFiles().some((file) => factory.test(fs.readFileSync(file, 'utf8'))),
    'createLoginOptions() no longer returns getDeviceId from the global settings');
});

test('the real SDK keeps one installation UUID across processes', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pi-device-id-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const sdk = pathToFileURL(path.join(root, 'node_modules/@earendil-works/pi-coding-agent/dist/index.js')).href;
  const agentDir = path.join(dir, 'agent');
  const script = `const { SettingsManager } = await import(${JSON.stringify(sdk)});
const settings = SettingsManager.create(${JSON.stringify(agentDir)}, ${JSON.stringify(agentDir)});
const id = settings.getOrCreateDeviceId(); await settings.flush(); console.log(id);`;
  const run = () => {
    const result = spawnSync(process.execPath, ['--input-type=module', '-e', script], { encoding: 'utf8' });
    assert.equal(result.status, 0, result.stderr);
    return result.stdout.trim();
  };
  const first = run();
  assert.match(first, UUID);
  assert.equal(run(), first);
  assert.equal(JSON.parse(fs.readFileSync(path.join(agentDir, 'settings.json'), 'utf8')).deviceId, first);
});

test('the real ChatGPT OAuth refuses without a device ID and puts the given one in the authorization URL', async () => {
  const provider = path.join(root, 'node_modules/@earendil-works/pi-ai/dist/auth/oauth/openai-chatgpt.js');
  const { openaiChatGPTOAuth } = await import(pathToFileURL(provider).href);
  let missing = false;
  try {
    await openaiChatGPTOAuth.login({ signal: new AbortController().signal, notify() {}, prompt: async () => '' });
  } catch (error) {
    missing = /device ID/i.test(error.message);
  }
  assert.ok(missing, 'expected the provider to refuse without a device ID');
  const id = '12345678-1234-4234-8234-123456789abc';
  const controller = new AbortController();
  let hostId = null;
  try {
    await openaiChatGPTOAuth.login({
      signal: controller.signal,
      notify(event) {
        if (event.type === 'auth_url') {
          hostId = new URL(event.url).searchParams.get('ext_agent_host_id');
          controller.abort();
        }
      },
      prompt: async () => { throw new Error('the test stops before account approval'); },
    }, { getDeviceId: () => id });
  } catch { /* aborted on purpose */ }
  assert.equal(hostId, `urn:uuid:${id}`);
});
