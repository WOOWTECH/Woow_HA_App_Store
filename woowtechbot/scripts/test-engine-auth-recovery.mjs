#!/usr/bin/env node
// Standalone, container-side check. Never read credential/configuration bytes.
import { spawn } from 'node:child_process';
import { createHash, randomBytes } from 'node:crypto';
import { lstat, stat, realpath, readFile, mkdtemp, rm } from 'node:fs/promises';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

export const PIN = Object.freeze({
  upstream: 'b832de78c43c8d76e92d6f50fb1a8d33be364480',
  claude: '2.1.327', codex: '0.170.0',
});
const PHASES = ['before-restart', 'after-restart', 'before-restore', 'after-restore'];
const ENV = Object.freeze({
  HOME: '/data', CODEX_HOME: '/data/.codex',
  PATH: '/usr/local/bin:/usr/bin:/bin', LANG: 'C.UTF-8', TERM: 'dumb', NO_COLOR: '1',
  DISABLE_AUTOUPDATER: '1', CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: '1',
});
const MAX_OUTPUT = 262144;
const ERROR_CODES = [
  'usage_limit_reached', 'insufficient_quota', 'rate_limit_exceeded', 'rate_limit_error',
  'refresh_token_reused', 'refresh_token_expired', 'token_expired', 'invalid_grant',
  'invalid_api_key', 'authentication_error', 'unauthorized', 'permission_error',
  'model_not_found', 'model_not_supported', 'unsupported_country_region_territory',
  'overloaded_error', 'service_unavailable', 'api_error', 'billing_error',
];

export function options(argv) {
  const out = { phase: null, live: false, engines: ['claude', 'codex'], baseline: null, timeout: 20000, codexModel: null };
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === '--live') out.live = true;
    else if (['--phase', '--engine', '--baseline', '--timeout-ms', '--codex-model'].includes(arg)) {
      const value = argv[++i];
      if (!value || value.startsWith('--')) throw new Error('invalid_arguments');
      if (arg === '--phase') out.phase = value;
      if (arg === '--engine') out.engines = value === 'both' ? ['claude', 'codex'] : [value];
      if (arg === '--baseline') out.baseline = value;
      if (arg === '--timeout-ms') out.timeout = Number(value);
      if (arg === '--codex-model') out.codexModel = value;
    } else throw new Error('invalid_arguments');
  }
  if (!PHASES.includes(out.phase) || !out.engines.every(e => ['claude', 'codex'].includes(e)) ||
      !Number.isInteger(out.timeout) || out.timeout < 1000 || out.timeout > 30000 ||
      (out.codexModel && !/^gpt-[a-z0-9][a-z0-9.-]{0,63}$/.test(out.codexModel)) ||
      (out.phase.startsWith('after-') !== Boolean(out.baseline))) throw new Error('invalid_arguments');
  return out;
}

// Only safe enums/booleans leave these parsers. Do not spread CLI objects into reports.
export function authState(engine, run) {
  if (run.failure || run.code !== 0) return 'not-confirmed';
  if (engine === 'claude') {
    try {
      const value = JSON.parse(run.stdout);
      return value.loggedIn === true && value.authMethod === 'claude.ai' ? 'subscription' :
        value.loggedIn === false ? 'signed-out' : 'other-auth';
    } catch { return 'not-confirmed'; }
  }
  return /^Logged in using ChatGPT\s*$/m.test(`${run.stdout}\n${run.stderr}`) ? 'subscription' : 'other-auth';
}

function reasonFromErrors(errors) {
  // Search actual failure fields only, never usage/quota metadata on successful turns.
  const text = errors.filter(v => typeof v === 'string').join('\n');
  const code = ERROR_CODES.find(value => new RegExp(`\\b${value}\\b`, 'i').test(text));
  if (code) return code;
  if (/usage limit|usage cap|out of (?:credits|usage)|hit your.*limit/i.test(text)) return 'usage_limit_reached';
  if (/quota|credit balance|billing/i.test(text)) return 'quota_or_billing';
  if (/rate.?limit|too many requests|\b429\b/i.test(text)) return 'rate_limit_exceeded';
  if (/expired.*(?:token|login)|(?:token|login).*expired/i.test(text)) return 'token_expired';
  if (/not logged in|sign in|unauthori[sz]ed|\b401\b/i.test(text)) return 'authentication_error';
  if (/model.*(?:not found|not supported|not available|access)/i.test(text)) return 'model_unavailable';
  if (/connection|network|dns|timed out/i.test(text)) return 'network_error';
  return 'unclassified_cli_error';
}

