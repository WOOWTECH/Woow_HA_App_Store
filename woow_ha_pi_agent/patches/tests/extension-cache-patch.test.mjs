// Offline checks of patches/fix-extension-cache-per-cwd.mjs: the hunks apply to
// the upstream shape exactly once, fail closed on any other shape, and the
// patched cache logic behaves as described (per folder, LRU, reload, in-flight).
// The real SDK file is exercised by extension-cache-live.test.mjs.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { HUNKS, MARK, MAX_CWDS, patchLoaderSource } from '../fix-extension-cache-per-cwd.mjs';

// The four upstream anchors in their 1.11.0 order, joined by enough of the
// surrounding function bodies to make an importable module. pathsEqual stands
// in for the SDK's (utils/paths.js: the same resolved path on POSIX).
const upstream = `const resolvePath = (p) => p;
const pathsEqual = (a, b) => a.replace(/\\/+$/, '') === b.replace(/\\/+$/, '');
${HUNKS[0].from}
${HUNKS[1].from}
export async function loadExtensionModule(extensionPath, cacheToken) {
    if (isCurrentCacheToken(cacheToken)) {
${HUNKS[2].from}
        if (cachedFactory) {
            return cachedFactory;
        }
    }
    const factory = await globalThis.__evaluateExtension(extensionPath);
    if (isCurrentCacheToken(cacheToken)) {
${HUNKS[3].from}
    }
    return factory;
}
export { useExtensionCacheCwd };
`;

async function importPatched(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ext-cache-patch-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const file = path.join(dir, 'loader.mjs');
  fs.writeFileSync(file, patchLoaderSource(upstream));
  return import(pathToFileURL(file).href);
}

function countingEvaluator() {
  const seen = [];
  globalThis.__evaluateExtension = async (extensionPath) => {
    seen.push(extensionPath);
    return () => {};
  };
  return seen;
}

test('the hunks apply once, leave no single-folder name behind, and re-patching changes nothing', () => {
  const patched = patchLoaderSource(upstream);
  assert.ok(patched.includes(MARK));
  assert.doesNotMatch(patched, /\bextensionCache(?:Cwd)?\b/);
  assert.match(patched, new RegExp(`EXTENSION_CACHE_MAX_CWDS = ${MAX_CWDS};`));
  assert.equal(patchLoaderSource(patched), patched);
});

test('an unknown, duplicated or extended upstream shape fails closed', () => {
  assert.throws(() => patchLoaderSource('export function somethingElse() {}'), /matched 0 times/);
  assert.throws(() => patchLoaderSource(upstream + HUNKS[2].from), /matched 2 times/);
  // A new upstream use of the old variable would be a ReferenceError at run time.
  assert.throws(() => patchLoaderSource(`${upstream}\nexport const size = () => extensionCache.size;\n`), /still referenced/);
});

test('a loader that no longer has pathsEqual in scope fails closed', () => {
  const without = upstream.replace(/^const pathsEqual = .*\n/m, '');
  assert.throws(() => patchLoaderSource(without), /pathsEqual is no longer imported/);
});

test('folders the SDK calls equal share one cache, under the spelling seen first', async (t) => {
  const loader = await importPatched(t);
  const seen = countingEvaluator();
  const first = loader.useExtensionCacheCwd('/project/');
  await loader.loadExtensionModule('/ext/a.ts', first);
  const second = loader.useExtensionCacheCwd('/project');
  assert.equal(second.cwd, '/project', 'the token still carries the folder as asked');
  assert.equal(second.cache, first.cache);
  await loader.loadExtensionModule('/ext/a.ts', second);
  assert.equal(seen.length, 1);
});

test('a file marked as patched but missing a patched hunk, or still using an old name, is refused', () => {
  const half = patchLoaderSource(upstream).replace(HUNKS[3].to, HUNKS[3].from);
  assert.throws(() => patchLoaderSource(half), /marked as patched/);
  const edited = `${patchLoaderSource(upstream)}\nexport const size = () => extensionCache.size;\n`;
  assert.throws(() => patchLoaderSource(edited), /still referenced/);
});

const cli = fileURLToPath(new URL('../fix-extension-cache-per-cwd.mjs', import.meta.url));
const runCli = (...files) => spawnSync(process.execPath, [cli, ...files], { encoding: 'utf8' });

