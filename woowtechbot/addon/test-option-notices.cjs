'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { decodeNotices, encodeNotices, logLine, mergeNotices, notice, publicNotices } = require('./option-notices.cjs');

test('notices round-trip through the environment, first one per key wins, the page gets feature and reason only', () => {
  const a = notice('android_push', 'Android 遠端推播', '缺少中繼網址', 'Android push needs its HTTPS relay URL');
  const b = notice('android_push', 'Android 遠端推播', 'later', 'later');
  const c = notice('llm_gw', '模型輸出上限閘道', '缺少模型服務網址', 'llm_gw_upstream is required when the gateway is on');
  assert.deepEqual(mergeNotices([a], [b, c]), [a, c]);
  assert.deepEqual(decodeNotices(encodeNotices([a, c])), [a, c]);
  assert.deepEqual(publicNotices([a]), [{ feature: 'Android 遠端推播', reason: '缺少中繼網址' }]);
  assert.equal(logLine(a), 'settings: android_push is off: Android push needs its HTTPS relay URL');
});

test('malformed notice lists are dropped instead of stopping the add-on', () => {
  for (const raw of [undefined, '', '{', '{}', '[1]', JSON.stringify([{ key: 'BAD KEY', feature: 'x', reason: 'y', log: 'z' }]),
    JSON.stringify([{ key: 'ok', feature: 'x', reason: 'line\nbreak', log: 'z' }])]) assert.deepEqual(decodeNotices(raw), []);
  assert.throws(() => notice('ok', '', 'reason', 'log'));
});
