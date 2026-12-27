// Exercise the patched upstream rotation against the image's read-only .next layout.
//
// Pi Web 0.25.0 rotates both preview-secret files at every start and refuses to start when it
// cannot (bin/rotate-preview-secrets.js). Upstream wrote the temporary file next to the file
// it replaces, i.e. inside .next, which root owns in the image: the service (UID 1000) would
// never start. patches/pi-web-source/pi-web-0.25.0-preview-symlink-rotation.patch (shared with
// the PaaS k3s and Podman packages) writes through the links into /var/cache/pi-agent-preview.
//
// PI_WEB_ROOT is the patched upstream checkout (CI: right after the three source patches).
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
const { rotatePreviewSecrets } = require(path.join(source, 'bin/rotate-preview-secrets.js'));
const keys = ['previewModeId', 'previewModeSigningKey', 'previewModeEncryptionKey'];
const original = { preview: Object.fromEntries(keys.map(k => [k, 'public-build-value'])), routes: { fixture: true } };
const repo = path.join(path.dirname(new URL(import.meta.url).pathname), '..');
const isRoot = typeof process.getuid === 'function' && process.getuid() === 0;

// Next.js >= 16.4 (the add-on builds 16.5.1) loads the preview-mode secrets from
// <distDir>/server/preview-props.json and compares the x-prerender-revalidate header with THAT
// file. The image keeps both files in the private runtime directory behind links.
function imageLayout() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'preview-props-'));
  const next = path.join(root, '.next'), server = path.join(next, 'server'), priv = path.join(root, 'private');
  fs.mkdirSync(server, { recursive: true }); fs.mkdirSync(priv, { mode: 0o700 });
  const manifestTarget = path.join(priv, 'prerender-manifest.json');
  const manifestLink = path.join(next, 'prerender-manifest.json');
  fs.writeFileSync(manifestTarget, JSON.stringify(original), { mode: 0o600 });
  fs.symlinkSync(manifestTarget, manifestLink);
  const propsTarget = path.join(priv, 'preview-props.json');
  const propsLink = path.join(server, 'preview-props.json');
  fs.writeFileSync(propsTarget, JSON.stringify(original.preview), { mode: 0o600 });
  fs.symlinkSync(propsTarget, propsLink);
  fs.chmodSync(server, 0o555); fs.chmodSync(next, 0o555);
  const dispose = () => {
    for (const dir of [next, server, priv]) { try { fs.chmodSync(dir, 0o700); } catch { /* already removed */ } }
    fs.rmSync(root, { recursive: true, force: true });
  };
  return { root, next, server, priv, manifestTarget, manifestLink, propsTarget, propsLink, dispose };
}

test('both files are rotated through their links with the same fresh secrets, privately and atomically, while .next stays read-only', () => {
  const layout = imageLayout();
  try {
    let previous = original.preview;
    for (let i = 0; i < 2; i++) {
      const result = rotatePreviewSecrets(layout.next);
      assert.deepEqual(result, { ok: true });
      for (const [link, target] of [[layout.manifestLink, layout.manifestTarget], [layout.propsLink, layout.propsTarget]]) {
        assert.ok(fs.lstatSync(link).isSymbolicLink(), `${path.basename(link)}: the read-only link must stay a link`);
        assert.equal(fs.readlinkSync(link), target);
        // Owner-only whatever the process umask is.
        assert.equal(fs.statSync(target).mode & 0o777, 0o600, `${path.basename(target)} must be owner-only`);
      }
      const manifest = JSON.parse(fs.readFileSync(layout.manifestTarget, 'utf8'));
      const props = JSON.parse(fs.readFileSync(layout.propsTarget, 'utf8'));
      assert.deepEqual(manifest.routes, original.routes);
      for (const key of keys) {
        assert.notEqual(props[key], previous[key], `${key} in server/preview-props.json was not rotated (round ${i + 1})`);
        assert.equal(props[key], manifest.preview[key], `${key} differs between the manifest and server/preview-props.json`);
      }
      // No half-written or stray temporary files, neither in the private directory nor in .next.
      assert.deepEqual(fs.readdirSync(layout.priv).sort(), ['prerender-manifest.json', 'preview-props.json']);
      assert.deepEqual(fs.readdirSync(layout.next).sort(), ['prerender-manifest.json', 'server']);
      assert.deepEqual(fs.readdirSync(layout.server), ['preview-props.json']);
      previous = manifest.preview;
    }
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
// and the runtime user (UID 1000) cannot read them. The rotation must fail closed, and the Dockerfile test
// below makes sure the image hands the files back to the runtime user.
for (const [name, file] of [['the manifest', 'manifestTarget'], ['server/preview-props.json', 'propsTarget']]) {
  test(`rotation fails closed when ${name} is unreadable by the runtime user`, { skip: isRoot && 'root reads any file' }, () => {
    const layout = imageLayout();
    try {
      fs.chmodSync(layout[file], 0o000);
      const result = rotatePreviewSecrets(layout.next);
      assert.equal(result.ok, false, 'a private file the runtime user cannot read must never be skipped');
      assert.equal(result.reason, 'unreadable');
      assert.deepEqual(fs.readdirSync(layout.priv).sort(), ['prerender-manifest.json', 'preview-props.json'], 'no temporary file may remain');
    } finally { layout.dispose(); }
  });
}

// One launch of the real launcher on a copy of bin/ with a fake Next, so nothing but the rotation runs.
function launchWithFakeNext(prepare) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'preview-cli-'));
  try {
    fs.cpSync(path.join(source, 'bin'), path.join(root, 'bin'), { recursive: true });
    fs.copyFileSync(path.join(source, 'package.json'), path.join(root, 'package.json'));
    fs.mkdirSync(path.join(root, '.next/server'), { recursive: true });
    prepare(root);
    const fakeNext = path.join(root, 'node_modules/next/dist/bin/next');
    const marker = path.join(root, 'next-started');
    fs.mkdirSync(path.dirname(fakeNext), { recursive: true });
    for (const file of [fakeNext, `${fakeNext}.js`]) fs.writeFileSync(file, `require('fs').writeFileSync(${JSON.stringify(marker)}, 'started')\n`);
    const home = path.join(root, 'home'); fs.mkdirSync(home);
    const result = spawnSync(process.execPath, [path.join(root, 'bin/pi-web.js'), '--port', '0', '--hostname', '127.0.0.1', '--no-open'], {
      encoding: 'utf8', timeout: 20000,
      env: { ...process.env, HOME: home, PI_CODING_AGENT_DIR: path.join(home, 'agent'), PI_WEB_NO_OPEN: '1', PI_WEB_SKIP_VERSION_CHECK: '1' },
    });
    return { result, started: fs.existsSync(marker), root };
  } finally {
    for (const dir of [path.join(root, 'private'), path.join(root, '.next/server'), path.join(root, '.next')]) {
      try { fs.chmodSync(dir, 0o700); } catch { /* not created */ }
    }
    fs.rmSync(root, { recursive: true, force: true });
  }
}