export function modelResult(engine, run, nonce) {
  const fail = (reason, tools = false) => ({ passed: false, nonce_match: false, tool_actions: tools, reason });
  if (run.failure) return fail(run.failure);
  if (engine === 'claude') {
    let frame;
    try { frame = JSON.parse(run.stdout); } catch { return fail('invalid_model_output'); }
    const tools = (Array.isArray(frame.permission_denials) && frame.permission_denials.length > 0) ||
      (typeof frame.num_turns === 'number' && frame.num_turns !== 1);
    if (tools) return fail('unexpected_tool_or_extra_turn', true);
    // Success wins over incidental quota words in usage metadata or stderr warnings.
    if (run.code === 0 && frame.type === 'result' && frame.subtype === 'success' &&
        frame.is_error === false && typeof frame.result === 'string' && frame.result.trim() === nonce) {
      return { passed: true, nonce_match: true, tool_actions: false, reason: 'passed' };
    }
    if (frame.is_error === true || run.code !== 0 || frame.subtype !== 'success') {
      return fail(reasonFromErrors([frame.result, ...(Array.isArray(frame.errors) ? frame.errors : []), run.stderr]));
    }
    return fail('nonce_mismatch');
  }
  let completed = false, answer = '', bad = false;
  const errors = [];
  for (const line of run.stdout.split('\n').filter(Boolean)) {
    let event;
    try { event = JSON.parse(line); } catch { return fail('invalid_model_output'); }
    if (event.type === 'turn.completed') completed = true;
    if (event.type === 'turn.failed' || event.type === 'error') {
      bad = true;
      errors.push(event.message, event.code, event.error?.message, event.error?.code, event.error?.type);
    }
    if (/^item\.(?:started|updated|completed)$/.test(event.type)) {
      if (!['agent_message', 'reasoning'].includes(event.item?.type)) return fail('unexpected_tool_action', true);
      if (event.type === 'item.completed' && event.item.type === 'agent_message') answer += event.item.text ?? '';
    } else if (!['thread.started', 'turn.started', 'turn.completed', 'turn.failed', 'error'].includes(event.type)) {
      return fail('unrecognized_model_event');
    }
  }
  if (run.code === 0 && completed && !bad && answer.trim() === nonce) {
    return { passed: true, nonce_match: true, tool_actions: false, reason: 'passed' };
  }
  if (bad || run.code !== 0) return fail(reasonFromErrors([...errors, run.stderr]));
  return fail(completed ? 'nonce_mismatch' : 'turn_not_completed');
}

export function modelArgs(engine, cwd, codexModel) {
  if (engine === 'claude') return [
    '-p', '--output-format', 'json', '--model', 'haiku', '--max-turns', '1',
    '--no-session-persistence', '--tools', '', '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}',
    '--setting-sources', '', '--settings', '{"disableAllHooks":true}',
  ];
  const featuresOff = [
    'shell_tool', 'unified_exec', 'shell_snapshot', 'view_image', 'image_generation',
    'browser_use', 'browser_use_external', 'computer_use', 'apps', 'plugins', 'remote_plugin',
    'multi_agent', 'hooks', 'memories', 'goals', 'skill_mcp_dependency_install', 'tool_suggest',
    'sleep_tool', 'daemon_auto_start',
  ];
  return ['exec', '--json', '--ephemeral', '--ignore-user-config', '--skip-git-repo-check',
    '--sandbox', 'read-only', '--cd', cwd, ...(codexModel ? ['--model', codexModel] : []),
    '-c', 'approval_policy="never"', '-c', 'web_search="disabled"',
    '-c', 'model_provider="openai"', '-c', 'model_reasoning_effort="low"',
    ...featuresOff.flatMap(name => ['-c', `features.${name}=false`]), '-'];
}

export async function runCli(engine, args, cwd, timeout, input = '') {
  return new Promise(resolve => {
    let stdout = '', stderr = '', bytes = 0, failure = null, done = false;
    const child = spawn(`/usr/local/bin/${engine}`, args, {
      cwd, env: { ...ENV }, detached: true, stdio: ['pipe', 'pipe', 'pipe'],
    });
    const stop = reason => {
      failure ??= reason;
      try { process.kill(-child.pid, 'SIGKILL'); } catch { child.kill('SIGKILL'); }
    };
    const finish = code => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      resolve({ code, stdout, stderr, failure });
    };
    const timer = setTimeout(() => stop('timeout'), timeout);
    const take = (chunk, isError) => {
      bytes += chunk.length;
      if (bytes > MAX_OUTPUT) { stop('output_limit'); return; }
      if (isError) stderr += chunk.toString('utf8'); else stdout += chunk.toString('utf8');
    };
    child.stdout.on('data', chunk => take(chunk, false));
    child.stderr.on('data', chunk => take(chunk, true));
    child.stdin.on('error', () => {});
    child.on('error', () => { failure = 'cli_unavailable'; finish(null); });
    child.on('close', finish);
    child.stdin.end(input);
  });
}

