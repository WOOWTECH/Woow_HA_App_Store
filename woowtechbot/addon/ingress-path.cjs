'use strict';
const { emptyOption, notice } = require('./option-notices.cjs');

const SPA_DOCUMENTS = new Set(['/', '/index.html', '/pair', '/desktop-viewer']);

// Only Supervisor may supply this header; the caller must enforce the peer address.
function ingressPath(value) {
  if (typeof value !== 'string' || !/^\/api\/hassio_ingress\/[A-Za-z0-9_-]+$/.test(value)) return null;
  return value;
}

function ingressOrigin(value) {
  if (typeof value !== 'string' || value === '') throw new Error('ingress_origin is required');
  let url;
  try { url = new URL(value); } catch { throw new Error('ingress_origin must be an exact http(s) origin'); }
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.pathname !== '/' || url.search || url.hash || value !== url.origin) {
    throw new Error('ingress_origin must be an exact http(s) origin');
  }
  return Object.freeze({ origin: url.origin, host: url.host, scheme: url.protocol.slice(0, -1) });
}

// ingress_origin (Home Assistant 網址) is optional (0.1.9). Empty means "automatic": the HA
// address is taken from each request Supervisor forwards (see requestIngressOrigin) and the
// administrator check talks to Core on the internal hassio network (INTERNAL_CORE). A value that
// is not an exact origin is treated as empty with a notice instead of stopping the add-on.
// Returns { origin: <ingressOrigin() result> | null, notice }.
function ingressOriginOption(value) {
  if (emptyOption(value)) return { origin: null, notice: null };
  try { return { origin: ingressOrigin(value), notice: null }; }
  catch {
    return { origin: null, notice: notice('ingress_origin', 'Home Assistant 網址設定',
      '格式不對（要像 https://ha.example.com，不含路徑與結尾斜線），已改用自動判斷', 'ingress_origin must be an exact http(s) origin; using the automatic HA address') };
  }
}

// Core as every add-on reaches it on the hassio network. Used only to ask Core who a browser's
// short-lived HA token belongs to when ingress_origin is empty; never derived from a request.
// Port 8123 first; HA Core 2026.12 on HAOS 18.4 answers 8123 with a redirect to port 80 (seen in
// the HAOS real test), and a WebSocket does not follow redirects, so port 80 is tried next.
const INTERNAL_CORES = Object.freeze(['http://homeassistant:8123', 'http://homeassistant']);
const INTERNAL_CORE = INTERNAL_CORES[0];
const HOST_HEADER = /^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*|\[[0-9a-f:.]+\])(?::\d{1,5})?$/;

// The HA origin of one Ingress request. With ingress_origin set it is that origin. Without it, the
// request's Host (Supervisor passes the browser's Host through) names it, and a browser Origin,
// when sent, must be the same host: the same-origin rule that ingress_origin enforced, without
// knowing the address in advance. The scheme comes from that Origin; without one (a plain GET),
// from X-Forwarded-Proto, else http. frame is the CSP frame-ancestors source: 'self' in automatic
// mode, because HA shows the Ingress page in a frame of its own origin.
// Returns { origin, host, scheme, frame } or null when the request does not qualify.
function requestIngressOrigin(req, configuredOrigin) {
  if (configuredOrigin) return { ...configuredOrigin, frame: configuredOrigin.origin };
  const host = typeof req.headers.host === 'string' ? req.headers.host.toLowerCase() : '';
  if (!host || host.length > 260 || !HOST_HEADER.test(host)) return null;
  const origin = req.headers.origin;
  let scheme;
  if (origin !== undefined) {
    let url;
    try { url = new URL(origin); } catch { return null; }
    if (typeof origin !== 'string' || !['http:', 'https:'].includes(url.protocol) || origin !== url.origin || url.host !== host) return null;
    scheme = url.protocol.slice(0, -1);
  } else {
    const forwarded = String(req.headers['x-forwarded-proto'] || '').split(',')[0].trim().toLowerCase();
    scheme = forwarded === 'https' ? 'https' : 'http';
  }
  return { origin: `${scheme}://${host}`, host, scheme, frame: "'self'" };
}

function trustedIngressRequest(req, configuredOrigin) {
  const prefix = ingressPath(req.headers['x-ingress-path']);
  if (!prefix) return null;
  if (!configuredOrigin) return requestIngressOrigin(req, null) ? prefix : null;
  if (req.headers.host !== configuredOrigin.host) return null;
  const origin = req.headers.origin;
  if (origin !== undefined && origin !== configuredOrigin.origin) return null;
  return prefix;
}

// A browser that revalidates a page it holds is answered with 304 and the page's headers, which replace the stored ones:
// the answer without a body must carry the same framing policy as the page.
function isDocumentAnswer(status, contentType) {
  const html = /^text\/html(?:;|$)/i.test(contentType || '');
  return (status === 200 && html) || (status === 304 && (contentType === undefined || html));
}

function rewriteHeaders(headers, prefix, frame) {
  if (!prefix && !frame) return headers;
  const result = { ...headers };
  if (prefix && typeof result.location === 'string' && /^\/(?!\/)/.test(result.location)) {
    if (result.location !== prefix && !result.location.startsWith(prefix + '/') && !result.location.startsWith(prefix + '?') && !result.location.startsWith(prefix + '#')) result.location = prefix + result.location;
  }
  if (prefix && Array.isArray(result['set-cookie'])) {
    result['set-cookie'] = result['set-cookie'].map(cookie => cookie.replace(/(;\s*path=)(\/[^;]*)/i, (match, key, cookiePath) => {
      if (cookiePath === prefix || cookiePath.startsWith(prefix + '/')) return match;
      return key + prefix + cookiePath;
    }));
  }
  if (frame && (frame.method === 'GET' || frame.method === 'HEAD') && SPA_DOCUMENTS.has(frame.path) &&
      isDocumentAnswer(frame.status, result['content-type']) &&
      result['content-security-policy'] === "frame-ancestors 'none'" && result['x-frame-options'] === 'DENY') {
    result['content-security-policy'] = `frame-ancestors ${frame.origin}`;
    delete result['x-frame-options'];
  }
  return result;
}
module.exports = { INTERNAL_CORE, INTERNAL_CORES, ingressOrigin, ingressOriginOption, ingressPath, requestIngressOrigin, rewriteHeaders, trustedIngressRequest };
