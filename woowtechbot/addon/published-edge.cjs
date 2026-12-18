'use strict';
const http = require('node:http');

function createPublishedEdge(settings, upstream = { host: '127.0.0.1', port: 8788 }) {
  if (!settings?.origin || !settings.host) throw new Error('separate published origin is required');
  const server = http.createServer((req, res) => {
    const fail = (status, text) => { res.writeHead(status, {
      'content-type': 'text/plain; charset=utf-8', 'cache-control': 'no-store',
      'x-content-type-options': 'nosniff', ...(status === 405 ? { allow: 'GET, HEAD' } : {}),
    }); res.end(req.method === 'HEAD' ? undefined : text); };
    if (req.headers.host !== settings.host) return fail(421, 'Unexpected published hostname.');
    if (!['GET', 'HEAD'].includes(req.method)) return fail(405, 'Published files are read-only.');
    const pathname = req.url?.split('?')[0];
    if (pathname === '/woowtechbot-published-healthz') {
      res.writeHead(200, { 'content-type': 'text/plain', 'cache-control': 'no-store' });
      return res.end(req.method === 'HEAD' ? undefined : 'ok\n');
    }
    if (!/^\/published\/[a-f0-9]{24}(?:\/|$)/.test(pathname || '')) return fail(404, 'Not found.');
    // This origin only serves public files. In particular, never forward a
    // browser's Cookie, Authorization or user-controlled forwarding headers.
    const proxy = http.request({ ...upstream, method: req.method, path: req.url,
      headers: { host: settings.host, 'accept-encoding': 'identity' } }, response => {
      const headers = { ...response.headers };
      delete headers['set-cookie'];
      delete headers['access-control-allow-credentials'];
      res.writeHead(response.statusCode, headers);
      response.pipe(res);
    });
    proxy.on('error', () => { if (!res.headersSent) fail(502, 'Published files are unavailable.'); else res.destroy(); });
    req.on('aborted', () => proxy.destroy());
    res.on('close', () => { if (!res.writableEnded) proxy.destroy(); });
    proxy.setTimeout(30000, () => proxy.destroy());
    proxy.end();
  });
  server.on('upgrade', (_req, socket) => socket.end('HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\n'));
  return server;
}

module.exports = { createPublishedEdge };
