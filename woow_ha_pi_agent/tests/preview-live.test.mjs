// Live proof, against a real Next server, of which preview id the add-on's launcher leaves valid.
//
// tests/preview-rotation.test.mjs shows the rotation rewrites files. This test asks the question
// that matters: with the image's layout, does the build-time preview id (public: it is in every
// published image) still skip proxy.ts (the password gate and the Host/Origin/Fetch-Metadata
// checks) through the x-prerender-revalidate header, and does the id of the current launch
// still do so? Next 16.4 decides with server/preview-props.json, not with the manifest.
//
// PI_WEB_ROOT is the built, patched checkout (CI: /opt/piweb-source/package, after
// `npm prune --omit=dev`, as the image ships it). Nothing in it is modified: the test works on
// a private copy that has the image's layout. Only status codes are reported, never an id.
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import http from 'node:http';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { setTimeout as delay } from 'node:timers/promises';
import { test } from 'node:test';

const source = process.env.PI_WEB_ROOT;
assert.ok(source, 'PI_WEB_ROOT must point to the built, patched upstream checkout');
assert.ok(fs.existsSync(path.join(source, '.next/BUILD_ID')), 'PI_WEB_ROOT must contain a production build');
const secretKeys = ['previewModeId', 'previewModeSigningKey', 'previewModeEncryptionKey'];

const freePort = () => new Promise((resolve, reject) => {
  const server = net.createServer();
  server.once('error', reject);
  server.listen(0, '127.0.0.1', () => { const { port } = server.address(); server.close(() => resolve(port)); });
});

const status = (port, headers = {}) => new Promise((resolve, reject) => {
  const request = http.get({ host: '127.0.0.1', port, path: '/api/home', headers }, response => {
    response.resume();
    response.once('end', () => resolve(response.statusCode));
  });
  request.setTimeout(5000, () => request.destroy(new Error('request timed out')));
  request.once('error', reject);
});

const readJson = file => JSON.parse(fs.readFileSync(file, 'utf8'));

// The image's layout: .next is read-only; the two files that carry the preview secrets are
// links into a private runtime directory (see the Dockerfile) and so is the Next cache.
function imageLayout() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'preview-live-'));
  const pkg = path.join(root, 'pkg'), priv = path.join(root, 'private'), home = path.join(root, 'home');
  const next = path.join(pkg, '.next'), server = path.join(next, 'server');
  for (const dir of [pkg, home]) fs.mkdirSync(dir);
  fs.mkdirSync(priv, { mode: 0o700 });
  fs.cpSync(path.join(source, 'bin'), path.join(pkg, 'bin'), { recursive: true });
  fs.copyFileSync(path.join(source, 'package.json'), path.join(pkg, 'package.json'));
  fs.symlinkSync(path.join(source, 'node_modules'), path.join(pkg, 'node_modules'));
  const cache = path.join(source, '.next/cache');
  fs.cpSync(path.join(source, '.next'), next, { recursive: true, filter: from => from !== cache });

  const published = {
    manifest: readJson(path.join(next, 'prerender-manifest.json')).preview,
    props: readJson(path.join(server, 'preview-props.json')),
  };
  for (const link of [path.join(next, 'prerender-manifest.json'), path.join(server, 'preview-props.json')]) {
    const target = path.join(priv, path.basename(link));
    fs.copyFileSync(link, target); fs.chmodSync(target, 0o600);
    fs.rmSync(link); fs.symlinkSync(target, link);
  }
  fs.mkdirSync(path.join(priv, 'next-cache'), { mode: 0o700 });
  fs.symlinkSync(path.join(priv, 'next-cache'), path.join(next, 'cache'));
  fs.chmodSync(server, 0o555); fs.chmodSync(next, 0o555);
  const dispose = () => {
    for (const dir of [next, server, priv]) { try { fs.chmodSync(dir, 0o700); } catch { /* already gone */ } }
    fs.rmSync(root, { recursive: true, force: true });
  };
  return { root, pkg, priv, home, published, dispose };
}

