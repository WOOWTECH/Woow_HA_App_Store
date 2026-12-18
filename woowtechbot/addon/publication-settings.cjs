'use strict';

function origin(value, name, https = false) {
  let url;
  try { url = new URL(value); } catch { throw new Error(`${name} must be an exact ${https ? 'HTTPS' : 'HTTP(S)'} origin`); }
  if (typeof value !== 'string' || !['http:', 'https:'].includes(url.protocol) ||
      (https && url.protocol !== 'https:') || url.username || url.password ||
      value !== url.origin || url.pathname !== '/' || url.search || url.hash) {
    throw new Error(`${name} must be an exact ${https ? 'HTTPS' : 'HTTP(S)'} origin`);
  }
  return url;
}

function publicationSettings(options = {}) {
  const raw = options.published_url;
  if (raw === undefined || raw === null || raw === '') return null;
  const published = origin(raw, 'published_url', true);
  const app = origin(options.public_url, 'public_url', true);
  const ha = origin(options.ingress_origin, 'ingress_origin');
  // A different port does not isolate cookies. Parent/child hostnames also
  // overlap cookie Domain scope, so use a sibling or unrelated DNS hostname.
  const overlaps = host => published.hostname === host || published.hostname.endsWith('.' + host) ||
    host.endsWith('.' + published.hostname);
  if (!published.hostname.split('.').every(label => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label)) ||
      !published.hostname.includes('.') || published.hostname.length > 253 || /^\d+(?:\.\d+){3}$/.test(published.hostname) ||
      [app.hostname, ha.hostname].some(overlaps)) {
    throw new Error('published_url needs a separate DNS hostname from the bot and HA management origins');
  }
  return Object.freeze({ origin: published.origin, host: published.host,
    managementOrigins: Object.freeze([...new Set([app.origin, ha.origin])]) });
}

function managementOriginAllowed(headers, settings) {
  if (!settings || headers.origin === undefined) return true;
  // Browser scripts cannot choose Origin. Block the published site and opaque
  // child documents here; leave other clients to the app's existing auth/origin
  // checks, including native apps that use a platform-specific Origin value.
  return typeof headers.origin === 'string' && headers.origin !== settings.origin && headers.origin !== 'null';
}

module.exports = { publicationSettings, managementOriginAllowed };
