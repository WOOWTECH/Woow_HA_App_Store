// Exercise the shipped filters with real nginx, without building a container or
// starting any plugin. Only the peers, upstream endpoints and paths are local.
import assert from 'node:assert/strict';
import { execFileSync, spawn, spawnSync } from 'node:child_process';
import { once } from 'node:events';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { setTimeout as delay } from 'node:timers/promises';

const root = path.resolve(import.meta.dirname, '..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
const nginx = process.env.NGINX_BIN || 'nginx';
const skip = !process.env.NGINX_BIN && spawnSync(nginx, ['-v']).error?.code === 'ENOENT'
  && 'nginx is not installed';
const prefix = '/api/hassio_ingress/abcdefghijklmnop';
const sidebar = `<link rel="stylesheet" href="${prefix}/_woow/od-plugins.css"><script defer src="${prefix}/_woow/od-plugins.js"></script>`;
const shell = read('tests/fixtures/upstream-response.html');
const csp = "default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'";

async function startProxy(t, handle) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ha-nav-'));
  const upstream = http.createServer(handle).listen(0, '127.0.0.1');
  let child;
  t.after(async () => {
    if (child?.kill()) await once(child, 'exit');
    upstream.close();
    fs.rmSync(dir, { recursive: true, force: true });
  });
  await once(upstream, 'listening');
  const backend = `127.0.0.1:${upstream.address().port}`;
  const probe = http.createServer().listen(0, '127.0.0.1');
  await once(probe, 'listening');
  const port = probe.address().port;
  await new Promise(resolve => probe.close(resolve));

  fs.writeFileSync(path.join(dir, 'back-link.conf'),
    'set $ha_return_path "/app/local_woow_ha_opendesign";\nset $ha_return_label "← 返回 OpenDesign";\n');
  for (const file of ['nginx.conf', 'paseo-setup.conf', 'paseo-proxy.conf']) {
    const config = read('rootfs/etc/nginx/' + file)
      .replace('listen 8099 default_server;', `listen 127.0.0.1:${port} default_server;`)
      .replaceAll('allow 172.30.32.2;', 'allow 127.0.0.2;')
      .replaceAll('/tmp/ha-opendesign-nginx', dir)
      .replace('/etc/nginx/mime.types', process.env.NGINX_MIME_TYPES || '/etc/nginx/mime.types')
      .replaceAll('/etc/nginx/paseo-', dir + '/paseo-')
      .replace('/run/ha-opendesign-return/back-link.conf', dir + '/back-link.conf')
      .replaceAll('/opt/ha-opendesign/', root + '/rootfs/opt/ha-opendesign/')
      .replaceAll(/proxy_pass http:\/\/127\.0\.0\.1:(?:7456|7681);/g, `proxy_pass http://${backend};`)
      .replace('unix:/run/ha-opendesign-mcp/admin.sock:/', backend + '/')
      .replace('unix:/run/ha-opendesign-paseo/bridge.sock', backend);
    fs.writeFileSync(path.join(dir, file), config);
  }
  const args = ['-p', dir + '/', '-e', 'stderr', '-c', path.join(dir, 'nginx.conf')];
  execFileSync(nginx, [...args, '-t'], { stdio: 'pipe' });
  child = spawn(nginx, args);
  t.diagnostic(`fixture=${dir} node=${process.pid} nginx=${child.pid}`);
  let log = '';
  child.stderr.on('data', data => { log += data; });

  const send = (route, headers = {}, localAddress = '127.0.0.2') => new Promise((resolve, reject) => {
    http.get({
      host: '127.0.0.1', port, path: route, localAddress, agent: false,
      headers: { 'X-Ingress-Path': prefix, ...headers },
    }, res => {
      let body = '';
      res.setEncoding('utf8');
      res.on('data', data => { body += data; });
      res.on('end', () => resolve({ status: res.statusCode, headers: res.headers, body }));
    }).on('error', reject);
  });
  for (let n = 0; ; n++) {
    try { await send('/console'); return send; }
    catch (error) {
      if (n === 100 || child.exitCode !== null) throw Error(log || error.message);
      await delay(20);
    }
  }
}

