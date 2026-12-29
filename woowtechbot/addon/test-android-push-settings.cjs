'use strict';
const assert = require('node:assert/strict');
const test = require('node:test');
const { androidPushSettings } = require('./android-push-settings.cjs');

const valid = {
  android_push_enabled: true,
  android_push_relay_url: 'https://push.example.test/v1/android-push',
  android_push_credential: 'A'.repeat(43),
};

test('disabled Android push does not pass stored relay secrets to the app', () => {
  assert.deepEqual(androidPushSettings({ ...valid, android_push_enabled: false }),
    { enabled: false, env: { WOOWTECH_ANDROID_PUSH: '0' } });
});

test('enabled Android push passes the exact scoped installation settings', () => {
  assert.deepEqual(androidPushSettings(valid), { enabled: true, env: {
    WOOWTECH_ANDROID_PUSH: '1',
    WOOWTECH_ANDROID_PUSH_RELAY: valid.android_push_relay_url,
    WOOWTECH_ANDROID_PUSH_CREDENTIAL: valid.android_push_credential,
  } });
});

test('missing credentials and unsafe relay URLs leave push off with a notice instead of stopping the add-on', () => {
  for (const change of [
    { android_push_credential: '' },
    { android_push_credential: 'bad' },
    { android_push_relay_url: 'http://push.example.test/v1/android-push' },
    { android_push_relay_url: 'https://user:pass@push.example.test/v1/android-push' },
    { android_push_relay_url: 'https://push.example.test/v1/android-push?x=1' },
    { android_push_relay_url: 'https://push.example.test/other' },
  ]) {
    const result = androidPushSettings({ ...valid, ...change });
    assert.deepEqual(result.env, { WOOWTECH_ANDROID_PUSH: '0' });
    assert.equal(result.enabled, false);
    assert.equal(result.notice.key, 'android_push');
    assert.match(result.notice.log, /Android push/);
    const shown = JSON.stringify(result.notice);
    for (const value of Object.values(change)) if (value) assert.equal(shown.includes(value), false);
    assert.equal(shown.includes(valid.android_push_credential), false);
  }
});

test('switched on but half-filled: push is off, the reason says what is missing, nothing throws', () => {
  const reason = options => androidPushSettings({ android_push_enabled: true, ...options }).notice.reason;
  assert.equal(reason({}), '缺少安裝權杖');
  assert.equal(reason({ android_push_relay_url: valid.android_push_relay_url }), '缺少安裝權杖');
  assert.equal(reason({ android_push_credential: valid.android_push_credential }), '缺少中繼網址');
  assert.equal(reason({ android_push_credential: valid.android_push_credential, android_push_relay_url: '' }), '缺少中繼網址');
  assert.match(reason({ android_push_credential: valid.android_push_credential, android_push_relay_url: 'push.example.test' }), /中繼網址格式不對/);
  assert.equal(reason({ android_push_credential: 'short', android_push_relay_url: valid.android_push_relay_url }), '安裝權杖格式不對');
});

test('an absent switch is off without a notice', () => {
  assert.deepEqual(androidPushSettings({}), { enabled: false, env: { WOOWTECH_ANDROID_PUSH: '0' } });
});
