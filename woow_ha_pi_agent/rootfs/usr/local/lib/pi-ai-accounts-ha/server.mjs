import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { randomBytes, timingSafeEqual } from 'node:crypto';
import { createAccountStore, PROVIDERS, logCode } from './store.mjs';
import { createLoginManager } from './login.mjs';

// The "AI 帳號" settings page: saved Claude Code / Codex logins of this host.
// Same boundary as the Omnigent and Agent Connect pages: nginx admits only the HA Supervisor
// ingress peer, and every API call needs this page's in-memory token plus same-origin metadata.
const staticRoot = '/usr/local/share/pi-ai-accounts-ha';
export const DEFAULT_BINS = Object.freeze({ claude: '/opt/pi-clis/claude/node_modules/.bin/claude', codex: '/opt/pi-clis/codex/node_modules/.bin/codex' });
const files = new Map([['/ai-accounts', ['index.html', 'text/html']], ['/ai-accounts/', ['index.html', 'text/html']],
  ['/ai-accounts/app.js', ['app.js', 'application/javascript']], ['/ai-accounts/style.css', ['style.css', 'text/css']]]);
const statuses = { INVALID_ACTION: 400, INVALID_PROVIDER: 400, INVALID_INPUT: 400, CONFIRM_REQUIRED: 400, ACCOUNT_NOT_FOUND: 404,
  LOGIN_BUSY: 409, NO_LOGIN: 409, ACCOUNT_ACTIVE: 409, CLI_UNAVAILABLE: 409, CREDENTIALS_MISSING: 409,
  CONFIG_INVALID: 409, CREDENTIALS_INVALID: 409, SWITCH_FAILED: 409, STORE_UNSAFE: 409 };
const ID = /^[a-f0-9]{16}$/;
function safeCode(error) {
  if (statuses[error?.code]) return error.code;
  console.error(`AI accounts request failed (${logCode(error)}).`);
  return 'AI_ACCOUNTS_FAILED';
}

