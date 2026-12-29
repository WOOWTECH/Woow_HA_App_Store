'use strict';
const fs = require('node:fs');
const http = require('node:http');
const { spawn, execFileSync } = require('node:child_process');
const path = require('node:path');
const { ingressOriginOption, requestIngressOrigin, rewriteHeaders, trustedIngressRequest } = require('./ingress-path.cjs');
const { PORTAL, createPortal } = require('./pairing-portal.cjs');
const { seedAdminEmail } = require('./admin-email.cjs');
const { mailSettings } = require('./mail-settings.cjs');
const { parseManagedMcp, startManagedMcpSync } = require('./managed-mcp.cjs');
const { rewriteAuthCacheHeaders } = require('./auth-cache.cjs');
const { publicationOption, managementOriginAllowed } = require('./publication-settings.cjs');
const { createPublishedEdge } = require('./published-edge.cjs');
const { androidPushSettings } = require('./android-push-settings.cjs');
const { serverName } = require('./server-name.cjs');
const { withoutSupervisorAccess } = require('./child-env.cjs');
const { dataFormatNotice } = require('./data-format-notice.cjs');
const { publicUrlOption } = require('./hosting-settings.cjs');
const { llmGatewaySettings } = require('./llm-gw-settings.cjs');
const { ENV: OPTION_NOTICES, decodeNotices, logLine, mergeNotices, notice } = require('./option-notices.cjs');

