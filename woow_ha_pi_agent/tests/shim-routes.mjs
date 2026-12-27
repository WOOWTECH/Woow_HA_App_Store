// Regression test for the HA Ingress URL shim in rootfs/etc/nginx/nginx.conf.
//
// WHY THIS EXISTS
//
// Under HA Ingress the app is served at /api/hassio_ingress/<token>/, but
// pi-web emits absolute paths (/api/..., /_next/..., /favicon...). The shim
// monkey-patches fetch / EventSource / XMLHttpRequest so those paths get the
// ingress prefix prepended before they leave the browser. A route the shim
// fails to match does not error — it escapes the iframe and lands on HA Core,
// which answers with its own 404 or login page. The symptom is "one panel in
// the UI is permanently broken", which is expensive to trace back to here.
//
// pi-web is pinned in the Dockerfile precisely because upstream can add routes
// without warning. When bumping PI_WEB_VERSION, add that release's new routes
// to ROUTES below and run:
//
//     node tests/shim-routes.mjs
//
// The shim source is not duplicated here — it is extracted from nginx.conf at
// run time, so this test cannot drift from what is actually served.
//
// Verified against pi-web 0.25.0; includes the MCP/OAuth routes of 0.12.0 and
// every route 0.25.0 added that the browser calls.

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));
const NGINX_CONF = join(HERE, "..", "rootfs", "etc", "nginx", "nginx.conf");
const PREFIX = "/api/hassio_ingress/abcdefghijklmnop1234";

function extractShim() {
  const conf = readFileSync(NGINX_CONF, "utf8");
  const m = conf.match(/sub_filter '<\/head>' '(<script>[\s\S]*?<\/script>)<\/head>';/);
  if (!m) throw new Error(`could not find the </head> shim in ${NGINX_CONF}`);
  return m[1].replace(/^<script>/, "").replace(/<\/script>$/, "");
}

// nginx reads each configuration parameter into a 4096-byte buffer (NGX_CONF_BUFFER); a longer quoted
// parameter stops nginx with "too long parameter, probably missing terminating ' character" and the
// add-on never serves a page. The whole sub_filter replacement is one parameter. Seen in CI when the
// 0.16.0 additions first pushed it to 4779 bytes; keep it compact.
{
  const conf = readFileSync(NGINX_CONF, "utf8");
  const param = conf.match(/sub_filter '<\/head>' '([^']*)';/)[1];
  const bytes = Buffer.byteLength(param, "utf8");
  const ok = bytes < 4096 && !param.includes("\\");
  console.log(`=== nginx parameter size ===\n  ${ok ? "PASS" : "FAIL"}  </head> shim is ${bytes} bytes (nginx limit 4095, no backslashes)`);
  if (!ok) process.exitCode = 1;
}

const calls = { fetch: [], eventsource: [], xhr: [] };
const g = globalThis;
g.location = { origin: "http://homeassistant.local:8123" };
g.window = g;
g.fetch = (u, o) => { calls.fetch.push(String(u)); calls.init = o; return Promise.resolve(); };
function ES(u){ calls.eventsource.push(String(u)); }
g.EventSource = ES;
g.XMLHttpRequest = function(){}; 
g.XMLHttpRequest.prototype.open = function(m,u){ calls.xhr.push(String(u)); };
g.Request = class {
  constructor(u, init) {
    if (init && typeof init === "object") { const { url, ...rest } = init; Object.assign(this, rest); }
    this.url = String(u && u.url !== undefined ? u.url : u);
  }
  toString() { return this.url; }
};
g.URL = URL;
g.history = { pushState(){}, replaceState(){} };
const attributes = [];
g.Element = { prototype: { setAttribute(n, v){ attributes.push([n, v]); } } };
g.HTMLLinkElement = undefined; g.HTMLScriptElement = undefined; g.HTMLImageElement = undefined;
// Element classes whose address property pi-web 0.25 assigns directly: the file tree's right-click
// "Download" does `link = document.createElement("a"); link.href = "/api/files/...?type=download";
// link.click()` (FileExplorer.tsx, upstream 0ce50c52), which never goes through setAttribute.
function elementClass(attr) {
  const C = function () { this._v = undefined; };
  Object.defineProperty(C.prototype, attr, {
    get() { return this._v; }, set(v) { this._v = v; }, configurable: true, enumerable: true,
  });
  return C;
}
g.HTMLAnchorElement = elementClass("href");
g.HTMLIFrameElement = elementClass("src");
// window.open: "View full history" opens /api/sessions/<id>/export?inline=1 (AppShell.tsx).
const opened = [];
g.open = function (u) { opened.push(u); return null; };
// window message listeners: the HTML preview's element picker reports the frame's location.pathname,
// which under Ingress carries the prefix (FileViewer.tsx -> pickedMentionPath).
const messageListeners = [];
g.addEventListener = function (t, l) { messageListeners.push([t, l]); };
g.removeEventListener = function (t, l) {
  const i = messageListeners.findIndex(([tt, ll]) => tt === t && ll === l);
  if (i >= 0) messageListeners.splice(i, 1);
};
g.MessageEvent = class {
  constructor(type, init = {}) {
    this.type = type; this.data = init.data; this.origin = init.origin ?? "";
    this.lastEventId = init.lastEventId ?? ""; this.source = init.source ?? null; this.ports = init.ports ?? [];
  }
};
// A serviceWorker container that mimics Home Assistant's: HA registers its own
// worker at scope "/" on the SAME origin the ingress iframe lives on, so every
// one of these accessors would otherwise hand pi-web *HA's* worker.
const haWorker = { scope: "/", pushManager: { subscribe: async () => ({ endpoint: "ha" }) } };
const swContainer = {
  register: async () => haWorker,
  getRegistration: async () => haWorker,
  getRegistrations: async () => [haWorker],
  ready: Promise.resolve(haWorker),
  controller: haWorker,
};
Object.defineProperty(g, "navigator", { value: { serviceWorker: swContainer }, configurable: true, writable: true });

