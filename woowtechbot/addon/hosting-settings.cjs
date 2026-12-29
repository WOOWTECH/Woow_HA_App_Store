'use strict';
const { randomBytes } = require('node:crypto');
const { publicationOption } = require('./publication-settings.cjs');
const { emptyOption, notice } = require('./option-notices.cjs');

const HOSTING_PORT = 8788;
const HOSTING_API = `/api/cloud/services/hosting/v1`;
const PUBLIC_URL_FORMAT = 'public_url must be an http(s) origin without credentials, path, query or fragment';

// public_url (手機可連線的服務網址) is optional. Empty keeps the browser through HA working and the
// phone pairing asks for it. A value that is not an http(s) origin is treated as empty, with a
// notice, instead of stopping the add-on. A trailing slash is accepted and dropped.
function publicUrlOption(raw) {
  if (emptyOption(raw)) return { url: '', notice: null };
  const bad = () => ({ url: '', notice: notice('public_url', '手機可連線的服務網址',
    '格式不對（要像 https://bot.example.com 或 http://192.168.1.10:18799，不含路徑），先當作沒填', PUBLIC_URL_FORMAT) });
  if (typeof raw !== 'string') return bad();
  let url;
  try { url = new URL(raw.trim()); } catch { return bad(); }
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.pathname !== '/' || url.search || url.hash ||
      url.origin === 'null') return bad();
  return { url: url.origin, notice: null };
}

function hostingSettings(options, tokenFactory = () => randomBytes(32).toString('hex')) {
  const publicUrl = publicUrlOption(options?.public_url);
  const normalized = { ...(options || {}), public_url: publicUrl.url };
  const publication = publicationOption(normalized);
  const notices = Object.freeze([publicUrl.notice, publication.notice].filter(Boolean));
  if (!publicUrl.url) return Object.freeze({ enabled: false, notices });
  const url = new URL(publicUrl.url);
  // A published app URL is handed to other devices and can contain active HTML.
  // Keep publication off for clear-text LAN origins; pairing still works there.
  if (url.protocol !== 'https:') return Object.freeze({ enabled: false, notices });
  const token = tokenFactory();
  if (typeof token !== 'string' || token.length < 32) throw new Error('hosting token generator returned a weak token');
  const root = `http://127.0.0.1:${HOSTING_PORT}`;
  const settings = publication.settings;
  return Object.freeze({
    enabled: true,
    root,
    healthPath: `${HOSTING_API}/apps`,
    token,
    notices,
    appEnv: Object.freeze({ OMB_CLOUD_HOSTING_URL: `${root}${HOSTING_API}`, OMB_CLOUD_HOSTING_TOKEN: token,
      WOOWTECHBOT_HOSTING_INTERNAL_URL: root }),
    relayEnv: Object.freeze({ WOOWTECHBOT_HOSTING_PORT: String(HOSTING_PORT),
      WOOWTECHBOT_HOSTING_DATA: '/data/.woowtechbot-hosting',
      WOOWTECHBOT_HOSTING_PUBLIC_URL: settings?.origin || url.origin,
      WOOWTECHBOT_HOSTING_TOKEN: token,
      ...(settings ? { WOOWTECHBOT_HOSTING_MANAGEMENT_ORIGINS: JSON.stringify(settings.managementOrigins) } : {}) }),
  });
}

module.exports = { HOSTING_API, HOSTING_PORT, hostingSettings, publicUrlOption };
