#!/usr/bin/env node
import assert from "node:assert/strict";
import { createHash, randomBytes } from "node:crypto";
import { readdir, readFile, stat, writeFile } from "node:fs/promises";
import { request } from "node:http";
import { join } from "node:path";
import process from "node:process";

const mode = process.argv[2];

async function environmentFor(fragment) {
  for (const entry of await readdir("/proc")) {
    if (!/^\d+$/.test(entry)) continue;
    const root = `/proc/${entry}`;
    const command = await readFile(join(root, "cmdline")).catch(() => null);
    if (!command || !command.toString().includes(fragment)) continue;
    const raw = await readFile(join(root, "environ"));
    return Object.fromEntries(raw.toString().split("\0").filter(Boolean).map((value) => {
      const at = value.indexOf("=");
      return [value.slice(0, at), value.slice(at + 1)];
    }));
  }
  throw new Error(`process not found: ${fragment}`);
}

async function tokenOnDisk(root, token) {
  for (const name of await readdir(root)) {
    if (name === "options.json") continue;
    const path = join(root, name);
    const info = await stat(path, { throwIfNoEntry: false });
    if (info?.isDirectory()) {
      if (await tokenOnDisk(path, token)) return true;
    } else if (info?.isFile() && info.size <= 5_000_000) {
      if ((await readFile(path)).includes(Buffer.from(token))) return true;
    }
  }
  return false;
}

async function relayContext() {
  const relay = await environmentFor("hosting-relay.mjs");
  const launcher = await environmentFor("launcher.cjs");
  const token = relay.WOOWTECHBOT_HOSTING_TOKEN;
  assert.match(token || "", /^[0-9a-f]{64}$/);
  assert.equal(launcher.OMB_CLOUD_HOSTING_TOKEN, token);
  assert.equal(launcher.OMB_CLOUD_HOSTING_URL, "http://127.0.0.1:8788/api/cloud/services/hosting/v1");
  assert.equal(launcher.WOOWTECHBOT_HOSTING_INTERNAL_URL, "http://127.0.0.1:8788");
  return { token, api: launcher.OMB_CLOUD_HOSTING_URL };
}

async function call(api, token, method, path, body) {
  const response = await fetch(`${api}${path}`, {
    method,
    headers: {
      authorization: `Bearer ${token}`,
      ...(body && !Buffer.isBuffer(body) ? { "content-type": "application/json" } : {}),
    },
    ...(body ? { body: Buffer.isBuffer(body) ? body : JSON.stringify(body) } : {}),
  });
  const answer = await response.json().catch(() => ({}));
  assert.ok(response.ok, `${method} ${path}: ${response.status} ${JSON.stringify(answer)}`);
  return answer;
}

async function edgeRequest(base, path, headers, method = "GET") {
  const target = new URL(path, base);
  return new Promise((resolve, reject) => {
    const call = request({ method, hostname: target.hostname, port: target.port, path: `${target.pathname}${target.search}`, headers }, (response) => {
      const chunks = [];
      response.on("data", (chunk) => chunks.push(chunk));
      response.on("end", () => resolve({ status: response.statusCode, headers: response.headers, body: Buffer.concat(chunks) }));
    });
    call.on("error", reject);
    call.setTimeout(10000, () => call.destroy(new Error("candidate edge request timeout")));
    call.end();
  });
}

