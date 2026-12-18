'use strict';

// Confirmed contract in OpenMausBot v0.1.207: server/routes/status.ts (GET /api/plan-usage) and
// server/plan-usage.ts (each window: available, usedPercent, remainingPercent, resetsAt).
// GET /api/plan-usage?refresh=1 reads provider usage; it does not start a model turn.
// The existing API refreshes ALL configured providers; only default Codex is reported here.
// No assertion about the Codex CLI's app-server schema is needed for this route.
// Official current app-server documentation (a separate alternative, not used here):
// https://learn.chatgpt.com/docs/app-server#6-rate-limits-chatgpt
// Run inside the existing add-on as maus: node /tmp/check-codex-quota.cjs
// No arguments, endpoint override, credential reads, auth copies, login/logout, or retries.
const http = require('node:http');
const { lstat } = require('node:fs/promises');

const REQUEST = Object.freeze({
  hostname: '127.0.0.1', port: 8799, method: 'GET', path: '/api/plan-usage?refresh=1',
  headers: Object.freeze({ accept: 'application/json', connection: 'close' }),
});
const MAX_BYTES = 262144;

function iso(value) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,3})?Z$/.test(value)) return null;
  const time = Date.parse(value);
  return Number.isFinite(time) ? new Date(time).toISOString() : null;
}

function windowQuota(value) {
  const percent = n => typeof n === 'number' && Number.isFinite(n) && n >= 0 && n <= 100;
  if (value?.available !== true || !percent(value.usedPercent) || !percent(value.remainingPercent) ||
      Math.abs(value.usedPercent + value.remainingPercent - 100) > 0.01) {
    return { known: false, used_percent: null, remaining_percent: null, resets_at: null };
  }
  return { known: true, used_percent: value.usedPercent, remaining_percent: value.remainingPercent,
    resets_at: iso(value.resetsAt) };
}

function unavailable(reason) {
  return { query_ok: false, availability: 'unknown', reason, fetched_at: null,
    quota: { five_hour: windowQuota(null), weekly: windowQuota(null) },
    real_model_verified: false, recovery_verified: false };
}

function sanitizeQuota(report) {
  if (!Array.isArray(report?.providers)) return unavailable('invalid_report');
  // Never substitute a different provider/account when the default Codex row is absent.
  const rows = report.providers.filter(row => row?.id === 'codex' && row.driver === 'codex');
  if (rows.length !== 1) return unavailable(rows.length ? 'ambiguous_codex_default' : 'codex_default_missing');
  const row = rows[0];
  if (row.ok !== true) return unavailable('provider_quota_unavailable'); // discard raw error/identity/plan
  const quota = { five_hour: windowQuota(row.fiveHour), weekly: windowQuota(row.weekly) };
  const windows = Object.values(quota);
  if (!windows.some(w => w.known)) return unavailable('quota_windows_unknown');
  const limited = windows.some(w => w.known && w.remaining_percent === 0);
  return { query_ok: true,
    availability: limited ? 'limited' : windows.every(w => w.known) ? 'primary_windows_headroom_reported' : 'unknown',
    reason: 'primary_windows_only', fetched_at: iso(report.fetchedAt), quota,
    // Main windows do not establish per-model access, credits, successful inference, or recovery.
    real_model_verified: false, recovery_verified: false };
}

function requestReport() {
  return new Promise((resolve, reject) => {
    let settled = false, response;
    const finish = (error, value) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      error ? reject(new Error(error)) : resolve(value);
    };
    const request = http.request(REQUEST, incoming => {
      response = incoming;
      if (response.statusCode !== 200) {
        finish([401, 403].includes(response.statusCode) ? 'local_admin_api_denied' : 'local_api_unavailable');
        response.destroy();
        return;
      }
      const chunks = [];
      let bytes = 0;
      response.on('data', chunk => {
        bytes += chunk.length;
        if (bytes > MAX_BYTES) {
          finish('response_too_large');
          response.destroy();
        } else chunks.push(chunk);
      });
      response.on('error', () => finish('local_api_unavailable'));
      response.on('end', () => {
        try { finish(null, JSON.parse(Buffer.concat(chunks).toString('utf8'))); }
        catch { finish('invalid_report'); }
      });
    });
    // Absolute deadline, including response body. node:http never follows redirects or env proxies.
    const timer = setTimeout(() => {
      finish('quota_query_timeout');
      request.destroy();
      response?.destroy();
    }, 15000);
    request.on('error', () => finish('local_api_unavailable'));
    request.end();
  });
}

async function main(args) {
  if (args.length) return unavailable('arguments_not_supported');
  // Metadata only. Prevent accidental use against a workstation's unrelated loopback service.
  try {
    const data = await lstat('/data');
    const launcher = await lstat('/app/dist-server/server-launcher.js');
    if (!data.isDirectory() || data.isSymbolicLink() || process.getuid() === 0 ||
        data.uid !== process.getuid() || !launcher.isFile()) return unavailable('run_in_addon_as_data_owner');
  } catch { return unavailable('run_in_addon_as_data_owner'); }
  try { return sanitizeQuota(await requestReport()); }
  catch (error) {
    const safe = ['local_admin_api_denied', 'local_api_unavailable', 'response_too_large', 'invalid_report', 'quota_query_timeout'];
    return unavailable(safe.includes(error.message) ? error.message : 'quota_query_failed');
  }
}

module.exports = { REQUEST, sanitizeQuota, main };
if (require.main === module) {
  if (process.argv.length === 3 && process.argv[2] === '--help') {
    console.log('Inside the rc.11 add-on, as maus: node /tmp/check-codex-quota.cjs\n' +
      'Fixed loopback GET /api/plan-usage?refresh=1; no endpoint arguments or credential reads.\n' +
      'Refreshes configured provider quotas; outputs default Codex primary windows only.\n' +
      'Exit 0 means a quota query returned usable data, including depleted data. It never proves model recovery.');
  } else {
    main(process.argv.slice(2)).then(result => {
      console.log(JSON.stringify(result));
      process.exitCode = result.query_ok ? 0 : 1;
    }).catch(() => {
      console.log(JSON.stringify(unavailable('quota_query_failed')));
      process.exitCode = 1;
    });
  }
}
