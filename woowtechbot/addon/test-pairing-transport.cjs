'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const { localPairing } = require('./pairing-portal.cjs');

test('interrupted and oversized owner responses reject promptly; later calls still work', async () => {
  let mode = 'aborted';
  const server = http.createServer((req, res) => {
    if (mode === 'aborted') {
      res.writeHead(200, { 'content-type': 'application/json', 'content-length': '100' });
      res.write('{');
      setImmediate(() => res.destroy());
    } else if (mode === 'oversized') {
      res.writeHead(200, { 'content-type': 'application/json' });
      res.end(JSON.stringify({ value: 'x'.repeat(300000) }));
    } else res.end('{"pairings":[]}');
  });
  // Only a test owner listener; do not replace an existing process on this port.
  await new Promise((resolve, reject) => { server.once('error', reject); server.listen(8799, '127.0.0.1', resolve); });
  try {
    for (const scenario of ['aborted', 'oversized']) {
      mode = scenario;
      let timer;
      try {
        await assert.rejects(Promise.race([
          localPairing('GET', '/api/auth/pairing'),
          new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('owner promise did not settle')), 1000); }),
        ]), error => error.status === 502, scenario);
      } finally { clearTimeout(timer); }
    }
    mode = 'valid';
    assert.deepEqual(await localPairing('GET', '/api/auth/pairing'), { status: 200, body: { pairings: [] } });
  } finally {
    server.closeAllConnections(); await new Promise(resolve => server.close(resolve));
  }
});
