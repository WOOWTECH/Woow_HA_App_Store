'use strict';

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

function request(target, method, path, body) {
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
    req.setTimeout(5000, () => req.destroy(new Error('managed MCP request timed out')));
    req.end(data || undefined);
  });
}

const expectedBody = definition => ({ type: 'http', url: definition.url, headers: {}, enabled: true,
  resultBudget: 16000, apps: true });

async function syncManagedMcp(target, definitions) {
  const listed = await request(target, 'GET', '/api/mcp/servers');
  if (listed.status !== 200 || !Array.isArray(listed.body.servers)) throw new Error(`cannot list MCP servers (${listed.status})`);
  const byName = new Map(listed.body.servers.map(server => [server.name, server]));
  const changed = [];
  for (const definition of definitions) {
    const current = byName.get(definition.name);
    if (!definition.enabled) {
      if (!current) continue;
      if (current.url !== definition.url) throw new Error(`MCP server ${definition.name} is not managed by this add-on`);
      const removed = await request(target, 'DELETE', `/api/mcp/servers/${encodeURIComponent(definition.name)}`);
      if (removed.status !== 200) throw new Error(`cannot remove MCP server ${definition.name} (${removed.status})`);
      changed.push(`removed ${definition.name}`);
      continue;
    }
    if (!current) {
      const added = await request(target, 'POST', '/api/mcp/servers', { name: definition.name, ...expectedBody(definition) });
      if (added.status !== 201) throw new Error(`cannot add MCP server ${definition.name} (${added.status})`);
      // OpenMausBot intentionally creates every new MCP server disabled, even
      // when the POST body says enabled. Enabling is a separate public API step.
      const enabled = await request(target, 'PATCH', `/api/mcp/servers/${encodeURIComponent(definition.name)}`, { enabled: true });
      if (enabled.status !== 200) throw new Error(`cannot enable MCP server ${definition.name} (${enabled.status})`);
      changed.push(`added ${definition.name}`);
      continue;
    }
    if (current.url !== definition.url) throw new Error(`MCP server ${definition.name} conflicts with an existing server`);
    // An existing disabled entry is an owner decision; startup must not re-enable it.
    if (current.enabled === false) continue;
    if (current.enabled === true && current.resultBudget === 16000 && current.apps !== false &&
        (!Array.isArray(current.headerKeys) || current.headerKeys.length === 0)) continue;
    const updated = await request(target, 'PUT', `/api/mcp/servers/${encodeURIComponent(definition.name)}`, expectedBody(definition));
    if (updated.status !== 200) throw new Error(`cannot update MCP server ${definition.name} (${updated.status})`);
    changed.push(`updated ${definition.name}`);
  }
  return changed;
}

async function syncManagedMcpWhenReady(target, definitions, options = {}) {
  const timeoutMs = options.timeoutMs ?? 30000;
  const intervalMs = options.intervalMs ?? 100;
  const end = Date.now() + timeoutMs;
  let last;
  while (Date.now() < end) {
    try { return await syncManagedMcp(target, definitions); }
    catch (error) {
      last = error;
      if (!/ENOENT|ECONNREFUSED|socket hang up|cannot list MCP servers \((?:0|404|502|503)\)/i.test(String(error?.message))) throw error;
      await new Promise(resolve => setTimeout(resolve, intervalMs));
    }
  }
  throw last || new Error('managed MCP server did not become ready');
}

module.exports = { MANAGED_TARGETS, parseManagedMcp, request, syncManagedMcp, syncManagedMcpWhenReady };
