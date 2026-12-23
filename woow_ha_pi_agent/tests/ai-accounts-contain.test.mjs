// Ported from Woow_native_os_pi_agent tests/ai-accounts-contain.test.mjs (0.2.22): store.mjs is shared byte for byte
// with Native, so its linkPolicy option is tested here too.
// store.mjs linkPolicy 'contain' (Native): pi-agent-adopt-logins links $PI_AGENT_HOME/home/.codex/auth.json (and on
// Linux .claude/.credentials.json) to the user's real files. A login or switch made on the AI accounts page must then
// replace the link with a regular file of this install and never write, rename or remove the user's own file.
// This add-on does not pass linkPolicy (pi-omnigent-ha/launch.mjs calls createAccountsServer() with no options), so it keeps
// the default, 'follow', as Podman and k3s do: see the last two tests here and the 18 tests in tests/ai-accounts-ha.test.mjs.
// Copied from Woow_podman_pi_agent_package 0.12.0-r14 (93083b3) with store.mjs; only this paragraph differs.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { once } from 'node:events';
import { createAccountsServer } from '../rootfs/usr/local/lib/pi-ai-accounts-ha/server.mjs';
import { createAccountStore } from '../rootfs/usr/local/lib/pi-ai-accounts-ha/store.mjs';
import { claudeFiles, codexAuth, installFakeClis } from './ai-accounts-fixtures.mjs';

const repo = path.resolve(import.meta.dirname, '..');
const pageDir = path.join(repo, 'rootfs/usr/local/share/pi-ai-accounts-ha');
const consoleError = console.error;
const logged = [];
console.error = (...args) => { logged.push(args.map(String).join(' ')); };
test.after(() => {
  console.error = consoleError;
  for (const secret of ['access-', 'refresh-', '@example.test', 'GOOD-', 'ABCD-12345']) assert.ok(!logged.join('\n').includes(secret), `the log must not carry ${secret}`);
});

const bytes = file => fs.readFileSync(file);
const read = file => JSON.parse(fs.readFileSync(file, 'utf8'));
const isLink = file => fs.lstatSync(file).isSymbolicLink();
const snapshot = dir => Object.fromEntries(fs.readdirSync(dir, { recursive: true }).sort().map(name => {
  const file = path.join(dir, name); const info = fs.lstatSync(file);
  return [name, info.isFile() ? `${info.mode & 0o777}:${info.mtimeMs}:${fs.readFileSync(file, 'base64')}` : info.isSymbolicLink() ? `link:${fs.readlinkSync(file)}` : `dir:${info.mode & 0o777}`];
}));

/** An install ($PI_AGENT_HOME) and the user's real home beside it, with the user's logins linked in. */
function layout(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ai-contain-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const f = { dir, install: path.join(dir, 'install'), real: path.join(dir, 'real-home') };
  f.home = path.join(f.install, 'home'); f.agent = path.join(f.install, 'data');
  for (const folder of [f.home, f.agent, path.join(f.real, '.codex'), path.join(f.real, '.claude')]) fs.mkdirSync(folder, { recursive: true, mode: 0o700 });
  f.realCodex = path.join(f.real, '.codex/auth.json');
  f.realClaude = path.join(f.real, '.claude/.credentials.json');
  fs.writeFileSync(f.realCodex, JSON.stringify(codexAuth('Y')), { mode: 0o600 });
  fs.writeFileSync(f.realClaude, JSON.stringify({ ...claudeFiles('A').credentials, mcpOAuth: { server: { accessToken: 'mcp-secret-user' } } }), { mode: 0o600 });
  // What pi-agent-adopt-logins makes: links to the user's files, and the account block merged into the install's .claude.json.
  fs.mkdirSync(path.join(f.home, '.codex'), { mode: 0o700 }); fs.mkdirSync(path.join(f.home, '.claude'), { mode: 0o700 });
  fs.symlinkSync(f.realCodex, path.join(f.home, '.codex/auth.json'));
  fs.symlinkSync(f.realClaude, path.join(f.home, '.claude/.credentials.json'));
  fs.writeFileSync(path.join(f.home, '.claude.json'), JSON.stringify({ numStartups: 3, oauthAccount: claudeFiles('A').account }));
  f.env = { PATH: process.env.PATH, HOME: f.home, PI_CODING_AGENT_DIR: f.agent };
  f.storeOptions = { linkPolicy: 'contain', containRoot: f.install, stableMs: 0, now: () => new Date(Date.now() + 1) };
  f.store = (options = f.storeOptions) => createAccountStore({ env: f.env, ...options });
  f.realBefore = snapshot(f.real);
  return f;
}

