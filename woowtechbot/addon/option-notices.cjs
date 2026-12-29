'use strict';

// Every add-on option is optional (0.1.9). A feature that is switched on but whose fields are
// missing or malformed does not stop the add-on: that one feature stays off, the log gets one
// line with the reason and the HA pairing page lists it ("XX 未啟用：…").
//
// A notice is fixed text written here and in the settings modules. It never contains an option's
// value, so a token, a private URL or a password cannot reach the log or the page through it.
const ENV = 'WOOWTECHBOT_OPTION_NOTICES';
const MAX_NOTICES = 16;
const KEY = /^[a-z0-9_]{1,64}$/;

function notice(key, feature, reason, log) {
  if (!KEY.test(key)) throw new Error('option notice: invalid key');
  for (const text of [feature, reason, log]) {
    if (typeof text !== 'string' || !text || text.length > 200 || /[\r\n]/.test(text)) throw new Error('option notice: invalid text');
  }
  return Object.freeze({ key, feature, reason, log });
}

function logLine(item) {
  return `settings: ${item.key} is off: ${item.log}`;
}

// The same feature can be checked by both supervisor.cjs and launcher.cjs (public_url,
// published_url); the first notice for a key wins so it is logged and shown once.
function mergeNotices(...lists) {
  const out = [];
  const seen = new Set();
  for (const list of lists) for (const item of list || []) {
    if (!item || seen.has(item.key) || out.length >= MAX_NOTICES) continue;
    seen.add(item.key);
    out.push(item);
  }
  return out;
}

function encodeNotices(list) {
  return JSON.stringify(mergeNotices(list).map(({ key, feature, reason, log }) => ({ key, feature, reason, log })));
}

// supervisor.cjs hands its notices to launcher.cjs in the environment. Anything that does not
// look like a notice list is dropped instead of stopping the add-on.
function decodeNotices(raw) {
  if (typeof raw !== 'string' || !raw || raw.length > 16384) return [];
  let parsed;
  try { parsed = JSON.parse(raw); } catch { return []; }
  if (!Array.isArray(parsed)) return [];
  const out = [];
  for (const item of parsed.slice(0, MAX_NOTICES)) {
    try { out.push(notice(item?.key, item?.feature, item?.reason, item?.log)); } catch { /* skip */ }
  }
  return out;
}

// What the pairing page receives: the feature and the reason, nothing else.
function publicNotices(list) {
  return mergeNotices(list).map(({ feature, reason }) => ({ feature, reason }));
}

function emptyOption(value) {
  return value === undefined || value === null || (typeof value === 'string' && value.trim() === '');
}

module.exports = { ENV, MAX_NOTICES, decodeNotices, emptyOption, encodeNotices, logLine, mergeNotices, notice, publicNotices };
