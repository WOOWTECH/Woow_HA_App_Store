'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { llmGatewaySettings } = require('./llm-gw-settings.cjs');

test('absent or switched-off gateway: no gateway, default output limit, no notice', () => {
  assert.deepEqual(llmGatewaySettings({}), { enabled: false, upstream: '', maxTokens: 32000, notices: [] });
  assert.deepEqual(llmGatewaySettings({ llm_gw_enabled: false, llm_gw_upstream: 'https://models.example.test/v1' }),
    { enabled: false, upstream: '', maxTokens: 32000, notices: [] });
});

test('switched on with a usable URL starts the gateway with the configured limit', () => {
  assert.deepEqual(llmGatewaySettings({ llm_gw_enabled: true, llm_gw_upstream: ' https://models.example.test/v1 ', llm_gw_max_tokens: 64000 }),
    { enabled: true, upstream: 'https://models.example.test/v1', maxTokens: 64000, notices: [] });
});

test('switched on but half-filled or malformed: gateway off with a notice, never throws, no URL in the notice', () => {
  for (const [upstream, reason] of [
    [undefined, '缺少模型服務網址'],
    ['', '缺少模型服務網址'],
    ['not a url', '模型服務網址格式不對（要 http(s) 網址，不含帳密或查詢參數）'],
    ['https://user:sk-secret@models.example.test/v1', '模型服務網址格式不對（要 http(s) 網址，不含帳密或查詢參數）'],
    ['https://models.example.test/v1?key=sk-secret', '模型服務網址格式不對（要 http(s) 網址，不含帳密或查詢參數）'],
    ['ftp://models.example.test', '模型服務網址格式不對（要 http(s) 網址，不含帳密或查詢參數）'],
  ]) {
    const result = llmGatewaySettings({ llm_gw_enabled: true, llm_gw_upstream: upstream });
    assert.equal(result.enabled, false);
    assert.deepEqual(result.notices.map(item => [item.key, item.reason]), [['llm_gw', reason]]);
    assert.equal(JSON.stringify(result.notices).includes('sk-secret'), false);
  }
});

test('an output limit out of range falls back to 32000 with a notice', () => {
  for (const value of [0, -1, 1000001, 1.5, 'many']) {
    const result = llmGatewaySettings({ llm_gw_max_tokens: value });
    assert.equal(result.maxTokens, 32000);
    assert.deepEqual(result.notices.map(item => item.key), ['llm_gw_max_tokens']);
  }
  assert.equal(llmGatewaySettings({ llm_gw_max_tokens: '' }).notices.length, 0);
});
