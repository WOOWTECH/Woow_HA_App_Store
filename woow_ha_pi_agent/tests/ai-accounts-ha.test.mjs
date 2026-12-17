// The "AI 帳號" settings page with stand-in Claude Code and Codex CLIs (tests/ai-accounts-fixtures.mjs):
// no network, no real login, no provider account.
import test, { after } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { once } from 'node:events';
import { createAccountsServer } from '../rootfs/usr/local/lib/pi-ai-accounts-ha/server.mjs';
import { officialUrl } from '../rootfs/usr/local/lib/pi-ai-accounts-ha/login.mjs';
import { identify } from '../rootfs/usr/local/lib/pi-ai-accounts-ha/store.mjs';
import { claudeFiles, codexAuth, installFakeClis } from './ai-accounts-fixtures.mjs';

const repo = path.resolve(import.meta.dirname, '..');
const pageDir = path.join(repo, 'rootfs/usr/local/share/pi-ai-accounts-ha');
const prefix = '/api/hassio_ingress/aiaccountsfixture0123';
// Everything the add-on log receives while these tests run; checked at the end for secrets.
const logged = [];
const consoleError = console.error;
console.error = (...args) => { logged.push(args.map(String).join(' ')); };
after(() => {
  console.error = consoleError;
  const text = logged.join('\n');
  for (const secret of ['access-', 'refresh-', 'mcp-secret', '@example.test', 'GOOD-', 'WRONG-', 'ABCD-12345', 'oauth/authorize', 'codex/device', 'env-token', 'sk-fixture', 'supervisor-secret'])
    assert.ok(!text.includes(secret), `the log must not carry ${secret}`);
});

// Tests look at the login files themselves (f.accounts.observe) instead of waiting for the server's timer, and judge
// them at once (stableMs 0) unless a test is about files that are still being written. "At once" needs the store's
// clock 1 ms ahead: a file's mtime has sub-millisecond digits and Date.now() is whole milliseconds, so a look in the
// same millisecond as the write would see the file as newer than now, i.e. still being written (about 1 look in 20 on
// pi1; CI saw it once as a token refresh judged together with an old name).
async function fixture(t, { mode = 'normal', login = {}, env: extra = {}, storeOptions = { stableMs: 0, now: () => new Date(Date.now() + 1) }, watchMs = 0 } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ai-accounts-'));
  const f = { dir, home: path.join(dir, 'home'), agent: path.join(dir, 'agent'), bin: path.join(dir, 'bin'), logs: path.join(dir, 'cli-log'), control: path.join(dir, 'control') };
  for (const folder of [f.home, f.agent, f.bin, f.logs, f.control]) fs.mkdirSync(folder, { recursive: true, mode: 0o700 });
  const bins = installFakeClis(f.bin);
  f.store = path.join(f.agent, 'ai-accounts');
  f.env = { PATH: process.env.PATH, HOME: f.home, PI_CODING_AGENT_DIR: f.agent, FAKE_MODE: mode, FAKE_LOG_DIR: f.logs, FAKE_CONTROL: f.control, ...extra };
  f.accounts = createAccountsServer({ env: f.env, directory: pageDir, bins, login, storeOptions, watchMs });
  // Stop the server (and any login it runs) first; the folder goes last, even if a stand-in outlived its login.
  t.after(async () => { try { f.accounts.close(); await settleChildren(f); } finally { fs.rmSync(dir, { recursive: true, force: true }); } });
  f.accounts.server.listen(0, '127.0.0.1'); await once(f.accounts.server, 'listening');
  f.base = `http://127.0.0.1:${f.accounts.server.address().port}`;
  const page = await fetch(`${f.base}/ai-accounts`, { headers: { 'X-Ingress-Path': prefix } });
  f.page = { status: page.status, headers: page.headers, html: await page.text() };
  f.token = f.page.html.match(/name="ai-accounts-token" content="([a-f0-9]{64})"/)?.[1];
  f.api = async (body, headers = {}) => {
    const response = await fetch(`${f.base}/api/ai-accounts`, { method: body ? 'POST' : 'GET',
      headers: { 'X-AI-Accounts-Token': f.token, ...(body ? { 'Content-Type': 'application/json' } : {}), ...headers }, ...(body ? { body: JSON.stringify(body) } : {}) });
    return { status: response.status, json: await response.json() };
  };
  f.until = async (predicate, label, timeout = 15000) => {
    const started = Date.now();
    for (;;) {
      const { json } = await f.api();
      if (predicate(json)) return json;
      if (Date.now() - started > timeout) throw new Error(`${label}: phase ${json.login?.phase} code ${json.login?.code}`);
      await new Promise(resolve => setTimeout(resolve, 40));
    }
  };
  f.provider = (json, key) => json.providers.find(item => item.key === key);
  f.cliRuns = prefix => fs.readdirSync(f.logs).filter(name => name.startsWith(prefix)).map(name => JSON.parse(fs.readFileSync(path.join(f.logs, name), 'utf8')));
  f.loginFolders = () => fs.existsSync(f.store) ? fs.readdirSync(f.store).filter(name => name.startsWith('.login-')) : [];
  return f;
}
// Every stand-in CLI has exited (a login is stopped by its process group).
async function settleChildren(f) {
  const alive = pid => { try { process.kill(pid, 0); return true; } catch { return false; } };
  for (let attempt = 0; attempt < 100; attempt++) {
    const running = fs.existsSync(f.logs) ? fs.readdirSync(f.logs).map(name => JSON.parse(fs.readFileSync(path.join(f.logs, name), 'utf8')).pid).filter(alive) : [];
    if (!running.length) return;
    await new Promise(resolve => setTimeout(resolve, 50));
  }
  throw new Error('a stand-in CLI outlived its login');
}
async function claudeLogin(f, who) {
  const started = await f.api({ action: 'login', provider: 'claude' });
  assert.equal(started.status, 200, JSON.stringify(started.json));
  await f.until(json => json.login?.phase === 'awaiting_code', 'Claude login waits for the code');
  assert.equal((await f.api({ action: 'code', code: `  GOOD-${who}#state  ` })).status, 200);
  const done = await f.until(json => json.login?.phase === 'done', 'Claude login finishes');
  // The next login may start only once this one's process has exited.
  await f.until(json => !json.login || json.login.phase === 'done', 'idle');
  await settleChildren(f);
  return done;
}
const mode = file => fs.statSync(file).mode & 0o777;
const read = file => JSON.parse(fs.readFileSync(file, 'utf8'));
const claudePaths = f => ({ credentials: path.join(f.home, '.claude/.credentials.json'), config: path.join(f.home, '.claude.json') });
function savedFolder(f, provider, id) { return path.join(f.store, provider, id); }
const savedToken = (f, id) => read(path.join(savedFolder(f, 'claude', id), 'credentials.json')).claudeAiOauth.refreshToken;
// What another Claude Code process or a terminal login writes into the active files.
function nameInConfig(f, who) { const file = claudePaths(f).config; const config = read(file); config.oauthAccount = claudeFiles(who).account; fs.writeFileSync(file, JSON.stringify(config)); }
function tokensOnDisk(f, who, generation) {
  const file = claudePaths(f).credentials; const credentials = read(file);
  credentials.claudeAiOauth = { ...claudeFiles(who).credentials.claudeAiOauth, accessToken: `access-${who}-${generation}`, refreshToken: `refresh-${who}-${generation}` };
  fs.writeFileSync(file, JSON.stringify(credentials));
}

