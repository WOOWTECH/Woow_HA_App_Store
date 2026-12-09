// Live proof against the SDK that ships in the image: moving between a chat
// (project folder) and Settings (agent folder) no longer evaluates every
// extension again. Before the patch each switch re-evaluated all of them
// (25.9 s with eight extensions on woowtech-ha, 12-08, the MCP page's
// "Pi Web 沒有及時回應").
//
// PI_WEB_ROOT is the installed, patched Pi Web package (CI: /opt/piweb-source/package,
// image build: /opt/piweb/lib/node_modules/@agegr/pi-web).
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';
import { MARK, MAX_CWDS } from '../fix-extension-cache-per-cwd.mjs';

const root = process.env.PI_WEB_ROOT;
assert.ok(root, 'PI_WEB_ROOT must point at the installed pi-web package');
const loaderFile = path.join(root, 'node_modules/@earendil-works/pi-coding-agent/dist/core/extensions/loader.js');
// No transform cache on disk: nothing of this test is left in the image or the runner.
process.env.JITI_FS_CACHE = 'false';

const loader = await import(pathToFileURL(loaderFile).href);

function fixture(t) {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'ext-cache-live-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const key = path.basename(base);
  // TypeScript like a real extension, so jiti evaluates it itself on every uncached load.
  const extension = path.join(base, 'counting-extension.ts');
  fs.writeFileSync(extension, `const counts = ((globalThis as any).__extensionCacheLive ??= {});
const mine = (counts[${JSON.stringify(key)}] ??= { evaluated: 0, initialised: 0 });
mine.evaluated++;
export default function (_pi: unknown) {
  mine.initialised++;
}
`);
  const folder = (name) => {
    const dir = path.join(base, name);
    fs.mkdirSync(dir, { recursive: true });
    return dir;
  };
  const counts = () => globalThis.__extensionCacheLive?.[key] ?? { evaluated: 0, initialised: 0 };
  const load = async (cwd, cached = true) => {
    const result = await (cached ? loader.loadExtensionsCached : loader.loadExtensions)([extension], cwd);
    assert.deepEqual(result.errors, []);
    assert.equal(result.extensions.length, 1);
  };
  return { folder, counts, load };
}

test('the image SDK carries the per-folder cache patch', () => {
  assert.ok(fs.readFileSync(loaderFile, 'utf8').includes(MARK), `${loaderFile} is not patched`);
});

test('a chat folder and the agent folder each evaluate an extension once, however often you switch', async (t) => {
  loader.clearExtensionCache();
  const { folder, counts, load } = fixture(t);
  const project = folder('project');
  const agent = folder('agent');
  for (let i = 0; i < 3; i++) {
    await load(project);
    await load(agent);
  }
  assert.equal(counts().evaluated, 2, 'one evaluation per folder, none on the five switches');
  assert.equal(counts().initialised, 6, 'every load still initialises its own extension instance');
});

test('an explicit reload still reads every extension again', async (t) => {
  loader.clearExtensionCache();
  const { folder, counts, load } = fixture(t);
  const project = folder('project');
  const agent = folder('agent');
  await load(project);
  await load(agent);
  loader.clearExtensionCache();
  await load(project);
  await load(agent);
  assert.equal(counts().evaluated, 4);
});

test(`at most ${MAX_CWDS} folders stay cached, the least recently used dropped first`, async (t) => {
  loader.clearExtensionCache();
  const { folder, counts, load } = fixture(t);
  const dirs = ['f1', 'f2', 'f3', 'f4', 'f5'].map(folder);
  for (const dir of dirs.slice(0, 4)) await load(dir);
  await load(dirs[0]);
  assert.equal(counts().evaluated, 4);
  await load(dirs[4]);
  for (const dir of [dirs[0], dirs[2], dirs[3], dirs[4]]) await load(dir);
  assert.equal(counts().evaluated, 5, 'the four kept folders are still cached');
  await load(dirs[1]);
  assert.equal(counts().evaluated, 6, 'the dropped folder is read again');
});

test('through createAgentSessionServices, the call Pi Web makes for a chat and for Settings', async (t) => {
  loader.clearExtensionCache();
  const { folder, counts } = fixture(t);
  const saved = { HOME: process.env.HOME, PI_CODING_AGENT_DIR: process.env.PI_CODING_AGENT_DIR };
  t.after(() => {
    for (const [name, value] of Object.entries(saved)) {
      if (value === undefined) delete process.env[name];
      else process.env[name] = value;
    }
  });
  process.env.HOME = folder('home');
  const agentDir = folder('agent');
  process.env.PI_CODING_AGENT_DIR = agentDir;
  const project = folder('project');
  // A global extension, discovered from the agent folder as on a real install.
  const extension = path.join(path.dirname(agentDir), 'counting-extension.ts');
  fs.mkdirSync(path.join(agentDir, 'extensions'));
  fs.copyFileSync(extension, path.join(agentDir, 'extensions', 'counting.ts'));
  const sdk = await import(pathToFileURL(path.join(root, 'node_modules/@earendil-works/pi-coding-agent/dist/index.js')).href);
  // lib/rpc-manager.ts opens chats in the project folder; lib/model-runtime.ts and
  // lib/mcp-test.ts use cwd = agentDir.
  for (const cwd of [project, agentDir, project, agentDir]) {
    const services = await sdk.createAgentSessionServices({ cwd, agentDir });
    const extensions = services.resourceLoader.getExtensions();
    assert.deepEqual(extensions.errors, []);
    assert.equal(extensions.extensions.length, 1);
  }
  assert.equal(counts().evaluated, 2, 'chat and Settings each evaluate the extension once');
});

test('uncached loads stay uncached', async (t) => {
  loader.clearExtensionCache();
  const { folder, counts, load } = fixture(t);
  const project = folder('project');
  await load(project, false);
  await load(project, false);
  assert.equal(counts().evaluated, 2);
});
