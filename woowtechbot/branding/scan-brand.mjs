#!/usr/bin/env node
// Counts where an OpenMausBot source tree still says OpenMausBot, MausBot or OpenMaus, by class, and says why.
// Run it on a rebranded tree (after rebrand.sh) to prove nothing is left unexplained, and on a tree before the rebrand
// to see what the rebrand will do. It reads the same rules as rebrand.mjs (rebrand/rules.mjs), so the two cannot drift.
//
// usage: node scan-brand.mjs <source root> [--details <file>] [--json <file>] [--expect-clean]
//   --details       one line per hit: class, file:line, the line
//   --json          the counts and the line metric as JSON
//   --expect-clean  exit 1 if any hit is still waiting to be rewritten (after a rebrand: a rule is missing)
// Needs the installed packages of the tree (the TypeScript compiler API), like rebrand.mjs.
//
// Classes (the first word is the area):
//   catalog  kept: <group>        a language-catalog string kept as upstream wrote it, for the reason of its group
//   catalog  kept: Cloud/Relay    "MausBot Cloud" or "MausBot Relay" inside a rebranded string
//   code     kept: <class>        a name in shipped code that a rule keeps (see CODE_KEEP in rebrand/rules.mjs)
//   code     comment/identifier   a name in a comment or an identifier: not readable text
//   catalog/code/tests  to-fix    readable text the rebrand has not rewritten yet (before the rebrand), or a rule is missing (after it)
//   tests    ...                  the same classes for test files
//   not shipped: <folder>         folders no woowtechbot image builds
//   root     licence/docs         LICENSE, NOTICE, README and the like: attribution
import { existsSync, readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { join, relative, resolve } from "node:path";

import { isShipped, isTestFile, loadTypescript, notShippedFiles, scanShipped } from "./rebrand/literals.mjs";
import { catalogCopies, CODE_TOKEN, KEEP_GROUPS, keepGroup, keepKey, NOT_SHIPPED, phoneAppSentenceMissed, rebrandValue, SHIPPED_FILES, UPSTREAM_APP_KEYS } from "./rebrand/rules.mjs";

const args = process.argv.slice(2);
const positional = args.filter((arg, i) => !arg.startsWith("--") && !["--details", "--json"].includes(args[i - 1]));
if (positional.length !== 1 || !existsSync(join(resolve(positional[0]), "src", "locales", "en.json"))) {
  console.error("usage: node scan-brand.mjs <OpenMausBot source root> [--details <file>] [--json <file>] [--expect-clean]");
  process.exit(2);
}
const root = resolve(positional[0]);
const option = (name) => (args.includes(name) ? args[args.indexOf(name) + 1] : undefined);
const counts = new Map();
const details = [];
const note = (area, cls, why, n = 1, where = "", text = "") => {
  const key = `${area}\t${cls}`;
  const row = counts.get(key) ?? { area, cls, why, n: 0 };
  row.n += n;
  counts.set(key, row);
  if (where) details.push(`${area}\t${cls}\t${where}\t${text.trim().slice(0, 160)}`);
};
const tokens = (text) => [...text.matchAll(CODE_TOKEN)].length;

// 1. Language catalogs.
const localesDir = join(root, "src", "locales");
for (const name of readdirSync(localesDir).filter((file) => file.endsWith(".json") && file !== "source-hashes.json")) {
  const area = name === "en.json" ? "catalog en" : "catalog other languages";
  const catalog = JSON.parse(readFileSync(join(localesDir, name), "utf8"));
  for (const [key, value] of Object.entries(catalog)) {
    if (name === "en.json" && phoneAppSentenceMissed(key, value)) {
      note(area, "to-fix", "a sentence about upstream's phone app whose {app} the app fills with this product's name: add the key to UPSTREAM_APP_KEYS", 1, `src/locales/${name}:${key}`, value);
    }
    const n = tokens(value);
    if (!n) continue;
    const where = `src/locales/${name}:${key}`;
    const group = keepGroup(key);
    if (group) note(area, `kept: ${group}`, KEEP_GROUPS[group].why, n, where, value);
    else if (UPSTREAM_APP_KEYS.has(key)) note(area, "kept: phone app, relay or upstream account sentence", "its {app} is the phone app, MausBot Relay or upstream's account; the rebrand writes MausBot into it", n, where, value);
    else {
      const rest = tokens(value.replace(/MausBot (?:Cloud|Relay)/g, ""));
      if (rest === 0) note(area, "kept: MausBot Cloud / MausBot Relay", "upstream's services keep their names", n, where, value);
      else note(area, "to-fix", "a catalog string the rebrand rewrites (or a rule is missing)", rest, where, value);
    }
  }
}

// 2. Code that ships, and the tests beside it.
const ts = loadTypescript(root);
const copies = catalogCopies(JSON.parse(readFileSync(join(localesDir, "en.json"), "utf8")), true);
for (const { file, hits, total } of scanShipped(root, ts, copies)) {
  const area = isTestFile(file) ? "tests" : "code";
  for (const hit of hits) {
    if (hit.keep) note(area, `kept: ${hit.keep.cls}`, hit.keep.why, 1, `${file}:${hit.line}`, hit.lineText);
    else note(area, "to-fix", "readable text the rebrand rewrites (or a rule is missing)", 1, `${file}:${hit.line}`, hit.lineText);
  }
  const outside = total - hits.length;
  if (outside > 0) note(area, "comment/identifier", "a comment, an identifier or an import path: not readable text", outside, file);
}

// 3. Folders no image builds, dev-only gallery pages, and the root's own files.
const notShipped = new Map(NOT_SHIPPED);
for (const file of notShippedFiles(root)) {
  if (isShipped(file)) continue;
  let text;
  try { text = readFileSync(join(root, file), "utf8"); } catch { continue; }
  const n = tokens(text);
  if (!n) continue;
  const top = file.split("/")[0];
  if (/(^|\/)[^/]*-preview\.(?:tsx|html)$/.test(file)) note("not shipped", "dev-only gallery pages", "served by the dev server only; vite builds index.html and the entry pages", n, file);
  else note("not shipped", `folder ${top}`, notShipped.get(top) ?? "not built into any image", n, file);
}
const ROOT_DOCS = /^(?:LICENSE|NOTICE|LICENSING\.md|README\.md|CONTRIBUTING\.md|CODE_OF_CONDUCT\.md|SECURITY\.md|CLA\.md|AGENTS\.md|DESIGN\.md)$/;
for (const name of readdirSync(root)) {
  const path = join(root, name);
  if (!statSync(path).isFile()) continue;
  if (SHIPPED_FILES.includes(name)) continue;
  let text;
  try { text = readFileSync(path, "utf8"); } catch { continue; }
  const n = tokens(text);
  if (!n) continue;
  if (ROOT_DOCS.test(name)) note("root", "licence/docs", "licences, notices and project documents credit the open-source project", n, name);
  else if (/-preview\.html$/.test(name)) continue;
  else note("root", "build config", "package, build and install files: names are technical (package name, paths, commands)", n, name);
}

// 4. The line metric: non-test lines (any case) with the name, per top folder.
const lines = new Map();
const NO_DESCEND = new Set(["node_modules", ".git", "dist", "dist-server", "docs"]);
const countLines = (dir) => {
  for (const name of readdirSync(dir)) {
    if (NO_DESCEND.has(name)) continue;
    const path = join(dir, name);
    const info = statSync(path);
    if (info.isDirectory()) { countLines(path); continue; }
    const file = relative(root, path).split("\\").join("/");
    if (isTestFile(file) || /^src\/locales\//.test(file) || info.size > 2_000_000 || /\.(png|jpe?g|gif|ico|woff2?|zip|gz|wasm|pdf|mp4|webp|duckdb)$/i.test(name)) continue;
    let text;
    try { text = readFileSync(path, "utf8"); } catch { continue; }
    if (text.includes("\0")) continue;
    const n = text.split("\n").filter((line) => /openmausbot|mausbot|openmaus/i.test(line)).length;
    if (n) lines.set(file.includes("/") ? file.split("/")[0] : "(root files)", (lines.get(file.includes("/") ? file.split("/")[0] : "(root files)") ?? 0) + n);
  }
};
countLines(root);

// Report.
const rows = [...counts.values()].sort((a, b) => a.area.localeCompare(b.area) || b.n - a.n);
const width = Math.max(...rows.map((row) => `${row.area}  ${row.cls}`.length));
console.log(`scan-brand: ${root}`);
for (const row of rows) console.log(`${`${row.area}  ${row.cls}`.padEnd(width)}  ${String(row.n).padStart(6)}   ${row.why}`);
const toFix = rows.filter((row) => row.cls === "to-fix").reduce((sum, row) => sum + row.n, 0);
const lineTotal = [...lines.values()].reduce((sum, n) => sum + n, 0);
console.log(`\nnon-test lines with the name, any case (no docs/, no catalogs): ${lineTotal} (${[...lines].sort((a, b) => b[1] - a[1]).map(([dir, n]) => `${dir} ${n}`).join(", ")})`);
console.log(`to fix: ${toFix}`);
if (option("--details")) writeFileSync(option("--details"), `${details.join("\n")}\n`);
if (option("--json")) writeFileSync(option("--json"), `${JSON.stringify({ classes: rows, lines: Object.fromEntries(lines), lineTotal, toFix }, null, 1)}\n`);
if (args.includes("--expect-clean") && toFix > 0) process.exitCode = 1;