test('the page and its API answer only the settings page itself', async t => {
  const f = await fixture(t);
  assert.equal(f.page.status, 200);
  assert.match(f.page.headers.get('content-security-policy'), /default-src 'none'; script-src 'self'.*frame-ancestors 'self'/);
  assert.equal(f.page.headers.get('cache-control'), 'no-store');
  assert.ok(f.page.html.includes(`src="${prefix}/ai-accounts/app.js"`) && f.page.html.includes(`href="${prefix}/ai-accounts/style.css"`));
  assert.ok(f.token, 'the page carries its in-memory token');
  const other = await (await fetch(`${f.base}/ai-accounts/`, { headers: { 'X-Ingress-Path': '/evil/path' } })).text();
  assert.ok(other.includes('src="/ai-accounts/app.js"'), 'an unexpected ingress path is not echoed');
  assert.match((await fetch(`${f.base}/ai-accounts/app.js`)).headers.get('content-type'), /^application\/javascript/);
  assert.equal((await fetch(`${f.base}/ai-accounts/style.css`)).status, 200);
  assert.equal((await fetch(`${f.base}/ai-accounts/../../etc/passwd`)).status, 404);
  assert.equal((await fetch(`${f.base}/ai-accounts`, { method: 'POST' })).status, 404);

  const plain = async (init, headers = {}) => { const response = await fetch(`${f.base}/api/ai-accounts`, { ...init, headers }); return { status: response.status, json: await response.json() }; };
  assert.deepEqual(await plain({}), { status: 403, json: { error: { code: 'UNTRUSTED_REQUEST' } } });
  assert.equal((await plain({}, { 'X-AI-Accounts-Token': '0'.repeat(64) })).status, 403);
  assert.equal((await f.api(undefined, { 'Sec-Fetch-Site': 'cross-site' })).status, 403);
  assert.equal((await f.api(undefined, { Origin: 'http://evil.test' })).status, 403);
  assert.equal((await f.api(undefined, { Origin: new URL(f.base).origin, 'Sec-Fetch-Site': 'same-origin' })).status, 200);
  assert.equal((await plain({ method: 'PUT' }, { 'X-AI-Accounts-Token': f.token })).status, 405);
  assert.equal((await plain({ method: 'POST', body: '{}' }, { 'X-AI-Accounts-Token': f.token, 'Content-Type': 'text/plain' })).status, 415);
  assert.equal((await plain({ method: 'POST', body: JSON.stringify({ action: 'code', code: 'x'.repeat(9000) }) }, { 'X-AI-Accounts-Token': f.token, 'Content-Type': 'application/json' })).status, 413);
  assert.deepEqual((await plain({ method: 'POST', body: '{' }, { 'X-AI-Accounts-Token': f.token, 'Content-Type': 'application/json' })).json, { error: { code: 'INVALID_JSON' } });
  assert.deepEqual((await plain({ method: 'POST', body: '[]' }, { 'X-AI-Accounts-Token': f.token, 'Content-Type': 'application/json' })).json, { error: { code: 'INVALID_REQUEST' } });
  for (const [body, status, code] of [[{ action: 'logout' }, 400, 'INVALID_ACTION'], [{ action: 'login', provider: 'pi' }, 400, 'INVALID_PROVIDER'],
    [{ action: 'switch', provider: 'claude', id: '../../x' }, 400, 'INVALID_INPUT'], [{ action: 'switch', provider: 'claude', id: '0123456789abcdef' }, 404, 'ACCOUNT_NOT_FOUND'],
    [{ action: 'remove', provider: 'codex', id: '0123456789abcdef' }, 400, 'CONFIRM_REQUIRED'], [{ action: 'deactivate', provider: 'codex' }, 400, 'CONFIRM_REQUIRED'],
    [{ action: 'code', code: 'GOOD-A#state' }, 409, 'NO_LOGIN'], [{ action: 'save-current', provider: 'codex' }, 409, 'CREDENTIALS_MISSING']]) {
    assert.deepEqual(await f.api(body), { status, json: { error: { code } } }, JSON.stringify(body));
  }
  const { json } = await f.api();
  assert.deepEqual(json.providers.map(item => [item.key, item.available, item.active, item.accounts]), [['claude', true, null, []], ['codex', true, null, []]]);
  assert.equal(json.login, null);
  assert.equal(fs.existsSync(f.store), false, 'reading the page creates nothing');
});

