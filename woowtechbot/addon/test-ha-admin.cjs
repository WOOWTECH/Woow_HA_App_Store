'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const { AccessError, verifyHaAdmin } = require('./ha-admin.cjs');

const TOKEN = 'A'.repeat(32);

class FakeEventTarget {
  constructor(url) {
    this.url = url;
    this.listeners = new Map();
    this.sent = [];
    this.closed = false;
    FakeEventTarget.instances.push(this);
  }
  addEventListener(type, listener) {
    if (!this.listeners.has(type)) this.listeners.set(type, []);
    this.listeners.get(type).push(listener);
  }
  dispatch(type, event = {}) {
    for (const listener of this.listeners.get(type) || []) listener(event);
  }
  send(value) { this.sent.push(JSON.parse(value)); }
  close() { this.closed = true; }
  message(data) { this.dispatch('message', { data: typeof data === 'string' ? data : JSON.stringify(data) }); }
}
FakeEventTarget.instances = [];

function socketFor(url = 'wss://ha.example.test/api/websocket') {
  FakeEventTarget.instances.length = 0;
  let constructedUrl;
  class Socket extends FakeEventTarget {
    constructor(value) { super(value); constructedUrl = value; }
  }
  return { WebSocketImpl: Socket, get socket() { return FakeEventTarget.instances[0]; }, get url() { return constructedUrl; } };
}

async function rejectsStatus(promise, status) {
  await assert.rejects(promise, error => error instanceof AccessError && error.status === status);
}

test('admin token is authenticated through HA WebSocket current-user proof, with no redirect', async () => {
  const fake = socketFor();
  const result = verifyHaAdmin('https://ha.example.test', TOKEN, { ...fake, timeoutMs: 1000 });
  const ws = fake.socket;
  assert.equal(fake.url, 'wss://ha.example.test/api/websocket');
  ws.message({ type: 'auth_required', ha_version: 'mock' });
  assert.deepEqual(ws.sent, [{ type: 'auth', access_token: TOKEN }]);
  ws.message({ type: 'auth_ok' });
  assert.deepEqual(ws.sent[1], { id: 1, type: 'auth/current_user' });
  ws.message({ id: 1, type: 'result', success: true, result: { id: 'owner-123', is_admin: true } });
  assert.deepEqual(await result, { id: 'owner-123' });
  assert.equal(ws.closed, true);
  assert.equal(ws.sent.some(message => /redirect|navigate/i.test(JSON.stringify(message))), false);
});

test('valid token for a non-admin current user is denied even if the sender claims ownership', async () => {
  const fake = socketFor();
  const result = verifyHaAdmin('http://ha.example.test:8123', TOKEN, { ...fake, timeoutMs: 1000 });
  const ws = fake.socket;
  assert.equal(fake.url, 'ws://ha.example.test:8123/api/websocket');
  ws.message({ type: 'auth_required' });
  ws.message({ type: 'auth_ok' });
  ws.message({ id: 1, type: 'result', success: true, result: { id: 'non-admin', is_admin: false, is_owner: true } });
  await rejectsStatus(result, 403);
  assert.equal(ws.closed, true);
});

test('malformed or absent token is rejected before opening a socket', async () => {
  const fake = socketFor();
  await rejectsStatus(verifyHaAdmin('https://ha.example.test', 'short', fake), 401);
  await rejectsStatus(verifyHaAdmin('https://ha.example.test', undefined, fake), 401);
  assert.equal(FakeEventTarget.instances.length, 0);
});

test('HA auth_invalid response returns 401 and closes the socket', async () => {
  const fake = socketFor();
  const result = verifyHaAdmin('https://ha.example.test', TOKEN, { ...fake, timeoutMs: 1000 });
  const ws = fake.socket;
  ws.message({ type: 'auth_required' });
  ws.message({ type: 'auth_invalid' });
  await rejectsStatus(result, 401);
  assert.equal(ws.closed, true);
});

test('WebSocket error and premature close report HA verification unavailable', async t => {
  for (const event of ['error', 'close']) {
    await t.test(event, async () => {
      const fake = socketFor();
      const result = verifyHaAdmin('https://ha.example.test', TOKEN, { ...fake, timeoutMs: 1000 });
      fake.socket.dispatch(event);
      await rejectsStatus(result, 503);
      assert.equal(fake.socket.closed, true);
    });
  }
});

test('verification timeout returns 503 and closes the socket', async () => {
  const fake = socketFor();
  const result = verifyHaAdmin('https://ha.example.test', TOKEN, { ...fake, timeoutMs: 5 });
  await rejectsStatus(result, 503);
  assert.equal(fake.socket.closed, true);
});

test('unexpected WebSocket protocol message fails closed', async () => {
  const fake = socketFor();
  const result = verifyHaAdmin('https://ha.example.test', TOKEN, { ...fake, timeoutMs: 1000 });
  const ws = fake.socket;
  ws.message({ type: 'auth_required' });
  ws.message({ type: 'auth_ok' });
  ws.message({ type: 'event', event: { type: 'something_else' } });
  await rejectsStatus(result, 503);
  assert.equal(ws.closed, true);
});

test('failed, mismatched, or malformed current-user proof is denied', async t => {
  const cases = [
    ['failed result', { id: 1, type: 'result', success: false, result: { id: 'owner', is_admin: true } }, 403],
    ['wrong id is a protocol failure', { id: 2, type: 'result', success: true, result: { id: 'owner', is_admin: true } }, 503],
    ['missing admin flag', { id: 1, type: 'result', success: true, result: { id: 'owner' } }, 403],
  ];
  for (const [name, reply, expectedStatus] of cases) {
    await t.test(name, async () => {
      const fake = socketFor();
      const result = verifyHaAdmin('https://ha.example.test', TOKEN, { ...fake, timeoutMs: 1000 });
      const ws = fake.socket;
      ws.message({ type: 'auth_required' });
      ws.message({ type: 'auth_ok' });
      ws.message(reply);
      await rejectsStatus(result, expectedStatus);
      assert.equal(ws.closed, true);
    });
  }
});
