// rootfs/usr/local/lib/pi-launch/settings-socket.mjs: where both HA settings bridges listen. nginx's worker
// (nobody) needs search permission on every directory of a socket path. In the data directory the pages
// failed with 502 as soon as that directory was private (0700, woowtech-ha 12-08), so the sockets have a
// directory of their own (0711). These tests run as any user; the nobody/0700 case itself, with the real
// nginx, is the installed-image seam `bridges` (tests/ha-nonroot/verify.py).
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { listenSettingsSocket, SETTINGS_SOCKET_DIR, SETTINGS_SOCKET_DIR_MODE } from '../rootfs/usr/local/lib/pi-launch/settings-socket.mjs';

const root = path.resolve(import.meta.dirname, '..');
const mode = file => fs.lstatSync(file).mode & 0o7777;

function fixture(t) {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'ss-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const data = path.join(base, 'data');
  fs.mkdirSync(data, { mode: 0o700 }); fs.chmodSync(data, 0o700);
  const dir = path.join(base, 'run');
  assert.ok(Buffer.byteLength(path.join(dir, 'omnigent-ha.sock')) < 100, 'set TMPDIR to a shorter directory');
  return { base, data, dir, env: { PI_HA_SETTINGS_SOCKET_DIR: dir, PI_CODING_AGENT_DIR: data } };
}
/** A socket file that nothing listens on, as a killed earlier start leaves one (closing a Node server would remove it). */
function staleSocket(file) {
  const made = spawnSync(process.execPath, ['-e', "require('node:net').createServer().listen(process.argv[1], () => process.kill(process.pid, 'SIGKILL'))", file], { timeout: 15000 });
  assert.equal(made.signal, 'SIGKILL', String(made.stderr));
  assert.ok(fs.lstatSync(file).isSocket());
}
/** Listen with a server that answers `name`, and wait until it is listening (the socket mode is set then). */
async function listen(t, name, env) {
  const server = http.createServer((request, response) => response.end(name));
  t.after(() => server.close());
  const socket = listenSettingsSocket(server, name, env);
  await new Promise((resolve, reject) => { server.once('listening', resolve); server.once('error', reject); });
  return socket;
}
const ask = socketPath => new Promise((resolve, reject) => {
  http.get({ socketPath, path: '/', timeout: 5000 }, response => {
    let body = ''; response.setEncoding('utf8').on('data', chunk => { body += chunk; }).on('end', () => resolve(body));
  }).on('error', reject);
});

test('the image default is a directory of its own under /run, outside the data directory', () => {
  assert.equal(SETTINGS_SOCKET_DIR, '/run/pi-agent-settings');
  assert.equal(SETTINGS_SOCKET_DIR_MODE, 0o711);
  assert.ok(!SETTINGS_SOCKET_DIR.startsWith('/data/'));
});

test('both sockets are made in their own 0711 directory, reachable (0666), and the data directory keeps its private mode', async t => {
  const f = fixture(t);
  const omnigent = await listen(t, 'omnigent-ha.sock', f.env);
  const paseo = await listen(t, 'paseo-ha.sock', f.env);
  assert.equal(omnigent, path.join(f.dir, 'omnigent-ha.sock'));
  assert.equal(paseo, path.join(f.dir, 'paseo-ha.sock'));
  assert.equal(mode(f.dir), 0o711, 'nginx may search the directory, nobody may list it');
  for (const socket of [omnigent, paseo]) { assert.ok(fs.lstatSync(socket).isSocket()); assert.equal(mode(socket), 0o666); }
  assert.deepEqual(fs.readdirSync(f.dir).sort(), ['omnigent-ha.sock', 'paseo-ha.sock'], 'nothing else is put there');
  assert.equal(mode(f.data), 0o700, 'the data directory is not loosened');
  assert.deepEqual(fs.readdirSync(f.data), [], 'and nothing is made in it');
  assert.equal(await ask(omnigent), 'omnigent-ha.sock');
  assert.equal(await ask(paseo), 'paseo-ha.sock');
});

test('an existing directory gets 0711 back (a umask-0077 mkdir makes 0700), and a stale socket from the last start is replaced', async t => {
  const f = fixture(t);
  fs.mkdirSync(f.dir, { mode: 0o700 }); fs.chmodSync(f.dir, 0o700);
  staleSocket(path.join(f.dir, 'paseo-ha.sock'));
  const socket = await listen(t, 'paseo-ha.sock', f.env);
  assert.equal(mode(f.dir), 0o711);
  assert.equal(await ask(socket), 'paseo-ha.sock');
});

