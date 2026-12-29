'use strict';
const { emptyOption, notice } = require('./option-notices.cjs');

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

// The add-on's view of published_url (0.1.9: every option is optional). Empty is off. Filled in but
// unusable (wrong format, or the HTTPS public_url / ingress_origin it needs is missing) is also
// off, with a notice for the log and the pairing page instead of stopping the add-on.
function publicationOption(options = {}) {
  if (emptyOption(options.published_url)) return { settings: null, notice: null };
  try { return { settings: publicationSettings(options), notice: null }; }
  catch (error) {
    const message = String(error?.message || '');
    let reason;
    if (message.startsWith('public_url')) {
      reason = emptyOption(options.public_url) ? '需要同時填「手機可連線的服務網址」（HTTPS）' : '「手機可連線的服務網址」要是 HTTPS 網址（不含路徑）';
    } else if (message.startsWith('ingress_origin')) {
      reason = emptyOption(options.ingress_origin) ? '需要同時填「Home Assistant 網址」' : '「Home Assistant 網址」格式不對';
    } else if (message.startsWith('published_url needs')) {
      reason = '發布網址要用與 woowtechbot、HA 都不同的主機名稱';
    } else reason = '發布網址格式不對（要 HTTPS 網址，不含路徑與結尾斜線）';
    return { settings: null, notice: notice('published_url', '獨立發布網址', reason, message.slice(0, 200)) };
  }
}

function managementOriginAllowed(headers, settings) {
  if (!settings || headers.origin === undefined) return true;
  // Browser scripts cannot choose Origin. Block the published site and opaque
  // child documents here; leave other clients to the app's existing auth/origin
  // checks, including native apps that use a platform-specific Origin value.
  return typeof headers.origin === 'string' && headers.origin !== settings.origin && headers.origin !== 'null';
}

module.exports = { publicationOption, publicationSettings, managementOriginAllowed };
