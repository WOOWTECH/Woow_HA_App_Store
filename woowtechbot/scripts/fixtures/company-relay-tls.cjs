'use strict';
// Test transport only: HTTPS loopback -> SSH Unix socket -> real isolated Odoo.
const fs = require('node:fs');
const http = require('node:http');
const https = require('node:https');
const server = https.createServer({ key: fs.readFileSync('/fixture/tls/key.pem'), cert: fs.readFileSync('/fixture/tls/cert.pem') }, (req, res) => {
  if (req.url !== '/api/woowtechbot/signin-mail' || req.method !== 'POST') {
    res.writeHead(404); res.end(); req.resume(); return;
  }
  const size = Number(req.headers['content-length']);
  if (!Number.isInteger(size) || size < 1 || size > 4096) {
    res.writeHead(413); res.end(); req.resume(); return;
  }
  const upstream = http.request({ socketPath: '/fixture/relay.sock', path: req.url, method: 'POST', timeout: 20000,
    headers: { 'content-type': 'application/json', 'content-length': String(size), host: 'platform.test', authorization: req.headers.authorization || '' } }, response => {
    res.writeHead(response.statusCode, { 'content-type': 'application/json', 'cache-control': 'no-store' });
    response.pipe(res);
  });
  upstream.on('timeout', () => upstream.destroy());
  upstream.on('error', () => { if (!res.headersSent) res.writeHead(502); res.end('{}'); });
  req.pipe(upstream);
});
server.listen(8444, '127.0.0.1');
process.on('SIGTERM', () => { server.closeAllConnections(); server.close(); });
