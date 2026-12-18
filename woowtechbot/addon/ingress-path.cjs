'use strict';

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

function trustedIngressRequest(req, configuredOrigin) {
  const prefix = ingressPath(req.headers['x-ingress-path']);
  if (!prefix || req.headers.host !== configuredOrigin.host) return null;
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
module.exports = { ingressOrigin, ingressPath, rewriteHeaders, trustedIngressRequest };