// One launch of the real launcher. Returns the live ids and a stop function that ends the whole group.
async function launch(layout, port) {
  const password = crypto.randomBytes(12).toString('hex');
  const child = spawn(process.execPath, [path.join(layout.pkg, 'bin/pi-web.js'), '--port', String(port), '--hostname', '127.0.0.1', '--no-open'], {
    cwd: layout.home, detached: true, stdio: ['ignore', 'ignore', 'pipe'],
    env: {
      ...process.env, HOME: layout.home, PI_CODING_AGENT_DIR: path.join(layout.home, 'agent'),
      PI_WEB_PASSWORD: password, PI_WEB_SKIP_VERSION_CHECK: '1', NEXT_TELEMETRY_DISABLED: '1',
    },
  });
  let stderr = '';
  child.stderr.on('data', chunk => { stderr += chunk; });
  const exited = new Promise(resolve => child.once('exit', resolve));
  const stop = async () => {
    for (const signal of ['SIGTERM', 'SIGKILL']) {
      try { process.kill(-child.pid, signal); } catch { /* group already gone */ }
      if (await Promise.race([exited.then(() => true), delay(8000).then(() => false)])) break;
    }
    try { process.kill(-child.pid, 'SIGKILL'); } catch { /* nothing left */ }
  };
  try {
    let ready = false;
    for (let attempt = 0; attempt < 120 && !ready; attempt++) {
      assert.equal(child.exitCode, null, `pi-web exited early: ${stderr.slice(-400)}`);
      try { ready = (await status(port)) === 401; } catch { /* not listening yet */ }
      if (!ready) await delay(500);
    }
    assert.ok(ready, 'pi-web did not start answering within 60 s');
  } catch (error) { await stop(); throw error; }
  return {
    stop,
    manifest: readJson(path.join(layout.priv, 'prerender-manifest.json')).preview,
    props: readJson(path.join(layout.priv, 'preview-props.json')),
  };
}

test('only the id of the current launch skips the password gate on a real Next server', { timeout: 240000 }, async () => {
  const layout = imageLayout();
  const published = new Set([layout.published.manifest.previewModeId, layout.published.props.previewModeId]);
  const previousLive = [];
  try {
    for (const round of [1, 2]) {
      const port = await freePort();
      const run = await launch(layout, port);
      try {
        // Next 16.4 decides with server/preview-props.json; the manifest id is checked below to be the same.
        const live = run.props.previewModeId;
        assert.equal(await status(port), 401, 'sanity: the password gate answers without the header');
        // What an attacker holds: the build-time id that every published image contains. The gate must stay.
        for (const stale of published) {
          assert.equal(await status(port, { 'x-prerender-revalidate': stale }), 401,
            `the published build-time preview id still skips the password gate (launch ${round})`);
        }
        // Ids of earlier launches and arbitrary ids are no better.
        for (const old of previousLive) {
          assert.equal(await status(port, { 'x-prerender-revalidate': old }), 401, `an earlier launch's preview id is still honoured (launch ${round})`);
        }
        assert.equal(await status(port, { 'x-prerender-revalidate': crypto.randomBytes(16).toString('hex') }), 401);
        // Positive control: the id of this launch is the one Next honours, so the checks above are not vacuous.
        assert.equal(await status(port, { 'x-prerender-revalidate': live }), 200,
          `the rotated id of launch ${round} must be the one Next honours`);
        // Both files carry one set of fresh secrets, none of them the published ones.
        for (const key of secretKeys) {
          assert.ok(run.props[key] === run.manifest[key], `${key} differs between the manifest and server/preview-props.json (launch ${round})`);
          assert.ok(run.props[key] !== layout.published.props[key] && run.props[key] !== layout.published.manifest[key],
            `${key} is still the published build-time value (launch ${round})`);
        }
        previousLive.push(live);
      } finally { await run.stop(); }
    }
  } finally { layout.dispose(); }
});
