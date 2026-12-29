'use strict';
const { notice } = require('./option-notices.cjs');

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

// A private URL that is not the dedicated /private_.../mcp endpoint turns only that connection off
// (its managed entry is disabled like an empty option) and leaves a notice; the add-on still starts.
// The notice never contains the URL.
function odooMcpSettings(options) {
  const gateways = [];
  const managed = [];
  const notices = [];
  for (const definition of DEFINITIONS) {
    let upstream = null;
    try { upstream = parseEndpoint(options?.[definition.option], definition); }
    catch (error) {
      notices.push(notice(definition.option, `${definition.label} MCP`,
        '私密網址格式不對（要專用的 HTTPS /private_…/mcp 網址），這個連線先不啟用', String(error.message).slice(0, 200)));
    }
    managed.push({ name: definition.name, url: `http://127.0.0.1:${definition.port}/mcp`, enabled: Boolean(upstream) });
    if (upstream) gateways.push({ ...definition, upstream });
  }
  return { gateways, managed, notices };
}

module.exports = { DEFINITIONS, odooMcpSettings, parseEndpoint };
