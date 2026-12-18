#!/usr/bin/env node
// Per-tenant static app hosting for woowtechbot. The API is loopback-only and
// implements OpenMausBot's included-hosting contract; the edge exposes only
// published site paths. State and blobs live on the tenant's /data volume.
import { createHash, randomBytes, timingSafeEqual } from "node:crypto";
import { constants as fsConstants } from "node:fs";
import { lstat, mkdir, open, readFile, readdir, rename, writeFile, unlink } from "node:fs/promises";
import { createServer } from "node:http";
import { extname, join, resolve } from "node:path";
import publication from "./publication-settings.cjs";

const HOST = "127.0.0.1";
const PORT = Number(process.env.WOOWTECHBOT_HOSTING_PORT || 8788);
const API = "/api/cloud/services/hosting/v1";
const DATA = resolve(process.env.WOOWTECHBOT_HOSTING_DATA || "/data/.woowtechbot-hosting");
const PUBLIC = String(process.env.WOOWTECHBOT_HOSTING_PUBLIC_URL || "").replace(/\/+$/, "");
const TOKEN = String(process.env.WOOWTECHBOT_HOSTING_TOKEN || "");
const LIMITS = { maxBytes: 25 * 1024 * 1024, maxFileBytes: 8 * 1024 * 1024, maxFiles: 500 };
const MAX_APPS = 20;

let publicUrl;
try { publicUrl = new URL(PUBLIC); } catch { throw new Error("hosting relay needs an https public URL and a strong token"); }
if (publicUrl.protocol !== "https:" || publicUrl.origin !== PUBLIC || publicUrl.pathname !== "/" || publicUrl.search || publicUrl.hash || TOKEN.length < 32) {
  throw new Error("hosting relay needs an https public URL and a strong token");
}
let separateOrigin = null;
if (process.env.WOOWTECHBOT_HOSTING_MANAGEMENT_ORIGINS !== undefined) {
  let origins;
  try { origins = JSON.parse(process.env.WOOWTECHBOT_HOSTING_MANAGEMENT_ORIGINS); } catch { throw new Error("invalid hosting management origins"); }
  if (!Array.isArray(origins) || !origins.length || origins.length > 2) throw new Error("invalid hosting management origins");
  separateOrigin = publication.publicationSettings({ published_url: PUBLIC,
    public_url: origins[0], ingress_origin: origins[1] || origins[0] });
}
const STATE = join(DATA, "apps.json"), BLOBS = join(DATA, "blobs");
await mkdir(BLOBS, { recursive: true });
let apps = await readFile(STATE, "utf8").then(JSON.parse).catch((error) => {
  if (error?.code === "ENOENT") return {};
  throw error;
});
if (!apps || typeof apps !== "object" || Array.isArray(apps)) throw new Error("invalid hosting state");
apps = Object.assign(Object.create(null), apps);

