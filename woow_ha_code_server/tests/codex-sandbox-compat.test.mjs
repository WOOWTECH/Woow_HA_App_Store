import {test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';

const root = fileURLToPath(new URL('..', import.meta.url));
const shimSource = fs.readFileSync(path.join(root, 'rootfs/opt/woow-agent-tools/sandbox-bin/bwrap'), 'utf8');
function fixture(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'woow-bwrap-'));
  t.after(() => fs.rmSync(dir, {recursive: true, force: true}));
  const backend = path.join(dir, 'real-bwrap'), shim = path.join(dir, 'bwrap');
  fs.writeFileSync(backend, `#!/bin/bash
if [ "$*" = '--unshare-user --ro-bind / / /bin/true' ]; then
  printf '%s\\n' "\${LC_ALL-unset}" >> "$PROBE_LOG"
  if [ "\${LC_ALL:-}" != C ] && [ -n "\${FIXTURE_PROBE_STDERR_LOCALIZED:-}" ]; then
    printf '%s' "$FIXTURE_PROBE_STDERR_LOCALIZED" >&2
  else
    printf '%s' "\${FIXTURE_PROBE_STDERR:-}" >&2
  fi
  exit "\${FIXTURE_PROBE_STATUS:-0}"
fi
printf '%s\\0' "$@" > "$ARGV_FILE"
printf '%s' "\${LC_ALL-unset}" > "$ARGV_FILE.lc_all"
printf '%s' "$FIXTURE_STDOUT"
printf '%s' "$FIXTURE_STDERR" >&2
if [ "\${CHECK_FD:-}" = 1 ]; then cat <&3; cat; fi
exit "\${FIXTURE_STATUS:-0}"
`, {mode: 0o755});
  // Redirect the fixed executable only in the test copy, never via a runtime override.
  assert.equal(shimSource.split('/usr/bin/bwrap').length - 1, 3);
  fs.writeFileSync(shim, shimSource.replaceAll('/usr/bin/bwrap', backend), {mode: 0o755});
  const probeLog = path.join(dir, 'probes');
  const run = (args, env = {}) => {
    const merged = {...process.env, ARGV_FILE: path.join(dir, 'args'), PROBE_LOG: probeLog, ...env};
    for (const key of Object.keys(merged)) if (merged[key] === null) delete merged[key];
    return spawnSync(shim, args, {encoding: 'utf8', env: merged});
  };
  const probes = () => fs.existsSync(probeLog) ? fs.readFileSync(probeLog, 'utf8').split('\n').filter(Boolean) : [];
  return {dir, shim, run, probes};
}