// nginx substitutes $safe_ingress_path at serve time; do the same here.
const js = extractShim().replace(
  'window.__INGRESS_PATH__="$safe_ingress_path"',
  `window.__INGRESS_PATH__=${JSON.stringify(PREFIX)}`,
);
new Function(js)();

// Routes pi-web calls from the browser, including MCP management and OAuth.
const ROUTES = [
  ["/api/home",                          true,  "0.8.4 baseline"],
  ["/api/sessions",                      true,  "0.8.4 baseline"],
  ["/api/models-config",                 true,  "0.8.4 baseline"],
  ["/api/terminal",                      true,  "0.12.0 NEW — terminal create"],
  ["/api/terminal/abc123/events",        true,  "0.12.0 NEW — terminal SSE"],
  ["/api/subagents/profiles",            true,  "0.12.0 NEW"],
  ["/api/sessions/search",               true,  "0.12.0 NEW"],
  ["/api/tools/settings",                true,  "0.12.0 NEW"],
  ["/api/push/subscribe",                true,  "0.12.0 NEW — web-push"],
  ["/api/app-update",                    true,  "0.12.0 NEW"],
  ["/api/mcp",                            true,  "0.10.0 MCP management"],
  ["/api/mcp/test",                       true,  "0.10.0 MCP connection test"],
  ["/api/mcp/sign-in",                    true,  "0.10.0 MCP OAuth start"],
  ["/api/mcp/sign-in/flow-123",           true,  "0.10.0 MCP OAuth flow"],
  ["/api/project-trust",                 true,  "0.10.0 project MCP trust"],
  ["/api/web-auth",                       true,  "0.11.0 web authentication"],
  ["/api/models-config/catalog",          true,  "0.12.0 model catalog"],
  ["/api/models-config/discover",         true,  "0.12.0 model discovery"],
  ["/api/provider-usage/query",           true,  "0.12.0 provider usage"],
  ["/api/sessions/ui-state",              true,  "0.12.0 session UI state"],
  ["/api/agent/running",                  true,  "0.12.0 running agents"],
  ["/api/agent/debug",                    true,  "0.25.0 NEW — debug panel"],
  ["/api/agent/debug?session=s-1",        true,  "0.25.0 NEW — debug panel for one session"],
  ["/api/file-index/browse?cwd=%2Fdata%2Fpi-agent&path=src", true, "0.25.0 NEW — @ path completion"],
  ["/api/html-preview/tok123/index.html", true,  "0.25.0 NEW — HTML preview page"],
  ["/api/html-preview/tok123/css/site.css", true, "0.25.0 NEW — HTML preview subresource"],
  ["/api/http-proxy",                     true,  "0.25.0 NEW — HTTP proxy setting"],
  ["/api/notices",                        true,  "0.25.0 NEW — transcript notices"],
  ["/api/queue-modes",                    true,  "0.25.0 NEW — steering/follow-up queue modes"],
  ["/api/plugins",                        true,  "plugins list / install / enable / disable"],
  ["/api/plugins?cwd=%2Fdata%2Fpi-agent", true,  "plugins list for a folder"],
  ["/api/plugins/check",                  true,  "0.25.0 plugin update check"],
  ["/api/sessions/stats",                 true,  "0.25.0 NEW — session stats"],
  ["/api/sessions/abc/entries/e1/user-image", true, "0.25.0 NEW — user image of an entry"],
  ["/api/starter-project",                true,  "0.25.0 NEW — starter project"],
  ["/api/web-plugins?card=x",             true,  "0.25.0 NEW — web cards"],
  ["/_next/static/chunks/main.js",       true,  "asset"],
  ["/favicon.ico",                       true,  "asset"],
  ["/manifest.webmanifest",              true,  "asset"],
  ["/icons/icon-192.png",                true,  "asset"],
  ["/?_rsc=1a2b3",                       true,  "RSC prefetch"],
  [`${PREFIX}/api/home`,                 false, "already prefixed — must NOT double-prefix"],
  ["https://api.openai.com/v1/models",   false, "absolute external — must not touch"],
];

