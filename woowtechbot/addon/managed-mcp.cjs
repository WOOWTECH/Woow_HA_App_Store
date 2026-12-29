'use strict';

const fs = require('node:fs');
const http = require('node:http');

const MANAGED_TARGETS = Object.freeze(new Map([
  ['ha_apporo_odoo_ro', 'http://127.0.0.1:8093/mcp'],
  ['ha_woow_prod_odoo_ro', 'http://127.0.0.1:8094/mcp'],
]));

function parseManagedMcp(raw) {
  let definitions;
  try { definitions = JSON.parse(raw || '[]'); } catch { throw new Error('invalid managed MCP configuration'); }
  if (!Array.isArray(definitions) || definitions.length !== MANAGED_TARGETS.size) {
    throw new Error('invalid managed MCP configuration');
  }
  const seen = new Set();
  for (const definition of definitions) {
    if (!definition || typeof definition !== 'object' || Array.isArray(definition) ||
        MANAGED_TARGETS.get(definition.name) !== definition.url || typeof definition.enabled !== 'boolean' ||
        seen.has(definition.name) || Object.keys(definition).some(key => !['name', 'url', 'enabled'].includes(key))) {
      throw new Error('invalid managed MCP configuration');
    }
    seen.add(definition.name);
  }
  return definitions;
}

function request(target, method, path, body, timeoutMs = 5000) {
  return new Promise((resolve, reject) => {
    const data = body === undefined ? null : Buffer.from(JSON.stringify(body));
    const req = http.request({ ...target, method, path, headers: data ? {
      'content-type': 'application/json', 'content-length': String(data.length),
    } : {} }, res => {
      const chunks = [];
      let size = 0;
      res.on('data', chunk => {
        size += chunk.length;
        if (size > 1024 * 1024) req.destroy(new Error('managed MCP response too large'));
        else chunks.push(chunk);
      });
      res.on('end', () => {
        let parsed = {};
        try { parsed = chunks.length ? JSON.parse(Buffer.concat(chunks).toString('utf8')) : {}; }
        catch { reject(new Error('managed MCP returned invalid JSON')); return; }
        resolve({ status: res.statusCode || 0, body: parsed });
      });
    });
    req.on('error', reject);
    req.setTimeout(timeoutMs, () => req.destroy(new Error('managed MCP request timed out')));
    req.end(data || undefined);
  });
}

const expectedBody = definition => ({ type: 'http', url: definition.url, headers: {}, enabled: true,
  resultBudget: 16000, apps: true });

// Entries this add-on created but has not enabled yet. OpenMausBot creates every
// new MCP server disabled, so adding is POST then PATCH. If the PATCH times out
// or is refused, the next start would otherwise see a disabled entry and keep it
// that way as an owner decision. The name is recorded before the POST and
// cleared once the entry is seen enabled (or removed), so a later start can tell
// "created by the add-on, never enabled" apart from "turned off by the owner".
// With no file (unit tests) the record only lives for one sync.
function pendingStore(file) {
  let names = new Set();
  if (file) {
    try {
      const value = JSON.parse(fs.readFileSync(file, 'utf8'));
      if (Array.isArray(value?.pending)) names = new Set(value.pending.filter(name => MANAGED_TARGETS.has(name)));
    } catch { /* missing or unreadable: nothing pending */ }
  }
  const save = () => {
    if (!file) return;
    // Best effort: a marker that cannot be written must not stop the add-on;
    // the only cost is the old behaviour (a half-added entry stays disabled).
    try {
      const temporary = `${file}.tmp`;
      fs.writeFileSync(temporary, `${JSON.stringify({ pending: [...names].sort() })}\n`, { mode: 0o600 });
      fs.renameSync(temporary, file);
    } catch { /* see above */ }
  };
  return {
    has: name => names.has(name),
    add(name) { if (!names.has(name)) { names.add(name); save(); } },
    delete(name) { if (names.delete(name)) save(); },
  };
}

