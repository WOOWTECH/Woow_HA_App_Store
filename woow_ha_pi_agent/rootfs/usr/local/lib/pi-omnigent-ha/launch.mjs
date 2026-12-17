import { spawn } from 'node:child_process';
import { seed, loadPlugin, BUNDLE } from './lifecycle.mjs';
import { createServer } from './server.mjs';
import { startBootWorker } from './worker.mjs';
import { superviseChild } from '../pi-launch/child-shutdown.mjs';
import { listenSettingsSocket } from '../pi-launch/settings-socket.mjs';

// Codes only: an error message can carry paths or server responses.
const logCode = error => [error?.code, error?.name].find(value => typeof value === 'string' && /^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(value)) || 'unknown';
let plugin, worker, child, stopWatching, shuttingDown = false, activeRoot = null;
// SIGTERM the worker's process group; on shutdown, wait for it (bounded) and
// SIGKILL the group if it is still there, so no worker outlives the add-on stop.
function stopWorker({ waitMs = 0 } = {}) {
  if (!worker) return Promise.resolve();
  const current = worker; worker = null;
  try { process.kill(-current.pid, 'SIGTERM'); } catch { return Promise.resolve(); }
  if (!waitMs || current.exitCode !== null || current.signalCode !== null) return Promise.resolve();
  return new Promise(resolve => {
    const timer = setTimeout(() => { try { process.kill(-current.pid, 'SIGKILL'); } catch {} resolve(); }, waitMs);
    current.once('exit', () => { clearTimeout(timer); resolve(); });
  });
}
async function activate() {
  const next = await loadPlugin();
  const lifecycle = next ? await next.lifecycle() : { active: false, registered: false, reason: 'package-removed-or-unregistered' };
  await (next || plugin)?.runtime.observeLifecycle?.(lifecycle);
  plugin = next || plugin;
  if (!lifecycle.active || !next.runtime.enabled()) { activeRoot = null; stopWorker(); return; }
  if (activeRoot === next.root) return;
  stopWorker();
  activeRoot = next.root;
  // Its boot result (resume outcome) and stderr reach the add-on log, redacted.
  worker = startBootWorker(next.root, { env: process.env });
  const current = worker;
  current.once('error', () => { if (worker === current) worker = null; });
  current.once('exit', () => { if (worker === current) worker = null; });
}
try {
  seed();
  const web = await import(`${BUNDLE}/src/web.mjs`);
  await activate();
  stopWatching = web.watchPackageLifecycle(async () => { if (!shuttingDown) await activate(); });
} catch (error) { console.error(`Omnigent setup needs attention (${logCode(error)}); Pi Web remains available.`); }

// A private Unix socket adds no host-network listener. Existing nginx peer
// restrictions remain the browser authentication boundary.
const server = createServer();
server.on('error', error => console.error(`Omnigent settings socket unavailable (${logCode(error)}).`));
// Outside the data directory, so its mode never decides whether nginx reaches the page (settings-socket.mjs).
try { listenSettingsSocket(server, 'omnigent-ha.sock'); }
catch (error) { console.error(`Omnigent settings socket unavailable (${logCode(error)}); Pi Web remains available.`); }
// The AI accounts page (saved Claude Code / Codex logins) is loaded on its own: no failure
// there, at load or at listen time, may keep Pi Web or the Omnigent page from starting.
let accounts;
try {
  const { createAccountsServer } = await import('../pi-ai-accounts-ha/server.mjs');
  accounts = createAccountsServer();
  accounts.server.on('error', error => console.error(`AI accounts settings socket unavailable (${logCode(error)}).`));
  listenSettingsSocket(accounts.server, 'ai-accounts-ha.sock');
} catch (error) { console.error(`AI accounts settings unavailable (${logCode(error)}); Pi Web remains available.`); }
// Use the pinned image runtime; never install/rebuild the plugin's Pi Web 0.10 overlay.
child = spawn('/usr/local/bin/pi-web', process.argv.slice(2), { stdio: 'inherit', env: process.env });
child.once('error', () => console.error('Pi Web failed to start.'));
// Stop budget (issue 212): inside the Paseo launcher's 5 s, so Pi Web gets
// 3.5 s to stop Next.js before it is killed, and this process always exits.
superviseChild(child, {
  name: 'Pi Web',
  killAfterMs: 3500, cleanupTimeoutMs: 2000, deadlineMs: 4000,
  cleanup: async () => {
    shuttingDown = true;
    server.close();
    server.closeAllConnections();
    accounts?.close();
    await Promise.all([stopWorker({ waitMs: 1500 }), stopWatching?.()]);
  },
});