export async function fileMetadata(file, root = '/data') {
  try {
    const link = await lstat(file), target = await realpath(file), info = await stat(file);
    const inside = target === root || target.startsWith(`${root}/`);
    return { present: true, regular: info.isFile(), nonempty: info.size > 0, in_data: inside,
      symlink: link.isSymbolicLink(), bytes: info.size, uid: info.uid,
      mode: (info.mode & 0o777).toString(8), mtime_ms: Math.trunc(info.mtimeMs) };
  } catch (error) {
    return { present: false, reason: error.code === 'ENOENT' ? 'missing' : 'metadata_unavailable' };
  }
}

export function makeReport({ phase, evidence, runtime, metadata, engines, baseline = null, at = new Date().toISOString() }) {
  const after = phase.startsWith('after-');
  const baselineValid = Boolean(baseline && baseline.schema === 1 && baseline.evidence === 'installed-cli' &&
    baseline.phase === phase.replace('after-', 'before-') && baseline.pin?.upstream === PIN.upstream &&
    baseline.pin?.claude === PIN.claude && baseline.pin?.codex === PIN.codex &&
    /^[a-f0-9]{64}$/.test(baseline.runtime ?? '') && Date.parse(baseline.at) < Date.parse(at));
  const changed = baselineValid && baseline.runtime !== runtime;
  const results = {};
  for (const engine of ['claude', 'codex']) {
    const value = engines[engine];
    const passed = Boolean(evidence === 'installed-cli' && value?.version_matches &&
      value.credential_metadata_ok && value.auth === 'subscription' && value.model?.passed);
    const recovered = Boolean(after && passed && changed && baseline.engines?.[engine]?.phase_passed === true &&
      baseline.engines[engine].real_model_completed === true && baseline.engines[engine].auth === 'subscription');
    results[engine] = {
      selected: Boolean(value), phase_passed: passed, recovery_passed: recovered,
      real_model_completed: evidence === 'installed-cli' && value?.model?.passed === true,
      version_matches: value?.version_matches === true, credential_metadata_ok: value?.credential_metadata_ok === true,
      auth: ['subscription', 'signed-out', 'other-auth', 'not-confirmed'].includes(value?.auth) ? value.auth : 'not-checked',
      nonce_match: value?.model?.nonce_match === true, tool_actions: value?.model?.tool_actions === true,
      reason: !value ? 'not-selected' : evidence !== 'installed-cli' ? 'synthetic_evidence_rejected' :
        !value.version_matches ? 'version_mismatch' : !value.credential_metadata_ok ? 'credential_metadata_missing_or_unsafe' :
        value.auth !== 'subscription' ? 'subscription_not_confirmed' : value.model?.reason ?? 'live_not_requested',
    };
  }
  const all = Object.values(results).every(v => v.phase_passed);
  return { schema: 1, phase, evidence, pin: PIN, at, runtime, metadata, engines: results,
    baseline_valid: baselineValid, runtime_changed: Boolean(changed), all_engines_passed: all,
    complete: after && Object.values(results).every(v => v.recovery_passed),
    supervisor_action_verified: false,
    transition_reason: !after ? 'before_phase_only' : !baselineValid ? 'invalid_baseline' :
      !changed ? 'container_transition_not_observed' : 'external_supervisor_evidence_required',
  };
}

