'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const { publicationOption, publicationSettings, managementOriginAllowed } = require('./publication-settings.cjs');

const options = (published_url, public_url = 'https://bot.example.test', ingress_origin = 'https://ha.home.test') => ({
  published_url, public_url, ingress_origin,
});

test('absent publication setting preserves legacy mode', () => {
  for (const config of [{}, { published_url: undefined }, { published_url: null }, { published_url: '' }]) {
    const settings = publicationSettings(config);
    assert.equal(settings, null);
    assert.equal(managementOriginAllowed({ origin: 'null' }, settings), true);
  }
});

test('accepts a canonical HTTPS publication origin on an unrelated hostname', () => {
  const settings = publicationSettings(options('https://apps.published.test'));
  assert.equal(settings.origin, 'https://apps.published.test');
  assert.equal(settings.host, 'apps.published.test');
  assert.deepEqual([...settings.managementOrigins], ['https://bot.example.test', 'https://ha.home.test']);
});

test('blocks only the publication and opaque origins while preserving native-client compatibility', () => {
  const settings = publicationSettings(options('https://apps.published.test'));
  assert.equal(managementOriginAllowed({ origin: 'https://apps.published.test' }, settings), false);
  assert.equal(managementOriginAllowed({ origin: 'null' }, settings), false);
  assert.equal(managementOriginAllowed({ origin: undefined }, settings), true);
  assert.equal(managementOriginAllowed({}, settings), true);
  assert.equal(managementOriginAllowed({ origin: 'capacitor://localhost' }, settings), true);
  assert.equal(managementOriginAllowed({ origin: 'https://other-client.example' }, settings), true);
  assert.equal(managementOriginAllowed({ origin: ['https://apps.published.test'] }, settings), false);
});

test('rejects matching hostnames even when ports differ', () => {
  assert.throws(() => publicationSettings(options('https://bot.example.test:9443')), /separate DNS hostname/);
  assert.throws(() => publicationSettings(options('https://ha.home.test:9443')), /separate DNS hostname/);
});

test('rejects parent and child hostnames relative to either management origin', () => {
  for (const published of [
    'https://example.test',
    'https://apps.bot.example.test',
    'https://home.test',
    'https://apps.ha.home.test',
  ]) assert.throws(() => publicationSettings(options(published)), /separate DNS hostname/, published);
});

test('rejects malformed, non-HTTPS, credentialed, or non-origin publication URLs', () => {
  for (const published of [
    'not a URL', 'http://apps.published.test', 'https://user:pass@apps.published.test',
    'https://apps.published.test/', 'https://apps.published.test/path',
    'https://apps.published.test?x=1', 'https://apps.published.test/#fragment',
    'https://[', 7,
  ]) assert.throws(() => publicationSettings(options(published)), /published_url/, String(published));
});

test('rejects invalid DNS labels, IP literals, and invalid management origins', () => {
  for (const published of [
    'https://apps..published.test', 'https://-apps.published.test',
    'https://apps-.published.test', 'https://127.0.0.1', 'https://localhost',
  ]) assert.throws(() => publicationSettings(options(published)), /separate DNS hostname/, published);

  assert.throws(() => publicationSettings(options('https://apps.published.test', 'http://bot.example.test')), /public_url/);
  assert.throws(() => publicationSettings(options('https://apps.published.test', 'https://user@bot.example.test')), /public_url/);
  assert.throws(() => publicationSettings(options('https://apps.published.test', 'https://bot.example.test/path')), /public_url/);
  assert.throws(() => publicationSettings(options('https://apps.published.test', 'https://bot.example.test', 'https://ha.home.test/path')), /ingress_origin/);
});

test('publicationOption: empty is off, half-filled or malformed is off with a notice and never throws', () => {
  for (const config of [{}, { published_url: '' }, { published_url: null }]) assert.deepEqual(publicationOption(config), { settings: null, notice: null });
  assert.equal(publicationOption(options('https://apps.published.test')).settings.origin, 'https://apps.published.test');
  const cases = [
    [{ published_url: 'https://apps.published.test' }, '需要同時填「手機可連線的服務網址」（HTTPS）'],
    [options('https://apps.published.test', 'http://bot.example.test'), '「手機可連線的服務網址」要是 HTTPS 網址（不含路徑）'],
    [{ published_url: 'https://apps.published.test', public_url: 'https://bot.example.test' }, '需要同時填「Home Assistant 網址」'],
    [options('https://apps.published.test', 'https://bot.example.test', 'ha.home.test'), '「Home Assistant 網址」格式不對'],
    [options('https://apps.bot.example.test'), '發布網址要用與 woowtechbot、HA 都不同的主機名稱'],
    [options('http://apps.published.test'), '發布網址格式不對（要 HTTPS 網址，不含路徑與結尾斜線）'],
  ];
  for (const [config, reason] of cases) {
    const result = publicationOption(config);
    assert.equal(result.settings, null);
    assert.equal(result.notice.key, 'published_url');
    assert.equal(result.notice.reason, reason);
  }
});