let pass = 0, fail = 0;
console.log("=== fetch() ===");
for (const [url, shouldPrefix, note] of ROUTES) {
  calls.fetch.length = 0;
  g.fetch(url);
  const got = calls.fetch[0];
  const expected = shouldPrefix ? PREFIX + url : url;
  const ok = got === expected;
  ok ? pass++ : fail++;
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${url}`);
  if (!ok) console.log(`        expected ${expected}\n        got      ${got}   (${note})`);
}

console.log("\n=== plugin enable / disable (POST body travels unchanged) ===");
// 0.25.0 enables and disables a package with POST /api/plugins {action, source, scope, cwd}; the HA
// lifecycle reads the result (extensions: []) from settings.json. The shim must only move the URL.
for (const action of ["enable", "disable"]) {
  calls.fetch.length = 0;
  const init = { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, source: "/opt/woow/pi-omnigent-plugin", scope: "user", cwd: "/data/pi-agent" }) };
  g.fetch("/api/plugins", init);
  const ok = calls.fetch[0] === PREFIX + "/api/plugins" && calls.init === init && JSON.parse(calls.init.body).action === action;
  ok ? pass++ : fail++;
  console.log(`  ${ok ? "PASS" : "FAIL"}  POST /api/plugins ${action} -> ${calls.fetch[0]}`);
}

console.log("\n=== frame and image addresses set through setAttribute ===");
// The HTML preview frame (0.25.0: <iframe src="/api/html-preview/<token>/<page>">) and the Settings tabs'
// frames. The settings-tabs patch already puts window.__INGRESS_PATH__ in front of its frame address,
// so the shim must leave that one alone (no double prefix).
for (const [name, value, expected] of [
  ["src", "/api/html-preview/tok123/index.html", PREFIX + "/api/html-preview/tok123/index.html"],
  ["src", "http://homeassistant.local:8123/api/html-preview/tok123/a.html", PREFIX + "/api/html-preview/tok123/a.html"],
  ["src", PREFIX + "/omnigent?embedded=1", PREFIX + "/omnigent?embedded=1"],
  ["src", PREFIX + "/paseo/setup?embedded=1", PREFIX + "/paseo/setup?embedded=1"],
  ["src", PREFIX + "/ai-accounts?embedded=1", PREFIX + "/ai-accounts?embedded=1"],
  ["src", "/icons/catppuccin/latte/json.svg", PREFIX + "/icons/catppuccin/latte/json.svg"],
  ["href", "https://app.paseo.sh/", "https://app.paseo.sh/"],
]) {
  attributes.length = 0;
  g.Element.prototype.setAttribute.call({}, name, value);
  const got = attributes[0]?.[1];
  const ok = got === expected;
  ok ? pass++ : fail++;
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}=${value}`);
  if (!ok) console.log(`        expected ${expected}\n        got      ${got}`);
}

