// A loopback-only Streamable HTTP MCP gateway for the two production Odoo servers.
// The upstream deployments expose write and arbitrary-method tools, so the add-on never gives their addresses directly
// to a bot. This process publishes an explicit allow-list, rejects every other tool before network I/O and never logs
// request bodies, response bodies, headers or the credential-bearing upstream URL.
import http from 'node:http';
import https from 'node:https';

const ALLOWED_TOOLS = new Set([
  'data_quality_report', 'diagnose_odoo_call', 'generate_json2_payload', 'inspect_model_relationships',
  'diagnose_access', 'upgrade_risk_report', 'analyze_upgrade_log', 'lookup_model_history', 'fit_gap_report',
  'health_check', 'list_instances', 'get_odoo_profile', 'list_models', 'get_model_fields', 'search_records',
  'read_record', 'read_attachment', 'aggregate_records', 'search_employee', 'search_holidays',
]);
const ALLOWED_METHODS = new Set(['initialize', 'ping', 'notifications/initialized', 'tools/list', 'tools/call']);
const MAX_REQUEST = 1024 * 1024;
const MAX_FILTERED_RESPONSE = 4 * 1024 * 1024;
const REQUEST_HEADERS = new Set(['accept', 'content-type', 'last-event-id', 'mcp-protocol-version',
  'mcp-session-id', 'user-agent']);
const RESPONSE_HEADERS = new Set(['cache-control', 'content-type', 'mcp-session-id', 'retry-after']);

const upstream = new URL(process.env.UPSTREAM_MCP_URL || 'https://invalid.invalid/mcp');
const port = Number(process.env.PORT || 0);
const expectedHost = process.env.EXPECTED_HOST || '';
const label = process.env.SERVER_LABEL || 'Odoo';
const testLoopback = process.env.ALLOW_HTTP_LOOPBACK === '1' && upstream.protocol === 'http:' &&
  /^(?:127(?:\.\d{1,3}){3}|\[::1\])$/.test(upstream.hostname);
if ((!testLoopback && upstream.protocol !== 'https:') || upstream.username || upstream.password || upstream.search || upstream.hash ||
    (!testLoopback && !/^\/private_[A-Za-z0-9_-]+\/mcp$/.test(upstream.pathname)) ||
    (expectedHost && upstream.hostname !== expectedHost)) throw new Error('invalid Odoo MCP upstream');
if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('invalid Odoo MCP gateway port');

function readBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = []; let size = 0;
    req.on('data', chunk => {
      size += chunk.length;
      if (size > MAX_REQUEST) req.destroy(Object.assign(new Error('request body too large'), { status: 413 }));
      else chunks.push(chunk);
    });
    req.on('end', () => resolve(Buffer.concat(chunks)));
    req.on('error', reject);
  });
}

function jsonRpcError(id, code, message) {
  return { jsonrpc: '2.0', id: id ?? null, error: { code, message } };
}

function inspectRequest(body) {
  let parsed;
  try { parsed = JSON.parse(body.toString('utf8')); } catch { return { error: jsonRpcError(null, -32700, 'Parse error') }; }
  const messages = Array.isArray(parsed) ? parsed : [parsed];
  if (!messages.length || messages.some(message => !message || typeof message !== 'object' || Array.isArray(message))) {
    return { error: jsonRpcError(null, -32600, 'Invalid request') };
  }
  for (const message of messages) {
    if (typeof message.method !== 'string' || !ALLOWED_METHODS.has(message.method)) {
      return { error: jsonRpcError(message.id, -32601, 'Method not available through the read-only gateway') };
    }
    if (message.method === 'tools/call') {
      const name = message.params?.name;
      if (typeof name !== 'string' || !ALLOWED_TOOLS.has(name)) {
        return { error: jsonRpcError(message.id, -32601, 'Tool blocked by the read-only gateway'), blocked: true };
      }
    }
  }
  return { parsed, filterTools: messages.some(message => message.method === 'tools/list') };
}

function filterValue(value) {
  if (Array.isArray(value)) return value.map(filterValue);
  if (!value || typeof value !== 'object') return value;
  const out = { ...value };
  if (out.result && Array.isArray(out.result.tools)) {
    out.result = { ...out.result, tools: out.result.tools.filter(tool => ALLOWED_TOOLS.has(tool?.name)) };
  }
  return out;
}

