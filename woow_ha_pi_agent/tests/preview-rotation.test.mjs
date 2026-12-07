// Exercise the patched upstream code against the read-only .next layout.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { spawnSync } from 'node:child_process';
import { test } from 'node:test';

const source = process.env.PI_WEB_ROOT;
assert.ok(source, 'PI_WEB_ROOT must point to the patched upstream checkout');
const require = createRequire(import.meta.url);
const { rotatePreviewSecrets, getRotationWarning } = require(path.join(source, 'bin/rotate-preview-secrets.js'));
const keys = ['previewModeId', 'previewModeSigningKey', 'previewModeEncryptionKey'];
const original = { preview: Object.fromEntries(keys.map(k => [k, 'public-build-value'])), routes: { fixture: true } };
const repo = path.join(path.dirname(new URL(import.meta.url).pathname), '..');
const isRoot = typeof process.getuid === 'function' && process.getuid() === 0;

test('read-only .next rotates its private linked manifest atomically on each launch', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'preview-'));
  const next = path.join(root, '.next'), priv = path.join(root, 'private');
  try {
    fs.mkdirSync(next); fs.mkdirSync(priv, { mode: 0o700 });
    const target = path.join(priv, 'prerender-manifest.json');
    fs.writeFileSync(target, JSON.stringify(original), { mode: 0o600 });
    const link = path.join(next, 'prerender-manifest.json');
    fs.symlinkSync(target, link); fs.chmodSync(next, 0o555);
    let previous = original.preview;
    for (let i = 0; i < 2; i++) {
      const result = rotatePreviewSecrets(next);
      assert.equal(result.ok, true, result.reason);
      assert.ok(fs.lstatSync(link).isSymbolicLink());
      const current = JSON.parse(fs.readFileSync(link));
      assert.deepEqual(current.routes, original.routes);
      for (const key of keys) assert.notEqual(current.preview[key], previous[key]);
      assert.deepEqual(fs.readdirSync(priv), ['prerender-manifest.json']);
      previous = current.preview;
    }
  } finally { fs.chmodSync(next, 0o700); fs.rmSync(root, { recursive: true, force: true }); }
});

test('CLI refuses to start Next if preview rotation fails', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'preview-fail-'));
  try {
    fs.cpSync(path.join(source, 'bin'), path.join(root, 'bin'), { recursive: true });
    fs.mkdirSync(path.join(root, '.next'));
    const fakeNext = path.join(root, 'node_modules/next/dist/bin/next.js');
    const marker = path.join(root, 'next-started');
    fs.mkdirSync(path.dirname(fakeNext), { recursive: true });
    fs.writeFileSync(fakeNext, `require('fs').writeFileSync(${JSON.stringify(marker)}, 'started')\n`);
    // A missing manifest is deterministic even when tests run as root.
    const result = spawnSync(process.execPath, [path.join(root, 'bin/pi-web.js')], {
      encoding: 'utf8', timeout: 10000, env: { ...process.env, PI_WEB_NO_OPEN: '1' },
    });
    assert.equal(result.status, 1, result.stderr);
    assert.match(result.stderr, /could not rotate pi-web's preview-mode secrets/);
    assert.equal(fs.existsSync(marker), false, 'Next must never be spawned on rotation failure');
    assert.doesNotMatch(result.stdout + result.stderr, /Ready in|Starting\.\.\./);
  } finally { fs.rmSync(root, { recursive: true, force: true }); }
});

// ---------------------------------------------------------------------------------------------
// Next.js >= 16.4 (the add-on builds 16.4.6) loads the preview-mode secrets from
// <distDir>/server/preview-props.json and compares the x-prerender-revalidate header with THAT
// file; prerender-manifest.json is no longer what decides. Rotating only the manifest therefore
// leaves the published build-time id working, and with it the bypass of proxy.ts (Host, Origin,
// Fetch-Metadata and password checks). The image keeps both files in the private runtime
// directory behind links, so the rotation has to follow the link of the second file as well.
// ---------------------------------------------------------------------------------------------

