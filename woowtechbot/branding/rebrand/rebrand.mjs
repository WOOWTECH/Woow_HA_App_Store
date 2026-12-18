#!/usr/bin/env node
// woowtechbot rebrand for an OpenMausBot source tree (v0.1.207). Run through ../rebrand.sh, after the numbered patches
// and after `pnpm install` (steps 4 and 5 need the installed TypeScript compiler and esbuild).
//
// What it does, in order:
//   1. Rewrites the product name in every language catalog (src/locales/*.json), key by key, by the rules in rules.mjs.
//   2. Re-records src/locales/source-hashes.json for English strings it changed, so a translation that was current stays
//      current (pnpm i18n:check would otherwise call every rebranded translation stale).
//   3. Rewrites code that holds an exact copy of a changed English string (chat notices, user errors, Electron copies,
//      and the tests that assert them), so the "catalog equals code" tests stay true.
//   4. Rewrites the product name in the readable text of the code that ships (server/, shared/, src/, the phone
//      protocol, skills/, the html pages) and of the tests beside it, phrase by phrase: rules.mjs keeps the names of
//      upstream's services, the phone app and the Chrome extension, the attribution, the names other software sees
//      and the technical ones (paths, ids, commands, addresses).
//   5. Regenerates shared/settings-places.ts from the rebranded English catalog.
//   6. Copies the woowtechbot icons from ../assets into public/.
// It is idempotent: a second run changes nothing. It never touches LICENSE, NOTICE or third_party/.
//
// Lower-case `openmausbot` (the CLI command and file names) is never changed: the command in the image keeps that name.
//
// Usage: rebrand.mjs <source root> [--report <file>] [--skip-code]
//   --report     lists every hit of step 4 and what was done with it
//   --skip-code  does steps 1-3 and 6 only (for a tree without installed packages). The image build must not pass it:
//                without steps 4 and 5 the code still says MausBot where a person reads it.
import { execFileSync } from "node:child_process";
import { copyFileSync, existsSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";

import { loadTypescript, rewrite, scanShipped } from "./literals.mjs";
import { catalogCopies, keepKey, rebrandValue, REVIEWED_RENAMES, sha256, UPSTREAM_APP_KEYS } from "./rules.mjs";

/** Parses a JSON file and proves that JSON.stringify(…, null, 2) writes it back byte for byte. */
function readJson(path) {
  const raw = readFileSync(path, "utf8");
  const data = JSON.parse(raw);
  const trailing = raw.endsWith("\n") ? "\n" : "";
  if (JSON.stringify(data, null, 2) + trailing !== raw) throw new Error(`${path} is not in JSON.stringify(value, null, 2) form; refusing to rewrite it`);
  return { data, write: (value) => writeFileSync(path, JSON.stringify(value, null, 2) + trailing) };
}

function* sourceFiles(dir) {
  for (const name of readdirSync(dir)) {
    if (name === "node_modules" || name === "dist" || name === "dist-server" || name === "resources" || name === "vendor") continue;
    const path = join(dir, name);
    const stat = statSync(path);
    if (stat.isDirectory()) yield* sourceFiles(path);
    else if (/\.(?:ts|tsx|mts|mjs|cjs|js)$/.test(name)) yield path;
  }
}

/** shared/settings-places.ts is generated from the English catalog by scripts/gen-settings-places.ts. Upstream runs that
 * with `node --experimental-strip-types`, which fails on its extensionless imports, so the generator is bundled first. */
function regenerateSettingsPlaces(root) {
  const require = createRequire(join(root, "package.json"));
  const esbuild = require("esbuild");
  const built = esbuild.buildSync({
    entryPoints: [join(root, "scripts", "gen-settings-places.ts")], bundle: true, platform: "node", format: "esm", packages: "external",
    write: false, logLevel: "silent", tsconfig: join(root, "tsconfig.json"),
  });
  const bundle = join(root, "scripts", ".gen-settings-places.bundle.mjs");
  writeFileSync(bundle, built.outputFiles[0].text);
  try {
    execFileSync(process.execPath, ["--no-warnings", bundle], { cwd: root, stdio: "inherit" });
  } finally {
    rmSync(bundle, { force: true });
  }
}

function main() {
  const args = process.argv.slice(2);
  const root = args.find((arg) => !arg.startsWith("--"));
  const reportAt = args.includes("--report") ? args[args.indexOf("--report") + 1] : undefined;
  const skipCode = args.includes("--skip-code");
  if (!root) throw new Error("usage: rebrand.mjs <OpenMausBot source root> [--report <file>] [--skip-code]");
  const assets = join(dirname(fileURLToPath(import.meta.url)), "..", "assets");
  const pkg = JSON.parse(readFileSync(join(root, "package.json"), "utf8"));
  if (pkg.name !== "openmausbot") throw new Error(`${root} is not an OpenMausBot source tree (package.json name is ${pkg.name})`);
  const localesDir = join(root, "src", "locales");

  // 1. English first: it decides which strings changed.
  const en = readJson(join(localesDir, "en.json"));
  const changed = new Map();
  const enNext = {};
  for (const [key, value] of Object.entries(en.data)) {
    const next = rebrandValue(key, value, "en");
    enNext[key] = next;
    if (next !== value) changed.set(key, { from: value, to: next });
  }
  en.write(enNext);
  let translated = 0;
  const codes = [];
  for (const file of readdirSync(localesDir).filter((name) => name.endsWith(".json") && name !== "en.json" && name !== "source-hashes.json").sort()) {
    const code = file.slice(0, -".json".length);
    const catalog = readJson(join(localesDir, file));
    const next = {};
    for (const [key, value] of Object.entries(catalog.data)) {
      next[key] = rebrandValue(key, value, code);
      if (next[key] !== value) translated += 1;
    }
    catalog.write(next);
    codes.push(code);
  }

  // 2. A translation recorded against the old English is current against the new English: same words, new name.
  const hashes = readJson(join(localesDir, "source-hashes.json"));
  let reblessed = 0;
  for (const recorded of Object.values(hashes.data.locales ?? {})) {
    for (const [key, { from, to }] of changed) {
      if (recorded[key] === sha256(from)) {
        recorded[key] = sha256(to);
        reblessed += 1;
      }
    }
  }
  hashes.write(hashes.data);

  // 3. Exact copies of a changed English string in code and tests.
  const pairs = [...changed.values()].map(({ from, to }) => [JSON.stringify(from), JSON.stringify(to)]);
  const synced = new Map();
  for (const top of ["server", "shared", "src", "electron", "packages/phone-protocol/src", "scripts"]) {
    const dir = join(root, top);
    if (!existsSync(dir)) continue;
    for (const path of sourceFiles(dir)) {
      const text = readFileSync(path, "utf8");
      let next = text;
      for (const [from, to] of pairs) if (next.includes(from)) next = next.replaceAll(from, to);
      if (next !== text) {
        writeFileSync(path, next);
        synced.set(relative(root, path), pairs.filter(([from]) => text.includes(from)).length);
      }
    }
  }

  // 4. Readable text in the code that ships, phrase by phrase.
  const rewritten = { files: 0, hits: 0, kept: new Map() };
  const report = [];
  const ts = skipCode ? null : loadTypescript(root);
  const copies = catalogCopies(en.data);
  for (const { file, text, hits } of skipCode ? [] : scanShipped(root, ts, copies)) {
    const todo = hits.filter((hit) => !hit.keep);
    for (const hit of hits) {
      if (hit.keep) rewritten.kept.set(hit.keep.cls, (rewritten.kept.get(hit.keep.cls) ?? 0) + 1);
      report.push({ file, line: hit.line, token: hit.token, action: hit.keep ? `kept: ${hit.keep.cls}` : "rewritten", text: hit.lineText.trim().slice(0, 200) });
    }
    if (!todo.length) continue;
    writeFileSync(join(root, file), rewrite(text, hits));
    rewritten.files += 1;
    rewritten.hits += todo.length;
  }
  if (reportAt) writeFileSync(reportAt, `${JSON.stringify(report, null, 1)}\n`);

  // 5. The Settings places bots cite are generated from the English catalog.
  if (!skipCode) regenerateSettingsPlaces(root);

  // 6. Icons.
  const icons = ["app-icon.svg", "app-icon-192.png", "app-icon-512.png", "apple-touch-icon.png"];
  for (const icon of icons) copyFileSync(join(assets, icon), join(root, "public", icon));

  // Report, and what a person should look at after an upstream release.
  const review = [...changed.keys()].filter((key) => !REVIEWED_RENAMES.has(key) && !keepKey(key) && !UPSTREAM_APP_KEYS.has(key)
    && /phone|iphone|android|app store|google play|relay|account|sign in to|download|extension|chrome/i.test(en.data[key]));
  const unreachedUpstream = [...UPSTREAM_APP_KEYS].filter((key) => !Object.hasOwn(en.data, key));
  const left = Object.entries(enNext).filter(([key, value]) => /MausBot|OpenMaus/.test(value) && !keepKey(key) && !UPSTREAM_APP_KEYS.has(key)
    && value.replace(/MausBot (?:Cloud|Relay)/g, "").match(/MausBot|OpenMaus/));
  const keptNote = [...rewritten.kept].map(([cls, count]) => `${cls} ${count}`).join(", ");
  console.log(`rebrand: ${changed.size} English strings changed, ${translated} translated strings changed in ${codes.length} languages, `
    + `${reblessed} source hashes re-recorded`);
  console.log(`rebrand: code copies synced in ${synced.size} files${synced.size ? `: ${[...synced.keys()].join(", ")}` : ""}`);
  if (skipCode) console.log("rebrand: --skip-code: the names in code and tests were NOT rewritten, shared/settings-places.ts was NOT regenerated");
  else {
    console.log(`rebrand: ${rewritten.hits} readable names rewritten in ${rewritten.files} shipped files; kept on purpose: ${keptNote || "none"}`);
    console.log("rebrand: shared/settings-places.ts regenerated");
  }
  console.log(`rebrand: icons copied: ${icons.join(", ")}`);
  if (unreachedUpstream.length) console.log(`rebrand: NOTE keys in UPSTREAM_APP_KEYS that this version no longer has: ${unreachedUpstream.join(", ")}`);
  if (review.length) console.log(`rebrand: REVIEW renamed strings that mention a phone, relay, account, download or extension (add each to KEEP_KEYS, UPSTREAM_APP_KEYS or REVIEWED_RENAMES):\n  ${review.map((key) => `${key}: ${en.data[key]}`).join("\n  ")}`);
  if (left.length) {
    console.error(`rebrand: unexpected brand names left in English: ${left.map(([key]) => key).join(", ")}`);
    process.exitCode = 1;
  }
}

main();
