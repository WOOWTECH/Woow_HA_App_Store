// Issue 58: the first-run video-tools install (pip + Chromium, minutes) must not
// keep s6-overlay's stage2 open. As an s6-rc oneshot it did, and a stop during
// the install waited until Supervisor's SIGKILL (exit 137) about 10 s later.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { once } from 'node:events';

const root = path.resolve(import.meta.dirname, '..');
const rcd = path.join(root, 'rootfs/etc/s6-overlay/s6-rc.d');
const runScript = path.join(rcd, 'video-tools/run');
const installer = path.join(root, 'rootfs/etc/s6-overlay/scripts/video-tools-init');

test('s6 layout: every service the user bundle starts is a longrun, video-tools included', () => {
  const services = fs.readdirSync(path.join(rcd, 'user/contents.d'));
  assert.ok(services.includes('video-tools'), `user bundle: ${services.join(', ')}`);
  for (const name of services) {
    const type = fs.readFileSync(path.join(rcd, name, 'type'), 'utf8').trim();
    assert.equal(type, 'longrun', `${name} is a ${type}: a oneshot holds stage2 open until it ends`);
  }
  const dockerfile = fs.readFileSync(path.join(root, 'Dockerfile'), 'utf8');
  assert.match(dockerfile, /\/etc\/s6-overlay\/s6-rc\.d\/video-tools\/run/, 'Dockerfile marks the run script executable');
});

// bashio is not installed outside the image: stand in for the log helpers.
const BASHIO_STUB = `
for level in info warning error debug; do eval "bashio::log.$level() { echo \\"[$level] \\$*\\"; }"; done
export -f bashio::log.info bashio::log.warning bashio::log.error bashio::log.debug
`;

function bash(t, script, env) {
  const proc = spawn('bash', ['-c', `${BASHIO_STUB}\n${script}`], {
    env: { ...process.env, ...env }, stdio: ['ignore', 'pipe', 'pipe'],
  });
  let out = '';
  proc.stdout.on('data', c => { out += c; });
  proc.stderr.on('data', c => { out += c; });
  t.after(() => { try { proc.kill('SIGKILL'); } catch {} });
  return { proc, output: () => out };
}
function tempDir(t, prefix) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), prefix));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return dir;
}
const alive = pid => { try { process.kill(pid, 0); return true; } catch { return false; } };
async function waitFor(cond, ms = 5000) {
  for (const end = Date.now() + ms; Date.now() < end; await new Promise(r => setTimeout(r, 50))) if (cond()) return true;
  return false;
}

// An installer that never finishes and ignores SIGTERM in its own child, like a
// pip or playwright download stuck on the network.
function hangingInstaller(dir) {
  const file = path.join(dir, 'installer.sh');
  fs.writeFileSync(file, `#!/bin/bash
echo $$ > "${dir}/installer.pid"
bash -c 'trap "" TERM; echo $$ > "${dir}/grandchild.pid"; while :; do sleep 1; done' &
wait
`, { mode: 0o755 });
  return file;
}

test('run: SIGTERM during the install ends the service within 4 s, kills the installer group, no sentinel', async t => {
  const dir = tempDir(t, 'video-tools-run-');
  const data = path.join(dir, 'data');
  const { proc, output } = bash(t, `. ${JSON.stringify(runScript)}`, {
    VIDEO_TOOLS_DATA: data, VIDEO_TOOLS_INSTALLER: hangingInstaller(dir),
  });
  assert.ok(await waitFor(() => fs.existsSync(path.join(dir, 'grandchild.pid'))), output());
  const pids = ['installer.pid', 'grandchild.pid'].map(f => Number(fs.readFileSync(path.join(dir, f), 'utf8')));
  t.after(() => pids.forEach(pid => { try { process.kill(pid, 'SIGKILL'); } catch {} }));

  const started = Date.now();
  proc.kill('SIGTERM');
  const [code, signal] = await once(proc, 'exit');
  const elapsed = Date.now() - started;
  assert.ok(elapsed < 4000, `stopped in ${elapsed} ms`);
  assert.equal(code, 0, output()); assert.equal(signal, null);
  assert.ok(await waitFor(() => pids.every(pid => !alive(pid)), 1000), 'installer and its children are gone');
  assert.equal(fs.existsSync(path.join(data, '.video-tools-installed')), false);
  assert.doesNotMatch(output(), /\[error\]/);
});

