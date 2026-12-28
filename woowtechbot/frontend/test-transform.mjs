import assert from "node:assert/strict";
import { mkdtemp, readFile, readdir, cp, rm, writeFile } from "node:fs/promises";
import { resolve, relative } from "node:path";
import { spawnSync } from "node:child_process";
import test, { after, before } from "node:test";
import { createHash } from "node:crypto";

const source = resolve(process.env.OMB_TEST_SOURCE ?? "../build-context");
const transform = resolve(import.meta.dirname, "transform.mjs");
const versionScript = resolve(import.meta.dirname, "version-brand-assets.mjs");
let temp;
const read = (file) => readFile(resolve(temp, file), "utf8");

before(async () => {
  temp = await mkdtemp(resolve(import.meta.dirname, ".transform-test-"));
  await cp(source, temp, { recursive: true, filter: (path) => !path.includes("node_modules") && !path.includes(".git") });
  const applied = spawnSync(process.execPath, [transform, temp], { encoding: "utf8" });
  assert.equal(applied.status, 0, applied.stderr);
});
after(() => rm(temp, { recursive: true, force: true }));

test("the transformation names the upstream version the lock pins", async () => {
  const lock = JSON.parse(await readFile(resolve(import.meta.dirname, "../source.lock.json"), "utf8"));
  assert.equal((await readFile(transform, "utf8")).match(/const SOURCE_VERSION = "([^"]+)"/)?.[1], lock.upstream_version);
  assert.equal(JSON.parse(await read("package.json")).version, lock.upstream_version);
  const other = await mkdtemp(resolve(import.meta.dirname, ".transform-test-"));
  try {
    await writeFile(resolve(other, "package.json"), JSON.stringify({ name: "openmausbot", version: "0.0.1" }));
    const refused = spawnSync(process.execPath, [transform, other], { encoding: "utf8" });
    assert.notEqual(refused.status, 0);
    assert.match(refused.stderr, new RegExp(`expected openmausbot ${lock.upstream_version.replaceAll(".", "\\.")}, got openmausbot 0\\.0\\.1`));
  } finally {
    await rm(other, { recursive: true, force: true });
  }
});

test("patch 0006's icon test follows the settings and about icons below the Ingress path", async () => {
  const test = await read("src/lib/brand.test.ts");
  assert.match(test, /expect\(source\)\.toContain\('src=\{appPath\("\/app-icon\.svg'\);/);
  assert.doesNotMatch(test, /toContain\('src="\/app-icon\.svg"'\)/);
  for (const file of ["src/components/settings/SettingsNav.tsx", "src/components/AboutDialog.tsx"]) {
    assert.match(await read(file), /src=\{appPath\("\/app-icon\.svg"\)\}/);
  }
});