function start() {
  // Every option is optional (0.1.9); options.json can even be {}. A feature that is on but not
  // filled in, or filled in wrongly, stays off: one log line and a notice on the HA pairing page.
  // Only a broken image or data directory (no maus user, a symlinked data directory) stops here.
  const options = JSON.parse(fs.readFileSync('/data/options.json', 'utf8')) || {};
  const publicUrlSetting = publicUrlOption(options.public_url);
  const publicUrl = publicUrlSetting.url;
  const ingressSetting = ingressOriginOption(options.ingress_origin);
  const configuredIngressOrigin = ingressSetting.origin;
  const publicationSetting = publicationOption({ ...options, public_url: publicUrl });
  const publication = publicationSetting.settings;
  const managedMcp = parseManagedMcp(process.env.WOOWTECHBOT_MANAGED_MCP_JSON);
  const mail = mailSettings(options, process.env);
  const androidPush = androidPushSettings(options);
  const llmGateway = llmGatewaySettings(options);
  const hostingInternal = process.env.WOOWTECHBOT_HOSTING_INTERNAL_URL || '';
  if (hostingInternal && hostingInternal !== 'http://127.0.0.1:8788') throw new Error('invalid internal hosting relay URL');
  // supervisor.cjs has logged its own notices already; log only the ones found here.
  const inherited = decodeNotices(process.env[OPTION_NOTICES]);
  const local = [publicUrlSetting.notice, ingressSetting.notice, publicationSetting.notice, mail.notice, androidPush.notice,
    ...llmGateway.notices].filter(Boolean);
  const known = new Set(inherited.map(item => item.key));
  for (const item of mergeNotices(local)) if (!known.has(item.key)) console.warn(logLine(item));
  if (!configuredIngressOrigin) console.log('settings: ingress_origin is empty; the HA address is taken from each Ingress request');
  const user = fs.readFileSync('/etc/passwd', 'utf8').split('\n').find(line => line.startsWith('maus:'));
  if (!user) throw new Error('upstream maus user not found');
  const [, , uid, gid] = user.split(':');
  fs.chownSync('/data', Number(uid), Number(gid));
  const statePath = '/data/.openmausbot';
  if (fs.existsSync(statePath)) {
    const state = fs.lstatSync(statePath);
    if (state.isSymbolicLink() || !state.isDirectory()) throw new Error('invalid OpenMausBot data directory');
    if (state.uid !== Number(uid) || state.gid !== Number(gid)) {
      const entries = fs.readdirSync('/data').filter(name => name !== 'options.json').map(name => path.join('/data', name));
      if (entries.length) execFileSync('/usr/bin/chown', ['-Rh', `${uid}:${gid}`, '--', ...entries]);
    }
  }
  const run = fs.mkdtempSync('/tmp/omb-edge-');
  fs.chownSync(run, Number(uid), Number(gid));
  fs.chmodSync(run, 0o700);
  process.setgid(Number(gid));
  process.setuid(Number(uid));
  for (const line of dataFormatNotice(statePath)) console.log(line);
  // An address that is not one plain email is skipped (nobody is seeded): the first HA
  // administrator who pairs through the HA pairing page signs in as an administrator anyway.
  let seedStatus;
  let seedNotice = null;
  try { seedStatus = seedAdminEmail({ dataDir: statePath, email: options.first_admin_email }).status; }
  catch (error) {
    if (error?.code !== 'ERR_ADMIN_EMAIL_EMAIL') throw error;
    seedStatus = 'invalid-email';
    seedNotice = notice('first_admin_email', '首位管理員 email', '格式不對，已略過；從 HA 配對頁登入的管理員仍是管理員',
      'first_admin_email is not one plain email address; skipped');
    console.warn(logLine(seedNotice));
  }
  const notices = mergeNotices(inherited, local, [seedNotice].filter(Boolean));
  const mainSocket = path.join(run, 'http.sock');
  const hookSocket = path.join(run, 'hooks.sock');
  const childEnvironment = withoutSupervisorAccess(process.env);
  delete childEnvironment.WOOWTECHBOT_MANAGED_MCP_JSON;
  delete childEnvironment[OPTION_NOTICES];
  delete childEnvironment.WOOWTECH_ANDROID_PUSH;
  delete childEnvironment.WOOWTECH_ANDROID_PUSH_RELAY;
  delete childEnvironment.WOOWTECH_ANDROID_PUSH_CREDENTIAL;
  const env = { ...childEnvironment, ...mail.env, ...androidPush.env, HOME: '/data', OMB_DATA_DIR: '/data/.openmausbot',
    OMB_TUNNEL_SOCKET: mainSocket, OMB_WEBHOOK_SOCKET: hookSocket,
    OMB_PUBLIC_URL: publicUrl, OMB_WEBHOOK_PUBLIC_URL: publicUrl, OMB_CONTROL_PLANE_URL: '',
    OMB_SERVER_NAME: serverName(process.env),
    OMB_OPENAI_COMPAT_MAX_TOKENS: String(llmGateway.maxTokens) };
  const emailReady = mail.enabled;
  const portal = createPortal({ origin: configuredIngressOrigin?.origin || null, publicUrl,
    adminEmailConfigured: seedStatus !== 'invalid-email' && Boolean(String(options.first_admin_email || '').trim()), seedStatus, emailReady, notices });
  const child = spawn('node', ['/app/dist-server/server-launcher.js'], { cwd: '/app', env, stdio: 'inherit' });
  const headers = (req, isIngress) => {
    const site = isIngress ? requestIngressOrigin(req, configuredIngressOrigin) : null;
    const h = { ...req.headers };
    for (const k of Object.keys(h)) if (k === 'forwarded' || k.startsWith('x-forwarded-') || k === 'x-real-ip' || k === 'x-ingress-path' || k.startsWith('x-hass-') || k.startsWith('x-remote-user-') || k.startsWith('x-woow-')) delete h[k];
    h['x-forwarded-for'] = req.socket.remoteAddress || 'unknown';
    h['x-forwarded-proto'] = isIngress ? site.scheme : (publicUrl ? new URL(publicUrl).protocol.slice(0, -1) : 'http');
    h['x-forwarded-host'] = isIngress ? site.host : (req.headers.host || '');
    return h;
  };
  const upstream = (req, isIngress) => {
    const pathname = req.url.split('?')[0];
    if (hostingInternal && pathname.startsWith('/published/')) return { host: '127.0.0.1', port: 8788,
      method: req.method, path: req.url, headers: headers(req, isIngress) };
    return { socketPath: pathname.startsWith('/hooks/') ? hookSocket : mainSocket,
      method: req.method, path: req.url, headers: headers(req, isIngress) };
  };
  function createEdge(isIngress) {
  const allowed = req => !isIngress || req.socket.remoteAddress === '172.30.32.2' || req.socket.remoteAddress === '::ffff:172.30.32.2';
  const edge = http.createServer((req, res) => {
    const reject = status => { res.writeHead(status, rewriteAuthCacheHeaders({ 'cache-control': 'no-store' }, req.url)); res.end(); };
    if (!allowed(req) || !managementOriginAllowed(req.headers, publication)) { reject(403); return; }
    const prefix = isIngress ? trustedIngressRequest(req, configuredIngressOrigin) : null;
    if (isIngress && !prefix) { reject(403); return; }
    const pathname = req.url.split('?')[0];
    if (publication && pathname.startsWith('/published/')) {
      if (!['GET', 'HEAD'].includes(req.method)) {
        res.writeHead(405, { allow: 'GET, HEAD', 'cache-control': 'no-store' }); res.end(); return;
      }
      res.writeHead(302, { location: publication.origin + req.url, 'cache-control': 'no-store' }); res.end(); return;
    }
    if (pathname === PORTAL || pathname.startsWith(PORTAL + '/')) { void portal(req, res, prefix); return; }
    if (!emailReady && pathname.startsWith('/api/auth/email/')) {
      res.writeHead(503, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' });
      res.end(JSON.stringify({ error: '驗證碼寄信尚未設定，請從 HA 管理入口使用一次性配對。' })); return;
    }
    if (isIngress && pathname === '/' && req.method === 'GET') {
      const session = http.request({ ...upstream(req, true), method: 'GET', path: '/api/auth/session' }, response => {
        response.resume();
        if ([401, 403].includes(response.statusCode)) {
          res.writeHead(302, { location: prefix + PORTAL + '/', 'cache-control': 'no-store' }); res.end();
        } else forward();
      });
      session.on('error', () => reject(502));
      session.setTimeout(5000, () => session.destroy()); session.end(); return;
    }
    forward();
    function forward() {
    const proxy = http.request(upstream(req, isIngress), response => {
      const frame = isIngress ? { origin: requestIngressOrigin(req, configuredIngressOrigin).frame, method: req.method, path: req.url.split('?')[0], status: response.statusCode } : null;
      res.writeHead(response.statusCode, response.statusMessage,
        rewriteAuthCacheHeaders(rewriteHeaders(response.headers, prefix, frame), req.url));
      response.pipe(res);
    });
    proxy.on('error', () => { if (!res.headersSent) reject(502); else res.end(); });
    req.on('aborted', () => proxy.destroy());
    res.on('close', () => { if (!res.writableEnded) proxy.destroy(); });
    req.pipe(proxy);
    }
  });
  edge.on('upgrade', (req, client, head) => {
    if (!allowed(req) || !managementOriginAllowed(req.headers, publication)) { client.end('HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n'); return; }
    if (isIngress && !trustedIngressRequest(req, configuredIngressOrigin)) { client.end('HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n'); return; }
    if (publication && req.url.startsWith('/published/')) { client.end('HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\n'); return; }
    if (req.url.startsWith(PORTAL)) { client.end('HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\n'); return; }
    const proxy = http.request(upstream(req, isIngress));
    proxy.on('upgrade', (response, socket, upstreamHead) => {
      let header = 'HTTP/' + response.httpVersion + ' ' + response.statusCode + ' ' + response.statusMessage + '\r\n';
      for (let i = 0; i < response.rawHeaders.length; i += 2) header += response.rawHeaders[i] + ': ' + response.rawHeaders[i+1] + '\r\n';
      client.write(header + '\r\n');
      if (upstreamHead.length) client.write(upstreamHead);
      if (head.length) socket.write(head);
      client.pipe(socket).pipe(client);
      socket.on('error', () => client.destroy());
      client.on('error', () => socket.destroy());
    });
    proxy.on('response', response => { client.end('HTTP/1.1 ' + response.statusCode + ' ' + response.statusMessage + '\r\nConnection: close\r\n\r\n'); response.resume(); });
    proxy.on('error', () => client.destroy());
    proxy.end();
  });
  return edge;
  }
  const edge = createEdge(false);
  const ingress = createEdge(true);
  const published = publication ? createPublishedEdge(publication) : null;
  edge.listen(8080, '0.0.0.0');
  ingress.listen(8099, '0.0.0.0');
  if (published) published.listen(8081, '0.0.0.0');
  let stopping = false;
  let managedSync = null;
  function stop(signal) {
    if (stopping) return;
    stopping = true;
    if (managedSync) managedSync.cancel();
    edge.close();
    ingress.close();
    if (published) published.close();
    child.kill(signal);
    setTimeout(() => child.kill('SIGKILL'), 25000).unref();
  }
  process.on('SIGTERM', () => stop('SIGTERM'));
  process.on('SIGINT', () => stop('SIGINT'));
  // The upstream explicitly treats its Unix tunnel socket as a remote proxy, so
  // management requests use the fixed loopback owner API instead.
  // A slow start (first boot, a busy or emulated machine) is not a failure:
  // startManagedMcpSync logs a warning and retries in the background, and does
  // not wait at all when no protected Odoo connection is turned on. Only a real
  // problem (for example a name conflict or a refused change) stops the add-on,
  // and only while a protected Odoo connection is turned on: with none turned
  // on, a failed clean-up of an earlier entry is a warning and the next start
  // tries again. The pending file (written as the maus user, so it lives in the
  // add-on's /data and its backup) remembers an entry the add-on created but has
  // not enabled yet, so the next start finishes it instead of treating it as
  // turned off by the owner.
  managedSync = startManagedMcpSync({ host: '127.0.0.1', port: 8799 }, managedMcp,
    { firstWindowMs: 60000, pendingPath: '/data/.woowtechbot-managed-mcp-pending.json' });
  void managedSync.done.then(result => {
    if (result.changes.length) console.log(`managed MCP: ${result.changes.join(', ')}`);
  }).catch(error => {
    console.error(`managed MCP: failed to apply the protected Odoo connections (${String(error?.message || error).slice(0, 200)})`);
    process.exitCode = 1;
    stop('SIGTERM');
  });
  edge.on('error', error => { console.error('edge:', error.message); process.exitCode = 1; stop('SIGTERM'); });
  ingress.on('error', error => { console.error('ingress:', error.message); process.exitCode = 1; stop('SIGTERM'); });
  if (published) published.on('error', error => { console.error('published:', error.message); process.exitCode = 1; stop('SIGTERM'); });
  child.on('error', error => { console.error('server:', error.message); edge.close(); ingress.close(); if (published) published.close(); process.exitCode = 1; });
  child.on('exit', code => {
    edge.close();
    ingress.close();
    if (published) published.close();
    fs.rmSync(run, { recursive: true, force: true });
    process.exit(stopping ? (process.exitCode || 0) : (code || 1));
  });
}
try { start(); } catch (error) { console.error('startup:', error.message); process.exit(1); }