test('Claude login: official link, code from the page, saved and made active; MCP logins and settings stay', async t => {
  const f = await fixture(t, { env: { CLAUDE_CODE_OAUTH_TOKEN: 'env-token', SUPERVISOR_TOKEN: 'supervisor-secret' } });
  const paths = claudePaths(f);
  fs.mkdirSync(path.dirname(paths.credentials), { mode: 0o700 });
  fs.writeFileSync(paths.credentials, JSON.stringify({ mcpOAuth: { server: { accessToken: 'mcp-secret' } } }), { mode: 0o600 });
  fs.writeFileSync(paths.config, JSON.stringify({ numStartups: 5, mcpServers: { shared: { type: 'http', url: 'https://mcp.example.test/' } } }), { mode: 0o644 });
  const before = await f.api();
  assert.deepEqual(f.provider(before.json, 'claude').envOverride, ['CLAUDE_CODE_OAUTH_TOKEN'], 'the page warns about a token in the add-on environment (name only)');
  assert.ok(!JSON.stringify(before.json).includes('env-token'));
  assert.equal(f.provider(before.json, 'claude').active, null, 'MCP tokens alone are not a login');

  assert.equal((await f.api({ action: 'login', provider: 'claude' })).status, 200);
  const waiting = await f.until(json => json.login?.phase === 'awaiting_code', 'the official link');
  assert.equal(waiting.login.url, 'https://claude.ai/oauth/authorize?abc=1&state=xyz');
  assert.equal(waiting.login.deviceCode, null);
  const [run] = f.cliRuns('claude-');
  assert.deepEqual(run.args, ['auth', 'login', '--claudeai']);
  assert.equal(path.dirname(run.dir), f.store); assert.match(path.basename(run.dir), /^\.login-/); assert.equal(run.mode, '700');
  assert.equal(run.cwd, run.dir); assert.equal(run.oauthToken, null, 'the login never sees the environment token');
  assert.equal(run.supervisorToken, null, "nor the add-on's Home Assistant token");
  assert.deepEqual((await f.api({ action: 'code', code: 'short' })).json, { error: { code: 'INVALID_INPUT' } });
  assert.deepEqual((await f.api({ action: 'code', code: 'two words here' })).json, { error: { code: 'INVALID_INPUT' } });
  assert.equal((await f.api({ action: 'code', code: 'WRONG-CODE#state' })).status, 200);
  const rejected = await f.until(json => json.login?.code === 'CODE_REJECTED', 'a rejected code is reported');
  assert.equal(rejected.login.phase, 'awaiting_code', 'and the same login asks again');
  assert.equal((await f.api({ action: 'code', code: 'GOOD-A#state' })).status, 200);
  const done = await f.until(json => json.login?.phase === 'done', 'login finishes');
  assert.deepEqual(done.login.result, { id: f.provider(done, 'claude').accounts[0].id, email: 'a@example.test', plan: 'Max' });
  assert.equal(done.login.url, null);
  const claude = f.provider(done, 'claude');
  assert.deepEqual({ ...claude.active, id: undefined }, { saved: true, id: undefined, email: 'a@example.test', plan: 'Max', organization: 'Org A' });
  assert.equal(claude.accounts.length, 1); assert.equal(claude.accounts[0].active, true);

  const credentials = read(paths.credentials);
  assert.equal(credentials.claudeAiOauth.refreshToken, 'refresh-A-1');
  assert.deepEqual(credentials.mcpOAuth, { server: { accessToken: 'mcp-secret' } }, 'MCP logins are kept');
  assert.equal(mode(paths.credentials), 0o600);
  const config = read(paths.config);
  assert.equal(config.oauthAccount.emailAddress, 'a@example.test');
  assert.equal(config.numStartups, 5); assert.deepEqual(Object.keys(config.mcpServers), ['shared']);
  assert.equal(mode(paths.config), 0o644, 'the global config keeps its mode');
  assert.equal(mode(f.store), 0o700);
  const folder = savedFolder(f, 'claude', claude.active.id);
  assert.equal(mode(folder), 0o700);
  for (const file of fs.readdirSync(folder)) assert.equal(mode(path.join(folder, file)), 0o600, file);
  assert.deepEqual(fs.readdirSync(folder).sort(), ['account.json', 'credentials.json', 'meta.json']);
  assert.deepEqual(read(path.join(folder, 'credentials.json')), { claudeAiOauth: credentials.claudeAiOauth }, 'only the Claude login is in the saved copy');
  await settleChildren(f);
  assert.deepEqual(f.loginFolders(), [], 'the login folder is removed');
});

test('switching keeps every login: the active one is saved back first, with the tokens the CLI rotated', async t => {
  const f = await fixture(t);
  const paths = claudePaths(f);
  const a = (await claudeLogin(f, 'A')).login.result.id;
  const b = (await claudeLogin(f, 'B')).login.result.id;
  assert.notEqual(a, b);
  let status = (await f.api()).json;
  assert.deepEqual(f.provider(status, 'claude').accounts.map(item => [item.email, item.active]), [['a@example.test', false], ['b@example.test', true]]);
  // Claude Code refreshed B's tokens while it was in use.
  const rotated = read(paths.credentials); rotated.claudeAiOauth.accessToken = 'access-B-2'; rotated.claudeAiOauth.refreshToken = 'refresh-B-2';
  fs.writeFileSync(paths.credentials, JSON.stringify(rotated));
  const switched = await f.api({ action: 'switch', provider: 'claude', id: a });
  assert.equal(switched.status, 200); assert.deepEqual(switched.json.operation, { action: 'switch', ok: true, provider: 'claude', id: a, changed: true });
  assert.equal(read(paths.credentials).claudeAiOauth.refreshToken, 'refresh-A-1');
  assert.equal(read(paths.config).oauthAccount.accountUuid, 'uuid-A');
  assert.equal(read(path.join(savedFolder(f, 'claude', b), 'credentials.json')).claudeAiOauth.refreshToken, 'refresh-B-2', 'B was saved back before the switch');
  await f.api({ action: 'switch', provider: 'claude', id: b });
  assert.equal(read(paths.credentials).claudeAiOauth.refreshToken, 'refresh-B-2', 'switching back uses the newest tokens');
  assert.equal((await f.api({ action: 'switch', provider: 'claude', id: b })).json.operation.changed, false);
  // Opening the page keeps the active copy current too.
  rotated.claudeAiOauth.refreshToken = 'refresh-B-3'; fs.writeFileSync(paths.credentials, JSON.stringify(rotated));
  await f.api();
  assert.equal(read(path.join(savedFolder(f, 'claude', b), 'credentials.json')).claudeAiOauth.refreshToken, 'refresh-B-3');
  assert.deepEqual(await f.api({ action: 'remove', provider: 'claude', id: b, confirm: true }), { status: 409, json: { error: { code: 'ACCOUNT_ACTIVE' } } });
  const removed = await f.api({ action: 'remove', provider: 'claude', id: a, confirm: true });
  assert.equal(removed.status, 200); assert.equal(fs.existsSync(savedFolder(f, 'claude', a)), false);
  status = removed.json;
  assert.deepEqual(f.provider(status, 'claude').accounts.map(item => item.email), ['b@example.test']);
  // The same account signed in again replaces its saved copy instead of adding a second one.
  assert.equal((await claudeLogin(f, 'B')).login.result.id, b);
  assert.equal(read(paths.credentials).claudeAiOauth.refreshToken, 'refresh-B-1', 'a new login wins over the older tokens');
  assert.equal(f.provider((await f.api()).json, 'claude').accounts.length, 1);
});