async function syncManagedMcp(target, definitions, options = {}) {
  const timeoutMs = options.requestTimeoutMs ?? 5000;
  const call = (method, path, body) => request(target, method, path, body, timeoutMs);
  const pending = pendingStore(options.pendingPath);
  // Errors of this first, read-only step are tagged so a server that is still
  // starting can be told apart from a refused change (see isNotReady).
  let listed;
  try { listed = await call('GET', '/api/mcp/servers'); }
  catch (error) { error.managedMcpStage = 'list'; throw error; }
  if (listed.status !== 200 || !Array.isArray(listed.body.servers)) {
    const error = new Error(`cannot list MCP servers (${listed.status})`);
    error.managedMcpStage = 'list';
    throw error;
  }
  const byName = new Map(listed.body.servers.map(server => [server.name, server]));
  const changed = [];
  for (const definition of definitions) {
    const current = byName.get(definition.name);
    const entryPath = `/api/mcp/servers/${encodeURIComponent(definition.name)}`;
    if (!definition.enabled) {
      if (!current) { pending.delete(definition.name); continue; }
      if (current.url !== definition.url) throw new Error(`MCP server ${definition.name} is not managed by this add-on`);
      const removed = await call('DELETE', entryPath);
      if (removed.status !== 200) throw new Error(`cannot remove MCP server ${definition.name} (${removed.status})`);
      pending.delete(definition.name);
      changed.push(`removed ${definition.name}`);
      continue;
    }
    if (!current) {
      pending.add(definition.name);
      const added = await call('POST', '/api/mcp/servers', { name: definition.name, ...expectedBody(definition) });
      if (added.status !== 201) throw new Error(`cannot add MCP server ${definition.name} (${added.status})`);
      // OpenMausBot intentionally creates every new MCP server disabled, even
      // when the POST body says enabled. Enabling is a separate public API step.
      const enabled = await call('PATCH', entryPath, { enabled: true });
      if (enabled.status !== 200) throw new Error(`cannot enable MCP server ${definition.name} (${enabled.status})`);
      pending.delete(definition.name);
      changed.push(`added ${definition.name}`);
      continue;
    }
    if (current.url !== definition.url) throw new Error(`MCP server ${definition.name} conflicts with an existing server`);
    if (current.enabled === false) {
      // An existing disabled entry is an owner decision; startup must not
      // re-enable it. The exception is an entry this add-on created and never
      // managed to enable (see pendingStore): that one is finished now.
      if (!pending.has(definition.name)) continue;
      const enabled = await call('PATCH', entryPath, { enabled: true });
      if (enabled.status !== 200) throw new Error(`cannot enable MCP server ${definition.name} (${enabled.status})`);
      pending.delete(definition.name);
      changed.push(`enabled ${definition.name}`);
      continue;
    }
    pending.delete(definition.name);
    if (current.enabled === true && current.resultBudget === 16000 && current.apps !== false &&
        (!Array.isArray(current.headerKeys) || current.headerKeys.length === 0)) continue;
    const updated = await call('PUT', entryPath, expectedBody(definition));
    if (updated.status !== 200) throw new Error(`cannot update MCP server ${definition.name} (${updated.status})`);
    changed.push(`updated ${definition.name}`);
  }
  return changed;
}

// The server is not ready yet (or not reachable): nothing was changed, so the
// same sync can simply run again later. A connection that never reached the
// server (ECONNREFUSED, ENOENT) is safe at any step; a slow or dropped answer
// is only treated this way while listing, which changes nothing. Every other
// error (a name conflict, a refused add/enable/update/remove, an answer that is
// not the MCP list) is a real problem and keeps its original meaning: the
// add-on stops with exit 1.
function isNotReady(error) {
  const message = String(error?.message);
  if (/ENOENT|ECONNREFUSED/i.test(message)) return true;
  if (error?.managedMcpStage !== 'list') return false;
  return /did not become ready|socket hang up|ECONNRESET|EPIPE|ETIMEDOUT|request timed out|cannot list MCP servers \((?:0|404|500|502|503|504)\)/i.test(message);
}

const sleepUnref = ms => new Promise(resolve => { const timer = setTimeout(resolve, ms); timer.unref?.(); });

async function syncManagedMcpWhenReady(target, definitions, options = {}) {
  const timeoutMs = options.timeoutMs ?? 30000;
  const intervalMs = options.intervalMs ?? 100;
  const sync = options.sync ?? syncManagedMcp;
  const sleep = options.sleep ?? (ms => new Promise(resolve => setTimeout(resolve, ms)));
  const now = options.now ?? Date.now;
  const end = now() + timeoutMs;
  let last;
  while (now() < end) {
    try { return await sync(target, definitions); }
    catch (error) {
      last = error;
      if (!isNotReady(error)) throw error;
      await sleep(intervalMs);
    }
  }
  throw last || Object.assign(new Error('managed MCP server did not become ready'), { managedMcpStage: 'list' });
}

// Background retries after the first window: 5 s, 10 s, 20 s, 40 s, 80 s, then
// every 160 s, eight in all (about 15 minutes) before giving up until the next
// start. The add-on keeps running the whole time.
const RETRY_DELAYS_MS = Object.freeze([5000, 10000, 20000, 40000, 80000, 160000, 160000, 160000]);

const reasonOf = error => String(error?.message || error).slice(0, 200);