function filterSse(buffer) {
  const lines = buffer.toString('utf8').split(/(\r?\n)/);
  return Buffer.from(lines.map(line => {
    if (!line.startsWith('data:')) return line;
    const raw = line.slice(5).trimStart();
    try { return `data: ${JSON.stringify(filterValue(JSON.parse(raw)))}`; } catch { return line; }
  }).join(''));
}

function filteredBody(contentType, buffer) {
  if (/^application\/json\b/i.test(contentType || '')) {
    try { return Buffer.from(JSON.stringify(filterValue(JSON.parse(buffer.toString('utf8'))))); }
    catch { throw new Error('upstream returned invalid JSON'); }
  }
  if (/^text\/event-stream\b/i.test(contentType || '')) return filterSse(buffer);
  throw new Error('upstream returned an unexpected tools/list response');
}

const agent = upstream.protocol === 'https:' ? new https.Agent({ keepAlive: true }) : new http.Agent({ keepAlive: true });
let draining = false;
const server = http.createServer(async (req, res) => {
  if (req.url === '/healthz') { res.writeHead(draining ? 503 : 200).end(draining ? 'draining' : 'ok'); return; }
  if ((req.url || '').split('?', 1)[0] !== '/mcp') { res.writeHead(404).end(); return; }
  let body = Buffer.alloc(0), inspected = { filterTools: false };
  if (req.method === 'POST') {
    if (!/^application\/json\b/i.test(String(req.headers['content-type'] || ''))) {
      res.writeHead(415, { 'content-type': 'application/json' }).end(JSON.stringify(jsonRpcError(null, -32600, 'content-type must be application/json'))); return;
    }
    try { body = await readBody(req); } catch (error) {
      if (!res.headersSent) res.writeHead(error?.status || 400, { 'content-type': 'application/json' });
      res.end(JSON.stringify(jsonRpcError(null, -32600, error?.message || 'invalid request'))); return;
    }
    inspected = inspectRequest(body);
    if (inspected.error) {
      if (inspected.blocked) process.stdout.write(`${new Date().toISOString()} ${label}: blocked a tool request\n`);
      res.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store' }).end(JSON.stringify(inspected.error)); return;
    }
  } else if (!['GET', 'DELETE'].includes(req.method || '')) { res.writeHead(405).end(); return; }

  const headers = { 'accept-encoding': 'identity' };
  for (const [name, value] of Object.entries(req.headers)) if (REQUEST_HEADERS.has(name.toLowerCase())) headers[name] = value;
  if (body.length || req.method === 'POST') headers['content-length'] = String(body.length);
  const lib = upstream.protocol === 'https:' ? https : http;
  const outgoing = lib.request(upstream, { method: req.method, headers, agent }, up => {
    const responseHeaders = {};
    for (const [name, value] of Object.entries(up.headers)) if (RESPONSE_HEADERS.has(name.toLowerCase())) responseHeaders[name] = value;
    if (!inspected.filterTools) {
      res.writeHead(up.statusCode || 502, responseHeaders); up.pipe(res); return;
    }
    const chunks = []; let size = 0;
    up.on('data', chunk => {
      size += chunk.length;
      if (size > MAX_FILTERED_RESPONSE) up.destroy(new Error('tools/list response too large'));
      else chunks.push(chunk);
    });
    up.on('end', () => {
      try {
        const filtered = filteredBody(up.headers['content-type'], Buffer.concat(chunks));
        responseHeaders['content-length'] = String(filtered.length);
        res.writeHead(up.statusCode || 502, responseHeaders).end(filtered);
      } catch { if (!res.headersSent) res.writeHead(502); res.end('invalid upstream response'); }
    });
    up.on('error', () => { if (!res.headersSent) res.writeHead(502); res.end('upstream error'); });
  });
  outgoing.on('error', () => { if (!res.headersSent) res.writeHead(502); res.end('upstream error'); });
  res.on('close', () => { if (!res.writableEnded) outgoing.destroy(); });
  outgoing.end(body);
});
server.requestTimeout = 0;
server.headersTimeout = 60000;
server.keepAliveTimeout = 65000;
process.on('SIGTERM', () => {
  if (draining) return; draining = true; server.close(() => process.exit(0)); server.closeIdleConnections?.();
  setTimeout(() => process.exit(0), 25000).unref();
});
server.listen(port, '127.0.0.1', () => process.stdout.write(`${new Date().toISOString()} ${label} read-only MCP ready on 127.0.0.1:${port}\n`));
