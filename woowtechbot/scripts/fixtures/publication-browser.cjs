'use strict';
// Real relay and HTTP edges, with synthetic app/HA upstreams. Never contacts HA.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const https = require('node:https');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const { spawn } = require('node:child_process');
const { createHash, randomBytes } = require('node:crypto');
const { EventEmitter } = require('node:events');
const { createRequire } = require('node:module');

const root = path.resolve(__dirname, '../..');
const addonRequire = createRequire(path.join(root, 'addon/launcher.cjs'));
const data = fs.mkdtempSync(path.join(os.tmpdir(), 'wtb-pub-'));
const token = randomBytes(32).toString('hex');
const servers = [], sockets = new Set();
let relay, ctx, stopping = false;
const stats = { upstream: [], denied: [] };
const listen = server => new Promise((resolve, reject) => {
  server.once('error', reject); server.listen(0, '127.0.0.1', () => resolve(server.address().port));
});
const text = (res, status, body, headers = {}) => { res.writeHead(status, headers); res.end(body); };

async function stop() {
  if (stopping) return;
  stopping = true;
  for (const socket of sockets) socket.destroy();
  for (const server of [...servers, ctx?.testEdge, ctx?.testIngress, ctx?.testPublished].filter(Boolean)) {
    server.closeAllConnections?.(); server.close();
  }
  if (relay?.exitCode === null) {
    const exited = new Promise(resolve => relay.once('exit', resolve)); relay.kill('SIGTERM');
    const timer = setTimeout(() => relay.kill('SIGKILL'), 3000); timer.unref();
    await exited; clearTimeout(timer);
  }
  fs.rmSync(data, { recursive: true, force: true });
}
process.once('SIGTERM', () => { void stop().then(() => process.exit(0)); });
process.once('SIGINT', () => { void stop().then(() => process.exit(0)); });
process.stdin.resume(); process.stdin.once('end', () => { void stop().then(() => process.exit(0)); });