// The image layout: a read-only .next whose two secret files are links into a private directory.
function imageLayout({ props = true } = {}) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'preview-props-'));
  const next = path.join(root, '.next'), server = path.join(next, 'server'), priv = path.join(root, 'private');
  fs.mkdirSync(server, { recursive: true }); fs.mkdirSync(priv, { mode: 0o700 });
  const manifestTarget = path.join(priv, 'prerender-manifest.json');
  fs.writeFileSync(manifestTarget, JSON.stringify(original), { mode: 0o600 });
  fs.symlinkSync(manifestTarget, path.join(next, 'prerender-manifest.json'));
  const propsTarget = path.join(priv, 'preview-props.json');
  const propsLink = path.join(server, 'preview-props.json');
  if (props) {
    fs.writeFileSync(propsTarget, JSON.stringify(original.preview), { mode: 0o600 });
    fs.symlinkSync(propsTarget, propsLink);
  }
  fs.chmodSync(server, 0o555); fs.chmodSync(next, 0o555);
  const dispose = () => {
    for (const dir of [next, server, priv]) { try { fs.chmodSync(dir, 0o700); } catch { /* already removed */ } }
    fs.rmSync(root, { recursive: true, force: true });
  };
  return { root, next, server, priv, manifestTarget, propsTarget, propsLink, dispose };
}

test('server/preview-props.json is rotated with the same fresh secrets as the manifest, privately and atomically', () => {
  const layout = imageLayout();
  try {
    let previous = original.preview;
    for (let i = 0; i < 2; i++) {
      const result = rotatePreviewSecrets(layout.next);
      assert.equal(result.ok, true, result.reason);
      assert.ok(fs.lstatSync(layout.propsLink).isSymbolicLink(), 'the read-only link must stay a link');
      const manifest = JSON.parse(fs.readFileSync(layout.manifestTarget, 'utf8'));
      const props = JSON.parse(fs.readFileSync(layout.propsTarget, 'utf8'));
      assert.deepEqual(manifest.routes, original.routes);
      for (const key of keys) {
        assert.notEqual(props[key], previous[key], `${key} in server/preview-props.json was not rotated (round ${i + 1})`);
        assert.equal(props[key], manifest.preview[key], `${key} differs between the manifest and server/preview-props.json`);
      }
      // Owner-only whatever the process umask is; no half-written or stray temporary files.
      assert.equal(fs.statSync(layout.propsTarget).mode & 0o777, 0o600, 'preview-props.json must be owner-only');
      assert.equal(fs.statSync(layout.manifestTarget).mode & 0o777, 0o600, 'the manifest must be owner-only');
      assert.deepEqual(fs.readdirSync(layout.priv).sort(), ['prerender-manifest.json', 'preview-props.json']);
      previous = manifest.preview;
    }
  } finally { layout.dispose(); }
});

test('a layout without server/preview-props.json (Next 16.3) still rotates the manifest', () => {
  const layout = imageLayout({ props: false });
  try {
    const result = rotatePreviewSecrets(layout.next);
    assert.equal(result.ok, true, result.reason);
    const manifest = JSON.parse(fs.readFileSync(layout.manifestTarget, 'utf8'));
    for (const key of keys) assert.notEqual(manifest.preview[key], original.preview[key]);
    assert.deepEqual(fs.readdirSync(layout.priv), ['prerender-manifest.json']);
  } finally { layout.dispose(); }
});

for (const [name, reason, damage] of [
  ['is a dangling link', 'missing', layout => fs.rmSync(layout.propsTarget)],
  ['is not valid JSON', 'unreadable', layout => fs.writeFileSync(layout.propsTarget, '{not json')],
  ['lacks a secret', 'unexpected-shape', layout => fs.writeFileSync(layout.propsTarget, JSON.stringify({ previewModeId: 'only-one' }))],
]) {
  test(`rotation fails closed when server/preview-props.json ${name}`, () => {
    const layout = imageLayout();
    try {
      damage(layout);
      const result = rotatePreviewSecrets(layout.next);
      assert.equal(result.ok, false, 'a file Next reads for the preview id must never be left unrotated');
      assert.equal(result.reason, reason);
    } finally { layout.dispose(); }
  });
}

test('rotation fails closed when the private directory cannot be written', { skip: isRoot && 'root ignores directory modes' }, () => {
  const layout = imageLayout();
  try {
    fs.chmodSync(layout.priv, 0o500);
    const result = rotatePreviewSecrets(layout.next);
    assert.equal(result.ok, false);
    assert.equal(result.reason, 'unwritable');
    fs.chmodSync(layout.priv, 0o700);
    assert.deepEqual(fs.readdirSync(layout.priv).sort(), ['prerender-manifest.json', 'preview-props.json'], 'no temporary file may remain');
  } finally { layout.dispose(); }
});

