'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { cleanupTestBot, applicationOptions, applicationThread, inspectApplicationMessages, successfulApplicationRun } = require('./test-installed-engine-application.cjs');
const name = 'HA credential recovery aaaa1111-bbbb-2222-cccc-333333333333';

function fixture(bots, detailOverride) {
  let current = structuredClone(bots);
  const deleted = [];
  return { deleted, async api(method, path) {
    if (method === 'GET' && path === '/api/bots?messages=0') return { bots: structuredClone(current) };
    const id = decodeURIComponent(path.split('/')[3].split('?')[0]);
    if (method === 'GET') return { bot: detailOverride ?? current.find(bot => bot.id === id) };
    assert.equal(method, 'DELETE');
    deleted.push(id); current = current.filter(bot => bot.id !== id);
    return {};
  } };
}
const original = { id: 'original', name: 'Existing user bot' };
const temporary = { id: 'temporary', name };

test('synthetic: default Claude check and explicit Codex selection remain distinct', () => {
  assert.deepEqual(applicationOptions(['before-restart']),
    { phase: 'before-restart', engine: 'claude', model: 'claude-haiku-5-5', allow: ['native:*'] });
  assert.deepEqual(applicationOptions(['after-restore', '--engine', 'codex', '--model', 'gpt-6-luna']),
    { phase: 'after-restore', engine: 'codex', model: 'gpt-6-luna', allow: ['native:*'] });
});

test('synthetic: run task thread is checked against its new bot identity', () => {
  const thread = 'bbbb1111-cccc-2222-dddd-333333333333';
  assert.equal(applicationThread({ targetType: 'bot', targetId: 'temporary', threadId: thread }, 'temporary'), thread);
  assert.throws(() => applicationThread({ targetType: 'bot', targetId: 'original', threadId: thread }, 'temporary'));
  assert.throws(() => applicationThread({ targetType: 'bot', targetId: 'temporary', threadId: '../../other' }, 'temporary'));
});
test('synthetic: old replies and activity-shaped tools cannot pass an exact no-tool turn', () => {
  const reply = { role: 'bot', kind: 'text', turnTerminal: true, text: 'nonce', at: 10 };
  assert.deepEqual(inspectApplicationMessages({ messages: [reply], hasMore: false }, 11, 'nonce'), { exactReplies: 0, toolEvents: 0 });
  assert.deepEqual(inspectApplicationMessages({ messages: [reply, { role: 'bot', kind: 'activity', at: 10, tool: { name: 'Bash' } }], hasMore: false }, 10, 'nonce'),
    { exactReplies: 1, toolEvents: 1 });
  assert.throws(() => inspectApplicationMessages({ messages: [{ ...reply, at: '10' }], hasMore: false }, 10, 'nonce'));
  assert.throws(() => inspectApplicationMessages({ messages: [reply], hasMore: true }, 10, 'nonce'));
  assert.throws(() => inspectApplicationMessages({ messages: [reply] }, 10, 'nonce'));
});
test('synthetic: only a settled completed run with an exact no-tool history passes', () => {
  const result = { ok: true, exitCode: 0, status: 'settled', state: 'completed' };
  const history = { exactReplies: 1, toolEvents: 0 };
  assert.equal(successfulApplicationRun(0, result, history), true);
  assert.equal(successfulApplicationRun(0, { ...result, state: 'running' }, history), false);
  assert.equal(successfulApplicationRun(0, { ...result, ok: false }, history), false);
  assert.equal(successfulApplicationRun(0, result, { ...history, toolEvents: 1 }), false);
  assert.equal(successfulApplicationRun(0, result, { ...history, exactReplies: 0 }), false);
});
test('synthetic: missing or unsafe Codex model is refused before network access', () => {
  for (const model of [undefined, 'https://example.test', 'gpt-6-luna --unsafe', 'gpt-6-luna;id']) {
    const args = ['before-restart', '--engine', 'codex'];
    if (model !== undefined) args.push('--model', model);
    assert.throws(() => applicationOptions(args));
  }
});
test('synthetic: unsupported engines, phases and extra arguments fail closed', () => {
  for (const args of [['anything'], ['before-restart', '--engine', 'other'],
    ['before-restart', '--model', 'other'], ['before-restart', '--url', 'https://example.test']]) {
    assert.throws(() => applicationOptions(args));
  }
});

test('synthetic: lost POST response recovers only the unique new test name', async () => {
  const f = fixture([original, temporary]);
  assert.equal(await cleanupTestBot(f.api, { name, originalIds: ['original'] }), true);
  assert.deepEqual(f.deleted, ['temporary']);
});
test('synthetic: normal cleanup rechecks identity before deleting', async () => {
  const f = fixture([original, temporary]);
  assert.equal(await cleanupTestBot(f.api, { id: 'temporary', name, originalIds: ['original'] }), true);
  assert.deepEqual(f.deleted, ['temporary']);
});
test('synthetic: known original ID can never be selected', async () => {
  const f = fixture([original, temporary]);
  await assert.rejects(cleanupTestBot(f.api, { id: 'original', name, originalIds: ['original'] }));
  assert.deepEqual(f.deleted, []);
});
test('synthetic: original bot with the same name is never deleted', async () => {
  const f = fixture([{ ...original, name }]);
  await assert.rejects(cleanupTestBot(f.api, { name, originalIds: ['original'] }));
  assert.deepEqual(f.deleted, []);
});
test('synthetic: changed name between listing and lookup prevents deletion', async () => {
  const f = fixture([original, temporary], { ...temporary, name: 'User renamed bot' });
  await assert.rejects(cleanupTestBot(f.api, { id: 'temporary', name, originalIds: ['original'] }));
  assert.deepEqual(f.deleted, []);
});
test('synthetic: ambiguous recovered names require manual cleanup', async () => {
  const f = fixture([original, temporary, { id: 'second', name }]);
  await assert.rejects(cleanupTestBot(f.api, { name, originalIds: ['original'] }));
  assert.deepEqual(f.deleted, []);
});
test('synthetic: failed creation with no committed bot leaves existing IDs intact', async () => {
  const f = fixture([original]);
  assert.equal(await cleanupTestBot(f.api, { name, originalIds: ['original'] }), true);
  assert.deepEqual(f.deleted, []);
});
test('synthetic: concurrent unrelated additions cannot be called an exact match', async () => {
  const f = fixture([original, temporary, { id: 'concurrent', name: 'Another user bot' }]);
  await assert.rejects(cleanupTestBot(f.api, { id: 'temporary', name, originalIds: ['original'] }));
  assert.deepEqual(f.deleted, ['temporary']);
});