test('run: with the sentinel and venv present it skips the install and idles until stopped', async t => {
  const dir = tempDir(t, 'video-tools-run-');
  const data = path.join(dir, 'data');
  fs.mkdirSync(path.join(data, 'venv/bin'), { recursive: true });
  fs.writeFileSync(path.join(data, 'venv/bin/python3'), '', { mode: 0o755 });
  fs.writeFileSync(path.join(data, '.video-tools-installed'), '');
  const marker = path.join(dir, 'ran');
  const inst = path.join(dir, 'installer.sh');
  fs.writeFileSync(inst, `#!/bin/sh\ntouch ${JSON.stringify(marker)}\n`, { mode: 0o755 });
  const { proc, output } = bash(t, `. ${JSON.stringify(runScript)}`, { VIDEO_TOOLS_DATA: data, VIDEO_TOOLS_INSTALLER: inst });
  await new Promise(r => setTimeout(r, 700));
  assert.equal(proc.exitCode, null, `still running (s6 would restart it in a loop otherwise): ${output()}`);
  assert.equal(fs.existsSync(marker), false, 'installer not run');
  proc.kill('SIGTERM');
  await once(proc, 'exit');
});

test('run: after the installer ends (success or failure) the service stays up, so s6 does not rerun it', async t => {
  const dir = tempDir(t, 'video-tools-run-');
  const count = path.join(dir, 'count');
  const inst = path.join(dir, 'installer.sh');
  fs.writeFileSync(inst, `#!/bin/sh\necho x >> ${JSON.stringify(count)}\nexit 0\n`, { mode: 0o755 });
  const { proc, output } = bash(t, `. ${JSON.stringify(runScript)}`, { VIDEO_TOOLS_DATA: path.join(dir, 'data'), VIDEO_TOOLS_INSTALLER: inst });
  assert.ok(await waitFor(() => fs.existsSync(count)), output());
  await new Promise(r => setTimeout(r, 700));
  assert.equal(proc.exitCode, null, output());
  const started = Date.now();
  proc.kill('SIGTERM');
  await once(proc, 'exit');
  assert.ok(Date.now() - started < 2000);
});

// Stand-ins for python3 / pip / playwright: `python3 -m venv DIR` builds a venv
// whose pip and playwright succeed unless FAIL_STEP names them.
function fakePython(dir) {
  const bin = path.join(dir, 'bin');
  fs.mkdirSync(bin);
  fs.writeFileSync(path.join(bin, 'python3'), `#!/bin/bash
[ "$1 $2" = "-m venv" ] || exit 2
v="$3"; mkdir -p "$v/bin"
printf '#!/bin/sh\\n' > "$v/bin/python3"
printf '#!/bin/sh\\n[ "$FAIL_STEP" = pip ] && exit 1\\nexit 0\\n' > "$v/bin/pip"
printf '#!/bin/sh\\n[ "$FAIL_STEP" = playwright ] && exit 1\\nexit 0\\n' > "$v/bin/playwright"
chmod +x "$v/bin/"*
`, { mode: 0o755 });
  return bin;
}
async function install(t, data, env = {}) {
  const dir = path.dirname(data);
  const { proc, output } = bash(t, `exec bash ${JSON.stringify(installer)}`, {
    VIDEO_TOOLS_DATA: data, PATH: `${fakePython(dir)}:${process.env.PATH}`, ...env,
  });
  const [code] = await once(proc, 'exit');
  return { code, out: output() };
}

test('installer: a half-built venv (no sentinel) is rebuilt, and the sentinel is written after success', async t => {
  const data = path.join(tempDir(t, 'video-tools-inst-'), 'data');
  fs.mkdirSync(path.join(data, 'venv/bin'), { recursive: true });
  fs.writeFileSync(path.join(data, 'venv/bin/python3'), '', { mode: 0o755 }); // left by a killed install
  fs.writeFileSync(path.join(data, 'venv/half-written'), '');
  const r = await install(t, data);
  assert.equal(r.code, 0, r.out);
  assert.equal(fs.existsSync(path.join(data, 'venv/half-written')), false, 'old venv removed');
  assert.ok(fs.existsSync(path.join(data, 'venv/bin/pip')), 'new venv built');
  assert.ok(fs.existsSync(path.join(data, '.video-tools-installed')), r.out);
});

for (const step of ['pip', 'playwright']) {
  test(`installer: when ${step} fails, no sentinel is written and the log has no ERROR`, async t => {
    const data = path.join(tempDir(t, 'video-tools-inst-'), 'data');
    const r = await install(t, data, { FAIL_STEP: step });
    assert.equal(r.code, 0, r.out);
    assert.equal(fs.existsSync(path.join(data, '.video-tools-installed')), false, r.out);
    assert.doesNotMatch(r.out, /\[error\]/);
  });
}