// The image build starts the real Pi Web as root (the add-on smoke test), and every start rotates the
// private files: a new inode owned by the process, mode 0600. Left as they are, the files belong to root
// and the runtime user (UID 1000) cannot read them: the first service start exited again and again with
// nothing but "could not be read". The rotation must fail closed, say which error code stopped it, and
// the Dockerfile test below makes sure the image hands the files back to the runtime user.
for (const [name, file] of [['the manifest', 'manifestTarget'], ['server/preview-props.json', 'propsTarget']]) {
  test(`rotation fails closed and names the error code when ${name} is unreadable by the runtime user`, { skip: isRoot && 'root reads any file' }, () => {
    const layout = imageLayout();
    try {
      fs.chmodSync(layout[file], 0o000);
      const result = rotatePreviewSecrets(layout.next);
      assert.equal(result.ok, false, 'a private file the runtime user cannot read must never be skipped');
      assert.equal(result.reason, 'unreadable');
      assert.equal(result.error.code, 'EACCES');
      assert.match(getRotationWarning(result.reason, result.error), /could not be read \(EACCES\)\./);
      assert.deepEqual(fs.readdirSync(layout.priv).sort(), ['prerender-manifest.json', 'preview-props.json'], 'no temporary file may remain');
    } finally { layout.dispose(); }
  });
}

test('CLI says which error code stopped the rotation when the private manifest cannot be read', { skip: isRoot && 'root reads any file' }, () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'preview-eacces-'));
  try {
    fs.cpSync(path.join(source, 'bin'), path.join(root, 'bin'), { recursive: true });
    fs.mkdirSync(path.join(root, '.next'));
    // What the first service start found in the image: a file the runtime user does not own and cannot read.
    fs.writeFileSync(path.join(root, '.next/prerender-manifest.json'), JSON.stringify(original), { mode: 0o000 });
    const fakeNext = path.join(root, 'node_modules/next/dist/bin/next.js');
    const marker = path.join(root, 'next-started');
    fs.mkdirSync(path.dirname(fakeNext), { recursive: true });
    fs.writeFileSync(fakeNext, `require('fs').writeFileSync(${JSON.stringify(marker)}, 'started')\n`);
    const result = spawnSync(process.execPath, [path.join(root, 'bin/pi-web.js')], {
      encoding: 'utf8', timeout: 10000, env: { ...process.env, PI_WEB_NO_OPEN: '1' },
    });
    assert.equal(result.status, 1, result.stderr);
    assert.match(result.stderr, /could not be read \(EACCES\)\./, 'the add-on log must say which error code stopped the rotation');
    assert.doesNotMatch(result.stderr, new RegExp(root.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')), 'and must not print a path');
    assert.equal(fs.existsSync(marker), false, 'Next must never be spawned with an unrotated preview id');
  } finally { fs.rmSync(root, { recursive: true, force: true }); }
});

test('the rotation warning carries only a plain error code, never a path or a message', () => {
  const denied = Object.assign(new Error("EACCES: permission denied, open '/var/cache/pi-agent-preview/preview-props.json'"), { code: 'EACCES' });
  const warning = getRotationWarning('unreadable', denied);
  assert.match(warning.split('\n')[0], /^Warning: could not rotate pi-web's preview-mode secrets because .* could not be read \(EACCES\)\.$/);
  assert.doesNotMatch(warning, /\/var\/cache|permission denied/);
  for (const code of ['evil\nforged line', 'lower case', 'E'.repeat(40), 42, undefined]) {
    const odd = getRotationWarning('unreadable', Object.assign(new Error('x'), { code }));
    assert.equal(odd, getRotationWarning('unreadable'), `a code like ${JSON.stringify(code)} must not reach the log`);
  }
  assert.equal(getRotationWarning('unreadable', new SyntaxError('Unexpected token')), getRotationWarning('unreadable'));
});

test('CLI refuses to start Next when only server/preview-props.json cannot be rotated', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'preview-props-fail-'));
  try {
    fs.cpSync(path.join(source, 'bin'), path.join(root, 'bin'), { recursive: true });
    fs.mkdirSync(path.join(root, '.next/server'), { recursive: true });
    // The manifest is perfectly rotatable; only the file Next 16.4 really reads is damaged.
    fs.writeFileSync(path.join(root, '.next/prerender-manifest.json'), JSON.stringify(original));
    fs.writeFileSync(path.join(root, '.next/server/preview-props.json'), '{not json');
    const fakeNext = path.join(root, 'node_modules/next/dist/bin/next.js');
    const marker = path.join(root, 'next-started');
    fs.mkdirSync(path.dirname(fakeNext), { recursive: true });
    fs.writeFileSync(fakeNext, `require('fs').writeFileSync(${JSON.stringify(marker)}, 'started')\n`);
    const result = spawnSync(process.execPath, [path.join(root, 'bin/pi-web.js')], {
      encoding: 'utf8', timeout: 10000, env: { ...process.env, PI_WEB_NO_OPEN: '1' },
    });
    assert.equal(result.status, 1, result.stderr);
    assert.match(result.stderr, /could not rotate pi-web's preview-mode secrets/);
    assert.match(result.stderr, /preview-props\.json/, 'the warning must name the file that failed');
    assert.equal(fs.existsSync(marker), false, 'Next must never be spawned with an unrotated preview id');
  } finally { fs.rmSync(root, { recursive: true, force: true }); }
});