test('the launcher refuses to start Next when server/preview-props.json cannot be rotated, naming only the file', () => {
  const { result, started, root } = launchWithFakeNext(dir => {
    // The manifest is perfectly rotatable; only the file Next 16.4+ really reads is damaged.
    fs.writeFileSync(path.join(dir, '.next/prerender-manifest.json'), JSON.stringify(original));
    fs.writeFileSync(path.join(dir, '.next/server/preview-props.json'), '{not json');
  });
  assert.equal(result.status, 1, result.stderr);
  assert.match(result.stderr, /Cannot start pi-web safely\. \.next\/server\/preview-props\.json could not be read\./);
  assert.doesNotMatch(result.stderr, new RegExp(root.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')), 'the add-on log gets no absolute path');
  assert.equal(started, false, 'Next must never be spawned with an unrotated preview id');
});

test('the launcher refuses to start Next when a private link cannot be written through', { skip: isRoot && 'root ignores directory modes' }, () => {
  const { result, started } = launchWithFakeNext(dir => {
    const priv = path.join(dir, 'private'); fs.mkdirSync(priv, { mode: 0o700 });
    for (const [name, value] of [['prerender-manifest.json', original], ['server/preview-props.json', original.preview]]) {
      const target = path.join(priv, path.basename(name));
      fs.writeFileSync(target, JSON.stringify(value), { mode: 0o600 });
      fs.symlinkSync(target, path.join(dir, '.next', name));
    }
    fs.chmodSync(path.join(dir, '.next/server'), 0o555); fs.chmodSync(path.join(dir, '.next'), 0o555);
    fs.chmodSync(priv, 0o500);
  });
  assert.equal(result.status, 1, result.stderr);
  assert.match(result.stderr, /Cannot start pi-web safely\. \.next\/server\/preview-props\.json could not be replaced\./);
  assert.equal(started, false, 'Next must never be spawned with an unrotated preview id');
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
  assert.match(dockerfile, /ln -s \/var\/cache\/pi-agent-preview\/prerender-manifest\.json \/opt\/piweb-source\/package\/\.next\/prerender-manifest\.json/);

  const verify = read('tests/ha-nonroot/verify.py');
  assert.match(verify, /\.next\/server\/preview-props\.json/, 'the installed image check must inspect the link');
  assert.match(verify, /preview-props\.template\.json/, 'and compare it with the build-time values');
  assert.match(verify, /x-prerender-revalidate/i, 'and ask the running server which preview id it honours');

  const workflow = read('.github/workflows/build.yml');
  assert.match(workflow, /node --test "\$GITHUB_WORKSPACE\/tests\/preview-live\.test\.mjs"/, 'CI must run the live proof against the real Next build');
  assert.match(workflow, /node --test "\$GITHUB_WORKSPACE\/patches\/tests\/container-layout-live\.test\.mjs"/, 'and the shared container-layout proof');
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
