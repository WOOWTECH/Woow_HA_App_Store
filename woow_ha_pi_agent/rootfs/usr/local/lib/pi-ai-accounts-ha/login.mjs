// One official CLI login at a time, run in a private folder of its own.
//
//   Claude Code: `claude auth login --claudeai` with CLAUDE_CONFIG_DIR=<folder>. It prints the
//                official sign-in link and reads the code the sign-in page shows from stdin
//                (no terminal needed).
//   Codex:       `codex login --device-auth` with CODEX_HOME=<folder>. It prints the official
//                device page and a one-time code, then waits until the code is approved.
//
// The login never touches the CLI's active files: Codex deletes CODEX_HOME/auth.json when a
// device login starts, so a failed or cancelled login must not run in the real CODEX_HOME. Only
// a login that exits 0 and leaves credentials is imported (store.importLogin) and made active.
// The link and code reach the protected settings page only while they are needed, never a log;
// logs carry phases and codes. The whole process group is stopped on cancel, timeout or exit.
import fs from 'node:fs';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { fail, logCode, LABELS } from './store.mjs';

const OFFICIAL_HOSTS = {
  claude: new Set(['claude.ai', 'claude.com', 'platform.claude.com', 'console.anthropic.com', 'auth.anthropic.com']),
  codex: new Set(['auth.openai.com']),
};
const COMMANDS = { claude: ['auth', 'login', '--claudeai'], codex: ['login', '--device-auth'] };
// Variables that would make the login use something else than the account being signed in.
const STRIP = { claude: ['CLAUDE_CODE_OAUTH_TOKEN', 'ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'CLAUDE_CONFIG_DIR'],
  codex: ['CODEX_API_KEY', 'OPENAI_API_KEY', 'CODEX_HOME'] };
// The add-on's own Home Assistant credentials: a login has no use for them.
const ADDON_SECRETS = ['SUPERVISOR_TOKEN', 'HASSIO_TOKEN'];
const DEVICE_CODE = /\b[A-Z0-9]{4,6}-[A-Z0-9]{4,6}\b/;
const ANSI = /\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]/g;
const LIVE = new Set(['starting', 'awaiting_code', 'awaiting_device', 'verifying']);

/** The first official https link in CLI output (no credentials, no port), or null. */
export function officialUrl(output, provider) {
  for (const match of String(output).matchAll(/https:\/\/[^\s<>"'`\x1b]+/g)) {
    try {
      const url = new URL(match[0].replace(/[).,;:!?\]]+$/, ''));
      if (url.protocol === 'https:' && !url.username && !url.password && !url.port && OFFICIAL_HOSTS[provider]?.has(url.hostname)) return url.href;
    } catch {}
  }
  return null;
}