async function serve(t, f) {
  f.bin = path.join(f.dir, 'bin'); f.logs = path.join(f.dir, 'cli-log'); f.control = path.join(f.dir, 'control');
  for (const folder of [f.logs, f.control]) fs.mkdirSync(folder, { recursive: true });
  const bins = installFakeClis(f.bin);
  const env = { ...f.env, FAKE_MODE: 'normal', FAKE_LOG_DIR: f.logs, FAKE_CONTROL: f.control };
  const accounts = createAccountsServer({ env, directory: pageDir, bins, storeOptions: f.storeOptions, watchMs: 0 });
  t.after(() => accounts.close());
  accounts.server.listen(0, '127.0.0.1'); await once(accounts.server, 'listening');
  const base = `http://127.0.0.1:${accounts.server.address().port}`;
  const token = (await (await fetch(`${base}/ai-accounts`)).text()).match(/content="([a-f0-9]{64})"/)[1];
  f.api = async body => {
    const response = await fetch(`${base}/api/ai-accounts`, { method: body ? 'POST' : 'GET',
      headers: { 'X-AI-Accounts-Token': token, ...(body ? { 'Content-Type': 'application/json' } : {}) }, ...(body ? { body: JSON.stringify(body) } : {}) });
    return { status: response.status, json: await response.json() };
  };
  f.until = async (predicate, label) => {
    const started = Date.now();
    for (;;) {
      const { json } = await f.api();
      if (predicate(json)) return json;
      if (Date.now() - started > 15000) throw new Error(`${label}: ${json.login?.phase} ${json.login?.code}`);
      await new Promise(resolve => setTimeout(resolve, 40));
    }
  };
  return f;
}

test('a Codex login replaces the link with this install\'s own file; the user\'s auth.json is untouched', async t => {
  const f = await serve(t, layout(t));
  const before = bytes(f.realCodex);
  const scoped = path.join(f.home, '.codex/auth.json');
  // The linked login is shown as the active one, like any other.
  let status = await f.api();
  assert.equal(status.json.providers.find(p => p.key === 'codex').active.email, 'y@example.test');
  assert.equal((await f.api({ action: 'login', provider: 'codex' })).status, 200);
  await f.until(json => json.login?.phase === 'awaiting_device', 'device code shown');
  fs.writeFileSync(path.join(f.control, 'approve-Z'), '');
  await f.until(json => json.login?.phase === 'done', 'Codex login done');
  assert.deepEqual(bytes(f.realCodex), before, 'the user\'s own auth.json is byte for byte what it was');
  assert.deepEqual(snapshot(f.real), f.realBefore, 'nothing in the real home changed, not even a time stamp');
  assert.equal(isLink(scoped), false, 'the link was replaced by a regular file');
  assert.equal(fs.statSync(scoped).mode & 0o777, 0o600);
  assert.equal(read(scoped).tokens.account_id, 'acct-Z');
  status = await f.api();
  const codex = status.json.providers.find(p => p.key === 'codex');
  assert.equal(codex.active.email, 'z@example.test');
  // The user's login was saved before it was replaced, so it can be switched back to.
  assert.deepEqual(codex.accounts.map(a => a.email).sort(), ['y@example.test', 'z@example.test']);
  const y = codex.accounts.find(a => a.email === 'y@example.test');
  assert.equal((await f.api({ action: 'switch', provider: 'codex', id: y.id })).status, 200);
  assert.equal(isLink(scoped), false);
  assert.equal(read(scoped).tokens.account_id, 'acct-Y');
  assert.deepEqual(bytes(f.realCodex), before);
  assert.deepEqual(snapshot(f.real), f.realBefore);
});

test('a Claude Code login and a switch never write the user\'s .credentials.json; MCP logins carried over stay in the install', async t => {
  const f = await serve(t, layout(t));
  const before = bytes(f.realClaude);
  const scoped = path.join(f.home, '.claude/.credentials.json');
  assert.equal((await f.api({ action: 'login', provider: 'claude' })).status, 200);
  await f.until(json => json.login?.phase === 'awaiting_code', 'waits for the code');
  assert.equal((await f.api({ action: 'code', code: 'GOOD-B#state' })).status, 200);
  await f.until(json => json.login?.phase === 'done', 'Claude login done');
  assert.deepEqual(bytes(f.realClaude), before);
  assert.deepEqual(snapshot(f.real), f.realBefore);
  assert.equal(isLink(scoped), false);
  const written = read(scoped);
  assert.equal(written.claudeAiOauth.refreshToken, 'refresh-B-1');
  assert.equal(written.mcpOAuth.server.accessToken, 'mcp-secret-user', 'what else the file held is kept, in the install\'s copy');
  assert.equal(read(path.join(f.home, '.claude.json')).oauthAccount.emailAddress, 'b@example.test');
  const claude = (await f.api()).json.providers.find(p => p.key === 'claude');
  const a = claude.accounts.find(item => item.email === 'a@example.test');
  assert.ok(a, 'the linked login A was saved before B replaced it');
  assert.equal((await f.api({ action: 'switch', provider: 'claude', id: a.id })).status, 200);
  assert.equal(read(scoped).claudeAiOauth.refreshToken, 'refresh-A-1');
  assert.deepEqual(bytes(f.realClaude), before);
  assert.deepEqual(snapshot(f.real), f.realBefore);
});

