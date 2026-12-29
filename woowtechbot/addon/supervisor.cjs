'use strict';
const fs = require('node:fs');
const http = require('node:http');
const { spawn, execFileSync } = require('node:child_process');
const { hostingSettings } = require('./hosting-settings.cjs');
const { odooMcpSettings } = require('./odoo-mcp-settings.cjs');
const { withoutSupervisorAccess } = require('./child-env.cjs');
const { serverOptionsEnv } = require('./server-name.cjs');
const { llmGatewaySettings } = require('./llm-gw-settings.cjs');
const { ENV: OPTION_NOTICES, encodeNotices, logLine, mergeNotices } = require('./option-notices.cjs');

// Every option is optional (0.1.9). A feature that is on but not filled in, or filled in wrongly,
// stays off with one log line and a notice on the HA pairing page; the add-on still starts.
const options = JSON.parse(fs.readFileSync('/data/options.json', 'utf8'));
const llmGateway = llmGatewaySettings(options);
const enabled = llmGateway.enabled;
const hostingConfig = hostingSettings(options);
const odooMcp = odooMcpSettings(options);
const notices = mergeNotices(hostingConfig.notices, llmGateway.notices, odooMcp.notices);
for (const item of notices) console.warn(logLine(item));
// server_name, turns_max_running and timezone for the server, through launcher.cjs (server-name.cjs).
const serverOptions = serverOptionsEnv(process.env, options);
for (const warning of serverOptions.warnings) console.warn(`settings: ${warning}`);
const user = fs.readFileSync('/etc/passwd', 'utf8').split('\n').find(line => line.startsWith('maus:'));
if (!user) throw new Error('upstream maus user not found');
const [, , uid, gid] = user.split(':');
const mcpUser = fs.readFileSync('/etc/passwd', 'utf8').split('\n').find(line => line.startsWith('woow-mcp:'));
if (!mcpUser) throw new Error('isolated MCP user not found');
const [, , mcpUid, mcpGid] = mcpUser.split(':');
fs.chownSync('/data', Number(uid), Number(gid));
const hostingData = '/data/.woowtechbot-hosting';
if (fs.existsSync(hostingData)) {
  const state = fs.lstatSync(hostingData);
  if (state.isSymbolicLink() || !state.isDirectory()) throw new Error('invalid woowtechbot hosting data directory');
  // Supervisor starts the relay before launcher.cjs. A Supervisor cold restore
  // can leave every file root-owned, so make this bounded hosting tree usable
  // before the relay drops to the upstream maus account.
  execFileSync('/usr/bin/chown', ['-Rh', `${uid}:${gid}`, '--', hostingData]);
}
let hosting, gateway, app, stopping = false, timer;
const mcpGateways = [];
const children = () => [app, gateway, ...mcpGateways, hosting].filter(Boolean);
function stop(code) {
  if (stopping) return;
  stopping = true;
  clearTimeout(timer);
  for (const child of children()) child.kill('SIGTERM');
  const deadline = setTimeout(() => { for (const child of children()) child.kill('SIGKILL'); process.exit(code); }, 27000);
  deadline.unref();
  const check = () => { if (children().every(child => child.exitCode !== null || child.signalCode)) process.exit(code); };
  for (const child of children()) child.once('exit', check);
  check();
}
process.on('SIGTERM', () => stop(0));
process.on('SIGINT', () => stop(0));
function startApp() {
  if (stopping) return;
  app = spawn('node', ['/opt/omb-addon/launcher.cjs'], { stdio: 'inherit', env: { ...withoutSupervisorAccess(process.env),
    ...serverOptions.env, ...(hostingConfig.appEnv || {}), WOOWTECHBOT_MANAGED_MCP_JSON: JSON.stringify(odooMcp.managed),
    [OPTION_NOTICES]: encodeNotices(notices) } });
  app.on('error', () => stop(1));
  app.on('exit', code => stop(code || 1));
}
function startMcpGateways(index = 0) {
  if (stopping) return;
  if (index >= odooMcp.gateways.length) { startApp(); return; }
  const definition = odooMcp.gateways[index];
  // The gateway intentionally receives a minimal environment without PATH so
  // it cannot inherit unrelated add-on credentials. Use the already-running
  // Node executable by absolute path instead of relying on command lookup.
  const child = spawn(process.execPath, ['/opt/omb-addon/odoo-mcp-readonly.mjs'], {
    stdio: 'inherit', uid: Number(mcpUid), gid: Number(mcpGid), env: {
      NODE_ENV: 'production', UPSTREAM_MCP_URL: definition.upstream, PORT: String(definition.port),
      EXPECTED_HOST: definition.host, SERVER_LABEL: definition.label,
    },
  });
  mcpGateways.push(child);
  child.on('error', () => stop(1));
  child.on('exit', () => stop(1));
  waitUntilReady(`http://127.0.0.1:${definition.port}/healthz`, () => startMcpGateways(index + 1));
}
function waitUntilReady(request, next) {
  const end = Date.now() + 10000;
  let completed = false;
  function retry() {
    if (completed || stopping) return;
    if (Date.now() >= end) { completed = true; stop(1); }
    else { clearTimeout(timer); timer = setTimeout(ready, 100); }
  }
  function ready() {
    if (completed || stopping) return;
    let settled = false;
    const again = () => { if (!settled) { settled = true; retry(); } };
    const req = http.get(request, res => {
      res.resume();
      if (res.statusCode !== 200) { again(); return; }
      if (settled || completed) return;
      settled = true; completed = true; clearTimeout(timer); next();
    });
    req.on('error', again);
    req.setTimeout(500, () => { if (!settled) req.destroy(); again(); });
  }
  ready();
}
function startGateway() {
  if (!enabled) { startMcpGateways(); return; }
  gateway = spawn('node', ['/opt/omb-addon/llm-gw.mjs'], { stdio: 'inherit', uid: Number(uid), gid: Number(gid), env: { ...withoutSupervisorAccess(process.env), UPSTREAM_BASE: llmGateway.upstream, DEFAULT_MAX_TOKENS: String(llmGateway.maxTokens), PORT: '8092' } });
  gateway.on('error', () => stop(1));
  gateway.on('exit', () => stop(1));
  waitUntilReady('http://127.0.0.1:8092/healthz', startMcpGateways);
}
if (!hostingConfig.enabled) startGateway();
else {
  hosting = spawn('node', ['/opt/omb-addon/hosting-relay.mjs'], { stdio: 'inherit', uid: Number(uid), gid: Number(gid),
    env: { ...withoutSupervisorAccess(process.env), ...hostingConfig.relayEnv } });
  hosting.on('error', () => stop(1));
  hosting.on('exit', () => stop(1));
  waitUntilReady({ host: '127.0.0.1', port: 8788, path: hostingConfig.healthPath,
    headers: { authorization: `Bearer ${hostingConfig.token}` } }, startGateway);
}
