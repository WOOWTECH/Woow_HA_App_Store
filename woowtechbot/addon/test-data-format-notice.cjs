'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');
const { dataFormatNotice } = require('./data-format-notice.cjs');

const made = [];
test.after(() => { for (const dir of made) fs.rmSync(dir, { recursive: true, force: true }); });

function folder(files) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'format-notice-'));
  made.push(dir);
  for (const [name, text] of Object.entries(files)) fs.writeFileSync(path.join(dir, name), text);
  return dir;
}

test('says there is no way back before the first start on data an earlier version left', () => {
  const dir = folder({ 'bots.json': '{}', 'config.json': '{}' });
  const lines = dataFormatNotice(dir);
  assert.equal(lines.length, 2);
  assert.match(lines[0], /^data format: .* earlier versions cannot read it afterwards .* only way back is a Home Assistant backup/);
  assert.match(lines[1], /^資料格式：.*唯一的退路是更新前建立的 Home Assistant 備份/);
  assert(lines.every(line => line.includes(dir)));
});

test('says it for a marker that holds the first format too', () => {
  assert.equal(dataFormatNotice(folder({ 'bots.json': '{}', 'data-format.json': '{"format":1,"writtenBy":"0.1.169"}' })).length, 2);
});

test('is silent once this version has converted the data', () => {
  for (const format of [2, 3]) {
    assert.deepEqual(dataFormatNotice(folder({ 'bots.json': '{}', 'data-format.json': JSON.stringify({ format, writtenBy: '0.1.207' }) })), []);
  }
  assert.deepEqual(dataFormatNotice(folder({ 'bots.json': '{}', 'data-format.json': '﻿{"format":2}' })), []);
});

test('is silent on a new install, which has no data to convert', () => {
  assert.deepEqual(dataFormatNotice(path.join(os.tmpdir(), 'format-notice-none-' + process.pid)), []);
  assert.deepEqual(dataFormatNotice(folder({})), []);
});

test('leaves a marker it cannot read to the server, which refuses it before touching a file', () => {
  for (const text of ['', '{', 'null', '{"format":"2"}', '{"format":0}', '{"format":1.5}']) {
    assert.deepEqual(dataFormatNotice(folder({ 'bots.json': '{}', 'data-format.json': text })), [], text);
  }
});

test('never throws, whatever the path is', () => {
  const file = path.join(folder({ 'a': 'x' }), 'a');
  for (const value of [file, '', undefined, null, 42]) assert.deepEqual(dataFormatNotice(value), []);
});