// startManagedMcpSync(target, definitions, options): apply the protected Odoo
// connections without letting a slow start stop the add-on.
//  - No connection turned on: nothing to wait for. Startup goes on at once and
//    only the clean-up of an entry left from an earlier setting runs later in
//    the background.
//  - Connections turned on: try for options.firstWindowMs (60 s in the
//    launcher). If the server is still not ready, log a warning, keep the MCP
//    connections the server already has, and retry in the background with the
//    delays above.
//  - Connections turned on and a real problem (isNotReady false): `done`
//    rejects, as before: the launcher reports it and exits 1. An invalid
//    WOOWTECHBOT_MANAGED_MCP_JSON never gets here: parseManagedMcp already
//    stops the start.
//  - No connection turned on and the clean-up fails for any other reason (the
//    DELETE timed out or was refused): only a warning. The entry is kept and
//    the next start tries again; nothing the owner turned on depends on it.
// options.pendingPath: file for the "created, not enabled yet" record (see
// pendingStore); options.requestTimeoutMs: per-request limit (5 s).
// Returns { done, cancel }: `done` resolves to { status, changes, retries }
// with status applied, applied-after-retry, cleanup-deferred, gave-up or
// cancelled.
function startManagedMcpSync(target, definitions, options = {}) {
  const log = options.log ?? (message => console.log(message));
  const warn = options.warn ?? (message => console.warn(message));
  const firstWindowMs = options.firstWindowMs ?? 60000;
  const intervalMs = options.intervalMs ?? 100;
  const retryDelaysMs = options.retryDelaysMs ?? RETRY_DELAYS_MS;
  const sync = options.sync ?? ((syncTarget, syncDefinitions) => syncManagedMcp(syncTarget, syncDefinitions,
    { pendingPath: options.pendingPath, requestTimeoutMs: options.requestTimeoutMs }));
  const sleep = options.sleep ?? sleepUnref;
  const anyEnabled = definitions.some(definition => definition.enabled);
  let cancelled = false;

  async function run() {
    if (anyEnabled) {
      try {
        const changes = await syncManagedMcpWhenReady(target, definitions, { timeoutMs: firstWindowMs, intervalMs, sync,
          sleep: options.sleep, now: options.now });
        return { status: 'applied', changes, retries: 0 };
      } catch (error) {
        if (!isNotReady(error)) throw error;
        warn(`managed MCP: the server was not ready within ${Math.round(firstWindowMs / 1000)} s (${reasonOf(error)}); ` +
          'the add-on keeps running with the MCP connections it already has and retries in the background');
      }
    } else {
      log('managed MCP: no protected Odoo connection is turned on; startup does not wait for the MCP sync');
    }
    for (let attempt = 1; attempt <= retryDelaysMs.length; attempt += 1) {
      await sleep(retryDelaysMs[attempt - 1]);
      if (cancelled) return { status: 'cancelled', changes: [], retries: attempt - 1 };
      try {
        const changes = await sync(target, definitions);
        if (anyEnabled) log(`managed MCP: applied the protected Odoo connections on background retry ${attempt}`);
        return { status: 'applied-after-retry', changes, retries: attempt };
      } catch (error) {
        if (!isNotReady(error)) {
          if (anyEnabled) throw error;
          warn(`managed MCP: could not remove a protected Odoo connection left from an earlier setting (${reasonOf(error)}); ` +
            'the add-on keeps running, keeps that entry and removes it on a later start');
          return { status: 'cleanup-deferred', changes: [], retries: attempt };
        }
        if (cancelled) return { status: 'cancelled', changes: [], retries: attempt };
        if (anyEnabled && attempt < retryDelaysMs.length) {
          warn(`managed MCP: background retry ${attempt}/${retryDelaysMs.length} failed (${reasonOf(error)}); ` +
            `next in ${Math.round(retryDelaysMs[attempt] / 1000)} s`);
        }
      }
    }
    if (anyEnabled) {
      warn(`managed MCP: gave up after ${retryDelaysMs.length} background retries; the add-on keeps running with the ` +
        'MCP connections it already has; restart the add-on to try again');
    } else {
      warn(`managed MCP: the server did not answer the clean-up of earlier protected Odoo connections after ` +
        `${retryDelaysMs.length} background retries; nothing is turned on, so the add-on runs normally and the next start tries again`);
    }
    return { status: 'gave-up', changes: [], retries: retryDelaysMs.length };
  }

  return { done: run(), cancel() { cancelled = true; } };
}

module.exports = { MANAGED_TARGETS, RETRY_DELAYS_MS, parseManagedMcp, request, syncManagedMcp, syncManagedMcpWhenReady,
  isNotReady, startManagedMcpSync };
