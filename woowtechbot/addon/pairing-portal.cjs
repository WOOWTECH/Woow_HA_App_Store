'use strict';
const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const { AccessError, verifyHaAdmin } = require('./ha-admin.cjs');
const { INTERNAL_CORES, requestIngressOrigin } = require('./ingress-path.cjs');
const { publicNotices } = require('./option-notices.cjs');

const PORTAL = '/_woowtechbot';
const TTL = 10 * 60 * 1000;
const ASSETS = new Map([
  ['/', ['index.html', 'text/html; charset=utf-8']],
  ['/index.html', ['index.html', 'text/html; charset=utf-8']],
  ['/style.css', ['style.css', 'text/css; charset=utf-8']],
  ['/app.js', ['app.js', 'text/javascript; charset=utf-8']],
  ['/fonts.css', ['fonts.css', 'text/css; charset=utf-8']],
  ['/fonts/poppins.ttf', ['fonts/poppins.ttf', 'font/ttf']],
  ['/fonts/outfit.ttf', ['fonts/outfit.ttf', 'font/ttf']],
  ['/fonts/noto-sans-tc.ttf', ['fonts/noto-sans-tc.ttf', 'font/ttf']],
]);

// This client is deliberately limited to the local app's pairing routes. No
// request headers, URLs or credentials from the browser reach its owner API.
function localPairing(method, route, body) {
  if (!/^\/api\/auth\/pairing(?:\/[\w-]+)?$/.test(route)) throw new Error('invalid owner route');
  return new Promise((resolve, reject) => {
    let settled = false;
    let deadline;
    const finish = (error, value) => {
      if (settled) return;
      settled = true;
      clearTimeout(deadline);
      if (error) reject(error); else resolve(value);
    };
    const fail = () => finish(new AccessError(502, '配對服務尚未就緒，請稍後重試。'));
    const req = http.request({ host: '127.0.0.1', port: 8799, path: route, method,
      headers: { 'content-type': 'application/json' } }, res => {
      const chunks = []; let size = 0;
      res.on('data', chunk => {
        size += chunk.length;
        if (size > 256000) { fail(); req.destroy(); } else chunks.push(chunk);
      });
      res.on('aborted', fail);
      res.on('error', fail);
      res.on('close', () => { if (!res.complete) fail(); });
      res.on('end', () => {
        try { finish(null, { status: res.statusCode, body: JSON.parse(Buffer.concat(chunks).toString()) }); }
        catch { fail(); }
      });
    });
    req.on('error', fail);
    deadline = setTimeout(() => { fail(); req.destroy(); }, 5000);
    req.end(body === undefined ? undefined : JSON.stringify(body));
  });
}

// Without ingress_origin: ask Core at its internal addresses in order and remember the one that
// answered. Only "Core could not be reached" (503) moves on; an answer (admin, not admin, token
// invalid) is final.
let internalCore = 0;
async function verifyAtInternalCore(token, verifyAt = verifyHaAdmin, cores = INTERNAL_CORES) {
  let last;
  for (let n = 0; n < cores.length; n++) {
    const index = (internalCore + n) % cores.length;
    try {
      const user = await verifyAt(cores[index], token);
      internalCore = index;
      return user;
    } catch (error) {
      if (!(error instanceof AccessError) || error.status !== 503) { internalCore = index; throw error; }
      last = error;
    }
  }
  throw last;
}

function send(res, status, data) {
  res.writeHead(status, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store',
    'referrer-policy': 'no-referrer', 'x-content-type-options': 'nosniff' });
  res.end(JSON.stringify(data));
}

async function jsonBody(req) {
  if (!/^application\/json(?:;|$)/i.test(req.headers['content-type'] || '')) throw new AccessError(415, '請使用 JSON 格式。');
  const chunks = []; let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > 1024) throw new AccessError(413, '請求過大。');
    chunks.push(chunk);
  }
  try { return JSON.parse(Buffer.concat(chunks).toString()); }
  catch { throw new AccessError(400, '請求格式有誤。'); }
}

