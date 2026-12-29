'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { DEFINITIONS, odooMcpSettings, parseEndpoint } = require('./odoo-mcp-settings.cjs');

test('Odoo MCP settings keep private endpoints behind fixed loopback gateways', () => {
  // The allow-listed hosts come from the module under test, so they are not repeated here.
  const [first, second] = DEFINITIONS;
  const options = {
    [first.option]: `https://${first.host}/private_fixture_a/mcp`,
    [second.option]: `https://${second.host}/private_fixture_b/mcp`,
  };
  const settings = odooMcpSettings(options);
  assert.deepEqual(settings.gateways.map(({ option, name, port, host, label }) => ({ option, name, port, host, label })), DEFINITIONS);
  assert.deepEqual(settings.managed, [
    { name: 'ha_apporo_odoo_ro', url: 'http://127.0.0.1:8093/mcp', enabled: true },
    { name: 'ha_woow_prod_odoo_ro', url: 'http://127.0.0.1:8094/mcp', enabled: true },
  ]);
  assert.equal(JSON.stringify(settings.managed).includes('private_fixture'), false);
  assert.deepEqual(odooMcpSettings({}).managed.map(item => item.enabled), [false, false]);
});

test('Odoo MCP endpoints are exact HTTPS private routes on their assigned hosts', () => {
  const definition = DEFINITIONS[0];
  const host = definition.host;
  assert.equal(parseEndpoint(`  https://${host}/private_abc-123_X/mcp  `, definition),
    `https://${host}/private_abc-123_X/mcp`);
  for (const value of [
    `http://${host}/private_x/mcp`,
    `https://user:password@${host}/private_x/mcp`,
    'https://evil.example/private_x/mcp',
    `https://${host}/mcp`,
    `https://${host}/private_x/mcp?token=x`,
    `https://${host}/private_x/mcp#fragment`,
    'not a URL',
  ]) assert.throws(() => parseEndpoint(value, definition), /invalid URL|dedicated HTTPS/);
});

test('a malformed private URL turns only that connection off with a notice and never throws', () => {
  const [first, second] = DEFINITIONS;
  const settings = odooMcpSettings({
    [first.option]: 'https://evil.example/private_secret_value/mcp',
    [second.option]: `https://${second.host}/private_fixture_b/mcp`,
  });
  assert.deepEqual(settings.managed.map(item => item.enabled), [false, true]);
  assert.deepEqual(settings.gateways.map(item => item.option), [second.option]);
  assert.deepEqual(settings.notices.map(item => item.key), [first.option]);
  assert.equal(JSON.stringify(settings.notices).includes('private_secret_value'), false);
  assert.deepEqual(odooMcpSettings({}).notices, []);
  assert.deepEqual(odooMcpSettings({ [first.option]: '', [second.option]: '' }).notices, []);
});
