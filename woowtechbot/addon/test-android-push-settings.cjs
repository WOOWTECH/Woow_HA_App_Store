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

test('rejects missing credentials and unsafe relay URLs before app startup', () => {
  for (const change of [
    { android_push_credential: '' },
    { android_push_credential: 'bad' },
    { android_push_relay_url: 'http://push.example.test/v1/android-push' },
    { android_push_relay_url: 'https://user:pass@push.example.test/v1/android-push' },
    { android_push_relay_url: 'https://push.example.test/v1/android-push?x=1' },
    { android_push_relay_url: 'https://push.example.test/other' },
  ]) assert.throws(() => androidPushSettings({ ...valid, ...change }), /Android push/);
});
