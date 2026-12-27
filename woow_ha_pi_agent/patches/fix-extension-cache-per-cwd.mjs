#!/usr/bin/env node
/**
 * Build-time patch: keep the SDK's extension cache per working folder.
 *
 * Usage: node fix-extension-cache-per-cwd.mjs <loader.js> [more...]
 * The Dockerfile and CI pass every
 * @earendil-works/pi-coding-agent/dist/core/extensions/loader.js found under
 * the Pi Web tree.
 *
 * WHY THIS EXISTS
 *
 * The SDK caches extension factories for ONE working folder. When a load asks
 * for a different folder it empties the cache, and jiti (moduleCache: false)
 * evaluates every extension again. Pi Web runs chats in the project folder but
 * Settings, the model list and the MCP connection test in the agent folder
 * (/data/pi-agent), so each move between a chat and Settings reloaded all
 * extensions. On a real install (woowtech-ha, eight extensions, 12-08) that
 * took 25.9 s while Pi Web answered nothing, and the MCP page gave up after
 * its 15 s wait ("Pi Web 沒有及時回應"). Still the same at 1.11.0 (Pi Web
 * 0.25.0, 2026-12-26), which only compares folders with pathsEqual() now.
 *
 * THE FIX
 *
 * One cache per resolved folder, the EXTENSION_CACHE_MAX_CWDS most recently
 * used kept. Folders are told apart with the SDK's own pathsEqual(), as
 * upstream does. Within a folder nothing changes: the same factories are reused,
 * exactly as upstream reuses them for every session in one folder. Only the
 * switch no longer throws the other folder's cache away. clearExtensionCache()
 * (an explicit reload) still empties every folder and bumps the generation,
 * so a load that was in flight never writes into the new cache; neither does
 * a load whose folder was dropped from the cache meanwhile.
 *
 * Every hunk must match exactly once, and no reference to the old single-folder
 * variables may remain, so an upstream refactor fails the build instead of
 * shipping without the fix or with a broken loader.
 */
import { readFileSync, writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

export const MARK = "PATCHED (Woow pi-agent image, extension cache per cwd)";
export const MAX_CWDS = 4;

export const HUNKS = [
  {
    from: `let extensionCacheCwd;
let extensionCacheGeneration = 0;
const extensionCache = new Map();
export function clearExtensionCache() {
    extensionCache.clear();
    extensionCacheCwd = undefined;
    extensionCacheGeneration++;
}
function useExtensionCacheCwd(cwd) {
    const resolvedCwd = resolvePath(cwd);
    if (extensionCacheCwd !== undefined && !pathsEqual(extensionCacheCwd, resolvedCwd)) {
        clearExtensionCache();
    }
    extensionCacheCwd = resolvedCwd;
    return { cwd: resolvedCwd, generation: extensionCacheGeneration };
}`,
    to: `// ${MARK}: one factory cache per working folder,
// the ${MAX_CWDS} most recently used kept. Upstream emptied the whole cache whenever
// the folder changed, so a chat (project folder) and Settings (agent folder)
// re-evaluated every extension on each switch.
const EXTENSION_CACHE_MAX_CWDS = ${MAX_CWDS};
let extensionCacheGeneration = 0;
const extensionCaches = new Map();
export function clearExtensionCache() {
    extensionCaches.clear();
    extensionCacheGeneration++;
}
function useExtensionCacheCwd(cwd) {
    const resolvedCwd = resolvePath(cwd);
    let key = resolvedCwd;
    for (const kept of extensionCaches.keys()) {
        if (pathsEqual(kept, resolvedCwd)) {
            key = kept;
            break;
        }
    }
    const cache = extensionCaches.get(key) ?? new Map();
    extensionCaches.delete(key);
    extensionCaches.set(key, cache);
    while (extensionCaches.size > EXTENSION_CACHE_MAX_CWDS) {
        extensionCaches.delete(extensionCaches.keys().next().value);
    }
    return { cwd: resolvedCwd, key, generation: extensionCacheGeneration, cache };
}`,
  },
  {
    from: `function isCurrentCacheToken(cacheToken) {
    return (cacheToken !== undefined &&
        extensionCacheCwd === cacheToken.cwd &&
        extensionCacheGeneration === cacheToken.generation);
}`,
    to: `function isCurrentCacheToken(cacheToken) {
    // ${MARK}: current while no reload happened
    // and its folder's cache is still the one kept.
    return (cacheToken !== undefined &&
        extensionCacheGeneration === cacheToken.generation &&
        extensionCaches.get(cacheToken.key) === cacheToken.cache);
}`,
  },
  {
    from: `        const cachedFactory = extensionCache.get(extensionPath);`,
    to: `        const cachedFactory = cacheToken.cache.get(extensionPath);`,
  },
  {
    from: `        extensionCache.set(extensionPath, factory);`,
    to: `        cacheToken.cache.set(extensionPath, factory);`,
  },
];

// Left over after patching = upstream code this patch does not know about.
const OLD_NAMES = /\bextensionCache(?:Cwd)?\b/;

const countOf = (text, part) => text.split(part).length - 1;

// The patched code calls the SDK's pathsEqual(); it must still be in scope.
const HAS_PATHS_EQUAL = /(?:import\s*\{[^}]*\bpathsEqual\b[^}]*\}|(?:function|const|let|var)\s+pathsEqual\b)/;