// origin is ingress_origin, or null when it is empty ("automatic"): then each request's own HA
// origin is used (requestIngressOrigin), the pairing link is relative to the Ingress page, and the
// HA administrator check asks Core on the internal hassio network (INTERNAL_CORE).
// notices are the optional features that are off because their options are incomplete.
function createPortal({ origin, publicUrl, adminEmailConfigured, seedStatus, emailReady, notices = [],
  verify = token => (origin ? verifyHaAdmin(origin, token) : verifyAtInternalCore(token)), call = localPairing,
  renderQr = require('./qr.cjs').qrSvg, assetRoot = path.join(__dirname, 'pairing-ui'), now = Date.now }) {
  const pending = new Map();
  const locks = new Map();
  let verifying = 0;
  async function serial(key, action) {
    const prior = locks.get(key) || Promise.resolve();
    let unlock;
    const lock = new Promise(resolve => { unlock = resolve; });
    locks.set(key, lock);
    await prior;
    try { return await action(); }
    finally { unlock(); if (locks.get(key) === lock) locks.delete(key); }
  }
  async function active(key) {
    const entry = pending.get(key);
    if (!entry) return null;
    const live = await call('GET', '/api/auth/pairing');
    if (live.status !== 200 || !Array.isArray(live.body.pairings)) throw new AccessError(502, '暫時無法讀取配對狀態。');
    if (entry.expiresAt <= now() || !live.body.pairings.some(p => p.id === entry.id)) {
      pending.delete(key); return null;
    }
    return entry;
  }
  async function cancel(key) {
    const entry = pending.get(key);
    if (!entry) return;
    const result = await call('DELETE', '/api/auth/pairing/' + encodeURIComponent(entry.id));
    if (![200, 404].includes(result.status)) throw new AccessError(502, '舊配對碼尚未取消，請重試。');
    pending.delete(key);
  }
  const shownNotices = publicNotices(notices);
  function view(entry, prefix) {
    if (!entry) return null;
    // The native scanner accepts an HTTP(S) /pair#code link. Keep the legacy
    // invite for the explicit "Open App" action, not for the camera QR.
    const externalUrl = publicUrl ? publicUrl + '/pair#code=' + encodeURIComponent(entry.code) : null;
    return { id: entry.id, code: entry.code, kind: entry.kind, expiresAt: entry.expiresAt,
      url: (origin || '') + prefix + '/pair#code=' + encodeURIComponent(entry.code),
      externalUrl,
      inviteUrl: entry.kind === 'phone' ? entry.inviteUrl : null,
      qrSvg: entry.kind === 'phone' ? renderQr(externalUrl) : null };
  }
  return async function handle(req, res, prefix) {
    try {
      if (!prefix) return send(res, 404, { error: '此功能僅提供 Home Assistant 管理入口使用。' });
      const here = origin || requestIngressOrigin(req, null)?.origin;
      if (!here) return send(res, 403, { error: '請從 HA 管理頁操作。' });
      const frame = origin || "'self'";
      const url = new URL(req.url, here);
      const route = url.pathname.slice(PORTAL.length);
      if (route === '' && req.method === 'GET') {
        res.writeHead(302, { location: prefix + PORTAL + '/', 'cache-control': 'no-store' }); res.end(); return;
      }
      if (ASSETS.has(route) && ['GET', 'HEAD'].includes(req.method)) {
        const [name, type] = ASSETS.get(route);
        res.writeHead(200, { 'content-type': type, 'cache-control': 'no-store', 'referrer-policy': 'no-referrer',
          'x-content-type-options': 'nosniff', 'content-security-policy': `default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors ${frame}` });
        res.end(req.method === 'HEAD' ? undefined : fs.readFileSync(path.join(assetRoot, name))); return;
      }
      if (!route.startsWith('/api/')) return send(res, 404, { error: '找不到頁面。' });
      if (req.headers['x-woow-action'] !== 'pairing' ||
          (req.headers.origin !== undefined && req.headers.origin !== here) ||
          (req.headers['sec-fetch-site'] && req.headers['sec-fetch-site'] !== 'same-origin') ||
          (['POST', 'DELETE'].includes(req.method) && req.headers.origin !== here)) {
        return send(res, 403, { error: '請從 HA 管理頁操作。' });
      }
      const authorization = req.headers['x-woow-ha-authorization'];
      if (typeof authorization !== 'string' || !authorization.startsWith('Bearer ')) throw new AccessError(401, '請重新登入 Home Assistant。');
      if (verifying >= 8) throw new AccessError(429, '請稍後再試。');
      let user;
      verifying++;
      try { user = await verify(authorization.slice(7)); }
      catch (error) {
        // Without ingress_origin the check goes to Core's internal address. If Core serves only
        // TLS or listens elsewhere, say which option fixes it.
        if (!origin && error instanceof AccessError && error.status === 503) {
          throw new AccessError(503, error.message + '若一直出現，請在外掛設定填入「Home Assistant 網址」。');
        }
        throw error;
      } finally { verifying--; }
      if (!user || typeof user.id !== 'string' || !user.id) throw new AccessError(403, '無法確認管理員身分。');
      if (route === '/api/status' && req.method === 'GET') return send(res, 200, {
        adminEmailConfigured, emailReady, publicUrl, seedStatus, haOrigin: origin ? 'configured' : 'automatic', notices: shownNotices });
      if (route !== '/api/pairing' || !['GET', 'POST', 'DELETE'].includes(req.method)) return send(res, 404, { error: '找不到操作。' });
      const body = req.method === 'POST' ? await jsonBody(req) : null;
      const kind = body?.kind ?? url.searchParams.get('kind');
      if (!['browser', 'phone'].includes(kind)) throw new AccessError(400, '請選擇瀏覽器或手機配對。');
      const key = user.id + ':' + kind;
      await serial(key, async () => {
        if (req.method === 'GET') {
          const existed = pending.has(key); const entry = await active(key);
          return send(res, 200, { pairing: view(entry, prefix), state: entry ? 'active' : (existed ? 'used_or_expired' : 'none') });
        }
        if (req.method === 'DELETE') { await cancel(key); return send(res, 200, { pairing: null, state: 'none' }); }
        if (kind === 'phone' && !publicUrl) throw new AccessError(409, '請先在外掛設定填入手機可達的 public_url。');
        for (const [id, item] of pending) if (item.expiresAt <= now()) pending.delete(id);
        if (!pending.has(key) && pending.size >= 64) throw new AccessError(429, '尚未完成的配對太多，請稍後再試。');
        await cancel(key);
        const minted = await call('POST', '/api/auth/pairing', { label: 'HA ' + kind, ttlMs: TTL, scopes: ['admin', 'client'] });
        const entry = minted.body;
        if (minted.status !== 200 || !/^[\w-]+$/.test(entry.id || '') ||
            typeof entry.code !== 'string' || !Number.isFinite(entry.expiresAt) || entry.expiresAt <= now() || entry.expiresAt > now() + TTL + 5000) {
          throw new AccessError(502, '未能產生有效配對碼，請稍後重試。');
        }
        if (kind === 'phone' && (typeof entry.inviteUrl !== 'string' || !entry.inviteUrl.startsWith('openmausbot://pair?'))) {
          await call('DELETE', '/api/auth/pairing/' + entry.id);
          throw new AccessError(502, '手機配對連結尚未就緒。');
        }
        // Keep only this portal's pending codes in memory, never session tokens.
        pending.set(key, { id: entry.id, code: entry.code, kind, expiresAt: entry.expiresAt, inviteUrl: entry.inviteUrl });
        return send(res, 200, { pairing: view(pending.get(key), prefix), state: 'active' });
      });
    } catch (error) { send(res, error instanceof AccessError ? error.status : 500,
      { error: error instanceof AccessError ? error.message : '操作暫時無法完成，請稍後重試。' }); }
  };
}

module.exports = { PORTAL, createPortal, localPairing, verifyAtInternalCore };