test('the CLI exits 1 without files, and on any bad file writes none of them', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ext-cache-cli-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const none = runCli();
  assert.equal(none.status, 1, none.stderr);
  const good = path.join(dir, 'good.js');
  const bad = path.join(dir, 'bad.js');
  fs.writeFileSync(good, upstream);
  fs.writeFileSync(bad, 'export function refactoredUpstream() {}\n');
  const failed = runCli(good, bad);
  assert.equal(failed.status, 1, failed.stderr);
  assert.match(failed.stderr, /bad\.js/);
  assert.equal(fs.readFileSync(good, 'utf8'), upstream, 'the good file was not written either');
  assert.equal(fs.readFileSync(bad, 'utf8'), 'export function refactoredUpstream() {}\n');
});

test('the CLI patches a known file with exit 0 and leaves it unchanged on a second run', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ext-cache-cli-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const file = path.join(dir, 'loader.js');
  fs.writeFileSync(file, upstream);
  const first = runCli(file);
  assert.equal(first.status, 0, first.stderr);
  const patched = fs.readFileSync(file, 'utf8');
  assert.equal(patched, patchLoaderSource(upstream));
  const second = runCli(file);
  assert.equal(second.status, 0, second.stderr);
  assert.match(second.stdout, /already patched/);
  assert.equal(fs.readFileSync(file, 'utf8'), patched);
});

test('each folder keeps its own factories; switching back reuses them', async (t) => {
  const loader = await importPatched(t);
  const seen = countingEvaluator();
  for (let i = 0; i < 3; i++) {
    for (const cwd of ['/project', '/data/pi-agent']) {
      await loader.loadExtensionModule('/ext/a.ts', loader.useExtensionCacheCwd(cwd));
    }
  }
  assert.deepEqual(seen, ['/ext/a.ts', '/ext/a.ts'], 'one evaluation per folder, none on the switches');
});

test('clearExtensionCache empties every folder, and a load begun before it is not served from before it', async (t) => {
  const loader = await importPatched(t);
  const seen = countingEvaluator();
  const before = loader.useExtensionCacheCwd('/project');
  await loader.loadExtensionModule('/ext/a.ts', before);
  await loader.loadExtensionModule('/ext/a.ts', loader.useExtensionCacheCwd('/agent'));
  loader.clearExtensionCache();
  // loadExtensionsInternal holds one token for its whole path list.
  await loader.loadExtensionModule('/ext/a.ts', before);
  assert.equal(seen.length, 3, 'the token from before the reload no longer reads the old cache');
  for (const cwd of ['/project', '/agent', '/project', '/agent']) {
    await loader.loadExtensionModule('/ext/a.ts', loader.useExtensionCacheCwd(cwd));
  }
  assert.equal(seen.length, 5, 'after the reload each folder reads the extension once more, then caches it');
});

test(`at most ${MAX_CWDS} folders are kept, the least recently used dropped first`, async (t) => {
  const loader = await importPatched(t);
  const seen = countingEvaluator();
  const load = (cwd) => loader.loadExtensionModule('/ext/a.ts', loader.useExtensionCacheCwd(cwd));
  for (const cwd of ['/f1', '/f2', '/f3', '/f4']) await load(cwd);
  await load('/f1');
  assert.equal(seen.length, 4);
  await load('/f5'); // drops /f2, the least recently used
  for (const cwd of ['/f1', '/f3', '/f4', '/f5']) await load(cwd);
  assert.equal(seen.length, 5, 'the four kept folders are still cached');
  await load('/f2');
  assert.equal(seen.length, 6, 'the dropped folder is read again');
});

test('a token whose folder was dropped meanwhile is not served from the dropped cache', async (t) => {
  const loader = await importPatched(t);
  const seen = countingEvaluator();
  const old = loader.useExtensionCacheCwd('/old');
  await loader.loadExtensionModule('/ext/a.ts', old);
  for (const cwd of ['/f1', '/f2', '/f3', '/f4']) loader.useExtensionCacheCwd(cwd);
  await loader.loadExtensionModule('/ext/a.ts', old);
  assert.equal(seen.length, 2);
});