export function createLoginManager({ store, bins, env = process.env, lock = fn => fn(), timeoutMs = 15 * 60_000, outputLimit = 32 * 1024,
  keepResultMs = 10 * 60_000, killGraceMs = 1500, launch = spawn } = {}) {
  let flow = null;
  // Set while a login's folder is being made, so two requests at once never start two logins.
  let reserving = false;

  const kill = (current, signal) => {
    try { process.kill(-current.child.pid, signal); } catch { try { current.child.kill(signal); } catch {} }
  };
  const removeFolder = current => { if (current.folder) { fs.rmSync(current.folder, { recursive: true, force: true }); current.folder = null; } };
  function end(current, phase, code = null, result = null) {
    // Once a finished login is being saved, cancelling or the time limit no longer applies.
    if (!LIVE.has(current.phase) || (current.importing && (phase === 'cancelled' || phase === 'expired'))) return;
    Object.assign(current, { phase, code, result, endedAt: Date.now(), url: null, deviceCode: null });
    clearTimeout(current.timer);
    console.error(`AI accounts: ${LABELS[current.provider]} login ${phase}${code ? ` (${code})` : ''}.`);
    if (!current.exited) {
      kill(current, 'SIGTERM');
      current.forced = setTimeout(() => kill(current, 'SIGKILL'), killGraceMs); current.forced.unref?.();
    } else removeFolder(current);
  }

  async function start(provider) {
    if (!LABELS[provider]) throw fail('INVALID_PROVIDER');
    // A cancelled login counts until its process has exited: two device logins at once are refused by OpenAI.
    if (reserving || (flow && (LIVE.has(flow.phase) || !flow.exited))) throw fail('LOGIN_BUSY');
    const bin = bins?.[provider];
    try { fs.accessSync(bin || '', fs.constants.X_OK); } catch { throw fail('CLI_UNAVAILABLE'); }
    reserving = true;
    try { return run(provider, bin, await lock(() => store.loginFolder())); } finally { reserving = false; }
  }

  function run(provider, bin, folder) {
    const childEnv = { ...env };
    for (const name of [...STRIP[provider], ...ADDON_SECRETS]) delete childEnv[name];
    Object.assign(childEnv, provider === 'claude' ? { CLAUDE_CONFIG_DIR: folder } : { CODEX_HOME: folder }, { NO_COLOR: '1', TERM: 'dumb' });
    // Packaged Codex already defaults to the file store; say so in case that default changes.
    if (provider === 'codex') {
      try { fs.writeFileSync(path.join(folder, 'config.toml'), 'cli_auth_credentials_store = "file"\n', { mode: 0o600 }); }
      catch (error) { fs.rmSync(folder, { recursive: true, force: true }); throw error; }
    }
    const current = { provider, phase: 'starting', code: null, result: null, url: null, deviceCode: null, folder,
      startedAt: Date.now(), expiresAt: Date.now() + timeoutMs, endedAt: null, exited: false, output: '', bytes: 0, submittedAt: -1 };
    let child;
    try {
      child = launch(bin, COMMANDS[provider], { cwd: folder, env: childEnv, detached: true, shell: false,
        stdio: [provider === 'claude' ? 'pipe' : 'ignore', 'pipe', 'pipe'] });
    } catch (error) { removeFolder(current); console.error(`AI accounts: ${LABELS[provider]} login could not start (${logCode(error)}).`); throw fail('CLI_UNAVAILABLE'); }
    current.child = child; flow = current;
    current.timer = setTimeout(() => end(current, 'expired', 'LOGIN_EXPIRED'), timeoutMs); current.timer.unref?.();
    const receive = chunk => {
      if (!LIVE.has(current.phase) || current.exited) return;
      current.bytes += chunk.length;
      if (current.bytes > outputLimit) return end(current, 'error', 'OUTPUT_LIMIT');
      current.output += chunk.toString('utf8').replace(ANSI, '');
      // Only what a space or line end follows: a link or code split across two reads is never taken half.
      const complete = current.output.replace(/\S+$/, '');
      if (current.phase === 'verifying') {
        // A rejected code: Claude Code says so and asks again in the same process.
        if (/paste code here/i.test(current.output.slice(current.submittedAt))) Object.assign(current, { phase: 'awaiting_code', code: 'CODE_REJECTED', submittedAt: current.output.length });
        return;
      }
      current.url ||= officialUrl(complete, provider);
      if (provider === 'codex' && !current.deviceCode) {
        const marker = complete.search(/one-time code/i);
        current.deviceCode = complete.slice(marker < 0 ? 0 : marker).match(DEVICE_CODE)?.[0] || null;
      }
      if (current.phase === 'starting' && current.url && (provider === 'claude' || current.deviceCode)) current.phase = provider === 'claude' ? 'awaiting_code' : 'awaiting_device';
    };
    child.stdout.on('data', receive);
    child.stderr.on('data', receive);
    child.stdin?.on('error', () => {});
    child.once('error', error => {
      console.error(`AI accounts: ${LABELS[provider]} login process error (${logCode(error)}).`);
      current.exited = true;
      end(current, 'error', 'CLI_UNAVAILABLE');
      removeFolder(current);
    });
    child.once('exit', async (code, signal) => {
      current.exited = true; current.output = '';
      clearTimeout(current.forced);
      // Anything the CLI left running in its group stops with it.
      try { process.kill(-child.pid, 'SIGKILL'); } catch {}
      if (LIVE.has(current.phase)) {
        if (code === 0 && !signal) {
          Object.assign(current, { phase: 'verifying', importing: true });
          clearTimeout(current.timer);
          try {
            const result = await lock(() => store.importLogin(provider, current.folder));
            end(current, 'done', null, { id: result.id, email: result.email, plan: result.plan });
          } catch (error) {
            if (!['CREDENTIALS_MISSING', 'CONFIG_INVALID', 'SWITCH_FAILED', 'STORE_UNSAFE'].includes(error?.code)) console.error(`AI accounts: ${LABELS[provider]} login import failed (${logCode(error)}).`);
            end(current, 'error', ['CREDENTIALS_MISSING', 'CONFIG_INVALID', 'SWITCH_FAILED', 'STORE_UNSAFE'].includes(error?.code) ? error.code : 'LOGIN_FAILED');
          }
        } else end(current, 'error', 'LOGIN_FAILED');
      }
      removeFolder(current);
    });
    return snapshot();
  }

  function submitCode(code) {
    if (!flow || flow.provider !== 'claude' || flow.phase !== 'awaiting_code') throw fail('NO_LOGIN');
    const value = typeof code === 'string' ? code.trim() : '';
    if (!/^[\x21-\x7e]{8,4096}$/.test(value)) throw fail('INVALID_INPUT');
    flow.child.stdin.write(`${value}\n`);
    Object.assign(flow, { phase: 'verifying', code: null, submittedAt: flow.output.length });
    return snapshot();
  }

  function cancel() {
    if (flow && LIVE.has(flow.phase)) end(flow, 'cancelled');
    return snapshot();
  }

  /** What the protected page may show. The link and code only while the login waits for them. */
  function snapshot() {
    if (!flow) return null;
    if (!LIVE.has(flow.phase) && flow.exited && Date.now() - flow.endedAt > keepResultMs) { flow = null; return null; }
    const waiting = flow.phase === 'awaiting_code' || flow.phase === 'awaiting_device';
    return { provider: flow.provider, phase: flow.phase, code: flow.code, result: flow.result,
      url: waiting ? flow.url : null, deviceCode: flow.phase === 'awaiting_device' ? flow.deviceCode : null,
      startedAt: new Date(flow.startedAt).toISOString(), expiresAt: new Date(flow.expiresAt).toISOString(),
      endedAt: flow.endedAt ? new Date(flow.endedAt).toISOString() : null };
  }

  return { start, submitCode, cancel, snapshot,
    busy: () => reserving || Boolean(flow && (LIVE.has(flow.phase) || !flow.exited)),
    /** On shutdown: stop a running login (its folder is removed when the process exits, or at the next start). */
    dispose() { if (flow && LIVE.has(flow.phase)) end(flow, 'cancelled'); if (flow && !flow.exited) kill(flow, 'SIGKILL'); } };
}
