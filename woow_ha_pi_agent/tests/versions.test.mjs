// cli-runtime/versions.json is the single source of the bundled Omnigent
// plugin, Agent Connect, Omnigent CLI, Claude Code and Codex versions. The
// package locks, the hash-locked Omnigent requirements, the reminder patch's
// validated version and the vendored archives' record must agree with it, and
// the Dockerfile, CI and image smoke must read it rather than repeat it.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { spawnSync } from 'node:child_process';

const root = path.resolve(import.meta.dirname, '..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
const pins = JSON.parse(read('cli-runtime/versions.json'));
const SEMVER = /^\d+\.\d+\.\d+$/;
const PLUGIN_VERSION = /^\d+\.\d+\.\d+(?:-rc\.\d+)?$/;
const escape = value => value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const mentions = (text, literal) => new RegExp(`(?<![\\w.])${escape(literal)}(?![\\w.])`).test(text);

const tar = (...args) => {
  const result = spawnSync('tar', args, { maxBuffer: 64 * 1024 * 1024 });
  assert.equal(result.status, 0, `tar ${args.join(' ')}: ${result.stderr}`);
  return result.stdout;
};
test('versions.json pins exact versions and the hash-checked frozen plugin archives', () => {
  for (const name of ['omnigentPlugin', 'agentConnect']) assert.match(pins[name]?.version ?? '', PLUGIN_VERSION, `${name}.version`);
  for (const name of ['omnigent', 'claude', 'codex']) assert.match(pins[name]?.version ?? '', SEMVER, `${name}.version`);
  const manifest = JSON.parse(read('candidate-packages/manifest.json')).artifacts;
  for (const [name, packageName] of [['omnigentPlugin', 'woowtech-pi-omnigent-plugin'], ['agentConnect', 'woowtech-pi-paseo']]) {
    const { version, archive, sha256, sourceCommit } = pins[name];
    assert.equal(archive, `candidate-packages/${packageName}-${version}.tgz`, name);
    assert.match(sha256, /^[0-9a-f]{64}$/, name);
    assert.match(sourceCommit, /^[0-9a-f]{40}$/, name);
    assert.equal(createHash('sha256').update(fs.readFileSync(path.join(root, archive))).digest('hex'), sha256, name);
    const candidate = manifest.find(row => row.file === path.basename(archive));
    assert.equal(candidate?.sha256, sha256, `${name}: manifest.json`);
    assert.equal(candidate?.sourceCommit, sourceCommit, `${name}: manifest.json`);
    if (pins[name].combinedPatchSha256) assert.equal(candidate?.combinedPatchSha256, pins[name].combinedPatchSha256, `${name}: combined patch manifest`);
    if (pins[name].adapterSha256) assert.equal(candidate?.adapterSha256, pins[name].adapterSha256, `${name}: adapter manifest`);
  }
  assert.equal(manifest.find(row => row.file === path.basename(pins.agentConnect.archive)).runtimeRevision, pins.agentConnect.runtimeRevision, 'manifest.json');
});

test('the paired plugin archives are the verified GitHub release assets', () => {
  assert.equal(pins.agentConnect.version, '0.1.30');
  assert.equal(pins.agentConnect.sourceCommit, '0cf022b7d4e17eea8e84e220e6fb7075eabbfe16');
  assert.equal(pins.agentConnect.archiveBuildCommit, '0cf022b7d4e17eea8e84e220e6fb7075eabbfe16');
  assert.equal(pins.agentConnect.sourceCommit, pins.agentConnect.archiveBuildCommit);
  assert.equal(pins.agentConnect.sha256, '1d2b00f4aa04c59b09e81d797a78e2679c0a7ce0d8931b498834d8582d7816f8');
  assert.equal(pins.agentConnect.adapterSha256, '22d3a604d0c3ddc9305afe07f9f68524bec906fddb16636c08ac2783b4442a6c');
  assert.equal(pins.omnigentPlugin.version, '0.3.45');
  assert.equal(pins.omnigentPlugin.sourceCommit, 'c4176e0c8b26e64b77fb48cc33e1f6568b1a2adc');
  assert.equal(pins.omnigentPlugin.sha256, '89b69e8fe989d240cd2522bd3462f245e7d7da37a1dd2523885120ceeee25ccc');
  assert.equal(pins.omnigentPlugin.combinedPatchSha256, '5762db121641d8c686003d57c45a0b31264022d9357f1bcbcf35e0246e7356b6');
  const manifest = JSON.parse(read('candidate-packages/manifest.json')).artifacts;
  const releases = {
    'woowtech-pi-paseo-0.1.30.tgz': 'https://github.com/WOOWTECH/pi-paseo-plugin/releases/download/v0.1.30/woowtech-pi-paseo-0.1.30.tgz',
    'woowtech-pi-omnigent-plugin-0.3.45.tgz': 'https://github.com/WOOWTECH/pi-omnigent-plugin/releases/download/v0.3.45/woowtech-pi-omnigent-plugin-0.3.45.tgz',
  };
  for (const pin of [pins.agentConnect, pins.omnigentPlugin]) {
    const row = manifest.find(item => item.file === path.basename(pin.archive));
    assert.equal(row?.status, 'verified GitHub release asset');
    assert.equal(row?.releaseUrl, releases[row.file], 'the release asset URL of these exact bytes');
  }
  assert.equal(pins.agentConnect.paseoVersion, '0.18.1');
  assert.equal(pins.agentConnect.runtimeRevision, '0.18.1-r1-650ff47586d4');
});

test('the pinned Omnigent archive contains the exact candidate package identity', () => {
  const pin = pins.omnigentPlugin;
  const pkg = JSON.parse(tar('-xzOf', path.join(root, pin.archive), 'package/package.json'));
  assert.equal(pkg.name, '@woowtech/pi-omnigent-plugin');
  assert.equal(pkg.version, pin.version);
  const patch = tar('-xzOf', path.join(root, pin.archive), 'package/integrations/pi-web/combined.adapter.patch');
  assert.equal(createHash('sha256').update(patch).digest('hex'), pin.combinedPatchSha256);
  const metadata = JSON.parse(tar('-xzOf', path.join(root, pin.archive), 'package/integrations/pi-web/combined.adapter-meta.json'));
  assert.equal(metadata.patchSha256, pin.combinedPatchSha256);
  assert.equal(metadata.paseo.packageName, '@woowtech/pi-paseo');
  assert.equal(metadata.paseo.packageVersion, pins.agentConnect.version);
  const paseoAdapter = tar('-xzOf', path.join(root, pins.agentConnect.archive), 'package/host/adapter.patch');
  assert.equal(metadata.paseo.adapterPatchSha256, pins.agentConnect.adapterSha256);
  assert.equal(createHash('sha256').update(paseoAdapter).digest('hex'), metadata.paseo.adapterPatchSha256);
  // 0.3.45 also accepts Agent Connect 0.1.29 and 0.1.28 (same adapter bytes), so either package can be rolled back alone.
  assert.deepEqual(metadata.paseo.compatiblePackageVersions, ['0.1.29', '0.1.28']);
  assert.equal(metadata.omnigent.packageName, pkg.name);
  assert.equal(metadata.omnigent.packageVersion, pin.version);
  const omnigentAdapter = tar('-xzOf', path.join(root, pin.archive), 'package/integrations/pi-web/adapter.patch');
  assert.equal(metadata.omnigent.adapterPatchSha256, createHash('sha256').update(omnigentAdapter).digest('hex'));
});

test('the Agent Connect archive is the pinned release: no bundled web client, runtime revision derived from its lockfile', () => {
  const { version, archive, paseoVersion, runtimeRevision } = pins.agentConnect;
  assert.deepEqual(fs.readdirSync(path.join(root, 'candidate-packages')).filter(name => /^woowtech-pi-paseo-.*\.tgz$/.test(name)), [path.basename(archive)],
    'exactly one Agent Connect archive: the Dockerfile COPY matches it by pattern');
  const pkg = JSON.parse(tar('-xzOf', path.join(root, archive), 'package/package.json'));
  assert.equal(pkg.name, '@woowtech/pi-paseo'); assert.equal(pkg.version, version);
  const members = tar('-tzf', path.join(root, archive)).toString().split('\n').filter(Boolean);
  assert.deepEqual(members.filter(member => /web-client/.test(member)), [], 'the bundled web client is gone since 0.1.23');
  for (const member of ['package/src/host-api.mjs', 'package/src/runtime-layout.mjs', 'package/runtime/package-lock.json']) assert.ok(members.includes(member), member);
  // The plugin names its runtime '<paseo version>-r<generation>-<first 12 of the lockfile sha256>'.
  const lock = createHash('sha256').update(tar('-xzOf', path.join(root, archive), 'package/runtime/package-lock.json')).digest('hex');
  assert.match(paseoVersion, SEMVER);
  assert.equal(runtimeRevision.replace(/-r\d+-/, '-r-'), `${paseoVersion}-r-${lock.slice(0, 12)}`);
  const runtime = JSON.parse(tar('-xzOf', path.join(root, archive), 'package/runtime/package.json'));
  assert.equal(runtime.dependencies['@getpaseo/cli'], paseoVersion, 'the daemon the runtime installs');
});

test('Agent Connect 0.1.30 carries the exact adapter and the rebuilt Better Paseo payload', () => {
  const pin = pins.agentConnect;
  const adapterMeta = JSON.parse(tar('-xzOf', path.join(root, pin.archive), 'package/host/adapter-meta.json'));
  const adapter = tar('-xzOf', path.join(root, pin.archive), 'package/host/adapter.patch');
  assert.equal(createHash('sha256').update(adapter).digest('hex'), pin.adapterSha256);
  assert.equal(adapterMeta.patchSha256, pin.adapterSha256);
  assert.equal(pin.runtimeRevision, '0.18.1-r1-650ff47586d4');
  const provenance = JSON.parse(tar('-xzOf', path.join(root, pin.archive), 'package/runtime/better-paseo/provenance.json'));
  assert.equal(provenance.smartCommit, '15153f0c178973d02e679e8bdbe2430404317ffe');
  for (const [file, hash] of Object.entries({
    'index.client.ts': '8dabc689dd06538eb412313485ab19a768d24da287b07e2ca9627d9bbff3519e',
    'index.server.ts': 'e2dcac63d3a3c2816b9e3c639e6abb2f71a5a50872af989dd6b83a7299bdcccd',
    'server/builtin.js': 'efaff4a20d9c83b54fa5c34d803f051a23db3cd8e1f3c100b41706a01a911f91',
    'builtin-build.json': 'ae4909d200c5580b05cb35c7ffb34b36614f3159ff7a4a56d634a57f143b686f',
    'THIRD_PARTY_NOTICES.txt': '1d89a0c7fddb8b83545bb727b9c1bb9bac35f1bbc173bc01081bb591ffc2f1e6',
  })) assert.equal(provenance.files[file], hash, file);
});

test('no bundled extension lists a host-provided Pi package in dependencies (Pi SDK 1.11 warns in every new chat)', () => {
  // Pi Web 0.25 (SDK 1.11, core/resource-loader.js collectExtensionPackageWarnings) shows a warning toast in every new
  // conversation for an extension package whose package.json lists one of these in "dependencies". Agent Connect 0.1.29
  // listed @earendil-works/pi-coding-agent there, and the toast covered the first reply on HAOS; 0.1.30 moved it to
  // peerDependencies with a "*" range.
  const hostProvided = ['@earendil-works/pi-agent-core', '@earendil-works/pi-ai', '@earendil-works/pi-coding-agent', '@earendil-works/pi-tui',
    '@mariozechner/pi-agent-core', '@mariozechner/pi-ai', '@mariozechner/pi-coding-agent', '@mariozechner/pi-tui', '@sinclair/typebox', 'typebox'];
  const archives = fs.readdirSync(path.join(root, 'candidate-packages')).filter(name => name.endsWith('.tgz'));
  assert.deepEqual(archives.sort(), [path.basename(pins.omnigentPlugin.archive), path.basename(pins.agentConnect.archive), 'woowtech-pi-agent-shared-runtime-0.1.6.tgz'].sort());
  for (const archive of archives) {
    const pkg = JSON.parse(tar('-xzOf', path.join(root, 'candidate-packages', archive), 'package/package.json'));
    assert.deepEqual(Object.keys(pkg.dependencies ?? {}).filter(name => hostProvided.includes(name)), [], archive);
  }
  const agentConnect = JSON.parse(tar('-xzOf', path.join(root, pins.agentConnect.archive), 'package/package.json'));
  assert.equal(agentConnect.peerDependencies['@earendil-works/pi-coding-agent'], '*');
});

test('the bundled Agent Connect writes dictation off unless the owner set it, and the add-on does not override it', () => {
  // Paseo 0.18.1 enables dictation by default and then downloads a ~630 MB speech model on first start;
  // Agent Connect 0.1.29+ writes features.dictation.enabled=false when config.json has no value.
  const runtime = tar('-xzOf', path.join(root, pins.agentConnect.archive), 'package/src/runtime.mjs').toString();
  assert.match(runtime, /function dictationSetting\(dictation\) \{\n\s+return typeof dictation\?\.enabled === 'boolean' \? dictation : \{ \.\.\.dictation, enabled: false \};/);
  assert.match(runtime, /dictation: dictationSetting\(config\.features\?\.dictation\)/);
  // PASEO_DICTATION_ENABLED in the daemon environment would win over config.json; nothing in the image sets it.
  const offenders = [];
  const walk = dir => {
    for (const entry of fs.readdirSync(path.join(root, dir), { withFileTypes: true })) {
      const rel = path.join(dir, entry.name);
      if (entry.isDirectory()) walk(rel);
      else if (entry.isFile() && /PASEO_DICTATION/.test(fs.readFileSync(path.join(root, rel), 'latin1'))) offenders.push(rel);
    }
  };
  walk('rootfs');
  for (const file of ['Dockerfile', 'config.yaml']) if (/PASEO_DICTATION/.test(read(file))) offenders.push(file);
  assert.deepEqual(offenders, []);
});

test('the Claude Code and Codex package locks install the pinned versions', () => {
  for (const [name, pkg] of [['claude', '@anthropic-ai/claude-code'], ['codex', '@openai/codex']]) {
    const manifest = JSON.parse(read(`cli-runtime/${name}/package.json`));
    const lock = JSON.parse(read(`cli-runtime/${name}/package-lock.json`));
    assert.equal(manifest.dependencies[pkg], pins[name].version, `cli-runtime/${name}/package.json`);
    assert.equal(lock.packages[''].dependencies[pkg], pins[name].version, `cli-runtime/${name}/package-lock.json root`);
    assert.equal(lock.packages[`node_modules/${pkg}`].version, pins[name].version, `cli-runtime/${name}/package-lock.json ${pkg}`);
  }
});

test('the hash-locked Omnigent requirements and the reminder patch gate use the pinned CLI', () => {
  const version = escape(pins.omnigent.version);
  assert.match(read('cli-runtime/omnigent/requirements.in'), new RegExp(`^omnigent==${version}$`, 'm'));
  assert.match(read('cli-runtime/omnigent/requirements.lock'), new RegExp(`^omnigent==${version} \\\\$`, 'm'));
  assert.match(read('patches/omnigent-reminder-patch/omnigent-reminder-patch.py'), new RegExp(`^EXPECTED_VERSION = "${version}"$`, 'm'),
    'revalidate the reminder patch anchors before moving the Omnigent CLI');
});

test('the Dockerfile, CI and image checks read the pins instead of repeating them', () => {
  const { omnigentPlugin, agentConnect } = pins;
  const literals = [omnigentPlugin.version, omnigentPlugin.sha256, pins.omnigent.version, pins.claude.version, pins.codex.version,
    agentConnect.version, agentConnect.sha256, agentConnect.sourceCommit, agentConnect.paseoVersion, agentConnect.runtimeRevision];
  for (const file of ['Dockerfile', '.github/workflows/build.yml', 'tests/omnigent-image-smoke.mjs', 'tests/cli-image-layers.mjs',
    'tests/paseo-image-smoke.mjs', 'tests/paseo-native-runtime.mjs', 'patches/build-paseo.mjs', 'patches/split-paseo-runtime.mjs']) {
    const text = read(file);
    for (const literal of literals) assert.equal(mentions(text, literal), false, `${file} repeats ${literal}; read cli-runtime/versions.json`);
  }
  const dockerfile = read('Dockerfile');
  assert.ok(dockerfile.includes("plugin_semver='^[0-9]+[.][0-9]+[.][0-9]+(-rc[.][0-9]+)?$'"),
    'plugin pins accept an explicit rc.N prerelease while CLI pins remain stable-only');
  assert.ok(dockerfile.includes("^candidate-packages/woowtech-pi-omnigent-plugin-[0-9]+[.][0-9]+[.][0-9]+(-rc[.][0-9]+)?[.]tgz$"),
    'the checksum-pinned candidate archive filename accepts the exact rc.N suffix');
  assert.match(dockerfile, /^COPY cli-runtime\/versions\.json \/tmp\/versions\.json$/m, 'the pins stage reads versions.json');
  assert.match(dockerfile, /^COPY cli-runtime\/versions\.json \/usr\/local\/share\/woow-ha-pi-agent\/versions\.json$/m,
    'the image smoke reads the pins the image was built from');
  // Agent Connect: the pins stage splits the pins; the builder takes the one vendored archive by pattern.
  for (const [pin, key] of [['version', 'version'], ['sha256', 'sha256'], ['runtime-revision', 'runtimeRevision']]) {
    assert.match(dockerfile, new RegExp(`^\\s*pin agent-connect/${pin} \\.agentConnect\\.${key} `, 'm'), `the pins stage reads agentConnect.${key}`);
  }
  assert.match(dockerfile, /^COPY --from=pins \/pins\/agent-connect\/ \/tmp\/pins\/agent-connect\/$/m);
  assert.match(dockerfile, /^COPY candidate-packages\/woowtech-pi-paseo-\*\.tgz \/tmp\/paseo\.tgz$/m, 'one archive, matched by pattern, so a new release needs no Dockerfile edit');
  assert.match(dockerfile, /PI_PASEO_EXPECTED_VERSION="\$\(< \/tmp\/pins\/agent-connect\/version\)"/);
  assert.match(dockerfile, /PI_PASEO_EXPECTED_RUNTIME_REVISION="\$\(< \/tmp\/pins\/agent-connect\/runtime-revision\)"/);
});

test('the image smoke exercises real sessions JSON over gzip HTTP with owned synthetic fixtures', () => {
  const smoke = read('tests/omnigent-image-smoke.mjs');
  const acceptance = read('tests/sessions-http-json-acceptance.mjs');
  const dockerfile = read('Dockerfile');
  assert.match(smoke, /verifySessionsHttpJson\(/);
  assert.match(dockerfile, /^COPY tests\/sessions-http-json-acceptance\.mjs \/tmp\/sessions-http-json-acceptance\.mjs$/m);
  assert.match(acceptance, /accept-encoding': 'gzip'/);
  assert.match(acceptance, /gunzipSync\(response\.body, \{ maxOutputLength: MAX_JSON_BYTES \}\)/);
  assert.match(acceptance, /JSON\.parse\(decoded\.toString\('utf8'\)\)/);
  assert.match(acceptance, /await fetchResponse\.json\(\)/, 'the standard client JSON path parses transparently decompressed gzip');
  assert.match(acceptance, /MAX_WIRE_BYTES = 1024 \* 1024/);
  assert.match(acceptance, /assert\.equal\(target\.hostname, '127\.0\.0\.1'/);
  assert.match(acceptance, /result\.on\('aborted'/);
  assert.match(acceptance, /result\.on\('error'/);
  assert.match(acceptance, /minimumSessions = 24/);
});


test('Pi Web is rebuilt from exact 0.25.0 source with the three shared, hash-locked source patches and a Next 16.5.1 security gate', () => {
  const pin = JSON.parse(read('patches/pi-web-source/build-pins.json'));
  const sha = file => createHash('sha256').update(fs.readFileSync(path.join(root, file))).digest('hex');
  assert.equal(pin.version, '0.25.0');
  assert.equal(pin.sourceRef, 'v0.25.0');
  assert.equal(pin.sourceCommit, '167d493f94a52682f70fe63bbc918cd8792886b7');
  assert.equal(pin.nextVersion, '16.5.1');
  assert.equal(pin.eslintConfigNextVersion, '16.5.1');
  assert.equal(pin.piSdkVersion, '1.11.0');
  assert.equal(pin.buildId, 'woow-pi-web-0.25.0-c1');
  assert.equal(pin.auditLevel, 'high');
  // Applied in this order; each file is the one the PaaS k3s and Podman packages carry (byte for byte).
  assert.deepEqual(pin.sourcePatches.map(entry => entry.patch), [
    'patches/pi-web-source/pi-web-0.25.0-deps.patch',
    'patches/pi-web-source/pi-web-0.25.0-preview-symlink-rotation.patch',
    'patches/pi-web-source/pi-web-0.25.0-settings-tabs.patch',
  ]);
  for (const entry of pin.sourcePatches) assert.equal(sha(entry.patch), entry.sha256, entry.patch);
  assert.equal(pin.patch, pin.sourcePatches[0].patch);
  assert.equal(pin.patchSha256, pin.sourcePatches[0].sha256);
  assert.deepEqual(fs.readdirSync(path.join(root, 'patches/pi-web-source')).sort(),
    ['build-pins.json', ...pin.sourcePatches.map(entry => path.basename(entry.patch))].sort(), 'no stale 0.12 patch is left to apply');
  const deps = read(pin.patch);
  assert.match(deps, /"next": "16\.5\.1"/);
  assert.match(deps, /\+    "ws": "8\.23\.1"/, 'the ws override HA carried for 0.12 is in the shared patch');
  assert.match(deps, /\+    "parse5": "8\.1\.1"/);
  assert.match(deps, /\+    "es-toolkit": "1\.53\.1"/);
  assert.match(deps, /generateBuildId: async \(\) => "woow-pi-web-0\.25\.0-c1"/);
  const rotation = read(pin.sourcePatches[1].patch);
  assert.match(rotation, /fs\.lstatSync\(link\)\.isSymbolicLink\(\) \? fs\.realpathSync\(link\) : link/);
  const tabs = read(pin.sourcePatches[2].patch);
  for (const literal of ['"/omnigent?embedded=1"', '"/paseo/setup?embedded=1"', '"/ai-accounts?embedded=1"', '__INGRESS_PATH__'])
    assert.ok(tabs.includes(literal), `settings tabs patch: ${literal}`);

  const dockerfile = read('Dockerfile');
  assert.match(dockerfile, /^ARG PI_WEB_VERSION=0\.25\.0$/m);
  assert.match(dockerfile, /^ARG PI_WEB_SOURCE_COMMIT=167d493f94a52682f70fe63bbc918cd8792886b7$/m);
  assert.match(dockerfile, /test \"\$PI_WEB_SOURCE_COMMIT\" = \"\$PINNED_SOURCE_COMMIT\"/);
  assert.match(dockerfile, /refs\/tags\/\$PINNED_SOURCE_REF/);
  assert.match(dockerfile, /rev-parse \"refs\/tags\/\$PINNED_SOURCE_REF\^\{commit\}\"/);
  assert.match(dockerfile, /git -C \"\$ROOT\" checkout --detach \"\$PINNED_SOURCE_COMMIT\"/);
  assert.ok(dockerfile.includes('for (const p of require(process.argv[1]).sourcePatches) console.log(p.sha256 + "  /opt/" + p.patch)'),
    'the Dockerfile applies sourcePatches in their recorded order');
  assert.ok(dockerfile.includes('echo "$entry" | sha256sum --check --strict -;'), 'each source patch is hash-checked before it is applied');
  assert.ok(dockerfile.includes('test "${#SOURCE_PATCHES[@]}" -eq 3;'));
  assert.doesNotMatch(dockerfile, /preview-rotation\.patch|patch-omnigent-settings|patch-chatgpt-device-id|print-compiled-settings-pins|MCP_TYPESCRIPT_PREAMBLE/);
  assert.ok(dockerfile.includes('rm -rf \"$ROOT/.git\" \"$ROOT/.next/cache\" \"$ROOT/node_modules/.cache\"'));
  assert.ok(dockerfile.includes('test ! -e \"$ROOT/.git\" && test ! -e \"$ROOT/.next/cache\"'));
  assert.match(dockerfile, /npm ci --include=dev/);
  assert.match(dockerfile, /npm audit --audit-level=high/);
  assert.match(dockerfile, /NEXT_TELEMETRY_DISABLED=1 npm run build/);
  assert.match(dockerfile, /node_modules\/next\/package\.json/);
  assert.match(dockerfile, /\.next\/BUILD_ID/);
  // pi-web update would put an unpatched npm Pi Web beside this one: the wrapper refuses it, and the notice is off.
  assert.match(dockerfile, /install -m 0755 \/opt\/patches\/pi-web-wrapper\.sh \/opt\/piweb\/bin\/pi-web/);
  assert.doesNotMatch(dockerfile, /ln -s \.\.\/lib\/node_modules\/@agegr\/pi-web\/bin\/pi-web\.js/);
  assert.match(dockerfile, /^\s+PI_WEB_SKIP_VERSION_CHECK=1$/m);
  assert.match(dockerfile, /node --test \/opt\/patches\/tests\/chatgpt-device-id-upstream\.test\.mjs/);
  assert.match(dockerfile, /node \/opt\/patches\/tests\/pi-sdk-cjk-paths\.mjs /);
  const wrapper = read('patches/pi-web-wrapper.sh');
  assert.match(wrapper, /if \[ "\$\{1:-\}" = update \]; then/);
  assert.match(wrapper, /export PI_WEB_SKIP_VERSION_CHECK="\$\{PI_WEB_SKIP_VERSION_CHECK:-1\}"/);
  assert.equal(fs.statSync(path.join(root, 'patches/pi-web-wrapper.sh')).mode & 0o111, 0o111, 'the wrapper is executable in git');

  const workflow = read('.github/workflows/build.yml');
  assert.match(workflow, /Build pinned Pi Web source and validate native settings/);
  assert.match(workflow, /jq -er '\.sourcePatches\[\] \| "\\\(\.sha256\) \\\(\.patch\)"'/);
  assert.match(workflow, /npm ci --include=dev/);
  assert.match(workflow, /npm audit --audit-level=high/);
  assert.match(workflow, /NEXT_TELEMETRY_DISABLED=1 npm run build/);
  assert.match(workflow, /PI_WEB_ROOT=\"\$pi_web_root\" node --test/);
  assert.match(workflow, /patches\/tests\/container-layout-live\.test\.mjs/);
  assert.doesNotMatch(workflow, /preview-rotation\.patch|patch-omnigent-settings|patch-chatgpt-device-id|npm pack @agegr\/pi-web/);
});

test('the hard-coded Pi Web version in the add-on text follows the pin', () => {
  const { version } = JSON.parse(read('patches/pi-web-source/build-pins.json'));
  for (const file of ['config.yaml', 'rootfs/usr/local/bin/pi-omnigent', 'rootfs/usr/local/share/pi-omnigent-ha/index.html',
    'tests/omnigent-image-smoke.mjs', 'tests/paseo-image-smoke.mjs']) {
    const text = read(file);
    // "Pi Web 0.10" is the plugin's own UI overlay, which the add-on refuses to install; every other version is ours.
    const named = [...text.matchAll(/Pi ?Web[ -]+(?:維持 |版本為 )?(\d+\.\d+(?:\.\d+)?)/gi)].map(match => match[1]).filter(value => value !== '0.10');
    assert.ok(named.length > 0, `${file} names the Pi Web version`);
    for (const value of named) assert.ok(version.startsWith(value), `${file} still says Pi Web ${value}`);
  }
});