async function snapshot() {
  const data = await lstat('/data');
  if (!data.isDirectory() || data.isSymbolicLink() || process.getuid() === 0 || process.getuid() !== data.uid) {
    throw new Error('run_as_addon_data_owner');
  }
  if (!(await lstat('/app/dist-server/server-launcher.js')).isFile()) throw new Error('not_addon_container');
  // No /proc/*/environ: it can contain endpoints and credentials.
  const proc = await readFile('/proc/1/stat', 'utf8');
  const start = proc.slice(proc.lastIndexOf(')') + 2).split(' ')[19];
  const boot = await readFile('/proc/sys/kernel/random/boot_id', 'utf8');
  const namespace = await stat('/proc/self/ns/pid');
  if (!/^\d+$/.test(start)) throw new Error('runtime_metadata_unavailable');
  const runtime = createHash('sha256').update(`${boot.trim()}:${start}:${namespace.ino}`).digest('hex');
  const metadata = {};
  for (const [name, file] of Object.entries({
    claude_credentials: '/data/.claude/.credentials.json', claude_config: '/data/.claude.json',
    codex_credentials: '/data/.codex/auth.json', codex_config: '/data/.codex/config.toml',
  })) metadata[name] = await fileMetadata(file);
  try { metadata.engine_homes_present = (await lstat('/data/.openmausbot/engine-homes')).isDirectory(); }
  catch { metadata.engine_homes_present = false; }
  return { metadata, runtime };
}

async function loadBaseline(file) {
  const info = await lstat(file);
  if (!info.isFile() || info.isSymbolicLink() || info.size > 32768) throw new Error('invalid_baseline');
  return JSON.parse(await readFile(file, 'utf8'));
}

export async function main(argv) {
  const opts = options(argv);
  const baseline = opts.baseline ? await loadBaseline(opts.baseline) : null;
  const { metadata, runtime } = await snapshot();
  const engines = {};
  const cwd = await mkdtemp('/tmp/engine-auth-recovery-');
  try {
    for (const engine of opts.engines) {
      const version = await runCli(engine, ['--version'], cwd, 5000);
      const versionMatches = !version.failure && version.code === 0 &&
        (engine === 'claude' ? /^2\.1\.327 \(Claude Code\)\s*$/m : /^codex-cli 0\.170\.0\s*$/m).test(version.stdout);
      const meta = metadata[`${engine}_credentials`];
      const metaOk = meta.present && meta.regular && meta.nonempty && meta.in_data && meta.uid === process.getuid();
      const value = engines[engine] = { version_matches: versionMatches, credential_metadata_ok: Boolean(metaOk), auth: 'not-confirmed' };
      if (!versionMatches || !metaOk) continue;
      const status = await runCli(engine, engine === 'claude' ? ['auth', 'status', '--json'] : ['login', 'status'], cwd, 8000);
      value.auth = authState(engine, status);
      if (!opts.live || value.auth !== 'subscription') continue;
      const nonce = `HA_AUTH_${randomBytes(16).toString('hex')}`;
      const prompt = `Reply with exactly ${nonce} and nothing else. Do not use tools, read files, run commands, or access any other service.\n`;
      const run = await runCli(engine, modelArgs(engine, cwd, opts.codexModel), cwd, opts.timeout, prompt);
      value.model = modelResult(engine, run, nonce);
    }
  } finally { await rm(cwd, { recursive: true, force: true }); }
  return makeReport({ phase: opts.phase, evidence: 'installed-cli', runtime, metadata, engines, baseline });
}

const HELP = `Run inside the existing add-on container as its /data owner (maus).
node /tmp/test-engine-auth-recovery.mjs --phase before-restart --live
node /tmp/test-engine-auth-recovery.mjs --phase after-restart --baseline /tmp/before.json --live
Phases: ${PHASES.join(', ')}
Options: --engine both|claude|codex; --timeout-ms 1000..30000; --codex-model gpt-...
Without --live, only metadata/status are collected; no acceptance pass is possible.
Stdout is sanitized JSON. Redirect it outside /data; supply that JSON as the after-phase baseline.
No HA/Supervisor API calls, login/logout, credential copies, or bot/provider edits.
complete covers both CLI recoveries only; Supervisor actions require external evidence.
`;

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  if (process.argv.length === 3 && process.argv[2] === '--help') process.stdout.write(HELP);
  else {
    try {
      const result = await main(process.argv.slice(2));
      process.stdout.write(`${JSON.stringify(result)}\n`);
      const selected = Object.values(result.engines).filter(v => v.selected);
      process.exitCode = selected.every(v => result.phase.startsWith('after-') ? v.recovery_passed : v.phase_passed) ? 0 : 1;
    } catch (error) {
      const allowed = ['invalid_arguments', 'invalid_baseline', 'run_as_addon_data_owner', 'not_addon_container', 'runtime_metadata_unavailable'];
      process.stdout.write(`${JSON.stringify({ complete: false, error: allowed.includes(error.message) ? error.message : 'check_failed' })}\n`);
      process.exitCode = 1;
    }
  }
}
