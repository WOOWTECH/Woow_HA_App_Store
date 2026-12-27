// Runs inside each final image during CI; no network/login/model turn.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import assert from 'node:assert/strict';
import http from 'node:http';
import { spawn, spawnSync } from 'node:child_process';
import { seed, loadPlugin, BUNDLE } from '/usr/local/lib/pi-omnigent-ha/lifecycle.mjs';

// The image's copy of cli-runtime/versions.json: the pins it was built from.
const pins = JSON.parse(fs.readFileSync('/usr/local/share/woow-ha-pi-agent/versions.json', 'utf8'));
const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'omnigent-image-smoke-'));
Object.assign(process.env, { HOME: path.join(temporary, 'home'), PI_CODING_AGENT_DIR: temporary,
  PI_HA_SETTINGS_SOCKET_DIR: path.join(temporary, 'settings-sockets'),
  PI_OMNIGENT_STATE_DIR: path.join(temporary, 'omnigent-plugin'), OMNIGENT_CONFIG_HOME: path.join(temporary, 'omni'),
  OMNIGENT_DATA_DIR: path.join(temporary, 'omni'), PI_OMNIGENT_SDK_ROOT: '/usr/local/lib/node_modules/@agegr/pi-web' });
fs.mkdirSync(process.env.HOME);
// A first-run extension must not quietly add/update engines. Discovery's
// --version probes are allowed; package-manager mutations are recorded/fail.
const guardDir = path.join(temporary, 'guard'); fs.mkdirSync(guardDir);
const installAttempts = path.join(temporary, 'install-attempts');
for (const command of ['npm', 'npx', 'uv', 'pip', 'pip3', 'curl', 'wget']) {
  const real = process.env.PATH.split(path.delimiter).map(directory => path.join(directory, command)).find(file => fs.existsSync(file));
  fs.writeFileSync(path.join(guardDir, command), `#!/usr/bin/env node\nimport{spawnSync}from'node:child_process';import{appendFileSync}from'node:fs';const args=process.argv.slice(2);if(args.length===1&&args[0]==='--version'){if(!${JSON.stringify(real || '')})process.exit(127);const r=spawnSync(${JSON.stringify(real || '')},args,{stdio:'inherit'});process.exit(r.status??1)}appendFileSync(${JSON.stringify(installAttempts)},${JSON.stringify(command + '\n')});process.exit(77);\n`, { mode: 0o755 });
}
process.env.PATH = `${guardDir}:${process.env.PATH}`;
let child;
try {
  const pkg = JSON.parse(fs.readFileSync(`${BUNDLE}/package.json`, 'utf8'));
  assert.equal(pkg.version, pins.omnigentPlugin.version);
  // Pi Web is not in versions.json: patches/pi-web-source/build-pins.json pins its source, patches and build.
  assert.equal(JSON.parse(fs.readFileSync('/usr/local/lib/node_modules/@agegr/pi-web/package.json', 'utf8')).version, '0.25.0');
  // Check the dependency actually installed in the final image, rather than
  // trusting the candidate manifest or the upstream package's declared range.
  assert.equal(JSON.parse(fs.readFileSync('/usr/local/lib/node_modules/@agegr/pi-web/node_modules/next/package.json', 'utf8')).version, '16.5.1');
  // /usr/local/bin/pi-web is the wrapper (patches/pi-web-wrapper.sh), not upstream's link: Pi Web 0.25's
  // `pi-web update` would install an unpatched npm Pi Web, so it is refused; other commands pass through.
  assert.equal(fs.lstatSync('/usr/local/bin/pi-web').isSymbolicLink(), false);
  const piWebVersion = spawnSync('/usr/local/bin/pi-web', ['version'], { env: process.env, encoding: 'utf8', timeout: 30000 });
  assert.equal(piWebVersion.status, 0, piWebVersion.stderr); assert.equal(piWebVersion.stdout.trim(), '0.25.0');
  for (const args of [['update'], ['update', '--check']]) {
    const refused = spawnSync('/usr/local/bin/pi-web', args, { env: process.env, encoding: 'utf8', timeout: 30000 });
    assert.equal(refused.status, 1, `pi-web ${args.join(' ')} must be refused`); assert.match(refused.stderr, /pi-web update is turned off in this container/);
  }
  console.log('SMOKE: loading registered image plugin');
  seed(); const plugin = await loadPlugin(); assert.equal(typeof plugin.runtime.resumeAuthorizedHost, 'function'); assert.equal((await plugin.lifecycle()).active, true);
  // Registration never creates a setup conversation: no onboarding state, no session.
  assert.equal(fs.existsSync(path.join(process.env.PI_OMNIGENT_STATE_DIR, 'onboarding.json')), false);
  assert.equal(fs.existsSync(path.join(temporary, 'sessions')), false);
  const sdk = await plugin.web.loadPiSdk();
  const loader = new sdk.DefaultResourceLoader({ cwd: process.env.HOME, agentDir: temporary, noSkills: true, noPromptTemplates: true, noThemes: true, noContextFiles: true });
  console.log('SMOKE: loading real SDK extensions');
  await loader.reload();
  const extensions = loader.getExtensions(); assert.deepEqual(extensions.errors, []);
  assert.ok(extensions.extensions.some(extension => extension.path.includes('pi-omnigent-plugin')));
  console.log('SMOKE: discovering preinstalled dependencies without installers');
  const installer = await import(`${BUNDLE}/src/installer.mjs`);
  // Newer plugins run the maintenance preservation verifier even when every
  // dependency is already in the image. Execute that exact guard, while still
  // refusing every installer command (including python -m pip).
  let maintenanceGuardRuns = 0;
  const dependencies = await installer.installDependencies({
    env: process.env,
    run: async (command, args, options) => {
      assert.equal(command, '/opt/omnigent/venv/bin/python', 'only the image SDK Python may run');
      assert.equal(args.length, 7, 'only the maintenance guard argv is allowed');
      assert.deepEqual(args.slice(0, 4), ['-I', '-B', path.join(BUNDLE, 'src/maintenance_preservation.py'), '--omnigent-bin']);
      assert.equal(fs.realpathSync(args[4]), '/opt/omnigent/venv/bin/omnigent');
      assert.deepEqual(args.slice(5), ['--state-dir', process.env.PI_OMNIGENT_STATE_DIR]);
      assert.equal(options.env.PI_OMNIGENT_STATE_DIR, process.env.PI_OMNIGENT_STATE_DIR);
      maintenanceGuardRuns += 1;
      return installer.runCommand(command, args, options);
    },
  });
  assert.equal(dependencies.ok, true, JSON.stringify(dependencies.issues));
  assert.equal(maintenanceGuardRuns, 1, 'the real source-preservation guard ran exactly once');
  assert.equal(dependencies.maintenancePreservation.ok, true);
  assert.deepEqual(dependencies.installedEngines.sort(), ['claude', 'codex', 'pi']);
  assert.equal(dependencies.claude.path, '/usr/local/bin/claude');
  assert.equal(dependencies.claude.version, pins.claude.version);
  assert.equal(dependencies.codex.version, pins.codex.version);
  const fallback = spawnSync('/opt/omnigent/venv/bin/python', ['-c',
    'from pathlib import Path; import claude_agent_sdk; from claude_agent_sdk._internal.transport.subprocess_cli import SubprocessCLITransport; assert not (Path(claude_agent_sdk.__file__).parent / "_bundled" / "claude").exists(); transport=SubprocessCLITransport("", claude_agent_sdk.ClaudeAgentOptions()); assert transport._find_cli() == "/usr/local/bin/claude"; print("SDK uses pinned official Claude wrapper")'],
    { env: process.env, encoding: 'utf8', timeout: 15000 });
  assert.equal(fallback.status, 0, fallback.stderr);
  console.log(`SMOKE: Claude SDK uses official CLI ${pins.claude.version}; duplicate SDK binary absent`);
  assert.equal(dependencies.omnigent.version, pins.omnigent.version); assert.equal(dependencies.changed, false);
  assert.equal(installer.DEPENDENCY_VERSIONS.omnigent, pins.omnigent.version, 'the image CLI is the version the plugin installs');
  const current = await plugin.runtime.status(); assert.equal(current.loginConfirmed, false); assert.notEqual(current.phase, 'ready');
  assert.equal(fs.existsSync(path.join(process.env.OMNIGENT_CONFIG_HOME, 'auth.json')), false);
  console.log('SMOKE: pi-omnigent refuses the Pi Web 0.10 setup and still reaches the plugin CLI');
  const refused = spawnSync('/usr/local/bin/pi-omnigent', ['install-ui'], { env: process.env, encoding: 'utf8', timeout: 15000 });
  assert.equal(refused.status, 2, refused.stderr); assert.match(refused.stderr, /Pi Web 0\.10/);
  assert.equal(fs.existsSync(path.join(process.env.HOME, '.local/share/pi-omnigent-web')), false);
  const cliStatus = spawnSync('/usr/local/bin/pi-omnigent', ['status'], { env: process.env, encoding: 'utf8', timeout: 60000 });
  assert.equal(cliStatus.status, 0, cliStatus.stderr); assert.equal(JSON.parse(cliStatus.stdout).loginConfirmed, false);
  // The actual entry point of the s6 pi-web service (pi-web/run: exec node .../pi-paseo-ha/launch.mjs) must start the
  // Omnigent launcher and with it Pi Web, and leave the session list untouched. PI_PASEO_AUTO_SETUP=false: Paseo does
  // not register itself, so no daemon, runtime install or relay connection starts in this offline gate.
  console.log('SMOKE: starting real Pi Web through the add-on launchers without a setup conversation');
  child = spawn(process.execPath, ['/usr/local/lib/pi-paseo-ha/launch.mjs'], {
    detached: true, stdio: ['ignore', 'pipe', 'pipe'], cwd: process.env.HOME,
    env: { ...process.env, PI_WEB_HOSTNAME: '127.0.0.1', PI_WEB_NO_OPEN: '1', PORT: '30141', PI_PASEO_AUTO_SETUP: 'false' },
  });
  // What the add-on log would show: keep every line (bounded), the worker's apart, and drain the rest so Pi Web never blocks.
  const workerLog = [], launcherLog = [];
  for (const stream of [child.stdout, child.stderr]) {
    let pending = '';
    stream.setEncoding('utf8').on('data', chunk => {
      const lines = (pending + chunk).split('\n'); pending = lines.pop().slice(-4096);
      launcherLog.push(...lines); if (launcherLog.length > 2000) launcherLog.splice(0, launcherLog.length - 2000);
      workerLog.push(...lines.filter(line => line.includes('Omnigent host worker')));
    });
  }
  const logTail = () => launcherLog.slice(-25).join('\n');
  let webReady = false;
  for (let attempt = 0; attempt < 90; attempt++) {
    try {
      const response = await fetch('http://127.0.0.1:30141/api/home', { signal: AbortSignal.timeout(2000) });
      if (response.ok) { webReady = true; break; }
    } catch {}
    if (child.exitCode !== null) break;
    await new Promise(resolve => setTimeout(resolve, 1000));
  }
  assert.equal(webReady, true, `real Pi Web starts\n${logTail()}`);
  // The Paseo launcher is the process that was started: its settings page must answer on its private socket
  // (a link-time failure such as a renamed export kills it before Pi Web ever starts).
  // Outside the data directory (rootfs/usr/local/lib/pi-launch/settings-socket.mjs); the image uses /run/pi-agent-settings.
  const paseoSocket = path.join(process.env.PI_HA_SETTINGS_SOCKET_DIR, 'paseo-ha.sock');
  assert.equal(fs.existsSync(path.join(temporary, 'paseo-ha.sock')), false, 'no settings socket in the data directory');
  const paseoGet = (route, headers = {}) => new Promise((resolve, reject) => {
    const request = http.request({ socketPath: paseoSocket, path: route, headers, timeout: 5000 }, response => {
      const chunks = [];
      response.on('data', chunk => chunks.push(chunk));
      response.on('end', () => resolve({ status: response.statusCode, headers: response.headers, body: Buffer.concat(chunks).toString() }));
    });
    request.on('error', reject).on('timeout', () => request.destroy(new Error('timeout'))).end();
  });
  const paseoPage = await paseoGet('/paseo/setup', { 'X-Ingress-Path': '/api/hassio_ingress/imagesmoke0123456789' });
  assert.equal(paseoPage.status, 200, `the Paseo settings page answers\n${logTail()}`);
  assert.match(paseoPage.headers['content-type'], /^text\/html/);
  assert.match(paseoPage.body, /<a id="open" hidden href="https:\/\/app\.paseo\.sh\/" target="_blank" rel="noopener noreferrer">/);
  assert.match(paseoPage.body, /<button id="start" type="button" disabled>/, 'the start control waits for the script and initial status');
  assert.ok(paseoPage.body.includes('src="/api/hassio_ingress/imagesmoke0123456789/paseo/app.js"'));
  const paseoToken = paseoPage.body.match(/name="paseo-token" content="([a-f0-9]{64})"/)?.[1];
  assert.ok(paseoToken, 'the page carries its in-memory token');
  const paseoStatus = await paseoGet('/api/paseo', { 'X-Paseo-Token': paseoToken });
  assert.equal(paseoStatus.status, 200); assert.deepEqual(JSON.parse(paseoStatus.body), { installed: false, enabled: false, phase: 'unavailable', providers: [] }, 'Paseo is not registered here');
  assert.equal((await paseoGet('/paseo-web/')).status, 404, 'the retired client is not served');
  // The Omnigent launcher also serves the AI accounts page (saved Claude Code / Codex logins) on a socket of its own.
  // Nothing is signed in on this image, both CLIs are found, and reading the page saves nothing.
  const aiSocket = path.join(process.env.PI_HA_SETTINGS_SOCKET_DIR, 'ai-accounts-ha.sock');
  const aiGet = (route, headers = {}) => new Promise((resolve, reject) => {
    const request = http.request({ socketPath: aiSocket, path: route, headers, timeout: 5000 }, response => {
      const chunks = [];
      response.on('data', chunk => chunks.push(chunk));
      response.on('end', () => resolve({ status: response.statusCode, headers: response.headers, body: Buffer.concat(chunks).toString() }));
    });
    request.on('error', reject).on('timeout', () => request.destroy(new Error('timeout'))).end();
  });
  const aiPage = await aiGet('/ai-accounts', { 'X-Ingress-Path': '/api/hassio_ingress/imagesmoke0123456789' });
  assert.equal(aiPage.status, 200, `the AI accounts page answers\n${logTail()}`);
  assert.ok(aiPage.body.includes('src="/api/hassio_ingress/imagesmoke0123456789/ai-accounts/app.js"'));
  const aiToken = aiPage.body.match(/name="ai-accounts-token" content="([a-f0-9]{64})"/)?.[1];
  assert.ok(aiToken, 'the AI accounts page carries its in-memory token');
  const aiStatus = await aiGet('/api/ai-accounts', { 'X-AI-Accounts-Token': aiToken });
  assert.equal(aiStatus.status, 200, aiStatus.body);
  const aiView = JSON.parse(aiStatus.body);
  assert.deepEqual(aiView.providers.map(item => [item.key, item.available, item.active, item.accounts.length, item.error ?? null]),
    [['claude', true, null, 0, null], ['codex', true, null, 0, null]], 'both image CLIs are found and nothing is signed in');
  assert.equal(aiView.login, null);
  assert.equal(fs.existsSync(path.join(temporary, 'ai-accounts')), false, 'reading the page saves nothing');
  assert.equal(fs.existsSync(path.join(temporary, 'pi-paseo')), false, 'no Paseo state, so no daemon was started');
  assert.equal(fs.existsSync(path.join(process.env.PI_OMNIGENT_STATE_DIR, 'onboarding.json')), false);
  assert.equal(fs.existsSync(path.join(temporary, 'sessions')), false);
  const { verifySessionsHttpJson } = await import(new URL('./sessions-http-json-acceptance.mjs', import.meta.url));
  const sessionsJson = await verifySessionsHttpJson({ baseUrl: 'http://127.0.0.1:30141', agentDir: temporary,
    piWebRoot: '/usr/local/lib/node_modules/@agegr/pi-web' });
  assert.equal(sessionsJson.returnedSyntheticSessions, 24);
  console.log(`SMOKE: live sessions HTTP JSON gzip response parsed (${sessionsJson.sessions} synthetic sessions, ${sessionsJson.decodedBytes} decoded bytes)`);
  console.log('SMOKE: web ready; waiting for offline activation receipt');
  const bootPath = path.join(temporary, 'omnigent-plugin/boot.json');
  for (let attempt = 0; attempt < 45 && !fs.existsSync(bootPath); attempt++) await new Promise(resolve => setTimeout(resolve, 1000));
  assert.equal(fs.existsSync(bootPath), true, 'background activation completes offline');
  const boot = JSON.parse(fs.readFileSync(bootPath, 'utf8'));
  assert.equal(boot.initialization.phase, 'needs-login');
  assert.equal(boot.startup.status, 'settings-required');
  for (let attempt = 0; attempt < 20 && !workerLog.length; attempt++) await new Promise(resolve => setTimeout(resolve, 500));
  assert.match(workerLog.join('\n'), /Omnigent host worker finished \(exit 0\): startup=settings-required initialization=needs-login/, 'the boot result reaches the add-on log');
  console.log(`SMOKE: add-on log: ${workerLog.join(' | ')}`);
  assert.equal(fs.existsSync(installAttempts), false, 'no package manager or engine download during fresh activation');
  // Neither launcher may have failed to link or start: these lines would also be in the add-on log.
  assert.doesNotMatch(launcherLog.join('\n'), /SyntaxError|ERR_MODULE_NOT_FOUND|does not provide an export|Paseo initialization needs attention|Paseo settings socket unavailable|Omnigent settings socket unavailable|AI accounts settings (?:socket )?unavailable|Pi Web failed to start/, 'the launchers logged no failure');
  fs.writeFileSync(path.join(temporary, 'settings.json'), JSON.stringify({ packages: [{ source: BUNDLE, extensions: [] }] }));
  assert.equal((await plugin.lifecycle()).active, false);
  fs.writeFileSync(path.join(temporary, 'settings.json'), JSON.stringify({ packages: [] }));
  assert.equal(seed().seeded, false); assert.equal(await loadPlugin(), null);
  console.log('Omnigent image smoke passed: the Paseo launcher starts the Omnigent launcher and Pi Web 0.25, its settings page answers, no setup conversation, no runtime install/login, worker result in the add-on log, pi-omnigent refuses install-ui, opt-out retained.');
} finally {
  if (child?.pid) {
    try { process.kill(-child.pid, 'SIGTERM'); } catch {}
    await new Promise(resolve => setTimeout(resolve, 500));
    try { process.kill(-child.pid, 'SIGKILL'); } catch {}
  }
  // A process outside the group could still hold the log pipe; never wait on it.
  child?.stdout?.destroy(); child?.stderr?.destroy();
  fs.rmSync(temporary, { recursive: true, force: true });
}