function assertPathsEqual(text) {
  if (!HAS_PATHS_EQUAL.test(text)) {
    throw new Error("pathsEqual is no longer imported by the extension loader");
  }
}

function assertNoOldNames(text) {
  const left = text.match(OLD_NAMES);
  if (left) {
    throw new Error(`old single-folder cache name still referenced: ${left[0]}`);
  }
}

/**
 * Returns the patched source; throws when the file is not the known shape.
 * A file that already carries MARK must carry every patched hunk exactly once,
 * so a half-patched file is refused instead of being taken as done.
 */
export function patchLoaderSource(src) {
  if (src.includes(MARK)) {
    for (const hunk of HUNKS) {
      const count = countOf(src, hunk.to);
      if (count !== 1) {
        throw new Error(`marked as patched, but a patched hunk is present ${count} times:\n${hunk.to}`);
      }
    }
    assertNoOldNames(src);
    assertPathsEqual(src);
    return src;
  }
  let out = src;
  for (const hunk of HUNKS) {
    const count = countOf(out, hunk.from);
    if (count !== 1) {
      throw new Error(`hunk matched ${count} times, expected once:\n${hunk.from}`);
    }
    out = out.replace(hunk.from, () => hunk.to);
  }
  assertNoOldNames(out);
  assertPathsEqual(out);
  return out;
}

/** CLI: every file is checked before any is written, so a failure changes nothing. */
export function main(files) {
  if (files.length === 0) {
    console.error("[patch] FAIL: no extensions/loader.js files given.");
    console.error("[patch] The upstream layout changed, or find matched nothing.");
    return 1;
  }
  const results = [];
  for (const file of files) {
    const src = readFileSync(file, "utf8");
    try {
      results.push({ file, src, out: patchLoaderSource(src) });
    } catch (error) {
      console.error(`[patch] FAIL: ${file}: ${error.message}`);
      console.error("[patch] Upstream changed the extension loader. Re-verify the fix before shipping.");
      console.error("[patch] No file was written.");
      return 1;
    }
  }
  let patched = 0;
  for (const { file, src, out } of results) {
    if (out === src) {
      console.log("[patch] already patched:", file);
      continue;
    }
    writeFileSync(file, out);
    console.log("[patch] patched (extension cache per cwd):", file);
    patched++;
  }
  console.log(`[patch] done — ${patched} patched, ${results.length - patched} already patched`);
  return 0;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  process.exitCode = main(process.argv.slice(2));
}