if (mode === "publish") {
  const output = process.argv[3];
  const { api, token } = await relayContext();
  const key = `app-integration-${randomBytes(6).toString("hex")}`;
  const files = [
    ["index.html", Buffer.from("<!doctype html><meta charset=utf-8><title>rc.9</title><h1>Published Apps rc.9</h1>")],
    ["report.docx", Buffer.from("candidate-docx")],
    ["report.xlsx", Buffer.from("candidate-xlsx")],
    ["report.pptx", Buffer.from("candidate-pptx")],
  ].map(([path, bytes]) => ({ path, bytes, size: bytes.length, sha1: createHash("sha1").update(bytes).digest("hex") }));
  const started = await call(api, token, "PUT", `/apps/${key}`, {
    title: "rc.9 Published Apps integration",
    files: files.map(({ path, size, sha1 }) => ({ path, size, sha1 })),
  });
  assert.equal(started.app.visibility, "private");
  assert.equal(started.required.length, files.length);
  for (const file of files) await call(api, token, "PUT", `/apps/${key}/files/${file.sha1}`, file.bytes);
  const shown = await call(api, token, "PATCH", `/apps/${key}`, { visibility: "public" });
  assert.equal(shown.app.visibility, "public");
  assert.equal(await tokenOnDisk("/data", token), false, "ephemeral hosting token leaked to /data");
  const route = new URL(shown.app.url).pathname;
  const result = {
    key,
    route,
    publicOrigin: new URL(shown.app.url).origin,
    tokenSha256: createHash("sha256").update(token).digest("hex"),
    files: files.map(({ path }) => path),
  };
  if (output) await writeFile(output, `${JSON.stringify(result)}\n`, { mode: 0o600 });
  console.log(JSON.stringify({ ok: true, mode, ...result, tokenPersisted: false }));
} else if (mode === "restart") {
  const previous = process.argv[3];
  const key = process.argv[4];
  assert.match(previous || "", /^[0-9a-f]{64}$/);
  assert.ok(key, "app key is required");
  const { api, token } = await relayContext();
  const current = createHash("sha256").update(token).digest("hex");
  assert.notEqual(current, previous, "hosting token was reused after restart");
  const answer = await call(api, token, "GET", `/apps/${key}`);
  assert.equal(answer.app.visibility, "public");
  assert.equal(await tokenOnDisk("/data", token), false, "rotated hosting token leaked to /data");
  console.log(JSON.stringify({ ok: true, mode, metadataPersisted: true, tokenRotated: true }));
} else if (mode === "edge") {
  const base = process.argv[3], route = process.argv[4], kind = process.argv[5];
  const isolated = process.argv[6] === "isolated";
  assert.ok(base && route && ["public", "ingress", "published"].includes(kind));
  const headers = kind === "ingress" ? {
    host: "ha.example.test",
    origin: "https://ha.example.test",
    "x-ingress-path": "/api/hassio_ingress/candidate-token",
  } : { host: kind === "published" ? "apps.example.test" : "bot.example.test" };
  let response = await edgeRequest(base, route, headers);
  if (isolated && kind !== "published") {
    assert.equal(response.status, 302);
    assert.equal(response.headers.location, `https://apps.example.test${route}`);
    assert.equal(response.headers["cache-control"], "no-store");
    assert.equal(response.headers["set-cookie"], undefined);
    response = await edgeRequest(base, route, headers, "POST");
    assert.equal(response.status, 405);
    for (const authPath of ["/api/auth/session", "/api/pair"]) {
      response = await edgeRequest(base, authPath, headers);
      assert([401, 403, 405].includes(response.status));
      assert.equal(response.headers["cache-control"], "no-store");
    }
    for (const origin of ["https://apps.example.test", "null"]) {
      response = await edgeRequest(base, "/api/config", { ...headers, origin });
      assert.equal(response.status, 403);
      response = await edgeRequest(base, "/api/config", { ...headers, origin, connection: "Upgrade", upgrade: "websocket" });
      assert.equal(response.status, 403);
    }
    response = await edgeRequest(base, route, { ...headers, connection: "Upgrade", upgrade: "websocket" });
    assert.equal(response.status, 404);
    console.log(JSON.stringify({ ok: true, mode, edge: kind, publicationMode: "isolated",
      redirect: true, readOnlyMethods: true, authNoStore: true, publishedOriginDenied: true, upgradeDenied: true }));
    process.exit(0);
  }
  assert.equal(response.status, 200);
  assert.match(response.headers["content-type"] || "", /^text\/html\b/);
  assert.equal(response.headers["cache-control"], "no-store, no-transform");
  assert.match(response.headers["content-security-policy"] || "", /\bsandbox allow-scripts\b/);
  if (isolated) assert.match(response.headers["content-security-policy"] || "", /\ballow-same-origin\b/);
  else assert.doesNotMatch(response.headers["content-security-policy"] || "", /\ballow-same-origin\b/);
  assert.match(response.body.toString(), /Published Apps rc\.9/);
  response = await edgeRequest(base, route, headers, "HEAD");
  assert.equal(response.status, 200);
  assert.equal(response.body.length, 0);
  response = await edgeRequest(base, route, headers, "POST");
  assert.equal(response.status, 405);
  assert.equal(response.headers.allow, "GET, HEAD");
  for (const [file, type] of [
    ["report.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"],
    ["report.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"],
    ["report.pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"],
  ]) {
    response = await edgeRequest(base, `${route}${file}`, headers);
    assert.equal(response.status, 200);
    assert.equal(response.headers["content-type"], type);
  }
  response = await edgeRequest(base, "/api/cloud/services/hosting/v1/apps", headers);
  assert.notEqual(response.status, 200, "private relay API was exposed through an edge");
  console.log(JSON.stringify({ ok: true, mode, edge: kind, publicationMode: isolated ? "isolated" : "legacy",
    html: true, cspSandbox: true, readOnlyMethods: true, officeMime: true, relayApiPrivate: true }));
} else {
  throw new Error("mode must be publish, restart or edge");
}
