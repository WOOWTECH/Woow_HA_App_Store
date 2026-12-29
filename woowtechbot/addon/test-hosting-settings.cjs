'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { hostingSettings, publicUrlOption } = require('./hosting-settings.cjs');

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
  assert.deepEqual(hostingSettings({ public_url: '' }), { enabled: false, notices: [] });
  assert.deepEqual(hostingSettings({}), { enabled: false, notices: [] });
  assert.deepEqual(hostingSettings({ public_url: 'http://phone.test:8080' }), { enabled: false, notices: [] });
});

test('invalid origins keep hosting off with a notice (the add-on still starts); a weak token factory still fails', () => {
  for (const public_url of ['https://user:pw@example.test', 'https://example.test/path', 'ftp://example.test', 'not a url', 42]) {
    const settings = hostingSettings({ public_url });
    assert.equal(settings.enabled, false);
    assert.deepEqual(settings.notices.map(item => item.key), ['public_url']);
    assert.match(settings.notices[0].log, /public_url/);
    assert.equal(JSON.stringify(settings.notices).includes('pw@'), false);
  }
  assert.throws(() => hostingSettings({ public_url: 'https://example.test' }, () => 'short'), /weak token/);
});

test('public_url: empty is off, a trailing slash is dropped, a bad value is treated as empty', () => {
  assert.deepEqual(publicUrlOption(undefined), { url: '', notice: null });
  assert.deepEqual(publicUrlOption('  '), { url: '', notice: null });
  assert.equal(publicUrlOption('https://bot.example.test/').url, 'https://bot.example.test');
  assert.equal(publicUrlOption('http://192.168.1.10:18799').url, 'http://192.168.1.10:18799');
  const bad = publicUrlOption('https://bot.example.test/path?token=private');
  assert.equal(bad.url, '');
  assert.equal(bad.notice.key, 'public_url');
  assert.equal(JSON.stringify(bad.notice).includes('private'), false);
});

test('half-filled published site: hosting keeps running, publication is off with a notice', () => {
  const token = 'b'.repeat(64);
  const withoutHa = hostingSettings({ public_url: 'https://bot.example.test', published_url: 'https://apps.published.test' }, () => token);
  assert.equal(withoutHa.enabled, true);
  assert.equal(withoutHa.relayEnv.WOOWTECHBOT_HOSTING_PUBLIC_URL, 'https://bot.example.test');
  assert.equal(Object.hasOwn(withoutHa.relayEnv, 'WOOWTECHBOT_HOSTING_MANAGEMENT_ORIGINS'), false);
  assert.deepEqual(withoutHa.notices.map(item => [item.key, item.reason]), [['published_url', '需要同時填「Home Assistant 網址」']]);
  const withoutApp = hostingSettings({ published_url: 'https://apps.published.test', ingress_origin: 'https://ha.home.test' });
  assert.equal(withoutApp.enabled, false);
  assert.deepEqual(withoutApp.notices.map(item => [item.key, item.reason]), [['published_url', '需要同時填「手機可連線的服務網址」（HTTPS）']]);
});