test('Claude Code refreshing its tokens, or an old conversation naming the previous account, never moves a login into another copy', async t => {
  const f = await fixture(t);
  const paths = claudePaths(f);
  const a = (await claudeLogin(f, 'A')).login.result.id;
  const b = (await claudeLogin(f, 'B')).login.result.id;
  // B is active. A process still signed in as A writes A's name back into ~/.claude.json; the tokens stay B's.
  nameInConfig(f, 'A');
  await f.accounts.observe();
  let claude = f.provider((await f.api()).json, 'claude');
  assert.deepEqual([claude.active.id, claude.active.email], [b, 'b@example.test'], 'the tokens decide who is signed in');
  assert.deepEqual(claude.accounts.map(item => [item.id, item.active]), [[a, false], [b, true]]);
  assert.equal(read(paths.config).oauthAccount.accountUuid, 'uuid-A', "looking writes none of Claude Code's files");
  // Then Claude Code refreshes B's tokens: the new ones are B's too.
  tokensOnDisk(f, 'B', 2);
  await f.accounts.observe();
  claude = f.provider((await f.api()).json, 'claude');
  assert.equal(claude.active.id, b);
  assert.deepEqual([savedToken(f, a), savedToken(f, b)], ['refresh-A-1', 'refresh-B-2'], "A's copy keeps A's tokens");
  assert.deepEqual(await f.api({ action: 'remove', provider: 'claude', id: b, confirm: true }), { status: 409, json: { error: { code: 'ACCOUNT_ACTIVE' } } });
  // Switching to B names B again; switching to A keeps B's newest tokens in B's copy.
  const again = await f.api({ action: 'switch', provider: 'claude', id: b });
  assert.equal(again.status, 200); assert.equal(again.json.operation.changed, true);
  assert.equal(read(paths.config).oauthAccount.accountUuid, 'uuid-B');
  assert.equal((await f.api({ action: 'switch', provider: 'claude', id: b })).json.operation.changed, false);
  nameInConfig(f, 'A');
  const toA = await f.api({ action: 'switch', provider: 'claude', id: a });
  assert.equal(toA.status, 200); assert.equal(toA.json.operation.changed, true);
  assert.equal(read(paths.credentials).claudeAiOauth.refreshToken, 'refresh-A-1');
  assert.equal(read(paths.config).oauthAccount.accountUuid, 'uuid-A');
  assert.deepEqual([savedToken(f, a), savedToken(f, b)], ['refresh-A-1', 'refresh-B-2']);
  // Someone signs in B in a terminal (new tokens and B's name together): that login is B's.
  tokensOnDisk(f, 'B', 7); nameInConfig(f, 'B');
  await f.accounts.observe();
  assert.deepEqual([savedToken(f, a), savedToken(f, b)], ['refresh-A-1', 'refresh-B-7']);
  assert.equal(f.provider((await f.api()).json, 'claude').active.id, b);
  // Tokens are recognized by a hash; the tokens themselves are only in the copies.
  const state = path.join(f.store, 'claude', 'state.json');
  assert.equal(mode(state), 0o600);
  assert.ok(!/refresh-|access-|@example/.test(fs.readFileSync(state, 'utf8')));

  // A login saved before Claude Code wrote its name stays that copy when the name appears later.
  const c = claudeFiles('C');
  fs.writeFileSync(paths.credentials, JSON.stringify(c.credentials)); fs.writeFileSync(paths.config, JSON.stringify({ numStartups: 1 }));
  const nameless = await f.api({ action: 'save-current', provider: 'claude' });
  assert.equal(nameless.status, 200);
  const unnamed = { saved: true, id: nameless.json.operation.id, email: null, plan: 'Pro', organization: null };
  assert.deepEqual(f.provider(nameless.json, 'claude').active, unnamed);
  fs.writeFileSync(paths.config, JSON.stringify({ numStartups: 1, oauthAccount: c.account }));
  await f.accounts.observe();
  assert.deepEqual(f.provider((await f.api()).json, 'claude').active, unnamed);
  tokensOnDisk(f, 'C', 2);
  await f.accounts.observe();
  assert.deepEqual(f.provider((await f.api()).json, 'claude').active, unnamed);
  assert.equal(savedToken(f, unnamed.id), 'refresh-C-2', 'its refreshed tokens are kept too');
});

test('a login still being written is never judged half-way', async t => {
  const f = await fixture(t, { storeOptions: { stableMs: 60_000 } });
  const paths = claudePaths(f);
  const a = (await claudeLogin(f, 'A')).login.result.id;
  const b = (await claudeLogin(f, 'B')).login.result.id;
  // A terminal login of A has written its tokens, not yet its name (~/.claude.json still names B).
  tokensOnDisk(f, 'A', 9);
  await f.accounts.observe();
  const status = (await f.api()).json;
  assert.deepEqual([savedToken(f, a), savedToken(f, b)], ['refresh-A-1', 'refresh-B-1'], 'no copy takes tokens nobody can tell apart yet');
  assert.equal(f.provider(status, 'claude').accounts.length, 2);
  // A switch must keep the active login: it is kept apart, without a name, and no other copy changes.
  const out = await f.api({ action: 'switch', provider: 'claude', id: a });
  assert.equal(out.status, 200, JSON.stringify(out.json));
  const kept = f.provider(out.json, 'claude').accounts.filter(item => item.email === null);
  assert.equal(kept.length, 1);
  assert.equal(savedToken(f, kept[0].id), 'refresh-A-9');
  assert.deepEqual([savedToken(f, a), savedToken(f, b)], ['refresh-A-1', 'refresh-B-1']);
  assert.equal(read(paths.credentials).claudeAiOauth.refreshToken, 'refresh-A-1');
});