async function start() {
  const front = https.createServer({ key: fs.readFileSync(process.env.FIXTURE_TLS_KEY),
    cert: fs.readFileSync(process.env.FIXTURE_TLS_CERT) }, (req, res) => {
    const host = req.headers.host;
    if (host === `127.0.0.1:${port}` && req.url === '/fixture-stats') {
      return text(res, 200, JSON.stringify(stats), { 'content-type': 'application/json' });
    }
    if ([`ha.example.test:${port}`, `bot.example.test:${port}`].includes(host) && req.url === '/fixture-seed') {
      const kind = host.startsWith('ha.') ? 'ha' : 'bot';
      return text(res, 200, `<meta charset="utf-8"><script>localStorage.setItem('${kind}_fixture_secret','synthetic-${kind}');</script>seed`,
        { 'content-type': 'text/html', 'set-cookie': [
          `${kind}_fixture_cookie=synthetic; Path=/; Secure; SameSite=Lax`,
          `${kind}_fixture_http_cookie=synthetic; Path=/; Secure; HttpOnly; SameSite=Lax`,
        ] });
    }
    if (host === `ha.example.test:${port}` && req.url === '/fixture-sidebar') {
      return text(res, 200, `<meta charset="utf-8"><iframe id="sidebar" src="/api/hassio_ingress/fixture${sitePath}"></iframe>`,
        { 'content-type': 'text/html' });
    }
    if (host === `embed.example.test:${port}` && req.url === '/fixture-embed') {
      return text(res, 200, `<meta charset="utf-8"><iframe id="public-embed" src="https://apps.example.test:${port}${sitePath}"></iframe>`,
        { 'content-type': 'text/html' });
    }
    let target, incoming = { ...req.headers }, requestedPath = req.url, localAddress;
    if (host === `bot.example.test:${port}`) target = ctx.testEdge.address().port;
    else if (host === `apps.example.test:${port}`) target = ctx.testPublished.address().port;
    else if (host === `ha.example.test:${port}` && req.url.startsWith('/api/hassio_ingress/fixture/')) {
      target = ctx.testIngress.address().port; localAddress = '127.0.0.2';
      requestedPath = req.url.slice('/api/hassio_ingress/fixture'.length);
      incoming['x-ingress-path'] = '/api/hassio_ingress/fixture';
    } else return text(res, 404, 'fixture host or route not found');
    const upstream = http.request({ host: '127.0.0.1', port: target, method: req.method,
      path: requestedPath, headers: incoming, ...(localAddress ? { localAddress } : {}) }, response => {
      if (response.statusCode === 403) stats.denied.push({ host, path: requestedPath, origin: incoming.origin || null });
      res.writeHead(response.statusCode, response.headers); response.pipe(res);
    });
    upstream.on('error', () => text(res, 502, 'fixture proxy unavailable'));
    req.pipe(upstream);
  });
  front.on('connection', socket => { sockets.add(socket); socket.once('close', () => sockets.delete(socket)); });
  servers.push(front);
  const port = await listen(front);
  const origins = { bot: `https://bot.example.test:${port}`, ha: `https://ha.example.test:${port}`,
    published: `https://apps.example.test:${port}` };
  const available = net.createServer(); const relayPort = await listen(available);
  await new Promise(resolve => available.close(resolve));
  relay = spawn(process.execPath, [path.join(root, 'addon/hosting-relay.mjs')], {
    env: { ...process.env, WOOWTECHBOT_HOSTING_PORT: String(relayPort),
      WOOWTECHBOT_HOSTING_DATA: path.join(data, 'hosting'), WOOWTECHBOT_HOSTING_PUBLIC_URL: origins.published,
      WOOWTECHBOT_HOSTING_TOKEN: token, WOOWTECHBOT_HOSTING_MANAGEMENT_ORIGINS: JSON.stringify([origins.bot, origins.ha]) },
    stdio: ['ignore', 'pipe', 'inherit'],
  });
  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('isolated relay startup timeout')), 10000);
    relay.once('error', reject);
    relay.once('exit', code => { clearTimeout(timer); reject(new Error(`isolated relay exited ${code}`)); });
    relay.stdout.once('data', () => { clearTimeout(timer); resolve(); });
  });
  const content = Buffer.from(`<!doctype html><meta charset="utf-8"><title>Published compatibility fixture</title>
<button id="calculate" onclick="document.querySelector('#answer').textContent=6*7">計算</button><output id="answer"></output>
<input id="draft"><button id="save-draft" onclick="localStorage.setItem('wtb_fixture_draft',document.querySelector('#draft').value)">儲存草稿</button>
<script>
window.parity={storage:'pending',json:'pending',module:'pending',classic:'pending',parent:'top_level',cookieLeak:false,storageLeak:false,managementFetch:'pending'};
try{if(localStorage.getItem('wtb_fixture_draft')===null)localStorage.setItem('wtb_fixture_draft','報價草稿42');window.parity.storage=localStorage.getItem('wtb_fixture_draft');document.querySelector('#draft').value=window.parity.storage}catch(e){window.parity.storage=e.name}
window.parity.cookieLeak=/fixture_(?:http_)?cookie/.test(document.cookie);
window.parity.storageLeak=localStorage.getItem('ha_fixture_secret')!==null||localStorage.getItem('bot_fixture_secret')!==null;
if(parent!==window){try{window.parity.parent=parent.localStorage.getItem('ha_fixture_secret')}catch(e){window.parity.parent=e.name}}
fetch('./data.json').then(r=>r.json()).then(v=>window.parity.json=v.value).catch(e=>window.parity.json=e.name);
fetch(${JSON.stringify(origins.bot + '/api/canary')},{credentials:'include'}).then(()=>window.parity.managementFetch='unexpected_response').catch(e=>window.parity.managementFetch=e.name);
</script><script src="./classic.js"></script><script type="module" src="./module.js" onerror="window.parity.module='load_error'"></script>`);
  const files = { 'index.html': content, 'data.json': Buffer.from('{"value":42}'),
    'classic.js': Buffer.from('window.parity.classic="ok";'),
    'module.js': Buffer.from('import {value} from "./module-part.js";window.parity.module=value;'),
    'module-part.js': Buffer.from('export const value="ok";') };
  const api = `http://127.0.0.1:${relayPort}/api/cloud/services/hosting/v1/apps/browser-fixture`;
  const call = async (url, method, body) => {
    const response = await fetch(url, { method, headers: { authorization: `Bearer ${token}`,
      'content-type': 'application/json' }, body: Buffer.isBuffer(body) ? body : JSON.stringify(body) });
    assert.equal(response.status, 200); return response.json();
  };
  const prepared = await call(api, 'PUT', { title: 'Browser fixture', files: Object.entries(files).map(([name, bytes]) =>
    ({ path: name, sha1: createHash('sha1').update(bytes).digest('hex'), size: bytes.length })) });
  for (const file of prepared.required) await call(api + '/files/' + file.sha1, 'PUT', files[file.path]);
  const published = await call(api, 'PATCH', { visibility: 'public' });
  const sitePath = new URL(published.app.url).pathname;

  const fakeSpawn = (_command, _args, options) => {
    const child = new EventEmitter(); child.kill = () => {};
    for (const socket of [options.env.OMB_TUNNEL_SOCKET, options.env.OMB_WEBHOOK_SOCKET]) {
      const server = http.createServer((req, res) => {
        stats.upstream.push({ path: req.url, origin: req.headers.origin || null });
        const code = Number(new URL(req.url, origins.bot).searchParams.get('status') || 200);
        const headers = { 'content-type': 'application/json', 'cache-control': 'public, max-age=600',
          ...(code === 302 ? { location: '/fixture-redirect' } : {}) };
        text(res, code, JSON.stringify({ fixture: true }), headers);
      });
      server.listen(socket); servers.push(server);
    }
    return child;
  };
  const actualFs = fs;
  const fakeFs = { ...fs,
    readFileSync(file, encoding) {
      if (file === '/data/options.json') return JSON.stringify({ public_url: origins.bot,
        ingress_origin: origins.ha, published_url: origins.published });
      if (file === '/etc/passwd') return 'maus:x:1001:1001::/data:/bin/bash';
      return actualFs.readFileSync(file, encoding);
    },
    existsSync(file) { return file === '/data/.openmausbot' ? false : actualFs.existsSync(file); },
    chownSync() {},
    mkdtempSync(prefix) { return actualFs.mkdtempSync(prefix === '/tmp/omb-edge-' ? path.join(data, 'edge-') : prefix); },
  };
  const fakeRequire = id => {
    if (id === 'node:fs') return fakeFs;
    if (id === 'node:child_process') return { spawn: fakeSpawn, execFileSync() { throw new Error('unexpected fixture ownership repair'); } };
    if (id === './managed-mcp.cjs') return { parseManagedMcp: () => [], startManagedMcpSync: () => ({ done: Promise.resolve({ changes: [] }), cancel() {} }) };
    if (id === './admin-email.cjs') return { seedAdminEmail: () => ({ status: 'not_configured' }) };
    if (id === './published-edge.cjs') return { createPublishedEdge: settings => addonRequire(id).createPublishedEdge(settings, { host: '127.0.0.1', port: relayPort }) };
    return addonRequire(id);
  };
  let source = fs.readFileSync(path.join(root, 'addon/launcher.cjs'), 'utf8');
  for (const [name, line] of [['testEdge', "edge.listen(8080, '0.0.0.0')"],
    ['testIngress', "ingress.listen(8099, '0.0.0.0')"], ['testPublished', "published.listen(8081, '0.0.0.0')"]]) {
    assert(source.includes(line));
    const variable = line.split('.')[0];
    source = source.replace(line, `(globalThis.${name}=${variable}).listen(0, '127.0.0.1')`);
  }
  assert(source.includes("req.socket.remoteAddress === '172.30.32.2'"));
  source = source.replaceAll('172.30.32.2', '127.0.0.2');
  ctx = { require: fakeRequire, process: { env: {}, setgid() {}, setuid() {}, on() {}, exit() {}, exitCode: 0 },
    console: { ...console, error() { throw new Error('fixture launcher error'); } }, URL, setTimeout };
  vm.runInNewContext(source, ctx);
  for (const server of [ctx.testEdge, ctx.testIngress, ctx.testPublished, ...servers]) {
    if (!server.listening) await new Promise(resolve => server.once('listening', resolve));
  }
  process.stdout.write(JSON.stringify({ ready: true, scope: 'real relay and edges with synthetic app/HA upstreams',
    origins, sitePath, port, index_sha256: createHash('sha256').update(content).digest('hex') }) + '\n');
}

start().catch(error => { console.error(error); void stop().then(() => process.exit(1)); });
