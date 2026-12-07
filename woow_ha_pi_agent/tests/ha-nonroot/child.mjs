// Installed runtime seams. No prompt, login, model or remote MCP.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { createHash } from 'node:crypto';
import { pathToFileURL } from 'node:url';
// A privilege failure is a hard stop, distinguishable from a diagnostic failure.
try {
  assert.equal(process.getuid(), 1000);
  assert.equal(process.getgid(), 1000);
  assert.deepEqual(process.getgroups().filter(g => g !== 1000), []);
  const status = fs.readFileSync('/proc/self/status', 'utf8');
  assert.match(status, /CapEff:\s+0000000000000000/);
  assert.match(status, /NoNewPrivs:\s+1/);
} catch (error) {
  console.error(error.stack); process.exit(78);
}
process.umask(0o077); // Same private-file policy as the installed service entrypoint.
const require = createRequire('/usr/local/lib/node_modules/@agegr/pi-web/package.json');
const seams = {
  identity: async () => ({ uid: process.getuid(), gid: process.getgid(), capabilities: 0, noNewPrivs: true }),
  caches: async () => {
    for (const key of ['npm_config_cache', 'UV_CACHE_DIR']) {
      const file = path.join(process.env[key], 'ci-write'); fs.writeFileSync(file, 'fixture'); fs.unlinkSync(file);
    }
    return { cachesWritable: true };
  },
  'next-cache': async () => {
    // A homepage 200 does not exercise the installed fetch cache's disk writer.
    const { default: FileSystemCache } = require('next/dist/server/lib/incremental-cache/file-system-cache');
    const { CachedRouteKind, IncrementalCacheKind } = require('next/dist/server/response-cache');
    const piweb = fs.realpathSync('/usr/local/lib/node_modules/@agegr/pi-web');
    for (const directory of [piweb, path.join(piweb, '.next'), path.join(piweb, '.next/server')]) {
      const info = fs.statSync(directory);
      assert.equal(info.uid, 0, 'built code stays root owned');
      assert.equal(info.mode & 0o022, 0, 'built code is not writable by runtime user');
    }
    const cacheLink = path.join(piweb, '.next/cache');
    assert.ok(fs.lstatSync(cacheLink).isSymbolicLink());
    assert.equal(fs.realpathSync(cacheLink), '/var/cache/pi-agent-next');
    assert.equal(fs.statSync(cacheLink).uid, 1000);
    assert.equal(fs.statSync(cacheLink).mode & 0o777, 0o700);
    const options = {
      fs: { ...fs.promises, existsSync: fs.existsSync, readFileSync: fs.readFileSync,
        mkdir: directory => fs.promises.mkdir(directory, { recursive: true }) },
      serverDistDir: path.join(piweb, '.next/server'), flushToDisk: true,
      maxMemoryCacheSize: 0, revalidatedTags: [],
    };
    assert.equal(FileSystemCache.memoryCache, undefined);
    const key = `ha-nonroot-${process.pid}`;
    const file = path.join(cacheLink, 'fetch-cache', key);
    const value = { kind: CachedRouteKind.FETCH, data: {
      headers: {}, body: 'offline-next-cache-fixture', status: 200, url: 'http://127.0.0.1/fixture',
    }, revalidate: 60 };
    try {
      await new FileSystemCache(options).set(key, value, { fetchCache: true, tags: [] });
      const info = fs.statSync(file);
      assert.equal(info.uid, 1000); assert.equal(info.gid, 1000);
      assert.equal(info.mode & 0o077, 0, 'cache follows runtime umask');
      assert.equal(JSON.parse(fs.readFileSync(file, 'utf8')).data.body, value.data.body);
      const readback = await new FileSystemCache(options).get(key, { kind: IncrementalCacheKind.FETCH, tags: [], softTags: [] });
      assert.equal(readback.value.data.body, value.data.body);
    } finally { fs.rmSync(file, { force: true }); }
    return { nextCacheUid: 1000, nextCacheDiskRoundtrip: true, codeOwnerUid: 0 };
  },
  pty: async () => {
    const pty = require('node-pty');
    const terminal = pty.spawn('/bin/bash', ['-lc', 'id -u; printf "HOME=%s\\n" "$HOME"'], { env: process.env, cwd: process.env.HOME });
    let output = '';
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => { terminal.kill(); reject(new Error('pty timeout')); }, 10000);
      terminal.onData(chunk => { output += chunk; });
      terminal.onExit(({ exitCode }) => { clearTimeout(timer); exitCode === 0 ? resolve() : reject(new Error('pty exit')); });
    });
    assert.match(output, /(?:^|\n)1000\r?\n/);
    assert.ok(output.includes('HOME=/data/pi-agent/home'));
    return { terminalUid: 1000 };
  },
  'native-runtime': async () => {
    // Real native PID writers, not a daemon start or provider turn.
    const { verifyNativeRuntime } = await import('/ha-nonroot/paseo-native-runtime.mjs');
    const native = await verifyNativeRuntime({ bundle: '/opt/woow/pi-paseo-plugin', runtimeDir: '/opt/woow/paseo-runtime' });
    assert.equal(native.uid, 1000);
    return { nativeWriterUid: native.uid, publicRuntimeReady: true };
  },
  'omnigent-python': async () => {
    const python = spawnSync('/opt/omnigent/venv/bin/python', ['-I', '-B', '-c', 'import os,omnigent; assert os.getuid()==1000'], { encoding: 'utf8', timeout: 10000 });
    assert.equal(python.status, 0, python.stderr);
    return { omnigentUid: 1000 };
  },
  'shared-enabled': async () => {
    // Independent scope: do not change the real s6 disabled-preservation case.
    const root = fs.mkdtempSync('/tmp/ha-shared-enabled-');
    const data = path.join(root, 'data'), home = path.join(data, 'home');
    fs.mkdirSync(home, { recursive: true });
    const mcp = path.join(data, 'mcp.json');
    const custom = { command: '/bin/false', args: ['synthetic-only'] };
    fs.writeFileSync(mcp, JSON.stringify({ userSentinel: 'synthetic-only', mcpServers: { custom_fixture: custom } }));
    const protectedFiles = ['home/.claude/.credentials.json', 'home/.codex/auth.json',
      'pi-paseo/daemon/server-id', 'sessions/history.jsonl'];
    for (const name of protectedFiles) {
      const file = path.join(data, name); fs.mkdirSync(path.dirname(file), { recursive: true });
      fs.writeFileSync(file, 'synthetic-not-authenticated\n');
    }
    const env = { ...process.env, HOME: home, PI_CODING_AGENT_DIR: data, PI_AGENT_DATA_DIR: data,
      PI_SHARED_HOME: home, PI_SHARED_DATA_DIR: data, PI_SHARED_RUNTIME_BUNDLE_DIR: '/opt/woow/pi-agent-shared-runtime' };
    let first;
    for (let attempt = 0; attempt < 2; attempt++) {
      const sync = spawnSync(process.execPath, ['/usr/local/bin/pi-agent-share-state.mjs'], { env, cwd: home, encoding: 'utf8', timeout: 30000 });
      assert.equal(sync.status, 0, sync.stderr); assert.match(sync.stdout, /Shared runtime: ready/);
      const bytes = fs.readFileSync(mcp, 'utf8'), value = JSON.parse(bytes), info = fs.statSync(mcp);
      assert.equal(info.uid, 1000); assert.equal(info.gid, 1000); assert.equal(info.mode & 0o777, 0o600);
      assert.equal(value.userSentinel, 'synthetic-only'); assert.deepEqual(value.mcpServers.custom_fixture, custom);
      assert.deepEqual(Object.keys(value.mcpServers).sort(), ['custom_fixture', 'pi_shared_memory']);
      assert.deepEqual(value.mcpServers.pi_shared_memory, { command: process.execPath,
        args: ['/opt/woow/pi-agent-shared-runtime/bin/memory.mjs'], env: { PI_SHARED_HOME: home, PI_SHARED_DATA_DIR: data } });
      if (attempt === 0) first = bytes; else assert.equal(bytes, first, 'enabled MCP bytes stabilize after initial derived entry');
      for (const name of protectedFiles) {
        const file = path.join(data, name); assert.equal(fs.readFileSync(file, 'utf8'), 'synthetic-not-authenticated\n');
        assert.equal(fs.statSync(file).uid, 1000); assert.equal(fs.statSync(file).mode & 0o777, 0o600);
      }
    }
    return { sharedRuntimeChoice: 'enabled', helperUid: 1000, customMcpPreserved: true,
      expectedDerivedEntry: 'pi_shared_memory', repeatStable: true, realInstalledSdk: true };
  },
  'official-provider': async () => {
    const { runtimeDirectory } = await import('/opt/woow/pi-paseo-plugin/src/runtime-layout.mjs');
    const runtime = runtimeDirectory({ runtimeDir: '/opt/woow/paseo-runtime' });
    const provider = path.join(runtime, 'node_modules/@getpaseo/server/dist/server/server/agent/providers/claude');
    assert.equal(createHash('sha256').update(fs.readFileSync(path.join(provider, 'agent.js'))).digest('hex'),
      '6f56bf2aee54221707b40ea35bcc201525190d6e88a20c0414f465c1ba088569', 'official 0.18.1 provider bytes unchanged');
    const { claudeQuery } = await import(pathToFileURL(path.join(provider, 'query.js')).href);
    const empty = fs.mkdtempSync('/tmp/ha-official-provider-');
    const controller = new AbortController();
    let providerUid, releasePrompt, timer;
    const parked = new Promise(resolve => { releasePrompt = resolve; });
    async function* noPrompt() { await parked; } // never yields an SDK user message
    const query = claudeQuery({ prompt: noPrompt(), options: {
      cwd: empty, abortController: controller, permissionMode: 'default',
      allowDangerouslySkipPermissions: true, persistSession: false, settingSources: [],
      pathToClaudeCodeExecutable: '/opt/pi-clis/claude/node_modules/.bin/claude',
      env: { PATH: '/usr/local/bin:/usr/bin:/bin', HOME: empty, CLAUDE_CONFIG_DIR: path.join(empty, '.claude'),
        DISABLE_TELEMETRY: '1', DISABLE_AUTOUPDATER: '1', CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: '1' },
    } }, { onChildProcess(child) {
      try {
        assert.match(fs.readFileSync(`/proc/${child.pid}/status`, 'utf8'), /Uid:\s+1000\s+1000\s+1000\s+1000/);
      } catch (error) { child.kill(); error.hardPrerequisite = true; throw error; }
      providerUid = 1000;
    } });
    try {
      const initialized = await Promise.race([query.initializationResult(),
        new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('official provider init timeout')), 30000); })]);
      assert.ok(initialized && typeof initialized === 'object');
      assert.equal(providerUid, 1000);
    } finally { clearTimeout(timer); controller.abort(); releasePrompt(); query.close(); }
    return { providerUid, officialProviderInitialized: true };
  },
};
try {
  const seam = process.argv[2];
  assert.ok(Object.hasOwn(seams, seam), 'explicit known runtime seam required');
  console.log(JSON.stringify({ success: true, seam, ...(await seams[seam]()), modelCalls: 0 }));
} catch (error) {
  console.error(error.stack); process.exitCode = error.hardPrerequisite ? 78 : 1;
}
