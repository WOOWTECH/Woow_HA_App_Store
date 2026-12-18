'use strict';
// Synthetic parser fixtures only. Never connect to HA, read auth, or run a model.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { REQUEST, sanitizeQuota, main } = require('./check-codex-quota.cjs');

const canaries = ['CANARY_TOKEN_FIXTURE', 'private-account@example.invalid', 'https://private.example.invalid'];
const window = (used, resetsAt = '2026-11-23T00:00:00Z') => ({
  available: true, usedPercent: used, remainingPercent: 100 - used, resetsAt,
});
const row = () => ({ id: 'codex', driver: 'codex', ok: true,
  name: canaries[1], token: canaries[0], endpoint: canaries[2],
  fiveHour: window(20), weekly: window(60), extra: [{ label: canaries[0] }],
  models: [{ name: canaries[1] }], error: canaries.join(' '),
});
const report = value => ({ fetchedAt: '2026-11-22T12:00:00.000Z', providers: value });
function noLeaks(result) {
  for (const canary of canaries) assert(!JSON.stringify(result).includes(canary));
  assert.equal(result.real_model_verified, false);
  assert.equal(result.recovery_verified, false);
}

test('only the confirmed local read endpoint is exposed; endpoint flags fail before networking', async () => {
  assert.equal(REQUEST.hostname, '127.0.0.1');
  assert.equal(REQUEST.port, 8799);
  assert.equal(REQUEST.method, 'GET');
  assert.equal(REQUEST.path, '/api/plan-usage?refresh=1');
  assert(Object.isFrozen(REQUEST));
  const result = await main(['--endpoint', canaries[2]]);
  assert.equal(result.reason, 'arguments_not_supported');
  noLeaks(result);
});

test('quota output discards all identities, raw errors, plans, and other providers', () => {
  const result = sanitizeQuota(report([row(), { ...row(), id: 'claude', driver: 'claude' }]));
  assert.equal(result.query_ok, true);
  assert.equal(result.availability, 'primary_windows_headroom_reported');
  assert.equal(result.quota.five_hour.remaining_percent, 80);
  assert.equal(result.quota.weekly.resets_at, '2026-11-23T00:00:00.000Z');
  noLeaks(result);
});

test('a depleted primary or weekly window reports limited; a past reset never implies recovery', () => {
  for (const slot of ['fiveHour', 'weekly']) {
    const value = row();
    value[slot] = window(100, '2020-01-01T00:00:00Z');
    const result = sanitizeQuota(report([value]));
    assert.equal(result.query_ok, true);
    assert.equal(result.availability, 'limited');
    noLeaks(result);
  }
});

test('missing, renamed, duplicate, or different-account rows never substitute for default Codex', () => {
  for (const providers of [[], [{ ...row(), id: 'other-codex' }], [row(), row()],
    [{ ...row(), driver: 'claude' }]]) {
    const result = sanitizeQuota(report(providers));
    assert.equal(result.query_ok, false);
    assert.equal(result.availability, 'unknown');
    noLeaks(result);
  }
});

test('provider errors/missing credentials remain unknown and do not export the error text', () => {
  const result = sanitizeQuota(report([{ ...row(), ok: false }]));
  assert.equal(result.reason, 'provider_quota_unavailable');
  assert.equal(result.availability, 'unknown');
  noLeaks(result);
});

test('missing and malformed window data cannot claim headroom', () => {
  const value = row();
  value.weekly = { available: false };
  assert.equal(sanitizeQuota(report([value])).availability, 'unknown');
  for (const patch of [{ usedPercent: '20' }, { usedPercent: Infinity }, { usedPercent: -1 },
    { usedPercent: 101 }, { remainingPercent: 95 }, { available: 'true' }]) {
    const bad = { ...window(20), ...patch };
    const result = sanitizeQuota(report([{ ...row(), fiveHour: bad, weekly: bad }]));
    assert.equal(result.query_ok, false);
    noLeaks(result);
  }
});

test('unsafe reset/fetch time strings become null and never reach output', () => {
  const result = sanitizeQuota({ fetchedAt: canaries[1], providers: [
    { ...row(), fiveHour: window(20, canaries[0]), weekly: window(60, canaries[2]) },
  ] });
  assert.equal(result.fetched_at, null);
  assert.equal(result.quota.five_hour.resets_at, null);
  assert.equal(result.quota.weekly.resets_at, null);
  noLeaks(result);
});

test('invalid reports fail closed with constant errors', () => {
  for (const value of [null, undefined, {}, { providers: canaries[0] }]) {
    const result = sanitizeQuota(value);
    assert.equal(result.reason, 'invalid_report');
    assert.equal(result.availability, 'unknown');
    noLeaks(result);
  }
});
