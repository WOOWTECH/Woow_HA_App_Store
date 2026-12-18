'use strict';

const DEFINITIONS = Object.freeze([
  Object.freeze({ option: 'apporo_odoo_mcp_url', name: 'ha_apporo_odoo_ro', port: 8093,
    host: 'apun-mcp-odoo.woowtech.io', label: 'Apporo Odoo' }),
  Object.freeze({ option: 'woow_prod_odoo_mcp_url', name: 'ha_woow_prod_odoo_ro', port: 8094,
    host: 'woowtech-mcp-odoo.woowtech.io', label: 'woow_prod Odoo' }),
]);

function parseEndpoint(raw, definition) {
  if (raw == null || raw === '') return null;
  if (typeof raw !== 'string') throw new Error(`${definition.label} MCP: URL must be text`);
  let url;
  try { url = new URL(raw.trim()); } catch { throw new Error(`${definition.label} MCP: invalid URL`); }
  if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash ||
      url.hostname !== definition.host || !/^\/private_[A-Za-z0-9_-]+\/mcp$/.test(url.pathname)) {
    throw new Error(`${definition.label} MCP: use its dedicated HTTPS /private_.../mcp endpoint`);
  }
  return url.href;
}

function odooMcpSettings(options) {
  const gateways = [];
  const managed = [];
  for (const definition of DEFINITIONS) {
    const upstream = parseEndpoint(options?.[definition.option], definition);
    managed.push({ name: definition.name, url: `http://127.0.0.1:${definition.port}/mcp`, enabled: Boolean(upstream) });
    if (upstream) gateways.push({ ...definition, upstream });
  }
  return { gateways, managed };
}

module.exports = { DEFINITIONS, odooMcpSettings, parseEndpoint };