console.log("\n=== addresses assigned as properties (a.href, iframe.src) ===");
// The 0.25 file tree's "Download" assigns a.href directly; without this the browser downloads from
// HA Core's own /api/files/... instead of the add-on. Already-prefixed values must not be prefixed again.
for (const [Cls, attr, value, expected] of [
  ["HTMLAnchorElement", "href", "/api/files/notes%2Fa.txt?type=download&cwd=%2Fdata", PREFIX + "/api/files/notes%2Fa.txt?type=download&cwd=%2Fdata"],
  ["HTMLAnchorElement", "href", "http://homeassistant.local:8123/api/files/a.txt?type=download", PREFIX + "/api/files/a.txt?type=download"],
  ["HTMLAnchorElement", "href", PREFIX + "/api/files/a.txt?type=download", PREFIX + "/api/files/a.txt?type=download"],
  ["HTMLAnchorElement", "href", "https://github.com/agegr/pi-web", "https://github.com/agegr/pi-web"],
  ["HTMLAnchorElement", "href", "blob:http://homeassistant.local:8123/1234", "blob:http://homeassistant.local:8123/1234"],
  ["HTMLIFrameElement", "src", "/api/html-preview/tok123/index.html", PREFIX + "/api/html-preview/tok123/index.html"],
  ["HTMLIFrameElement", "src", PREFIX + "/omnigent?embedded=1", PREFIX + "/omnigent?embedded=1"],
]) {
  const el = new g[Cls]();
  el[attr] = value;
  const got = el[attr];
  const ok = got === expected;
  ok ? pass++ : fail++;
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${Cls}.${attr} = ${value}`);
  if (!ok) console.log(`        expected ${expected}\n        got      ${got}`);
}

console.log("\n=== window.open (View full history) ===");
for (const [value, expected] of [
  ["/api/sessions/s1/export?inline=1", PREFIX + "/api/sessions/s1/export?inline=1"],
  [PREFIX + "/api/sessions/s1/export?inline=1", PREFIX + "/api/sessions/s1/export?inline=1"],
  [new URL("http://homeassistant.local:8123/api/sessions/s1/export?inline=1"), PREFIX + "/api/sessions/s1/export?inline=1"],
  ["https://app.paseo.sh/", "https://app.paseo.sh/"],
]) {
  opened.length = 0;
  g.open(value, "_blank", "noopener");
  const got = opened[0];
  const ok = got === expected;
  ok ? pass++ : fail++;
  console.log(`  ${ok ? "PASS" : "FAIL"}  open(${value})`);
  if (!ok) console.log(`        expected ${expected}\n        got      ${got}`);
}

console.log("\n=== HTML preview element picker (message from the preview frame) ===");
// The frame reports location.pathname; under Ingress that is PREFIX + /api/html-preview/<token>/...,
// while pi-web compares it with its unprefixed frame address. The shim strips the prefix from this one
// message type only; the event's source stays the frame's window (FileViewer checks it).
{
  const frame = { name: "preview-frame" };
  const received = [];
  const listener = function (e) { received.push(e); };
  g.addEventListener("message", listener);
  const wrapped = messageListeners.at(-1)[1];
  const dispatch = (data) => { received.length = 0; wrapped.call(g, { data, origin: "null", lastEventId: "", source: frame, ports: [] }); return received[0]; };
  const checks = [
    ["picked page loses the prefix", () => {
      const e = dispatch({ type: "pi-web/picked", lines: "3-5", page: PREFIX + "/api/html-preview/tok123/sub/page.html", keep: false });
      return e.data.page === "/api/html-preview/tok123/sub/page.html" && e.data.lines === "3-5" && e.data.keep === false && e.source === frame;
    }],
    ["unprefixed picked page is passed through unchanged", () => {
      const d = { type: "pi-web/picked", lines: "1", page: "/api/html-preview/tok123/index.html" };
      return dispatch(d).data === d;
    }],
    ["other message types are passed through unchanged", () => {
      const d = { type: "pi-web/pick-ready", page: PREFIX + "/api/html-preview/tok123/index.html" };
      return dispatch(d).data === d;
    }],
    ["a picked page outside html-preview is not rewritten", () => {
      const d = { type: "pi-web/picked", lines: "1", page: PREFIX + "/api/files/.env" };
      return dispatch(d).data === d;
    }],
    ["string messages are passed through unchanged", () => dispatch("hello").data === "hello"],
    ["removeEventListener removes the wrapped listener", () => {
      g.removeEventListener("message", listener);
      return !messageListeners.some(([, l]) => l === wrapped);
    }],
  ];
  for (const [name, fn] of checks) {
    const ok = fn();
    ok ? pass++ : fail++;
    console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}`);
  }
}

