import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { mkdir, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';

// OpenCode 1.18.33 installs @opencode-ai/plugin into its config directory on
// every start unless node_modules exists there and package-lock.json lists
// every package.json dependency; that install leaks a lock that stalls the
// first BYOK run for minutes (release-gating/298). The image carries the
// installed tree; the launcher hands it to the persistent home on start.
const seeder = new URL('../rootfs/usr/local/libexec/ha-opendesign-opencode-deps', import.meta.url).pathname;
const launcher = await readFile(new URL('../rootfs/usr/local/bin/ha-opendesign', import.meta.url), 'utf8');
const SEED_PACKAGE = '{\n  "dependencies": {\n    "@opencode-ai/plugin": "1.18.33"\n  }\n}\n';
const SEED_LOCK = '{"name":"opencode","lockfileVersion":3,"packages":{"":{"dependencies":{"@opencode-ai/plugin":"1.18.33"}}}}\n';

async function fixture() {
  const root = await mkdtemp(path.join(tmpdir(), 'ha-opencode-deps-'));
  const seed = path.join(root, 'seed');
  await mkdir(path.join(seed, 'node_modules/@opencode-ai/plugin'), { recursive: true });
  await writeFile(path.join(seed, 'node_modules/@opencode-ai/plugin/package.json'), '{"version":"1.18.33"}');
  await writeFile(path.join(seed, 'package.json'), SEED_PACKAGE);
  await writeFile(path.join(seed, 'package-lock.json'), SEED_LOCK);
  return { root, seed, config: path.join(root, 'home/.config/opencode') };
}

function run(seed, config) {
  return spawnSync('sh', [seeder, seed, config], { encoding: 'utf8' });
}

const installed = (config) => existsSync(path.join(config, 'node_modules/@opencode-ai/plugin/package.json'));

test('a fresh home gets the plugin dependencies OpenCode would otherwise install', async () => {
  const { root, seed, config } = await fixture();
  try {
    await mkdir(path.dirname(config), { recursive: true });
    const result = run(seed, config);
    assert.equal(result.status, 0, result.stderr);
    assert.ok(installed(config));
    assert.equal(await readFile(path.join(config, 'package.json'), 'utf8'), SEED_PACKAGE);
    assert.equal(await readFile(path.join(config, 'package-lock.json'), 'utf8'), SEED_LOCK);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test('the files an interrupted OpenCode start leaves behind do not block seeding', async () => {
  const { root, seed, config } = await fixture();
  try {
    await mkdir(config, { recursive: true });
    await writeFile(path.join(config, 'opencode.jsonc'), '{"$schema":"https://opencode.ai/config.json"}');
    await writeFile(path.join(config, '.gitignore'), 'node_modules\n');
    const result = run(seed, config);
    assert.equal(result.status, 0, result.stderr);
    assert.ok(installed(config));
    assert.equal(await readFile(path.join(config, 'opencode.jsonc'), 'utf8'), '{"$schema":"https://opencode.ai/config.json"}');
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test('a restored home with our package.json but no node_modules is seeded again', async () => {
  const { root, seed, config } = await fixture();
  try {
    await mkdir(config, { recursive: true });
    await writeFile(path.join(config, 'package.json'), SEED_PACKAGE);
    await writeFile(path.join(config, 'package-lock.json'), SEED_LOCK);
    const result = run(seed, config);
    assert.equal(result.status, 0, result.stderr);
    assert.ok(installed(config));
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test('an existing node_modules or a user package.json is left to OpenCode', async () => {
  for (const [name, prepare] of [
    ['node_modules', (config) => mkdir(path.join(config, 'node_modules/left-alone'), { recursive: true })],
    ['user package.json', (config) => writeFile(path.join(config, 'package.json'), '{"dependencies":{"my-plugin":"1.0.0"}}')],
  ]) {
    const { root, seed, config } = await fixture();
    try {
      await mkdir(config, { recursive: true });
      await prepare(config);
      const result = run(seed, config);
      assert.equal(result.status, 0, `${name}: ${result.stderr}`);
      assert.ok(!installed(config), `${name}: seed must not be copied`);
      assert.ok(!existsSync(path.join(config, 'package-lock.json')), `${name}: no lock may be added`);
    } finally {
      await rm(root, { recursive: true, force: true });
    }
  }
});

test('a failed copy leaves no partial node_modules behind', async () => {
  const { root, seed, config } = await fixture();
  try {
    await rm(path.join(seed, 'node_modules'), { recursive: true });
    await mkdir(config, { recursive: true });
    const result = run(seed, config);
    assert.notEqual(result.status, 0);
    assert.ok(!existsSync(path.join(config, 'node_modules')), 'OpenCode must still see a missing node_modules');
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test('the launcher seeds OpenCode dependencies as the agent UID before OpenDesign starts', () => {
  const call = launcher.indexOf('/usr/local/libexec/ha-opendesign-opencode-deps /opt/ha-opendesign/agent-deps/opencode-plugin "$DATA_DIR/home/.config/opencode"');
  assert.ok(call > 0, 'launcher must call the seeder with the image seed and the persistent config dir');
  const line = launcher.slice(launcher.lastIndexOf('\n', call), launcher.indexOf('\n', call));
  assert.match(line, /no_supervisor_env\[@\]\}" su-exec open-design:open-design /);
  assert.match(line, /\|\| echo /, 'a failed seed must not stop the add-on; OpenCode then installs on its own');
  assert.ok(call < launcher.indexOf('start_child opendesign'), 'seed before the daemon can start OpenCode');
});

test('the image builds the seed from the committed lock and proves OpenCode then takes no install lock', async () => {
  const dockerfile = await readFile(new URL('../Dockerfile', import.meta.url), 'utf8');
  const manifest = JSON.parse(await readFile(new URL('../runtime/agent-deps/opencode-plugin/package.json', import.meta.url), 'utf8'));
  const opencode = /ARG CORE_OPENCODE_VERSION=(\S+)/.exec(dockerfile)[1];
  // OpenCode asks for the plugin at its own version; the only other key is the
  // toml override (see the advisory test below).
  assert.deepEqual(manifest, { dependencies: { '@opencode-ai/plugin': opencode }, overrides: { toml: '5.0.1' } });
  assert.match(dockerfile, /COPY runtime\/agent-deps\/opencode-plugin\/package\.json runtime\/agent-deps\/opencode-plugin\/package-lock\.json \/opt\/ha-opendesign\/agent-deps\/opencode-plugin\//);
  assert.match(dockerfile, /npm ci --ignore-scripts [^\n]*--prefix \/opt\/ha-opendesign\/agent-deps\/opencode-plugin/);
  assert.match(dockerfile, /\$\{CORE_OPENCODE_VERSION\}[^\n]*opencode-plugin\/node_modules\/@opencode-ai\/plugin\/package\.json/);
  assert.match(dockerfile, /ha-opendesign-opencode-deps \/opt\/ha-opendesign\/agent-deps\/opencode-plugin/);
  assert.match(dockerfile, /opencode models[^\n]*\n[^\n]*locks\/\$\(printf "npm-install:%s" "\$dir" \| sha1sum/);
  assert.match(dockerfile, /test ! -e "\$lock" && cmp -s \/opt\/ha-opendesign\/agent-deps\/opencode-plugin\/package-lock\.json "\$dir\/package-lock\.json"/);
});

test('the seeded tree carries no toml below 5.0.1 (four High toml-node advisories)', async () => {
  // effect 4.0.0-beta.83 asks for toml ^4.1.1; package.json overrides it.
  // GHSA-h895-cgqg-jf52, GHSA-9j65-hcg3-gc64, GHSA-4qx8-w7c3-pj3p and
  // GHSA-9qmh-m7c6-f92p affect toml <= 5.0.0.
  const lock = JSON.parse(await readFile(new URL('../runtime/agent-deps/opencode-plugin/package-lock.json', import.meta.url), 'utf8'));
  const tomls = Object.entries(lock.packages).filter(([name]) => /(^|\/)node_modules\/toml$/.test(name));
  assert.ok(tomls.length > 0, 'the lock should still contain toml (effect depends on it)');
  for (const [name, entry] of tomls) {
    const [major, minor, patch] = entry.version.split('.').map(Number);
    assert.ok(major > 5 || (major === 5 && (minor > 0 || patch >= 1)), `${name} is ${entry.version}; needs >= 5.0.1`);
  }
});