const json = (res, status, value) => {
  res.writeHead(status, { "content-type": "application/json", "cache-control": "no-store", "x-content-type-options": "nosniff" });
  res.end(JSON.stringify(value));
};
const failure = (res, status, error, message, extra = {}) => json(res, status, { error, message, ...extra });
const safeEqual = (given) => {
  const a = Buffer.from(given || ""), b = Buffer.from(`Bearer ${TOKEN}`);
  return a.length === b.length && timingSafeEqual(a, b);
};
const RESERVED_KEYS = new Set(["__proto__", "constructor", "prototype"]);
const BLOB_NAME = /^[a-f0-9]{40}$/;
const TEMP_BLOB_NAME = /^\.[a-f0-9]{40}\.\d+\.[a-f0-9]+\.tmp$/;
const TEMP_STATE_NAME = /^apps\.json\.\d+\.[a-f0-9]+\.tmp$/;
const validKey = (key) => /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(key) && !RESERVED_KEYS.has(key.toLowerCase());
const pathProblem = (path) => {
  if (!path || path.length > 512 || /[\p{Cc}\\#?]/u.test(path) || path.startsWith("/")) return true;
  const parts = path.split("/");
  if (parts.some((part) => !part || part === "." || part === ".." || (part.startsWith(".") && part !== ".well-known"))) return true;
  const top = parts[0].toLowerCase();
  return (parts.length === 1 && (top === "_redirects" || top === "netlify.toml")) || top === "netlify";
};
const validateState = (state) => {
  const sites = new Set();
  if (Object.keys(state).length > MAX_APPS) throw new Error("invalid hosting state");
  for (const [key, app] of Object.entries(state)) {
    if (!validKey(key) || !app || typeof app !== "object" || Array.isArray(app) || app.key !== key ||
      !/^[a-f0-9]{24}$/.test(app.site) || sites.has(app.site) || typeof app.title !== "string" ||
      !['public', 'private'].includes(app.visibility) || !app.files || typeof app.files !== "object" || Array.isArray(app.files) ||
      !app.pending || typeof app.pending !== "object" || Array.isArray(app.pending)) throw new Error("invalid hosting state");
    sites.add(app.site);
    const files = Object.entries(app.files);
    if (!files.length || files.length > LIMITS.maxFiles || !files.some(([path]) => path === "index.html")) throw new Error("invalid hosting state");
    for (const [path, sha] of files) if (pathProblem(path) || typeof sha !== "string" || !BLOB_NAME.test(sha)) throw new Error("invalid hosting state");
    for (const [sha, wanted] of Object.entries(app.pending)) {
      if (!BLOB_NAME.test(sha) || !wanted || typeof wanted !== "object" || pathProblem(wanted.path) ||
        app.files[wanted.path] !== sha || !Number.isInteger(wanted.size) || wanted.size < 0 || wanted.size > LIMITS.maxFileBytes) throw new Error("invalid hosting state");
    }
  }
};
validateState(apps);
const persist = async (state) => {
  const tmp = `${STATE}.${process.pid}.${randomBytes(4).toString("hex")}.tmp`;
  try {
    await writeFile(tmp, `${JSON.stringify(state)}\n`, { mode: 0o600, flag: "wx" });
    await rename(tmp, STATE);
  } finally {
    await unlink(tmp).catch(() => {});
  }
};
const copyState = () => Object.assign(Object.create(null), apps);
const commit = async (state) => { await persist(state); apps = state; };
const referencedBlobs = () => new Set(Object.values(apps).flatMap((app) => Object.values(app?.files || {})).filter((sha) => BLOB_NAME.test(sha)));
const garbageCollect = async () => {
  const referenced = referencedBlobs();
  for (const entry of await readdir(BLOBS, { withFileTypes: true })) {
    const orphan = BLOB_NAME.test(entry.name) && (!entry.isFile() || !referenced.has(entry.name));
    if (orphan || TEMP_BLOB_NAME.test(entry.name)) await unlink(join(BLOBS, entry.name)).catch((error) => {
      if (error?.code !== "ENOENT") throw error;
    });
  }
  for (const entry of await readdir(DATA, { withFileTypes: true })) {
    if (TEMP_STATE_NAME.test(entry.name)) await unlink(join(DATA, entry.name)).catch((error) => {
      if (error?.code !== "ENOENT") throw error;
    });
  }
};
const collectGarbage = async () => garbageCollect().catch((error) => console.warn("hosting relay garbage collection failed", error?.message || error));
const atomicBlobWrite = async (sha, body) => {
  const target = join(BLOBS, sha);
  const tmp = join(BLOBS, `.${sha}.${process.pid}.${randomBytes(4).toString("hex")}.tmp`);
  try {
    await writeFile(tmp, body, { mode: 0o600, flag: "wx" });
    await rename(tmp, target);
  } finally {
    await unlink(tmp).catch(() => {});
  }
};
let mutationQueue = Promise.resolve();
const mutate = (work) => {
  const result = mutationQueue.then(work, work);
  mutationQueue = result.then(() => undefined, () => undefined);
  return result;
};
await collectGarbage();
const view = (app) => ({
  key: app.key, title: app.title, url: `${PUBLIC}/published/${app.site}/`,
  state: Object.keys(app.pending || {}).length ? "uploading" : "ready", visibility: app.visibility,
  createdAt: app.createdAt, updatedAt: app.updatedAt, publishedAt: app.publishedAt,
});
const allowance = () => ({ apps: { used: Object.keys(apps).length, max: MAX_APPS }, publishes: { used: 0, max: 1000, resetsAt: "2099-01-01T00:00:00.000Z" }, limits: LIMITS });
const contentType = (path) => ({
  ".html": "text/html; charset=UTF-8", ".css": "text/css; charset=UTF-8", ".js": "text/javascript; charset=UTF-8",
  ".json": "application/json; charset=UTF-8", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp", ".ico": "image/x-icon", ".txt": "text/plain; charset=UTF-8",
  ".woff": "font/woff", ".woff2": "font/woff2", ".pdf": "application/pdf",
  ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
})[extname(path).toLowerCase()] || "application/octet-stream";

const readBody = (req) => new Promise((resolveBody, reject) => {
  const chunks = []; let size = 0, tooLarge = false;
  req.on("data", (chunk) => {
    size += chunk.length;
    if (size > LIMITS.maxBytes + 1024 * 1024) { tooLarge = true; chunks.length = 0; }
    else if (!tooLarge) chunks.push(chunk);
  });
  req.on("end", () => {
    if (tooLarge) reject(Object.assign(new Error("request body too large"), { code: "BODY_TOO_LARGE" }));
    else resolveBody(Buffer.concat(chunks));
  });
  req.on("error", reject);
});

const servePublished = async (req, res, url) => {
  if (!['GET', 'HEAD'].includes(req.method || "")) {
    res.setHeader("allow", "GET, HEAD");
    return failure(res, 405, "method_not_allowed", "Method not allowed.");
  }
  let pathname;
  try { pathname = decodeURIComponent(url.pathname); } catch { return failure(res, 400, "invalid_path", "Invalid path."); }
  const live = /^\/published\/([a-f0-9]{24})(?:\/(.*))?$/.exec(pathname);
  const app = live && Object.values(apps).find((one) => one.site === live[1]);
  const path = live?.[2] || "index.html";
  const sha = app && Object.prototype.hasOwnProperty.call(app.files || {}, path) ? app.files[path] : "";
  if (!app || app.visibility !== "public" || pathProblem(path) || typeof sha !== "string" || !BLOB_NAME.test(sha)) return failure(res, 404, "not_found", "Not found.");
  const file = join(BLOBS, sha);
  const handle = await open(file, fsConstants.O_RDONLY | fsConstants.O_NOFOLLOW).catch(() => null);
  if (!handle) return failure(res, 404, "not_found", "Not found.");
  const info = await handle.stat().catch(() => null);
  if (!info?.isFile()) { await handle.close().catch(() => {}); return failure(res, 404, "not_found", "Not found."); }
  const type = contentType(path);
  const headers = {
    "content-type": type, "content-length": info.size, "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    // Prevent edge script injection into HTML served with an opaque sandbox origin.
    "cache-control": type.startsWith("text/html") ? "no-store, no-transform" : "no-store",
    // Storage and module scripts need a real origin. Only a validated hostname
    // separate from both management sites may retain it; the legacy same-host
    // route remains opaque. The dedicated edge never exposes management APIs.
    // Public sites remain embeddable elsewhere; management isolation must not
    // depend on restricting which pages can display a public artifact.
    "content-security-policy": `sandbox allow-scripts allow-forms allow-modals allow-popups allow-downloads${separateOrigin ? " allow-same-origin" : ""}; object-src 'none'`,
    "origin-agent-cluster": "?1",
  };
  res.writeHead(200, headers);
  if (req.method === "HEAD") { await handle.close(); return res.end(); }
  const stream = handle.createReadStream();
  stream.on("error", (error) => { console.error("hosting relay file read failed", error?.message || error); res.destroy(error); });
  stream.pipe(res);
};

const handleApi = async (req, res, url, body) => {
  const rest = url.pathname.slice(API.length);
  if (rest === "/apps" && req.method === "GET") return json(res, 200, { apps: Object.values(apps).sort((a, b) => b.createdAt.localeCompare(a.createdAt)).map(view), allowance: allowance() });
  const fileRoute = /^\/apps\/([^/]+)\/files\/([0-9a-f]{40})$/.exec(rest);
  const appRoute = fileRoute ? null : /^\/apps\/([^/]+)$/.exec(rest);
  let key;
  try { key = decodeURIComponent((fileRoute || appRoute)?.[1] || ""); } catch { return failure(res, 400, "invalid_app_key", "Invalid app key."); }
  if (!validKey(key)) return failure(res, 400, "invalid_app_key", "Invalid app key.");
  const app = apps[key];
  if (fileRoute && req.method === "PUT") {
    const sha = fileRoute[2], wanted = app?.pending?.[sha];
    if (!wanted) return failure(res, 409, "not_required", "This file is not required.");
    if (body.length !== wanted.size) return failure(res, 400, "size_mismatch", "File size mismatch.", { path: wanted.path });
    if (createHash("sha1").update(body).digest("hex") !== sha) return failure(res, 400, "digest_mismatch", "File digest mismatch.", { path: wanted.path });
    await atomicBlobWrite(sha, body);
    const next = { ...app, pending: { ...app.pending }, updatedAt: new Date().toISOString() };
    delete next.pending[sha];
    if (!Object.keys(next.pending).length) next.publishedAt = next.updatedAt;
    const state = copyState(); state[key] = next; await commit(state);
    return json(res, 200, { uploaded: true, remaining: Object.keys(next.pending).length, state: Object.keys(next.pending).length ? "uploading" : "ready" });
  }
  if (!appRoute) return failure(res, 404, "not_found", "Not found.");
  if (req.method === "GET") return app ? json(res, 200, { app: view(app) }) : failure(res, 404, "app_not_found", "There is no such app.");
  if (req.method === "DELETE") {
    if (!app) return failure(res, 404, "app_not_found", "There is no such app.");
    const state = copyState(); delete state[key]; await commit(state); await collectGarbage();
    return json(res, 200, { deleted: true, allowance: allowance() });
  }
  if (req.method === "PATCH") {
    if (!app) return failure(res, 404, "app_not_found", "There is no such app.");
    let patch;
    try { patch = JSON.parse(body.toString() || "{}"); } catch { return failure(res, 400, "invalid_json", "Send JSON."); }
    if (!['public', 'private'].includes(patch.visibility)) return failure(res, 400, "invalid_request", "Invalid visibility.");
    const next = { ...app, visibility: patch.visibility, updatedAt: new Date().toISOString() };
    const state = copyState(); state[key] = next; await commit(state);
    return json(res, 200, { app: view(next) });
  }
  if (req.method !== "PUT") return failure(res, 405, "method_not_allowed", "Method not allowed.");
  let manifest;
  try { manifest = JSON.parse(body.toString()); } catch { return failure(res, 400, "invalid_json", "Send JSON."); }
  const files = Array.isArray(manifest.files) ? manifest.files : [];
  if (typeof manifest.title !== "string" || !manifest.title.trim() || manifest.title.length > 120 || !files.length) return failure(res, 400, "invalid_request", "A title and files are required.");
  if (!app && Object.keys(apps).length >= MAX_APPS) return failure(res, 429, "apps_limit_reached", "The app limit is reached.", { apps: { used: MAX_APPS, max: MAX_APPS } });
  if (files.length > LIMITS.maxFiles) return failure(res, 413, "too_many_files", "Too many files.", { files: files.length, max: LIMITS.maxFiles });
  const seen = new Set(), digests = new Map(); let bytes = 0;
  for (const file of files) {
    if (!file || typeof file.path !== "string" || typeof file.sha1 !== "string" || !BLOB_NAME.test(file.sha1) || !Number.isInteger(file.size) || file.size < 0 || seen.has(file.path) || pathProblem(file.path) || (digests.has(file.sha1) && digests.get(file.sha1) !== file.size)) return failure(res, 400, "invalid_files", "Invalid app file.", { path: file?.path });
    if (file.size > LIMITS.maxFileBytes) return failure(res, 413, "file_too_large", "File too large.", { path: file.path, size: file.size, max: LIMITS.maxFileBytes });
    seen.add(file.path); digests.set(file.sha1, file.size); bytes += file.size;
  }
  if (!seen.has("index.html")) return failure(res, 400, "invalid_files", "index.html is required.", { path: "index.html" });
  if (bytes > LIMITS.maxBytes) return failure(res, 413, "app_too_large", "App too large.", { bytes, max: LIMITS.maxBytes });
  const now = new Date().toISOString();
  let site = app?.site;
  if (!site) {
    const sites = new Set(Object.values(apps).map((one) => one.site));
    do { site = randomBytes(12).toString("hex"); } while (sites.has(site));
  }
  const next = { key, site, createdAt: app?.createdAt || now, title: manifest.title.trim(), updatedAt: now,
    visibility: "private", files: Object.fromEntries(files.map((file) => [file.path, file.sha1])), pending: Object.create(null) };
  for (const file of files) {
    const info = await lstat(join(BLOBS, file.sha1)).catch(() => null);
    if (!info?.isFile() || info.size !== file.size) next.pending[file.sha1] = { path: file.path, size: file.size };
  }
  next.publishedAt = Object.keys(next.pending).length ? null : now;
  const state = copyState(); state[key] = next; await commit(state); await collectGarbage();
  return json(res, 200, { app: view(next), created: !app, required: Object.keys(next.pending).map((sha1) => ({ path: next.pending[sha1].path, sha1 })), allowance: allowance() });
};

const server = createServer((req, res) => {
  void (async () => {
    const url = new URL(req.url || "/", `http://${HOST}:${PORT}`);
    if (url.pathname.startsWith("/published/")) return servePublished(req, res, url);
    if (!url.pathname.startsWith(`${API}/`)) return failure(res, 404, "not_found", "Not found.");
    if (!safeEqual(req.headers.authorization)) return failure(res, 401, "invalid_api_key", "This app hosting token is not valid.");
    let body = Buffer.alloc(0);
    if (!['GET', 'HEAD'].includes(req.method || "")) {
      try { body = await readBody(req); } catch (error) {
        if (error?.code === "BODY_TOO_LARGE") return failure(res, 413, "request_too_large", "Request body too large.");
        throw error;
      }
    }
    if (req.method === "GET") return handleApi(req, res, url, body);
    return mutate(() => handleApi(req, res, url, body));
  })().catch((error) => { console.error("hosting relay request failed", error?.message || error); if (!res.headersSent) failure(res, 500, "internal", "Hosting failed."); else res.destroy(); });
});

server.listen(PORT, HOST, () => console.log(`woowtechbot hosting relay listening on ${HOST}:${PORT}`));
for (const signal of ["SIGTERM", "SIGINT"]) process.on(signal, () => server.close(() => process.exit(0)));
