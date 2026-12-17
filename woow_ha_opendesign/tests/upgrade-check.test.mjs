import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { once } from 'node:events';
import { access, chmod, constants, lstat, mkdir, mkdtemp, readFile, rm, symlink, writeFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { basename, join } from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';

const execute = promisify(execFile);
const hooks = fileURLToPath(new URL('../upgrade-check/', import.meta.url));
const canary = 'synthetic-never-report-this';
const readJSON = async path => JSON.parse(await readFile(path, 'utf8'));

test('Store hooks are executable LF Python entry points inside the mounted directory', async () => {
  for (const name of ['seed', 'verify']) {
    const file = join(hooks, name);
    await access(file, constants.X_OK);
    assert.ok((await lstat(file)).isFile());
    const source = await readFile(file, 'utf8');
    assert.match(source, /^#!\/usr\/bin\/env python3\n/);
    assert.doesNotMatch(source, /\r/);
  }
});

// Same data and hook state but distinct report directories, like Store #138.
// The add-on double only sees HTTP and its own disposable data volume.
test('Stable → PR upgrade preserves synthetic data and Agent Connect identity', async t => {
  const root = await mkdtemp(join(tmpdir(), 'od-upgrade-'));
  t.after(() => rm(root, { recursive: true, force: true }));
  const data = join(root, 'data');
  const paseo = join(data, 'opendesign', 'paseo');
  const state = join(root, 'hook-state');
  for (const dir of [paseo, state, join(root, 'old'), join(root, 'new')]) {
    await mkdir(dir, { recursive: true });
  }
  const homes = ['.claude', '.codex'].map(name => join(data, 'opendesign', 'home', name));
  for (const home of homes) await mkdir(home, { recursive: true, mode: 0o700 });
  const installationId = randomUUID();
  const onboarding = { initialized: true, projectId: randomUUID(), conversationId: randomUUID() };
  const marked = { id: onboarding.projectId, metadata: { woowPaseoInstallation: randomUUID() } };
  const save = (name, value) => writeFile(join(paseo, name), JSON.stringify(value));
  await save('state.json', { installationId, updatedAt: 'before', extra: canary });
  await save('onboarding.json', onboarding);

  const calls = [];
  const conversation = randomUUID();
  let project, file, fault;
  const server = createServer(async (req, res) => {
    let text = '';
    for await (const chunk of req) text += chunk;
    const path = req.url;
    calls.push([req.method, path]);
    assert.equal(JSON.stringify([req.headers, text]).includes(canary), false);
    assert.ok(!req.headers.authorization && !req.headers.cookie);
    assert.match(req.headers['x-ingress-path'], /^\/api\/hassio_ingress\/[A-Za-z0-9_-]{16,128}$/);
    const json = body => res.writeHead(200, { 'Content-Type': 'application/json' }).end(JSON.stringify(body));
    const base = '/api/projects/' + project?.id;
    if (fault === 'redirect') return res.writeHead(302, { Location: '/unexpected' }).end(canary);
    if (fault === 'error') return res.writeHead(500).end(canary);
    if (req.method === 'POST' && path === '/api/projects') {
      project = JSON.parse(text);
      assert.equal(project.skipDiscoveryBrief, true);
      assert.match(project.id, /^[0-9a-f-]{36}$/);
      return json({ project, conversationId: conversation });
    }
    if (req.method === 'POST' && path === base + '/files') {
      file = JSON.parse(text);
      assert.ok(file.content.length > 20);
      return json({ file: { name: file.name } });
    }
    if (req.method === 'GET' && path === '/api/projects') {
      const projects = [marked, project];
      if (fault === 'duplicate') projects.push({ ...marked, id: randomUUID() });
      if (fault === 'project') projects.pop();
      return json({ projects });
    }
    if (req.method === 'GET' && path === base + '/conversations') {
      return json({ conversations: [{ id: fault === 'conversation' ? randomUUID() : conversation }] });
    }
    if (req.method === 'GET' && path === '/api/projects/' + marked.id + '/conversations') {
      return json({ conversations: fault === 'onboarding' ? [] : [{ id: onboarding.conversationId }] });
    }
    if (req.method === 'GET' && path === base + '/files/' + file?.name && fault !== 'missing') {
      return res.end(fault === 'changed' ? canary : file.content);
    }
    res.writeHead(404).end(canary);
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => server.close());
  const env = {
    PATH: process.env.PATH, PYTHONDONTWRITEBYTECODE: '1', DATA_DIR_DATA: data, HOOK_STATE_DIR: state,
    ADDON_HOST: '127.0.0.1', ADDON_URL: 'http://127.0.0.1:' + server.address().port,
    SUPERVISOR_TOKEN: canary, HTTP_PROXY: 'http://127.0.0.1:1',
  };
  async function run(name, pass, extra = {}) {
    const phase = name === 'seed' ? 'old' : 'new';
    const dir = join(root, phase);
    const report = join(dir, name + '.json');
    await rm(report, { force: true });
    const result = await execute(join(hooks, name), [], {
      cwd: hooks, timeout: 5000, env: { ...env, REPORT_DIR: dir, PHASE: phase, ...extra },
    }).catch(error => error);
    assert.equal(result.stdout, '');
    assert.equal(result.stderr, '');
    assert.equal(result.code ?? 0, pass ? 0 : 1);
    const { checks } = await readJSON(report);
    assert.ok(checks.length >= (pass ? 3 : 1));
    assert.equal(new Set(checks.map(c => c.name)).size, checks.length);
    for (const c of checks) {
      assert.ok(c.name && c.name !== '(the hook)' && typeof c.detail === 'string');
      assert.ok(['pass', 'fail'].includes(c.result));
    }
    assert.equal(checks.some(c => c.result === 'fail'), !pass);
    for (const value of [canary, installationId, onboarding.conversationId, conversation, project?.id, file?.content]) {
      if (value) assert.equal(JSON.stringify(checks).includes(value), false);
    }
  }

  await run('seed', false, { PHASE: 'new' });
  await run('seed', false, { ADDON_URL: env.ADDON_URL + '/other' });
  await run('seed', false, { ADDON_HOST: 'localhost' });
  await t.test('no work or traceback outside a Store report context', async () => {
    await assert.rejects(execute(join(hooks, 'seed'), [], {
      cwd: hooks, timeout: 5000, env: { ...env, PHASE: 'old' },
    }), { code: 1, stdout: '', stderr: '' });
  });
  await run('verify', false); // No receipt yet.
  assert.deepEqual(calls, []);
  const receipt = join(state, 'receipt.json');
  await t.test('failed Stable readback leaves no usable receipt', async () => {
    fault = 'changed';
    await run('seed', false);
    await assert.rejects(access(receipt), { code: 'ENOENT' });
    fault = undefined;
    calls.length = 0;
  });
  await run('seed', true);
  assert.equal(calls.filter(([method]) => method === 'POST').length, 2);
  const original = await readFile(receipt, 'utf8');
  for (const value of [canary, installationId, onboarding.conversationId, conversation]) {
    assert.equal(original.includes(value), false);
  }
  calls.length = 0;
  await save('state.json', { installationId, updatedAt: 'after' });
  await run('verify', true);

  for (const scenario of ['project', 'conversation', 'missing', 'changed', 'onboarding', 'duplicate', 'redirect', 'error']) {
    await t.test('rejects ' + scenario, async () => {
      fault = scenario;
      await run('verify', false);
      fault = undefined;
    });
  }
  for (const home of homes) {
    await t.test('refuses a public or redirected CLI home on upgrade ' + basename(home), async () => {
      await chmod(home, 0o755);
      await run('verify', false);
      await rm(home, { recursive: true });
      await symlink(state, home);
      await run('verify', false);
      await rm(home);
      await mkdir(home, { mode: 0o700 });
      await run('verify', true);
    });
  }
  await t.test('detects a replaced installation even if all OpenDesign rows survived', async () => {
    await save('state.json', { installationId: randomUUID() });
    await run('verify', false);
    await save('state.json', { installationId });
  });
  await t.test('detects a changed installation marker', async () => {
    const originalMarker = marked.metadata.woowPaseoInstallation;
    marked.metadata.woowPaseoInstallation = randomUUID();
    await run('verify', false);
    marked.metadata.woowPaseoInstallation = originalMarker;
  });
  await t.test('detects a replacement conversation even when both sides agree on its new ID', async () => {
    const originalChat = onboarding.conversationId;
    onboarding.conversationId = randomUUID();
    await save('onboarding.json', onboarding);
    await run('verify', false);
    onboarding.conversationId = originalChat;
    await save('onboarding.json', onboarding);
  });
  await t.test('fails if Agent Connect state is missing on the new version', async () => {
    await rm(join(paseo, 'state.json'));
    await run('verify', false);
    await save('state.json', { installationId });
  });
  await run('verify', true);
  await t.test('refuses a redirected identity file', async () => {
    await rm(join(paseo, 'state.json'));
    await symlink('other.json', join(paseo, 'state.json'));
    await save('other.json', { installationId });
    await run('verify', false);
  });
  assert.ok(calls.every(([method, path]) => method === 'GET' && path !== '/unexpected'));
  assert.equal(await readFile(receipt, 'utf8'), original);
  await t.test('an invalid receipt never reaches the daemon', async () => {
    calls.length = 0;
    await writeFile(receipt, JSON.stringify({ project: '../' + canary }));
    await run('verify', false);
    assert.deepEqual(calls, []);
  });
});