test('what a switch or sign-out wrote counts at once, before the files have settled', async t => {
  // The real wait (2 s) with a clock the test moves: `settled` looks as if the files had been left alone for 5 s.
  const clock = { skew: 0 };
  const f = await fixture(t, { storeOptions: { stableMs: 2000, now: () => new Date(Date.now() + clock.skew) } });
  const settled = async () => { clock.skew = 5000; try { await f.accounts.observe(); } finally { clock.skew = 0; } };
  const paths = claudePaths(f);
  const a = (await claudeLogin(f, 'A')).login.result.id;
  const b = (await claudeLogin(f, 'B')).login.result.id;
  // An old conversation names A while B is active, and the server's look records that.
  nameInConfig(f, 'A'); await settled();
  // The user switches to A, and Claude Code refreshes A's long-unused tokens at once: they are A's.
  assert.equal((await f.api({ action: 'switch', provider: 'claude', id: a })).status, 200);
  tokensOnDisk(f, 'A', 2); await settled();
  assert.deepEqual([savedToken(f, a), savedToken(f, b)], ['refresh-A-2', 'refresh-B-1']);
  // Again A's name over B's tokens; the user signs out, then signs in A in a terminal: that login is A's.
  assert.equal((await f.api({ action: 'switch', provider: 'claude', id: b })).status, 200);
  nameInConfig(f, 'A'); await settled();
  assert.equal((await f.api({ action: 'deactivate', provider: 'claude', confirm: true })).status, 200);
  const signedIn = claudeFiles('A');
  signedIn.credentials.claudeAiOauth = { ...signedIn.credentials.claudeAiOauth, accessToken: 'access-A-5', refreshToken: 'refresh-A-5' };
  fs.writeFileSync(paths.credentials, JSON.stringify(signedIn.credentials)); fs.writeFileSync(paths.config, JSON.stringify({ oauthAccount: signedIn.account }));
  await settled();
  assert.deepEqual([savedToken(f, a), savedToken(f, b)], ['refresh-A-5', 'refresh-B-1']);
});

test('the server looks at the login files on its own, so a refreshed login is kept without opening the page', async t => {
  const f = await fixture(t, { watchMs: 25 });
  const a = (await claudeLogin(f, 'A')).login.result.id;
  tokensOnDisk(f, 'A', 2);
  const started = Date.now();
  while (savedToken(f, a) !== 'refresh-A-2') {
    assert.ok(Date.now() - started < 5000, 'the refreshed tokens reach the saved copy');
    await new Promise(resolve => setTimeout(resolve, 25));
  }
});

test('signing out keeps the login saved for later; nothing else is removed', async t => {
  const f = await fixture(t);
  const paths = claudePaths(f);
  fs.writeFileSync(paths.config, JSON.stringify({ numStartups: 3 }), { mode: 0o600 });
  const a = (await claudeLogin(f, 'A')).login.result.id;
  const credentials = read(paths.credentials); credentials.mcpOAuth = { server: { accessToken: 'mcp-secret' } }; fs.writeFileSync(paths.credentials, JSON.stringify(credentials));
  const out = await f.api({ action: 'deactivate', provider: 'claude', confirm: true });
  assert.equal(out.status, 200); assert.deepEqual(out.json.operation, { action: 'deactivate', ok: true, provider: 'claude', id: a, changed: true });
  assert.deepEqual(read(paths.credentials), { mcpOAuth: { server: { accessToken: 'mcp-secret' } } });
  assert.equal('oauthAccount' in read(paths.config), false); assert.equal(read(paths.config).numStartups, 3);
  const claude = f.provider(out.json, 'claude');
  assert.equal(claude.active, null); assert.deepEqual(claude.accounts.map(item => [item.id, item.active]), [[a, false]]);
  assert.equal((await f.api({ action: 'deactivate', provider: 'claude', confirm: true })).json.operation.changed, false);
  await f.api({ action: 'switch', provider: 'claude', id: a });
  assert.equal(read(paths.credentials).claudeAiOauth.refreshToken, 'refresh-A-1');
  assert.deepEqual(read(paths.credentials).mcpOAuth, { server: { accessToken: 'mcp-secret' } });
});

test('a login made elsewhere is shown, can be saved, and is never lost by a switch', async t => {
  const f = await fixture(t);
  const paths = claudePaths(f);
  const elsewhere = claudeFiles('C');
  fs.mkdirSync(path.dirname(paths.credentials), { mode: 0o700 });
  fs.writeFileSync(paths.credentials, JSON.stringify(elsewhere.credentials), { mode: 0o600 });
  fs.writeFileSync(paths.config, JSON.stringify({ oauthAccount: elsewhere.account }), { mode: 0o600 });
  const codexFile = path.join(f.home, '.codex/auth.json');
  fs.mkdirSync(path.dirname(codexFile), { mode: 0o700 }); fs.writeFileSync(codexFile, JSON.stringify(codexAuth('Z')), { mode: 0o600 });
  let status = (await f.api()).json;
  assert.deepEqual(f.provider(status, 'claude').active, { saved: false, id: null, email: 'c@example.test', plan: 'Pro', organization: 'Org C' });
  assert.deepEqual(f.provider(status, 'codex').active, { saved: false, id: null, email: 'z@example.test', plan: 'Plus', organization: null });
  assert.equal(fs.existsSync(f.store), false);
  const saved = await f.api({ action: 'save-current', provider: 'codex' });
  assert.equal(saved.status, 200); assert.equal(f.provider(saved.json, 'codex').active.saved, true);
  // Signing in another Claude account saves the one that was active.
  await claudeLogin(f, 'A');
  status = (await f.api()).json;
  // A is saved first, C when A replaces it.
  assert.deepEqual(f.provider(status, 'claude').accounts.map(item => [item.email, item.active]), [['a@example.test', true], ['c@example.test', false]]);
  const c = f.provider(status, 'claude').accounts.find(item => item.email === 'c@example.test').id;
  await f.api({ action: 'switch', provider: 'claude', id: c });
  assert.equal(read(paths.credentials).claudeAiOauth.refreshToken, 'refresh-C-1');
});

