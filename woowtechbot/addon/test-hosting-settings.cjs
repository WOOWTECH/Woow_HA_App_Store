'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { hostingSettings } = require('./hosting-settings.cjs');

test('published apps use a private loopback API and a fresh strong token for an HTTPS public URL', () => {
  const token = 'a'.repeat(64);
  const settings = hostingSettings({ public_url: 'https://bot.example.test' }, () => token);
  assert.equal(settings.enabled, true);
  assert.equal(settings.appEnv.OMB_CLOUD_HOSTING_URL, 'http://127.0.0.1:8788/api/cloud/services/hosting/v1');
  assert.equal(settings.appEnv.OMB_CLOUD_HOSTING_TOKEN, token);
  assert.equal(settings.appEnv.WOOWTECHBOT_HOSTING_INTERNAL_URL, 'http://127.0.0.1:8788');
  assert.deepEqual(settings.relayEnv, {
    WOOWTECHBOT_HOSTING_PORT: '8788',
    WOOWTECHBOT_HOSTING_DATA: '/data/.woowtechbot-hosting',
    WOOWTECHBOT_HOSTING_PUBLIC_URL: 'https://bot.example.test',
    WOOWTECHBOT_HOSTING_TOKEN: token,
  });
});

test('publication stays off without a stable HTTPS public URL while pairing can still use HTTP', () => {
  assert.deepEqual(hostingSettings({ public_url: '' }), { enabled: false });
  assert.deepEqual(hostingSettings({ public_url: 'http://phone.test:8080' }), { enabled: false });
});

test('invalid origins and weak token factories fail closed', () => {
  for (const public_url of ['https://user:pw@example.test', 'https://example.test/path', 'ftp://example.test', 'not a url']) {
    assert.throws(() => hostingSettings({ public_url }), /public_url/);
  }
  assert.throws(() => hostingSettings({ public_url: 'https://example.test' }, () => 'short'), /weak token/);
});
