const assert = require('node:assert/strict');
const { test } = require('node:test');
const { readFileSync } = require('node:fs');
const vm = require('node:vm');
const { completeAudioReport } = require('./fixtures/audio-download-acceptance.cjs');

function report() {
  const formats = {};
  for (const [ext, mime] of Object.entries({ wav: 'audio/wav', mp3: 'audio/mpeg', m4a: 'audio/mp4', ogg: 'audio/ogg', flac: 'audio/flac', aac: 'audio/aac', opus: 'audio/opus' })) {
    formats[ext] = { uploadStatus: 201, downloadStatus: 200, mime, noStore: true, exactBytes: true, rangeStatus: 206, rangeExact: true, unauthDenied: true, deleteStatus: 200 };
  }
  return { formats };
}

test('requires every audio format, canonical MIME and private caching', () => {
  assert.equal(completeAudioReport(report()), true);
  for (const ext of Object.keys(report().formats)) {
    for (const [key, value] of Object.entries({ uploadStatus: 500, downloadStatus: 404, mime: 'application/octet-stream', noStore: false, exactBytes: false, rangeStatus: 200, rangeExact: false, unauthDenied: false, deleteStatus: 500 })) {
      const result = report();
      result.formats[ext][key] = value;
      assert.equal(completeAudioReport(result), false, `${ext}: ${key}`);
    }
    const missing = report();
    delete missing.formats[ext];
    assert.equal(completeAudioReport(missing), false, `missing ${ext}`);
  }
});

test('empty, partial, unexpected and errored results fail closed', () => {
  assert.equal(completeAudioReport({}), false);
  assert.equal(completeAudioReport({ formats: {} }), false);
  const unexpected = report();
  unexpected.formats.txt = unexpected.formats.wav;
  assert.equal(completeAudioReport(unexpected), false);
  assert.equal(completeAudioReport({ ...report(), error: { type: 'Error' } }), false);
});

test('a fixture transport failure writes a private failure report and fails the process', async () => {
  const fakeProcess = {};
  const writes = [];
  const mainModule = { exports: {} };
  const fakeRequire = name => name === 'node:fs'
    ? { writeFileSync: (...args) => writes.push(args) } : require(name);
  fakeRequire.main = mainModule;
  await vm.runInNewContext(readFileSync(require.resolve('./fixtures/audio-download-acceptance.cjs'), 'utf8'), {
    require: fakeRequire, module: mainModule, process: fakeProcess, AbortSignal,
    console: { log() {} },
    fetch: async () => ({ ok: true, json: async () => ({}) }),
  });
  assert.equal(fakeProcess.exitCode, 1);
  assert.equal(writes.length, 1);
  assert.equal(writes[0][0], '/results/audio-download.json');
  assert.equal(writes[0][2].mode, 0o600);
  assert.equal(JSON.parse(writes[0][1]).complete, false);
});