export function createAccountsServer({ env = process.env, directory = staticRoot, bins = DEFAULT_BINS, storeOptions = {},
  store = createAccountStore({ env, ...storeOptions }), login = {}, watchMs = 5000 } = {}) {
  // This token stays in memory and the same-origin settings page. No cookie,
  // query-string token or browser origin can authorize a request by itself.
  const token = randomBytes(32).toString('hex');
  const tokenBytes = Buffer.from(token);
  const trusted = value => { const given = Buffer.from(String(value ?? '')); return given.length === tokenBytes.length && timingSafeEqual(given, tokenBytes); };
  // Every change to the saved or active logins runs one at a time (page actions and a login finishing).
  let queue = Promise.resolve();
  const lock = fn => { const run = queue.then(fn); queue = run.catch(() => {}); return run; };
  const logins = createLoginManager({ store, bins, env, lock, ...login });
  try { store.cleanLoginFolders(); } catch (error) { console.error(`AI accounts: leftover login folders not removed (${logCode(error)}).`); }
  // Claude Code refreshes its login on its own; looking every few seconds ties a refreshed login to its
  // saved copy right away, not only when this page happens to be open (store.observe).
  const reported = new Set();
  const observe = () => lock(() => store.observe()).catch(error => {
    const code = logCode(error);
    if (!reported.has(code)) { reported.add(code); console.error(`AI accounts: background check failed (${code}).`); }
  });
  const watcher = watchMs > 0 ? setInterval(observe, watchMs) : null;
  watcher?.unref?.();
  const view = async () => ({ providers: await lock(() => store.status(bins)), login: logins.snapshot() });
  const provider = value => { if (!PROVIDERS.includes(value)) throw Object.assign(new Error(), { code: 'INVALID_PROVIDER' }); return value; };
  const account = value => { if (typeof value !== 'string' || !ID.test(value)) throw Object.assign(new Error(), { code: 'INVALID_INPUT' }); return value; };
  const confirmed = body => { if (body.confirm !== true) throw Object.assign(new Error(), { code: 'CONFIRM_REQUIRED' }); };
  async function act(body) {
    let operation;
    switch (body.action) {
      case 'login': operation = { provider: provider(body.provider) }; await logins.start(body.provider); break;
      case 'code': logins.submitCode(body.code); operation = {}; break;
      case 'cancel': logins.cancel(); operation = {}; break;
      case 'switch': operation = { provider: provider(body.provider), ...(await lock(() => store.activate(body.provider, account(body.id)))) }; break;
      case 'remove': provider(body.provider); account(body.id); confirmed(body); operation = { provider: body.provider, ...(await lock(() => store.remove(body.provider, body.id))) }; break;
      case 'save-current': operation = { provider: provider(body.provider), ...(await lock(() => store.saveActive(body.provider))) }; break;
      case 'deactivate': provider(body.provider); confirmed(body); operation = { provider: body.provider, ...(await lock(() => store.deactivate(body.provider))) }; break;
      default: throw Object.assign(new Error(), { code: 'INVALID_ACTION' });
    }
    return { ...(await view()), operation: { action: body.action, ok: true, ...operation } };
  }

  const server = http.createServer(async (req, res) => {
    const reply = (status, body) => {
      res.writeHead(status, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' });
      res.end(JSON.stringify(body));
    };
    try {
      const url = new URL(req.url, 'http://localhost');
      if (url.pathname === '/api/ai-accounts') {
        const site = req.headers['sec-fetch-site'];
        let originAllowed = true;
        if (req.headers.origin) {
          try {
            const origin = new URL(req.headers.origin);
            // TLS can terminate at HA's external proxy. Supervisor preserves the browser Host;
            // Fetch Metadata and the private token also gate same-site, different-origin callers.
            originAllowed = ['https:', 'http:'].includes(origin.protocol) && origin.origin === req.headers.origin && origin.host === req.headers.host;
          } catch { originAllowed = false; }
        }
        if (!originAllowed || (site && !['same-origin', 'none'].includes(site))) return reply(403, { error: { code: 'UNTRUSTED_REQUEST' } });
        if (!trusted(req.headers['x-ai-accounts-token'])) return reply(403, { error: { code: 'UNTRUSTED_REQUEST' } });
        if (req.method === 'GET') return reply(200, await view());
        if (req.method !== 'POST') return reply(405, { error: { code: 'METHOD_NOT_ALLOWED' } });
        if (!/^application\/json(?:\s*;|$)/i.test(req.headers['content-type'] || '')) return reply(415, { error: { code: 'JSON_REQUIRED' } });
        const chunks = []; let bytes = 0;
        for await (const chunk of req) {
          bytes += chunk.length;
          if (bytes > 8192) return reply(413, { error: { code: 'REQUEST_TOO_LARGE' } });
          chunks.push(chunk);
        }
        let body;
        try { body = JSON.parse(Buffer.concat(chunks).toString()); } catch { return reply(400, { error: { code: 'INVALID_JSON' } }); }
        if (!body || typeof body !== 'object' || Array.isArray(body)) return reply(400, { error: { code: 'INVALID_REQUEST' } });
        return reply(200, await act(body));
      }
      const entry = files.get(url.pathname);
      if (!entry || req.method !== 'GET') return reply(404, { error: { code: 'NOT_FOUND' } });
      const prefix = /^\/api\/hassio_ingress\/[A-Za-z0-9_-]{16,128}$/.test(req.headers['x-ingress-path'] || '') ? req.headers['x-ingress-path'] : '';
      let content;
      try { content = fs.readFileSync(path.join(directory, entry[0]), 'utf8'); }
      catch (error) { if (error.code === 'ENOENT') return reply(404, { error: { code: 'NOT_FOUND' } }); throw error; }
      content = content.replace('__CSRF_TOKEN__', token).replaceAll('__INGRESS_PREFIX__', prefix);
      res.writeHead(200, { 'Content-Type': `${entry[1]}; charset=utf-8`, 'Cache-Control': 'no-store',
        'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer',
        'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'self'" });
      res.end(content);
    } catch (error) {
      const code = safeCode(error);
      reply(statuses[code] || 503, { error: { code } });
    }
  });
  return { server, logins, observe,
    close() { clearInterval(watcher); logins.dispose(); server.close(); server.closeAllConnections(); } };
}