test('signing out removes the install\'s link, never the user\'s file', t => {
  const f = layout(t);
  const store = f.store();
  assert.equal(store.deactivate('codex').changed, true);
  assert.equal(fs.existsSync(path.join(f.home, '.codex/auth.json')), false);
  assert.equal(store.deactivate('claude').changed, true);
  // Claude Code's file also held an MCP login: what is left of it (no claudeAiOauth) becomes the install's own file.
  const left = path.join(f.home, '.claude/.credentials.json');
  assert.equal(isLink(left), false);
  assert.deepEqual(read(left), { mcpOAuth: { server: { accessToken: 'mcp-secret-user' } } });
  assert.deepEqual(snapshot(f.real), f.realBefore);
  // Both logins stay saved and can be made active again, as regular files.
  const y = store.status({}).find(p => p.key === 'codex').accounts[0];
  store.activate('codex', y.id);
  assert.equal(isLink(path.join(f.home, '.codex/auth.json')), false);
  assert.deepEqual(snapshot(f.real), f.realBefore);
});

test('a folder that leads out of the install is refused, not written through', t => {
  const f = layout(t);
  const store = f.store();
  const scoped = path.join(f.home, '.codex/auth.json');
  store.saveActive('codex');                       // Y, through the link
  fs.rmSync(scoped); fs.writeFileSync(scoped, JSON.stringify(codexAuth('Z')));
  store.saveActive('codex');                       // Z, a regular file
  // A link for the whole folder (not what adopt-logins makes, but possible by hand).
  fs.rmSync(path.join(f.home, '.codex'), { recursive: true });
  fs.symlinkSync(path.join(f.real, '.codex'), path.join(f.home, '.codex'));
  const z = store.status({}).find(p => p.key === 'codex').accounts.find(a => a.email === 'z@example.test');
  assert.throws(() => store.activate('codex', z.id), { code: 'STORE_UNSAFE' });
  assert.throws(() => store.deactivate('codex'), { code: 'STORE_UNSAFE' });
  assert.deepEqual(snapshot(f.real), f.realBefore);
});

test('a link that stays inside the install is still written through; a login file not there yet is created', t => {
  const f = layout(t);
  const inside = path.join(f.install, 'shared-codex.json');
  fs.writeFileSync(inside, JSON.stringify(codexAuth('Y')));
  const scoped = path.join(f.home, '.codex/auth.json');
  fs.rmSync(scoped); fs.symlinkSync(inside, scoped);
  const store = f.store();
  store.saveActive('codex');
  fs.writeFileSync(inside, JSON.stringify(codexAuth('Z'))); store.saveActive('codex');
  const y = store.status({}).find(p => p.key === 'codex').accounts.find(a => a.email === 'y@example.test');
  store.activate('codex', y.id);
  assert.equal(isLink(scoped), true, 'a link within the install is kept');
  assert.equal(read(inside).tokens.account_id, 'acct-Y');
  // No .codex folder at all: created inside the install.
  fs.rmSync(path.join(f.home, '.codex'), { recursive: true });
  store.activate('codex', y.id);
  assert.equal(read(scoped).tokens.account_id, 'acct-Y');
  assert.deepEqual(snapshot(f.real), f.realBefore);
});

test('the default policy is unchanged: a link is written through, as HA, Podman and k3s do', t => {
  const f = layout(t);
  const store = f.store({ stableMs: 0, now: () => new Date(Date.now() + 1) });
  store.saveActive('codex');
  fs.rmSync(path.join(f.home, '.codex/auth.json'));
  fs.writeFileSync(path.join(f.home, '.codex/auth.json'), JSON.stringify(codexAuth('Z')));
  store.saveActive('codex');
  fs.rmSync(path.join(f.home, '.codex/auth.json'));
  fs.symlinkSync(f.realCodex, path.join(f.home, '.codex/auth.json'));
  const z = store.status({}).find(p => p.key === 'codex').accounts.find(a => a.email === 'z@example.test');
  store.activate('codex', z.id);
  assert.equal(isLink(path.join(f.home, '.codex/auth.json')), true);
  assert.equal(read(f.realCodex).tokens.account_id, 'acct-Z', '"follow" writes the file the link names');
});

test('contain needs an absolute root; an unknown policy is refused', () => {
  assert.throws(() => createAccountStore({ env: { HOME: '/nonexistent' }, linkPolicy: 'contain' }), { code: 'INVALID_INPUT' });
  assert.throws(() => createAccountStore({ env: { HOME: '/nonexistent' }, linkPolicy: 'contain', containRoot: 'relative' }), { code: 'INVALID_INPUT' });
  assert.throws(() => createAccountStore({ env: { HOME: '/nonexistent' }, linkPolicy: 'replace' }), { code: 'INVALID_INPUT' });
});