test('a login file whose tokens are blank is no login: not shown, not saved, and a new login replaces it', async t => {
  // woowtech-ha (12-17): Claude Code had emptied its tokens while ~/.claude.json still named the account.
  // `claude auth status` said no login, but the page showed it as the active login and would have saved it.
  const f = await fixture(t);
  const paths = claudePaths(f);
  const named = claudeFiles('C');
  fs.mkdirSync(path.dirname(paths.credentials), { mode: 0o700 });
  fs.writeFileSync(paths.credentials, JSON.stringify({ claudeAiOauth: { ...named.credentials.claudeAiOauth, accessToken: '', refreshToken: '', expiresAt: 0 } }), { mode: 0o600 });
  fs.writeFileSync(paths.config, JSON.stringify({ oauthAccount: named.account }), { mode: 0o600 });
  const codexFile = path.join(f.home, '.codex/auth.json');
  const blankCodex = codexAuth('Z'); blankCodex.tokens = { ...blankCodex.tokens, access_token: '', refresh_token: '' };
  fs.mkdirSync(path.dirname(codexFile), { mode: 0o700 }); fs.writeFileSync(codexFile, JSON.stringify(blankCodex), { mode: 0o600 });
  const status = (await f.api()).json;
  assert.equal(f.provider(status, 'claude').active, null);
  assert.equal(f.provider(status, 'codex').active, null);
  for (const provider of ['claude', 'codex']) {
    assert.deepEqual(await f.api({ action: 'save-current', provider }), { status: 409, json: { error: { code: 'CREDENTIALS_MISSING' } } });
    assert.deepEqual((await f.api({ action: 'deactivate', provider, confirm: true })).json.operation, { action: 'deactivate', ok: true, provider, id: null, changed: false });
  }
  assert.equal(fs.existsSync(f.store), false, 'nothing is saved');
  // A new login replaces the blank one without keeping it as an account.
  await claudeLogin(f, 'A');
  const after = (await f.api()).json;
  assert.deepEqual(f.provider(after, 'claude').accounts.map(item => [item.email, item.active]), [['a@example.test', true]]);
  assert.equal(read(paths.credentials).claudeAiOauth.refreshToken, 'refresh-A-1');
});

test('Codex device login runs in a CODEX_HOME of its own; the active login changes only when it succeeds', async t => {
  const f = await fixture(t, { env: { OPENAI_API_KEY: 'sk-fixture' } });
  // ~/.codex/auth.json may be a link (Omnigent sessions link theirs to it): it is written through and stays a link.
  const shared = path.join(f.home, 'shared/codex-auth.json'), link = path.join(f.home, '.codex/auth.json');
  fs.mkdirSync(path.dirname(shared), { recursive: true }); fs.mkdirSync(path.dirname(link), { recursive: true });
  fs.writeFileSync(shared, JSON.stringify(codexAuth('Z')), { mode: 0o600 }); fs.symlinkSync(shared, link);
  const original = fs.readFileSync(shared);
  assert.equal((await f.api({ action: 'login', provider: 'codex' })).status, 200);
  const waiting = await f.until(json => json.login?.phase === 'awaiting_device', 'device code');
  assert.equal(waiting.login.url, 'https://auth.openai.com/codex/device');
  assert.equal(waiting.login.deviceCode, 'ABCD-12345');
  const [run] = f.cliRuns('codex-');
  assert.deepEqual(run.args, ['login', '--device-auth']);
  assert.equal(path.dirname(run.home), f.store); assert.equal(run.config, 'cli_auth_credentials_store = "file"\n'); assert.equal(run.apiKey, null);
  assert.deepEqual(fs.readFileSync(shared), original, 'the active login is untouched while the device login runs');
  fs.writeFileSync(path.join(f.control, 'approve-Y'), '');
  const done = await f.until(json => json.login?.phase === 'done', 'device login finishes');
  assert.deepEqual({ ...done.login.result, id: undefined }, { id: undefined, email: 'y@example.test', plan: 'Plus' });
  assert.equal(fs.lstatSync(link).isSymbolicLink(), true, 'still a link');
  assert.equal(read(shared).tokens.refresh_token, 'refresh-codex-Y-1'); assert.equal(mode(shared), 0o600);
  const codex = f.provider(done, 'codex');
  assert.deepEqual(codex.accounts.map(item => [item.email, item.active]), [['y@example.test', true], ['z@example.test', false]]);
  await f.api({ action: 'switch', provider: 'codex', id: codex.accounts.find(item => item.email === 'z@example.test').id });
  assert.equal(read(shared).tokens.refresh_token, 'refresh-codex-Z-1');
  const out = await f.api({ action: 'deactivate', provider: 'codex', confirm: true });
  assert.equal(out.status, 200); assert.equal(fs.existsSync(shared), false); assert.equal(f.provider(out.json, 'codex').active, null);
  await settleChildren(f);
  assert.deepEqual(f.loginFolders(), []);
});

test('a refused, cancelled or expired login changes nothing and leaves no folder or process', async t => {
  const f = await fixture(t);
  const codexFile = path.join(f.home, '.codex/auth.json');
  fs.mkdirSync(path.dirname(codexFile), { mode: 0o700 }); fs.writeFileSync(codexFile, JSON.stringify(codexAuth('Z')), { mode: 0o600 });
  const original = fs.readFileSync(codexFile);
  await f.api({ action: 'login', provider: 'codex' });
  await f.until(json => json.login?.phase === 'awaiting_device', 'device code');
  fs.writeFileSync(path.join(f.control, 'deny'), '');
  const refused = await f.until(json => json.login?.phase === 'error', 'refused');
  assert.equal(refused.login.code, 'LOGIN_FAILED'); assert.equal(refused.login.deviceCode, null);
  assert.deepEqual(fs.readFileSync(codexFile), original);
  fs.rmSync(path.join(f.control, 'deny'));
  await settleChildren(f); assert.deepEqual(f.loginFolders(), []);

  await f.api({ action: 'login', provider: 'claude' });
  await f.until(json => json.login?.phase === 'awaiting_code', 'Claude link');
  const cancelled = await f.api({ action: 'cancel' });
  assert.equal(cancelled.json.login.phase, 'cancelled'); assert.equal(cancelled.json.login.url, null);
  await settleChildren(f); assert.deepEqual(f.loginFolders(), []);
  assert.equal(fs.existsSync(path.join(f.home, '.claude/.credentials.json')), false);

  const g = await fixture(t, { login: { timeoutMs: 400 } });
  await g.api({ action: 'login', provider: 'claude' });
  const expired = await g.until(json => json.login?.phase === 'expired', 'expiry');
  assert.equal(expired.login.code, 'LOGIN_EXPIRED');
  await settleChildren(g); assert.deepEqual(g.loginFolders(), []);
});

