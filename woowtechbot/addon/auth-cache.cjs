'use strict';

function isAuthCachePath(requestTarget) {
  if (typeof requestTarget !== 'string') return false;
  const pathname = requestTarget.split(/[?#]/, 1)[0];
  return pathname === '/api/auth' || pathname.startsWith('/api/auth/') || pathname === '/api/pair';
}

function rewriteAuthCacheHeaders(headers, requestTarget) {
  if (!isAuthCachePath(requestTarget)) return headers;
  const result = { ...headers };
  for (const name of Object.keys(result)) {
    if (name.toLowerCase() === 'cache-control') delete result[name];
  }
  result['cache-control'] = 'no-store';
  return result;
}

module.exports = { isAuthCachePath, rewriteAuthCacheHeaders };