for (const reason of ['Operation not permitted', 'Permission denied', 'Invalid argument']) {
  test(`only the recognized proc-mount preflight diagnostic is normalized: ${reason}`, t => {
    const {run} = fixture(t);
    for (const command of ['/bin/true', '/usr/bin/true']) {
      const r = run(['--proc', '/proc', '--', command], {
        FIXTURE_STDERR: `before\nbwrap: Can't mount proc on /proc: ${reason}\nafter\n`,
        FIXTURE_STDOUT: 'separate stdout', FIXTURE_STATUS: '1',
      });
      assert.equal(r.status, 1);
      assert.equal(r.stdout, 'separate stdout');
      assert.equal(r.stderr, `before\nbwrap: Can't mount proc on /newroot/proc: ${reason}\nafter\n`);
    }
  });
}
test('real commands and unrecognized preflight failures pass through byte-for-byte', t => {
  const {run} = fixture(t);
  for (const [command, error] of [
    ['/bin/sh', "bwrap: Can't mount proc on /proc: Operation not permitted\n"],
    ['/bin/true', "bwrap: Can't mount proc on /proc: No such file or directory\n"],
    ['/bin/true', "bwrap: Can't mount proc on /newroot/proc: Operation not permitted\n"],
    ['/bin/true', 'bwrap: Creating new namespace failed: Operation not permitted\n'],
    ['/bin/true', "prefix bwrap: Can't mount proc on /proc: Permission denied\n"],
  ]) {
    const r = run(['--', command], {FIXTURE_STDERR: error, FIXTURE_STDOUT: 'output', FIXTURE_STATUS: '23'});
    assert.equal(r.status, 23); assert.equal(r.stderr, error); assert.equal(r.stdout, 'output');
  }
});
const MOUNT_DENIAL = 'bwrap: Failed to make / slave: Permission denied\n';
const HINT = "woow-codex: Codex's sandbox cannot start: this container's security policy (for example AppArmor) denies mounts. See security/codex/README.md in this image's source repository (on Home Assistant: the add-on Documentation, section \"Codex sandbox\").\n";
test('a sandbox blocked by a mount denial gets one hint line pointing to the docs', t => {
  const {dir, run} = fixture(t);
  const args = ['--unshare-user', '--ro-bind', '/', '/', '--', '/bin/sh', '-c', 'echo hi'];
  const r = run(args, {FIXTURE_PROBE_STDERR: MOUNT_DENIAL, FIXTURE_PROBE_STATUS: '1',
    FIXTURE_STDERR: MOUNT_DENIAL, FIXTURE_STDOUT: '', FIXTURE_STATUS: '1'});
  assert.equal(r.status, 1);
  assert.equal(r.stdout, '');
  assert.equal(r.stderr, HINT + MOUNT_DENIAL);
  assert.equal(fs.readFileSync(path.join(dir, 'args'), 'utf8'), args.join('\0') + '\0');
});
test('no hint when the sandbox works or fails for another reason, and never on the preflight', t => {
  const {run} = fixture(t);
  for (const [command, probe] of [
    ['/bin/sh', ''],
    ['/bin/sh', 'bwrap: Creating new namespace failed: Operation not permitted\n'],
    ['/bin/sh', 'bwrap: Failed to make / slave: Operation not permitted\n'],
    ['/bin/true', MOUNT_DENIAL],
    ['/usr/bin/true', MOUNT_DENIAL],
  ]) {
    const r = run(['--unshare-user', '--', command], {FIXTURE_PROBE_STDERR: probe, FIXTURE_PROBE_STATUS: probe ? '1' : '0',
      FIXTURE_STDERR: 'real stderr\n', FIXTURE_STDOUT: 'output', FIXTURE_STATUS: '5'});
    assert.equal(r.status, 5); assert.equal(r.stderr, 'real stderr\n'); assert.equal(r.stdout, 'output');
  }
});
test('the hint keys on the errno text, not on bwrap\'s exact wording', t => {
  const {dir, run, probes} = fixture(t);
  const args = ['--unshare-user', '--', '/bin/sh', '-c', 'echo hi'];
  for (const probe of [
    'bwrap: Failed to make / rslave: Permission denied\n',
    'bwrap: Failed to mount tmpfs: Permission denied\n',
    'bwrap: some future wording: Permission denied',
    'warning: unrelated line\nbwrap: Failed to make / slave: Permission denied\n',
  ]) {
    // The real call fails with a different text than the probe: the hint depends on the probe only.
    const r = run(args, {FIXTURE_PROBE_STDERR: probe, FIXTURE_PROBE_STATUS: '1',
      FIXTURE_STDERR: 'bwrap: real call error\n', FIXTURE_STDOUT: '', FIXTURE_STATUS: '1'});
    assert.equal(r.status, 1);
    assert.equal(r.stderr, HINT + 'bwrap: real call error\n');
    assert.equal(fs.readFileSync(path.join(dir, 'args'), 'utf8'), args.join('\0') + '\0');
  }
  // A probe that exits 0 never triggers the hint, whatever it prints.
  const r = run(args, {FIXTURE_PROBE_STDERR: 'bwrap: Permission denied\n', FIXTURE_PROBE_STATUS: '0',
    FIXTURE_STDERR: '', FIXTURE_STATUS: '0'});
  assert.equal(r.status, 0); assert.equal(r.stderr, '');
  assert.equal(probes().length, 5);
});
test('the probe reads errors in the C locale; the real call keeps the caller\'s locale', t => {
  const {dir, run, probes} = fixture(t);
  // C.UTF-8 is present wherever these tests run (a locale that is not installed makes bash warn; see the next test).
  const r = run(['--unshare-user', '--', '/bin/sh'], {LANG: 'C.UTF-8', LANGUAGE: 'zh_TW', LC_ALL: 'C.UTF-8',
    FIXTURE_PROBE_STDERR_LOCALIZED: 'bwrap: Failed to make / slave: \u62d2\u7d55\u4e0d\u7b26\u6b0a\u9650\u7684\u64cd\u4f5c\n',
    FIXTURE_PROBE_STDERR: MOUNT_DENIAL, FIXTURE_PROBE_STATUS: '1',
    FIXTURE_STDERR: MOUNT_DENIAL, FIXTURE_STATUS: '1'});
  assert.equal(r.stderr, HINT + MOUNT_DENIAL);
  assert.deepEqual(probes(), ['C']);
  assert.equal(fs.readFileSync(path.join(dir, 'args.lc_all'), 'utf8'), 'C.UTF-8');
});
test('a caller LC_ALL naming a missing locale gets no extra stderr line from the probe', t => {
  const {dir, run, probes} = fixture(t);
  const missing = 'xx_XX.UTF-8';
  const r = run(['--unshare-user', '--', '/bin/sh'], {LANG: missing, LC_ALL: missing,
    FIXTURE_PROBE_STDERR: MOUNT_DENIAL, FIXTURE_PROBE_STATUS: '1',
    FIXTURE_STDERR: MOUNT_DENIAL, FIXTURE_STATUS: '1'});
  // bash itself may warn once per process start about the missing locale (no line number; the
  // shim and the test's fake bwrap are both bash). A warning with a line number would come from
  // a statement inside the shim, such as a temporary LC_ALL=C prefix being undone.
  const lines = r.stderr.split(/(?<=\n)/);
  assert.deepEqual(lines.filter(l => /line \d+: warning: setlocale/.test(l)), []);
  assert.equal(lines.filter(l => !/^[^\n]*: warning: setlocale: /.test(l)).join(''), HINT + MOUNT_DENIAL);
  assert.equal(r.status, 1);
  assert.deepEqual(probes(), ['C']);
  assert.equal(fs.readFileSync(path.join(dir, 'args.lc_all'), 'utf8'), missing);
});
test('one probe per sandboxed call, none for --help, --version, no arguments or the preflight', t => {
  const {run, probes} = fixture(t);
  const env = {FIXTURE_PROBE_STDERR: MOUNT_DENIAL, FIXTURE_PROBE_STATUS: '1',
    FIXTURE_STDERR: 'usage\n', FIXTURE_STDOUT: 'help', FIXTURE_STATUS: '0'};
  for (const args of [['--help'], ['--version'], [], ['--unshare-user', '--', '/bin/true'], ['--', '/usr/bin/true']]) {
    const r = run(args, env);
    assert.equal(r.status, 0); assert.equal(r.stderr, 'usage\n'); assert.equal(r.stdout, 'help');
  }
  assert.equal(probes().length, 0);
  for (let i = 0; i < 2; i++) {
    const r = run(['--unshare-user', '--', '/bin/sh'], env);
    assert.equal(r.stderr, HINT + 'usage\n');
  }
  assert.equal(probes().length, 2);
});
test('namespace flags, empty arguments, stdin and inherited descriptors remain intact', t => {
  const {dir, shim} = fixture(t);
  const args = ['--unshare-user', '--unshare-pid', '--unshare-net', '--proc', '/proc', '', 'a b', '--', '/bin/true'];
  const fd = path.join(dir, 'fd'); fs.writeFileSync(fd, 'descriptor\n');
  const r = spawnSync('/bin/bash', ['-c', 'exec 3< "$1"; shift; exec "$@"', 'test', fd, shim, ...args], {
    encoding: 'utf8', input: 'stdin\n',
    env: {...process.env, ARGV_FILE: path.join(dir, 'args'), PROBE_LOG: path.join(dir, 'probes'), CHECK_FD: '1', FIXTURE_STATUS: '7'},
  });
  assert.equal(r.status, 7); assert.equal(r.stdout, 'descriptor\nstdin\n');
  assert.equal(fs.readFileSync(path.join(dir, 'args'), 'utf8'), args.join('\0') + '\0');
});
test('native and ACP launchers use the same shim without modifying auth or sandbox policy', t => {
  const {dir} = fixture(t), launcher = path.join(dir, 'codex'), cli = path.join(dir, 'cli'), acp = path.join(dir, 'acp');
  fs.writeFileSync(cli, '#!/bin/sh\nprintf "%s\\n" "$PATH" "$CODEX_HOME" "$@"\n', {mode: 0o755});
  fs.writeFileSync(launcher, fs.readFileSync(path.join(root, 'rootfs/usr/local/bin/woow-codex'), 'utf8')
    .replace('/opt/woow-agent-tools/node_modules/.bin/codex', cli), {mode: 0o755});
  fs.writeFileSync(acp, '#!/bin/sh\nexec "$CODEX_PATH" "$@"\n', {mode: 0o755});
  const adapter = path.join(dir, 'codex-code');
  fs.writeFileSync(adapter, fs.readFileSync(path.join(root, 'rootfs/usr/local/bin/codex-code'), 'utf8')
    .replace('/usr/local/bin/codex', launcher)
    .replace('/opt/woow-agent-tools/node_modules/.bin/codex-acp', acp), {mode: 0o755});
  const args = ['exec', '--sandbox', 'workspace-write', 'a prompt'];
  for (const command of [launcher, adapter]) {
    const r = spawnSync(command, args, {encoding: 'utf8', env: {...process.env, PATH: '/usr/bin:/bin', CODEX_HOME: '/private/auth'}});
    assert.equal(r.status, 0);
    assert.equal(r.stdout, ['/opt/woow-agent-tools/sandbox-bin:/usr/bin:/bin', '/private/auth', ...args, ''].join('\n'));
  }
});