test('one login at a time, only official links reach the page, and runaway output is cut off', async t => {
  const f = await fixture(t);
  await f.api({ action: 'login', provider: 'claude' });
  assert.deepEqual(await f.api({ action: 'login', provider: 'codex' }), { status: 409, json: { error: { code: 'LOGIN_BUSY' } } });
  await f.api({ action: 'cancel' });
  await settleChildren(f);
  let next;
  for (let attempt = 0; attempt < 50 && (next = await f.api({ action: 'login', provider: 'codex' })).status === 409; attempt++) await new Promise(resolve => setTimeout(resolve, 20));
  assert.equal(next.status, 200, 'a new login once the old process has exited');
  await f.api({ action: 'cancel' });

  const evil = await fixture(t, { mode: 'evil-url' });
  await evil.api({ action: 'login', provider: 'claude' });
  await new Promise(resolve => setTimeout(resolve, 600));
  const shown = (await evil.api()).json.login;
  assert.equal(shown.phase, 'starting'); assert.equal(shown.url, null, 'no lookalike host or plain http link reaches the page');
  await evil.api({ action: 'cancel' });

  const flood = await fixture(t, { mode: 'flood' });
  await flood.api({ action: 'login', provider: 'claude' });
  const stopped = await flood.until(json => json.login?.phase === 'error', 'output limit');
  assert.equal(stopped.login.code, 'OUTPUT_LIMIT');

  // Two requests at once: the second is refused before the first has even made its folder.
  const twice = await fixture(t);
  const first = twice.accounts.logins.start('codex');
  await assert.rejects(twice.accounts.logins.start('codex'), { code: 'LOGIN_BUSY' });
  await first;
  await twice.until(json => json.login?.phase === 'awaiting_device', 'the one login');
  assert.equal(twice.cliRuns('codex-').length, 1);
  await twice.api({ action: 'cancel' });

  // A link or code that arrives in two pieces is shown whole, never the first half.
  const split = await fixture(t, { mode: 'split' });
  await split.api({ action: 'login', provider: 'claude' });
  assert.equal((await split.until(json => json.login?.phase === 'awaiting_code', 'the link')).login.url, 'https://claude.ai/oauth/authorize?abc=1&state=xyz');
  await split.api({ action: 'cancel' });
  await settleChildren(split);
  for (let attempt = 0; attempt < 50 && (next = await split.api({ action: 'login', provider: 'codex' })).status === 409; attempt++) await new Promise(resolve => setTimeout(resolve, 20));
  assert.equal(next.status, 200);
  assert.equal((await split.until(json => json.login?.phase === 'awaiting_device', 'the code')).login.deviceCode, 'ABCD-12345');
  await split.api({ action: 'cancel' });

  assert.equal(officialUrl('see https://claude.ai/oauth/authorize?x=1.', 'claude'), 'https://claude.ai/oauth/authorize?x=1');
  for (const text of ['http://claude.ai/x', 'https://claude.ai:8443/x', 'https://user@claude.ai/x', 'https://claude.ai.evil.test/x', 'https://evil.test/claude.ai'])
    assert.equal(officialUrl(text, 'claude'), null, text);
  assert.equal(officialUrl('https://claude.ai/x', 'codex'), null, 'each CLI has its own hosts');
});

test('a login that has finished is saved even when cancel arrives while it is being saved', async t => {
  // A lock held by the test keeps the finished login waiting to be saved.
  let release, hold = false;
  const gate = new Promise(resolve => { release = resolve; });
  const f = await fixture(t, { login: { lock: fn => (hold ? gate.then(fn) : Promise.resolve().then(fn)) } });
  await f.api({ action: 'login', provider: 'codex' });
  await f.until(json => json.login?.phase === 'awaiting_device', 'device code');
  hold = true;
  fs.writeFileSync(path.join(f.control, 'approve-Y'), '');
  await f.until(json => json.login?.phase === 'verifying', 'the login finished and waits to be saved');
  assert.equal((await f.api({ action: 'cancel' })).json.login.phase, 'verifying', 'too late to cancel');
  release();
  const done = await f.until(json => json.login?.phase === 'done', 'saved');
  assert.equal(done.login.result.email, 'y@example.test');
  assert.equal(f.provider(done, 'codex').active.email, 'y@example.test');
  assert.deepEqual(f.loginFolders(), []);
});

test('an unreadable credentials file is kept aside, and a switch that cannot finish puts the previous login back', async t => {
  const f = await fixture(t);
  const paths = claudePaths(f);
  const a = (await claudeLogin(f, 'A')).login.result.id;
  const b = (await claudeLogin(f, 'B')).login.result.id;
  // Claude Code cannot read its credentials file either.
  const broken = '{"claudeAiOauth": {"refreshToken": "refresh-B-1"';
  fs.writeFileSync(paths.credentials, broken);
  assert.equal(f.provider((await f.api()).json, 'claude').active, null);
  const out = await f.api({ action: 'switch', provider: 'claude', id: a });
  assert.equal(out.status, 200, JSON.stringify(out.json));
  assert.equal(read(paths.credentials).claudeAiOauth.refreshToken, 'refresh-A-1');
  const aside = fs.readdirSync(path.dirname(paths.credentials)).filter(name => name.startsWith('.credentials.json.unreadable-'));
  assert.equal(aside.length, 1);
  assert.equal(fs.readFileSync(path.join(path.dirname(paths.credentials), aside[0]), 'utf8'), broken);
  assert.equal(mode(path.join(path.dirname(paths.credentials), aside[0])), mode(paths.credentials));
  if (process.getuid?.() === 0) return; // root ignores the read-only folder below
  // The account name cannot be written (read-only home folder): the previous tokens are put back.
  fs.chmodSync(f.home, 0o500);
  try {
    const failed = await f.api({ action: 'switch', provider: 'claude', id: b });
    assert.deepEqual(failed, { status: 503, json: { error: { code: 'AI_ACCOUNTS_FAILED' } } });
    assert.equal(read(paths.credentials).claudeAiOauth.refreshToken, 'refresh-A-1');
    assert.equal(read(paths.config).oauthAccount.accountUuid, 'uuid-A');
  } finally { fs.chmodSync(f.home, 0o700); }
  assert.equal(f.provider((await f.api()).json, 'claude').active.id, a);
});

