'use strict';
const assert = require('node:assert/strict');
const test = require('node:test');
const { serverName } = require('./server-name.cjs');

test('names the server woowtechbot, as on PaaS, instead of the container hostname', () => {
  assert.equal(serverName({}), 'woowtechbot');
  assert.equal(serverName({ OMB_SERVER_NAME: '' }), 'woowtechbot');
  assert.equal(serverName({ OMB_SERVER_NAME: '  ' }), 'woowtechbot');
});

test('keeps a name the installation already passes in, such as the Podman edition', () => {
  assert.equal(serverName({ OMB_SERVER_NAME: 'woowtechbot-openclaw' }), 'woowtechbot-openclaw');
  assert.equal(serverName({ OMB_SERVER_NAME: ' Office bot ' }), 'Office bot');
});

const { serverOptionsEnv } = require('./server-name.cjs');

test('server_name, turns_max_running and timezone become the server environment, as on PaaS', () => {
  assert.deepEqual(serverOptionsEnv({}, { server_name: ' 家裡的 bot ', turns_max_running: 5, timezone: 'Asia/Tokyo' }),
    { env: { OMB_SERVER_NAME: '家裡的 bot', OMB_TURNS_MAX_RUNNING: '5', TZ: 'Asia/Tokyo' }, warnings: [] });
});

test('empty or missing options change nothing: default name, OpenMausBot auto, Home Assistant time zone', () => {
  assert.deepEqual(serverOptionsEnv({ TZ: 'Europe/London' }, {}), { env: {}, warnings: [] });
  assert.deepEqual(serverOptionsEnv({ TZ: 'Europe/London' }, { server_name: '  ', timezone: '', turns_max_running: null }),
    { env: {}, warnings: [] });
});

test('a name or turn limit the edition already passes in wins over the option', () => {
  const result = serverOptionsEnv({ OMB_SERVER_NAME: 'podman-name', OMB_TURNS_MAX_RUNNING: '3' },
    { server_name: 'option-name', turns_max_running: 8 });
  assert.deepEqual(result, { env: {}, warnings: [] });
});

test('the timezone option replaces the time zone Supervisor sets', () => {
  assert.deepEqual(serverOptionsEnv({ TZ: 'Europe/London' }, { timezone: 'UTC' }).env, { TZ: 'UTC' });
});

test('values that are not valid are left out with a warning instead of stopping the add-on', () => {
  for (const options of [{ server_name: 'x'.repeat(65) }, { server_name: 'tab\there' }, { turns_max_running: 0 },
    { turns_max_running: 65 }, { turns_max_running: 2.5 }, { timezone: 'Not/AZone' }, { timezone: '../etc/passwd' }]) {
    const result = serverOptionsEnv({}, options);
    assert.deepEqual(result.env, {}, JSON.stringify(options));
    assert.equal(result.warnings.length, 1, JSON.stringify(options));
  }
});