console.log("\n=== EventSource() — this is how pi-web streams terminal output ===");
for (const url of ["/api/terminal/abc123/events", "/api/sessions/x/events"]) {
  calls.eventsource.length = 0;
  new g.EventSource(url);
  const got = calls.eventsource[0];
  const ok = got === PREFIX + url;
  ok ? pass++ : fail++;
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${url} -> ${got}`);
}

console.log("\n=== XMLHttpRequest ===");
calls.xhr.length = 0;
const x = new g.XMLHttpRequest(); g.XMLHttpRequest.prototype.open.call(x, "POST", "/api/terminal");
console.log(`  (open called with) ${calls.xhr[0] ?? "<none>"}`);

console.log("\n=== trailing slash on the ingress prefix (the v0.14.1 404) ===");
// Next.js App Router builds its RSC prefetch URL from the canonical pathname with
// the trailing slash normalised OFF, producing "<prefix>?_rsc=...". HA Core routes
// /api/hassio_ingress/{token}/{path} and does not match without that slash, so Core
// 404s the prefetch; Next then hard-navigates to the same slash-less URL and the
// whole page becomes "404: Not Found" about a second after it rendered correctly.
// The shim used to pass these through untouched because of its "already prefixed,
// leave alone" early-out. Reproduced live against the box, then fixed here.
const slashCases = [
  [PREFIX,                       PREFIX + "/",                  "bare prefix, no slash"],
  [PREFIX + "?_rsc=QLBdCDjfp",   PREFIX + "/?_rsc=QLBdCDjfp",   "RSC prefetch (the actual failing request)"],
  [PREFIX + "#frag",             PREFIX + "/#frag",             "prefix + fragment"],
  [PREFIX + "/",                 PREFIX + "/",                  "already correct, must not double"],
  [PREFIX + "/api/home",         PREFIX + "/api/home",          "normal prefixed path untouched"],
];
for (const [input, expected, note] of slashCases) {
  calls.fetch.length = 0;
  g.fetch(input);
  const got = calls.fetch[0];
  const ok = got === expected;
  ok ? pass++ : fail++;
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${note}`);
  if (!ok) console.log(`        in  ${input}\n        exp ${expected}\n        got ${got}`);
}

console.log("\n=== fetch argument shapes (the v0.14.2 miss) ===");
// v0.14.2 applied FS() only when fetch was called with a STRING. Next.js's RSC
// fetch builds `new URL(href, location.origin)` and hands fetch a URL OBJECT,
// so the one request that actually breaks the page went unrepaired and the
// deployed fix changed nothing. Every argument shape must be covered.
const shapeCases = [
  ["string", () => PREFIX + "?_rsc=QLBdCDjfp"],
  ["URL object", () => new URL(location.origin + PREFIX + "?_rsc=QLBdCDjfp")],
  ["Request object", () => new g.Request(PREFIX + "?_rsc=QLBdCDjfp")],
];
for (const [name, make] of shapeCases) {
  calls.fetch.length = 0;
  g.fetch(make());
  const got = String(calls.fetch[0] ?? "");
  // Accept either the absolute or the origin-relative form; what matters is
  // that the slash after the ingress token is present.
  const ok = got.includes(PREFIX + "/?_rsc=");
  ok ? pass++ : fail++;
  console.log(`  ${ok ? "PASS" : "FAIL"}  fetch(${name}) keeps the slash`);
  if (!ok) console.log(`        got ${got}`);
}

console.log("\n=== service worker neutralisation ===");
// Regression guard for the v0.14.1 fix. pi-web (0.12.0 and 0.25.0) retains push code that calls
// navigator.serviceWorker.getRegistration(); the v0.14.0 shim only replaced
// register(), so that call returned Home Assistant's own service worker and
// pi-web subscribed its VAPID key to it. Every accessor that can hand out a
// real registration must be neutralised, not just register().
const swChecks = [
  ["register() resolves a stub, not HA's worker", async () => {
    const r = await navigator.serviceWorker.register("/sw.js", { scope: "/" });
    return !!r && r !== haWorker && !r.pushManager;
  }],
  ["getRegistration() resolves undefined", async () => {
    return (await navigator.serviceWorker.getRegistration()) === undefined;
  }],
  ["getRegistrations() resolves empty", async () => {
    const r = await navigator.serviceWorker.getRegistrations();
    return Array.isArray(r) && r.length === 0;
  }],
  ["controller is null", async () => navigator.serviceWorker.controller === null],
  ["ready does not resolve to HA's worker", async () => {
    const raced = await Promise.race([
      navigator.serviceWorker.ready.then(() => "resolved"),
      new Promise((res) => setTimeout(() => res("pending"), 50)),
    ]);
    return raced === "pending";
  }],
];
for (const [name, fn] of swChecks) {
  const ok = await fn();
  ok ? pass++ : fail++;
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}`);
}

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail || process.exitCode ? 1 : 0);