test('the image relocates server/preview-props.json and the CI proves the live server honours only the rotated id', () => {
  const read = file => fs.readFileSync(path.join(repo, file), 'utf8');
  const dockerfile = read('Dockerfile');
  // The build fails if Next stops writing the file (a rename upstream would silently re-open the bypass).
  assert.match(dockerfile, /test -f \/opt\/piweb-source\/package\/\.next\/server\/preview-props\.json/);
  assert.match(dockerfile, /cp \/opt\/piweb-source\/package\/\.next\/server\/preview-props\.json \/opt\/piweb-source\/preview-props\.template\.json/);
  assert.match(dockerfile, /install -o 1000 -g 1000 -m 0600 \/opt\/piweb-source\/preview-props\.template\.json \/var\/cache\/pi-agent-preview\/preview-props\.json/);
  assert.match(dockerfile, /rm \/opt\/piweb-source\/package\/\.next\/server\/preview-props\.json/);
  assert.match(dockerfile, /ln -s \/var\/cache\/pi-agent-preview\/preview-props\.json \/opt\/piweb-source\/package\/\.next\/server\/preview-props\.json/);

  const verify = read('tests/ha-nonroot/verify.py');
  assert.match(verify, /\.next\/server\/preview-props\.json/, 'the installed image check must inspect the link');
  assert.match(verify, /preview-props\.template\.json/, 'and compare it with the build-time values');
  assert.match(verify, /x-prerender-revalidate/i, 'and ask the running server which preview id it honours');

  const workflow = read('.github/workflows/build.yml');
  assert.match(workflow, /node --test "\$GITHUB_WORKSPACE\/tests\/preview-live\.test\.mjs"/, 'CI must run the live proof against the real Next build');
});

test('the image gives the private preview files back to the runtime user after the build-time smoke test that starts Pi Web as root', () => {
  const dockerfile = fs.readFileSync(path.join(repo, 'Dockerfile'), 'utf8');
  const smoke = dockerfile.indexOf('node /tmp/omnigent-image-smoke.mjs');
  assert.ok(smoke > 0, 'the smoke test that starts the real launcher (and so rotates the private files as root) is expected in the image build');
  const afterSmoke = dockerfile.slice(smoke);
  // Root-run rotation replaced both files with root-owned ones (0600): put the build-time values back, owned by
  // UID/GID 1000 and owner-only; the launcher rotates them again at every start.
  assert.match(afterSmoke, /install -o 1000 -g 1000 -m 0600 \/opt\/piweb-source\/prerender-manifest\.template\.json \/var\/cache\/pi-agent-preview\/prerender-manifest\.json/);
  assert.match(afterSmoke, /install -o 1000 -g 1000 -m 0600 \/opt\/piweb-source\/preview-props\.template\.json \/var\/cache\/pi-agent-preview\/preview-props\.json/);
  assert.match(afterSmoke, /chown -R 1000:1000 \/var\/cache\/pi-agent-next \/var\/cache\/pi-agent-preview/);
  // And the build fails, rather than the first service start, if anything in them still belongs to someone else.
  assert.match(afterSmoke, /find \/var\/cache\/pi-agent-preview \/var\/cache\/pi-agent-next ! -user 1000/);
  assert.match(afterSmoke, /stat -c '%u:%g:%a' \/var\/cache\/pi-agent-preview\/prerender-manifest\.json \/var\/cache\/pi-agent-preview\/preview-props\.json/);
});