test('the socket that 0.15.32 and earlier left in the data directory is removed; anything else with that name is kept', async t => {
  const f = fixture(t);
  staleSocket(path.join(f.data, 'omnigent-ha.sock'));
  fs.writeFileSync(path.join(f.data, 'paseo-ha.sock'), 'not a socket: not ours\n');
  await listen(t, 'omnigent-ha.sock', f.env);
  await listen(t, 'paseo-ha.sock', f.env);
  assert.equal(fs.existsSync(path.join(f.data, 'omnigent-ha.sock')), false, 'the old socket is gone');
  assert.equal(fs.readFileSync(path.join(f.data, 'paseo-ha.sock'), 'utf8'), 'not a socket: not ours\n', 'a file is never removed');
  assert.equal(mode(f.data), 0o700);
});

test('a link, a file, or something other than a socket at the socket path is refused before anything is changed', async t => {
  const f = fixture(t);
  const elsewhere = path.join(f.base, 'elsewhere');
  fs.mkdirSync(elsewhere, { mode: 0o700 }); fs.chmodSync(elsewhere, 0o700);
  fs.symlinkSync(elsewhere, f.dir);
  const server = http.createServer();
  assert.throws(() => listenSettingsSocket(server, 'paseo-ha.sock', f.env), { code: 'ENOTDIR' });
  assert.equal(mode(elsewhere), 0o700, 'the link target is not chmodded');
  assert.deepEqual(fs.readdirSync(elsewhere), [], 'and nothing is made in it');
  assert.equal(server.listening, false);

  const file = fixture(t);
  fs.writeFileSync(file.dir, 'x');
  assert.throws(() => listenSettingsSocket(http.createServer(), 'paseo-ha.sock', file.env), { code: 'ENOTDIR' });

  const occupied = fixture(t);
  fs.mkdirSync(occupied.dir, { mode: 0o711 });
  fs.mkdirSync(path.join(occupied.dir, 'paseo-ha.sock'));
  assert.throws(() => listenSettingsSocket(http.createServer(), 'paseo-ha.sock', occupied.env), { code: 'EEXIST', message: 'Socket path occupied' });
  assert.ok(fs.lstatSync(path.join(occupied.dir, 'paseo-ha.sock')).isDirectory(), 'it is left as it was');
});

test('nginx, pi-agent-init and the bridges name the same directory, and no settings socket is under /data', () => {
  const conf = fs.readFileSync(path.join(root, 'rootfs/etc/nginx/nginx.conf'), 'utf8');
  const targets = [...conf.matchAll(/proxy_pass http:\/\/unix:([^;]+);/g)].map(match => match[1]);
  assert.deepEqual(targets.sort(), [`${SETTINGS_SOCKET_DIR}/ai-accounts-ha.sock`, `${SETTINGS_SOCKET_DIR}/omnigent-ha.sock`, `${SETTINGS_SOCKET_DIR}/paseo-ha.sock`]);
  const init = fs.readFileSync(path.join(root, 'rootfs/etc/s6-overlay/scripts/pi-agent-init'), 'utf8');
  assert.match(init, new RegExp(`^SOCKET_DIR=${SETTINGS_SOCKET_DIR}$`, 'm'));
  assert.match(init, /^install -d -o 1000 -g 1000 -m 0711 "\$\{SOCKET_DIR\}"/m, 'owned by the runtime user, 0711, at every start');
  for (const name of ['pi-paseo-ha', 'pi-omnigent-ha']) {
    const launcher = fs.readFileSync(path.join(root, 'rootfs/usr/local/lib', name, 'launch.mjs'), 'utf8');
    assert.match(launcher, /listenSettingsSocket\(server, '(paseo|omnigent)-ha\.sock'\)/, `${name} listens through the helper`);
    assert.doesNotMatch(launcher, /PI_CODING_AGENT_DIR[^\n]*\.sock|\.listen\(socket/, `${name} has no socket path of its own`);
  }
  // The AI accounts page is served by the Omnigent launcher, through the same helper.
  const omnigent = fs.readFileSync(path.join(root, 'rootfs/usr/local/lib/pi-omnigent-ha/launch.mjs'), 'utf8');
  assert.match(omnigent, /listenSettingsSocket\(accounts\.server, 'ai-accounts-ha\.sock'\)/);
});