test("pages load their assets relative to the Ingress path", async () => {
  assert.match(await read("vite.config.ts"), /base: "\.\/"/);
  const html = await read("index.html");
  assert.match(html, /base\.href = ingress \? `\$\{ingress\}\/` : "\/"/);
  assert.match(html, /href="\.\/app-icon\.svg"/);
  assert.match(html, /src="\.\/src\/main\.tsx"/);
  assert.match(await read("rail.html"), /src="\.\/src\/rail\.tsx"/);
  assert.match(await read("point.html"), /src="\.\/src\/point\.tsx"/);
  const manifest = await read("public/manifest.webmanifest");
  assert.match(manifest, /"start_url": "\."/);
  assert.equal([...manifest.matchAll(/"src": "\.\//g)].length, 2);
});

test("page routes are read below the Ingress path and every page that sends the person on keeps it", async () => {
  const main = await read("src/main.tsx");
  assert.match(main, /PAGES_WITHOUT_THE_APP\.has\(routePath\(\)\)/);
  for (const route of ["/home", "/pair", "/desktop-viewer", "/local-app"]) assert.match(main, new RegExp(`routePath\\(\\) === "${route}"`));
  assert.doesNotMatch(main, /location\.pathname/);
  assert.doesNotMatch(main, /\bappPath\b/);
  const pair = await read("src/pair/PairPage.tsx");
  assert.equal([...pair.matchAll(/const next = appRoute\(customers \? CUSTOMERS_LINK : asked\);/g)].length, 1);
  assert.equal([...pair.matchAll(/const asked = pairedDestination\(location\.search\);/g)].length, 1);
  assert.equal([...pair.matchAll(/location\.replace\(appRoute\(pairedDestination\(location\.search\)\)\)/g)].length, 1);
  assert.match(pair, /<a href=\{appRoute\("\/"\)\}/);
  for (const file of ["src/rail.tsx", "src/point.tsx"]) {
    assert.match(await read(file), /location\.replace\(appRoute\(`\/\$\{location\.search\}\$\{location\.hash\}`\)\)/);
    assert.match(await read(file), /^import "\.\/lib\/ingress-runtime";\n/);
  }
  assert.match(await read("src/pair/BrowserSignInPage.tsx"), /location\.replace\(appRoute\("\/"\)\)/);
});

test("links, downloads and the theme keep their addresses inside the Ingress path", async () => {
  assert.match(await read("src/components/remote-desktop-panel.tsx"), /appPath\(raw\)/);
  assert.match(await read("src/components/WorkspaceBackupSettings.tsx"), /link\.href = String\(appUrl\(downloadPath\(job\.id\)\)\)/);
  assert.match(await read("src/components/browser/StreamSurface.tsx"), /anchor\.href = String\(appUrl\(download\.url\)\)/);
  assert.match(await read("src/lib/theme/runtime.ts"), /applyThemeCss\(ingressCss/);
  assert.match(await read("src/lib/ingress-runtime.ts"), /hassio_ingress/);
  assert.match(await read("src/lib/brand.ts"), /touch\.href = String\(appUrl\(favicon\)\)/);
  for (const file of ["src/components/settings/SettingsNav.tsx", "src/components/AboutDialog.tsx"]) {
    assert.match(await read(file), /src=\{appPath\("\/app-icon\.svg"\)\}/);
  }
});

test("icon references carry the artwork's hash, and doing it again changes nothing", async () => {
  const versioned = spawnSync(process.execPath, [versionScript, temp], { encoding: "utf8" });
  assert.equal(versioned.status, 0, versioned.stderr);
  const digest = (bytes) => createHash("sha256").update(bytes).digest("hex").slice(0, 12);
  const iconHashes = {};
  for (const icon of ["app-icon.svg", "apple-touch-icon.png", "app-icon-192.png", "app-icon-512.png"]) {
    iconHashes[icon] = digest(await readFile(resolve(import.meta.dirname, "../branding/assets", icon)));
  }
  const manifestText = await read("public/manifest.webmanifest");
  const parsed = JSON.parse(manifestText);
  assert.equal(parsed.start_url, ".");
  assert.equal(parsed.scope, ".");
  for (const icon of parsed.icons) {
    const name = icon.src.slice(2).split("?")[0];
    assert.equal(icon.src, `./${name}?v=${iconHashes[name]}`);
  }
  const versionedHtml = await read("index.html");
  for (const name of ["app-icon.svg", "apple-touch-icon.png"]) assert(versionedHtml.includes(`href="./${name}?v=${iconHashes[name]}"`));
  assert(versionedHtml.includes(`href="./manifest.webmanifest?v=${digest(manifestText)}"`));
  for (const file of ["src/components/AboutDialog.tsx", "src/components/settings/SettingsNav.tsx"]) {
    assert((await read(file)).includes(`appPath("/app-icon.svg?v=${iconHashes["app-icon.svg"]}")`));
  }
  const repeat = spawnSync(process.execPath, [versionScript, temp], { encoding: "utf8" });
  assert.equal(repeat.status, 0, repeat.stderr);
  assert.equal(await read("index.html"), versionedHtml);
  assert.equal(await read("public/manifest.webmanifest"), manifestText);
});

// What the runtime cannot reach, found in the prepared page's code so that a new upstream release cannot add one unseen.
// Location's methods cannot be replaced, so every navigation has to be scoped where it is written, or say why it is not.
const UNSCOPED_NAVIGATIONS = [
  ["src/components/computer-takeover.ts", "fallbackTab.location.replace", "safe", 1, "the desktop address of a Cloud computer, which is another server's"],
  ["src/lib/connector-oauth.ts", "page.location.replace", "target", 1, "a connector's own sign-in page"],
  ["src/pair/PairPage.tsx", "location.replace", "next", 2, "scoped where it is read (const next = appRoute(...))"],
];
// Browser features that take an address and that the runtime does not wrap: none is in use, and one that appears needs a wrapper.
const UNWRAPPED_FEATURES = /\b(?:navigator\.sendBeacon|new XMLHttpRequest|navigator\.serviceWorker|importScripts\(|new SharedWorker\(|new Worker\(\s*["'`]|WebAssembly\.(?:instantiateStreaming|compileStreaming)\()|\.wasm\b|\.action\s*=[^=]|\bimport\(\s*["'`]\//;

// An assignment to the page's location, not a variable of that name or an attribute of a component.
const ASSIGNED_LOCATION = /(?<![\w$.-])(?<!\b(?:const|let|var)\s+)(?:(?:window|globalThis|document|top|parent)\.)?location(?:\.href)?\s*=(?![=>{])/;

async function* pageSources(dir) {
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    const path = resolve(dir, entry.name);
    if (entry.isDirectory()) { if (!["testing", "locales"].includes(entry.name)) yield* pageSources(path); continue; }
    if (/\.tsx?$/.test(entry.name) && !/\.test\.tsx?$|-preview\.tsx$/.test(entry.name)) yield path;
  }
}

/** The arguments of every call that starts at `opener` in `text`, split at top-level commas. */
function calls(text, opener) {
  const found = [];
  for (const match of text.matchAll(opener)) {
    const args = [""]; let depth = 0, quote = "";
    for (let at = match.index + match[0].length; at < text.length; at++) {
      const char = text[at];
      if (quote) { args[args.length - 1] += char; if (char === "\\") args[args.length - 1] += text[++at] ?? ""; else if (char === quote) quote = ""; continue; }
      if (char === '"' || char === "'" || char === "`") quote = char;
      else if ("([{".includes(char)) depth++;
      else if (")]}".includes(char)) { if (depth === 0) break; depth--; }
      else if (char === "," && depth === 0) { args.push(""); continue; }
      args[args.length - 1] += char;
    }
    found.push({ callee: match[1], args: args.map((arg) => arg.trim()) });
  }
  return found;
}

test("no other way out of the Ingress path is left in the prepared page", async () => {
  const unscoped = [], features = [], history = [], assigned = [];
  for await (const file of pageSources(resolve(temp, "src"))) {
    const name = relative(temp, file).split("\\").join("/");
    const text = await readFile(file, "utf8");
    for (const { callee, args } of calls(text, /((?:[\w$]+\.)*location\.(?:replace|assign))\(/g)) {
      if (!/\bapp(?:Route|Url|Path)\(/.test(args[0])) unscoped.push([name, callee, args[0]].join("|"));
    }
    for (const { args } of calls(text, /((?:window\.)?history\.(?:pushState|replaceState))\(/g)) {
      if (/^["'`]\//.test(args[2] ?? "")) history.push(`${name}|${args[2]}`);
    }
    text.split("\n").forEach((line, index) => {
      if (UNWRAPPED_FEATURES.test(line) && !/^\s*(?:\/\/|\*)/.test(line)) features.push(`${name}:${index + 1}: ${line.trim()}`);
      if (ASSIGNED_LOCATION.test(line) && !/^\s*(?:\/\/|\*)/.test(line)) assigned.push(`${name}:${index + 1}: ${line.trim()}`);
    });
  }
  const counted = [...Map.groupBy(unscoped.sort(), (site) => site)].map(([site, same]) => `${site}|${same.length}`);
  assert.deepEqual(counted, UNSCOPED_NAVIGATIONS.map(([file, callee, argument, count]) => [file, callee, argument, count].join("|")).sort(),
    "a navigation that is neither scoped with appRoute/appUrl/appPath nor listed in UNSCOPED_NAVIGATIONS");
  assert.deepEqual(history, [], "history.pushState/replaceState to a root path would leave the Ingress path");
  assert.deepEqual(assigned, [], "an assignment to location would leave the Ingress path");
  assert.deepEqual(features, [], "a browser feature that takes an address and that the runtime does not wrap");
});

test("the transformation applies once", () => {
  const again = spawnSync(process.execPath, [transform, temp], { encoding: "utf8" });
  assert.notEqual(again.status, 0);
});