test('HA plugin navigation', { skip }, async t => {
  const mcp = read('mcp-runtime/vendor/packages/mcp-admin-ui/src/index.html');
  const paseo = execFileSync('tar', ['-xOzf', path.join(root, 'paseo-runtime/package.tgz'), 'package/ui/setup.html'], { encoding: 'utf8' });
  const ttyd = '<html><head><script src="/console/app.js"></script></head><body></body></html>';
  const chunk = 'const page = "<head></HEAD>", base = "/_next/static/", icon = `/agent-icons/demo.svg`;';
  const send = await startProxy(t, (req, res) => {
    res.setHeader('Content-Security-Policy', csp);
    res.setHeader('X-Test-Origin', req.headers.origin ?? 'absent');
    res.setHeader('X-Test-Host', req.headers.host);
    res.setHeader('X-Test-Upgrade', req.headers.upgrade ?? 'absent');
    if (req.url.endsWith('?error')) res.statusCode = 403;
    res.setHeader('Content-Type', 'text/html; charset=utf-8');
    if (req.url.endsWith('/chunk.js')) {
      res.setHeader('Content-Type', 'text/javascript');
      return res.end(chunk);
    }
    const mount = req.headers['x-ingress-path'];
    if (mount?.endsWith('/mcp-admin') && !req.url.startsWith('/api/')) {
      return res.end(mcp.replaceAll('__MCP_UI_BASE__', mount));
    }
    if (req.url.startsWith('/paseo/setup')) {
      return res.end(paseo.replaceAll('/paseo/assets/', mount + '/paseo/assets/').replace('href="/plugins"', `href="${mount}/plugins"`));
    }
    res.end(req.url === '/console/' ? ttyd : shell);
  });

  await t.test('the SPA loads navigation after both HA bridges, with one prefix on every asset', async () => {
    const expected = read('tests/fixtures/ingress-response.html');
    for (const route of ['/settings/omnigent', '/', '/plugins?tab=personal', '/settings/', '/projects',
      '/projects/p/conversations/c/files/design.html', '/design-systems/create', '/marketplace/example']) {
      const page = await send(route);
      assert.equal(page.status, 200, route);
      assert.equal(page.headers['content-security-policy'], csp);
      assert.equal(page.body, expected, route);
    }
  });

  await t.test('API, project previews, exports and arbitrary HTML pass through byte for byte', async () => {
    for (const route of ['/api/projects/p/raw/index.html', '/api/projects/p/preview/scope/index.html',
      '/api/projects/p/export/html', '/api/plugin-previews/p/index.html', '/api/integrations/omnigent/status',
      '/frames/p.html', '/artifacts/p.html', '/projects/p/preview/index.html', '/unknown.html',
      '/settings/omnigent/extra', '/plugins/example/preview', '/_next/static/example.html']) {
      const page = await send(route);
      assert.equal(page.status, 200, route);
      assert.equal(page.body, shell, route);
    }
  });

  await t.test('ttyd, authorized MCP pages and both Paseo URLs keep their own URL handling and CSP', async () => {
    const admin = mcp.replaceAll('__MCP_UI_BASE__', prefix + '/mcp-admin');
    const setup = paseo.replaceAll('/paseo/assets/', prefix + '/paseo/assets/')
      .replace('href="/plugins" class="back-link">← 返回外掛', 'href="/app/local_woow_ha_opendesign" class="ha-return">← 返回 OpenDesign');
    const pages = [
      ['/console/', ttyd.replace('/console/', prefix + '/console/')],
      ...['', 'overview', 'backend', 'tools', 'access', 'diagnostics'].map(name => ['/mcp-admin/' + name, admin]),
      ['/paseo/setup', setup], ['/paseo/setup/', setup],
    ];
    for (const [route, expected] of pages) {
      const page = await send(route);
      assert.equal(page.status, 200, route);
      assert.equal(page.headers['content-security-policy'], csp);
      assert.equal(page.body, expected.replace('</head>', sidebar + '</head>'), route);
    }
    for (const route of ['/console/ws', '/console/token', '/mcp-admin/api/capabilities', '/api/paseo-bridge']) {
      assert.equal((await send(route)).body, shell, route);
    }
  });

  await t.test('only the two navigation files are served as no-store assets behind the HA peer ACL', async () => {
    for (const [name, type] of [['od-plugins.js', 'application/javascript'], ['od-plugins.css', 'text/css']]) {
      const route = '/_woow/' + name;
      const asset = await send(route);
      assert.equal(asset.status, 200);
      assert.equal(asset.headers['content-type'], type, route);
      assert.equal(asset.headers['cache-control'], 'no-store');
      assert.equal(asset.body, read('rootfs/opt/ha-opendesign/' + name));
      assert.equal((await send(route, { 'X-Forwarded-For': '172.30.32.2' }, '127.0.0.3')).status, 403);
    }
    assert.equal((await send('/_woow/headless-entry.mjs')).body, shell);
  });

  await t.test('Next still gets URL rewrites but HTML templates inside scripts get no injected tags', async () => {
    const result = await send('/_next/static/chunks/chunk.js');
    assert.equal(result.body, chunk.replace('/_next/', prefix + '/_next/').replace('/agent-icons/', prefix + '/agent-icons/'));
    assert.equal((await send('/api/projects/p/raw/chunk.js')).body, chunk);
    assert.equal((await send('/mcp-admin/assets/chunk.js')).body, chunk);
  });

  await t.test('rejected and unscoped requests never receive plugin navigation', async () => {
    for (const route of ['/console/', '/mcp-admin/', '/settings/omnigent', '/paseo/setup']) {
      const denied = await send(route + '?error');
      assert.equal(denied.status, 403, route);
      assert.doesNotMatch(denied.body, /od-plugins/);
      const invalid = await send(route, { 'X-Ingress-Path': prefix + '/../invalid' });
      assert.doesNotMatch(invalid.body, /od-plugins|invalid/);
      if (route === '/paseo/setup') assert.equal(invalid.status, 403);
    }
    for (const route of ['/paseo/setup', '/mcp-admin/tools']) {
      assert.equal((await send(route, {}, '127.0.0.1')).status, 403);
    }
  });

  await t.test('native Origin checks, ttyd Origin, host and upgrade headers are unchanged', async () => {
    for (const route of ['/settings/omnigent', '/api/integrations/omnigent/status']) {
      const result = await send(route, { Origin: 'https://other.test', 'Sec-Fetch-Site': 'cross-site' });
      assert.equal(result.headers['x-test-origin'], 'null');
      assert.equal(result.headers['x-test-host'], '127.0.0.1:7456');
    }
    const ws = await send('/console/ws', { Connection: 'Upgrade', Upgrade: 'websocket' });
    assert.equal(ws.headers['x-test-upgrade'], 'websocket');
    assert.equal(ws.headers['x-test-origin'], 'http://127.0.0.1:7681');
    assert.equal(ws.body, shell);
  });
});