test('the saved logins are never read or written through a link, and a damaged copy is refused', async t => {
  const f = await fixture(t);
  const elsewhere = path.join(f.dir, 'elsewhere'); fs.mkdirSync(elsewhere);
  fs.symlinkSync(elsewhere, f.store);
  const status = (await f.api()).json;
  assert.deepEqual(status.providers.map(item => item.error), ['STORE_UNSAFE', 'STORE_UNSAFE']);
  assert.deepEqual(await f.api({ action: 'login', provider: 'claude' }), { status: 409, json: { error: { code: 'STORE_UNSAFE' } } });
  assert.deepEqual(fs.readdirSync(elsewhere), []);
  fs.unlinkSync(f.store);

  const id = (await claudeLogin(f, 'A')).login.result.id;
  await claudeLogin(f, 'B');
  // A copy whose login no longer matches its record (token-only key changes) is not swapped in.
  fs.writeFileSync(path.join(savedFolder(f, 'claude', id), 'account.json'), '{}');
  assert.deepEqual(await f.api({ action: 'switch', provider: 'claude', id }), { status: 409, json: { error: { code: 'STORE_UNSAFE' } } });
  assert.equal(read(claudePaths(f).credentials).claudeAiOauth.refreshToken, 'refresh-B-1', 'the active login is untouched');
  // A damaged copy can still be removed from the page.
  const removed = await f.api({ action: 'remove', provider: 'claude', id, confirm: true });
  assert.equal(removed.status, 200); assert.equal(fs.existsSync(savedFolder(f, 'claude', id)), false);
  // The active login's own copy damaged: the page still works, nothing is written into the damaged copy,
  // and a switch keeps the active login as a separate copy.
  const b = f.provider(removed.json, 'claude').active.id;
  const a = (await claudeLogin(f, 'A')).login.result.id;
  await f.api({ action: 'switch', provider: 'claude', id: b });
  fs.writeFileSync(path.join(savedFolder(f, 'claude', b), 'credentials.json'), '{"claudeAiOauth":');
  const shown = await f.api();
  assert.equal(shown.status, 200);
  assert.deepEqual(f.provider(shown.json, 'claude').active, { saved: false, id: null, email: 'b@example.test', plan: 'Pro', organization: 'Org B' });
  assert.equal(fs.readFileSync(path.join(savedFolder(f, 'claude', b), 'credentials.json'), 'utf8'), '{"claudeAiOauth":');
  const away = await f.api({ action: 'switch', provider: 'claude', id: a });
  assert.equal(away.status, 200);
  const kept = f.provider(away.json, 'claude').accounts.filter(item => item.email === null);
  assert.equal(kept.length, 1); assert.equal(savedToken(f, kept[0].id), 'refresh-B-1');
  assert.equal((await f.api({ action: 'remove', provider: 'claude', id: b, confirm: true })).status, 200);
});

test('the saved logins are created even when the agent folder does not exist yet', async t => {
  const f = await fixture(t, { env: { PI_CODING_AGENT_DIR: path.join(os.tmpdir(), `ai-accounts-missing-${process.pid}`, 'agent') } });
  t.after(() => fs.rmSync(path.join(os.tmpdir(), `ai-accounts-missing-${process.pid}`), { recursive: true, force: true }));
  const done = await claudeLogin(f, 'A');
  assert.equal(done.login.result.email, 'a@example.test');
  assert.equal(mode(path.join(os.tmpdir(), `ai-accounts-missing-${process.pid}`, 'agent', 'ai-accounts')), 0o700);
});

test('who a login belongs to', () => {
  const codex = identify('codex', { auth: codexAuth('Y') });
  assert.deepEqual(codex, { key: 'chatgpt:acct-Y:user-Y', email: 'y@example.test', plan: 'Plus', organization: null });
  assert.equal(identify('codex', { auth: { OPENAI_API_KEY: 'sk-fixture' } }).plan, 'API key');
  assert.ok(!identify('codex', { auth: { OPENAI_API_KEY: 'sk-fixture' } }).key.includes('sk-fixture'));
  assert.equal(identify('codex', { auth: {} }), null);
  const c = claudeFiles('C');
  assert.deepEqual(identify('claude', { credentials: c.credentials, account: { oauthAccount: c.account } }), { key: 'account:uuid-C:org-C', email: 'c@example.test', plan: 'Pro', organization: 'Org C' });
  const tokenOnly = identify('claude', { credentials: c.credentials, account: {} });
  assert.match(tokenOnly.key, /^token:[a-f0-9]{32}$/); assert.equal(tokenOnly.email, null);
  assert.equal(identify('claude', { credentials: { mcpOAuth: {} }, account: {} }), null);
  // Blank tokens are no login, even when ~/.claude.json still names the account; one filled token is enough.
  const blank = { ...c.credentials.claudeAiOauth, accessToken: '', refreshToken: '', expiresAt: 0 };
  assert.equal(identify('claude', { credentials: { claudeAiOauth: blank }, account: { oauthAccount: c.account } }), null);
  assert.equal(identify('claude', { credentials: { claudeAiOauth: { ...blank, accessToken: 'access-C-only' } }, account: { oauthAccount: c.account } }).key, 'account:uuid-C:org-C');
  const z = codexAuth('Z');
  assert.equal(identify('codex', { auth: { ...z, tokens: { ...z.tokens, access_token: '', refresh_token: '' } } }), null);
  assert.equal(identify('codex', { auth: { ...z, tokens: { ...z.tokens, access_token: '' } } }).key, 'chatgpt:acct-Z:user-Z');
  assert.equal(identify('codex', { auth: { OPENAI_API_KEY: '' } }), null);
});
