import http from 'node:http';
import net from 'node:net';
import authFixture from './ha-auth-fixture.cjs';

const listenHost = process.env.LISTEN_HOST ?? '0.0.0.0';
const listenPort = Number(process.env.LISTEN_PORT ?? '8123');
const haOrigin = new URL(process.env.HA_ORIGIN ?? 'http://ha.test:8123');
const ingressPath = process.env.INGRESS_PATH ?? '/api/hassio_ingress/openmausbot-e2e-token';
const addonHost = process.env.ADDON_HOST ?? 'openmausbot';
const addonPort = Number(process.env.ADDON_PORT ?? '8099');

if (!ingressPath.startsWith('/') || ingressPath.endsWith('/')) {
  throw new Error('INGRESS_PATH must start with / and must not end with /');
}

function isExpectedHost(req) {
  return req.headers.host === haOrigin.host;
}

function ingressTarget(rawUrl) {
  const url = new URL(rawUrl, haOrigin);
  if (url.pathname !== ingressPath && !url.pathname.startsWith(`${ingressPath}/`)) return null;
  const strippedPath = url.pathname.slice(ingressPath.length) || '/';
  return `${strippedPath}${url.search}`;
}

function proxyHeaders(req) {
  const headers = { ...req.headers };
  delete headers.connection;
  delete headers['content-length'];
  headers.host = haOrigin.host;
  headers['x-ingress-path'] = ingressPath;
  headers['x-hass-source'] = 'simulated-supervisor-e2e';
  return headers;
}

const server = http.createServer((req, res) => {
  if (!isExpectedHost(req)) {
    res.writeHead(421, { 'content-type': 'text/plain' });
    res.end('unexpected Host; use configured HA_ORIGIN\n');
    return;
  }

  if (req.url === '/healthz') {
    res.writeHead(200, { 'content-type': 'text/plain' });
    res.end('ok\n');
    return;
  }

  if (req.url === '/dashboard') {
    const src = `${ingressPath}/`;
    res.writeHead(200, {
      'content-type': 'text/html; charset=utf-8',
      'cache-control': 'no-store',
    });
    res.end(`<!doctype html><meta charset="utf-8"><title>Simulated HA</title>
      ${process.env.PAIRING_AUTH_FIXTURE === '1' ? authFixture.dashboard : ''}
      <h1>Simulated Home Assistant</h1>
      <iframe id="addon" title="OpenMausBot" src="${src}" style="width:100%;height:600px"></iframe>
      <script>
        fetch('${ingressPath}/api/config').then(response => {
          document.documentElement.dataset.unpairedStatus = String(response.status);
        }).catch(error => { document.documentElement.dataset.unpairedError = error.message; });
      </script>`);
    return;
  }

  const target = ingressTarget(req.url);
  if (target === null) {
    res.writeHead(404, { 'content-type': 'text/plain' });
    res.end('simulated Supervisor route not found\n');
    return;
  }

  const upstream = http.request({
    host: addonHost,
    port: addonPort,
    localAddress: process.env.ADDON_LOCAL_ADDRESS || undefined,
    method: req.method,
    path: target,
    headers: proxyHeaders(req),
  }, upstreamRes => {
    res.writeHead(upstreamRes.statusCode ?? 502, upstreamRes.statusMessage, upstreamRes.headers);
    upstreamRes.pipe(res);
  });
  upstream.on('error', error => {
    if (!res.headersSent) res.writeHead(502, { 'content-type': 'text/plain' });
    res.end(`simulated Supervisor upstream error: ${error.message}\n`);
  });
  req.pipe(upstream);
});

server.on('upgrade', (req, client, head) => {
  if (process.env.PAIRING_AUTH_FIXTURE === '1' && isExpectedHost(req) && req.url === '/api/websocket') {
    authFixture.upgrade(req, client); return;
  }
  const target = isExpectedHost(req) ? ingressTarget(req.url) : null;
  if (target === null) {
    client.end('HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\n');
    return;
  }
  const upstream = net.connect({ port: addonPort, host: addonHost,
    localAddress: process.env.ADDON_LOCAL_ADDRESS || undefined }, () => {
    let request = `${req.method} ${target} HTTP/${req.httpVersion}\r\n`;
    const headers = proxyHeaders(req);
    headers.connection = 'Upgrade';
    for (const [name, value] of Object.entries(headers)) request += `${name}: ${value}\r\n`;
    upstream.write(`${request}\r\n`);
    if (head.length) upstream.write(head);
    client.pipe(upstream).pipe(client);
  });
  upstream.on('error', () => client.destroy());
  client.on('error', () => upstream.destroy());
});

server.listen(listenPort, listenHost, () => {
  console.log(JSON.stringify({ event: 'ready', haOrigin: haOrigin.origin, ingressPath, listenPort }));
});
