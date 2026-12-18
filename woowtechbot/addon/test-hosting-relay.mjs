#!/usr/bin/env node
import { createHash, randomBytes } from "node:crypto";
import { mkdtemp, readFile, readdir, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";

const token = randomBytes(32).toString("hex"), port = 19000 + Math.floor(Math.random() * 1000);
const data = await mkdtemp(join(tmpdir(), "wtb-hosting-test-"));
const startRelay = async () => {
  const child = spawn(process.execPath, [fileURLToPath(new URL("./hosting-relay.mjs", import.meta.url))], {
    env: { ...process.env, WOOWTECHBOT_HOSTING_PORT: String(port), WOOWTECHBOT_HOSTING_DATA: data,
      WOOWTECHBOT_HOSTING_PUBLIC_URL: "https://bot.example.test", WOOWTECHBOT_HOSTING_TOKEN: token },
    stdio: ["ignore", "pipe", "inherit"],
  });
  await new Promise((resolve, reject) => {
    let output = "";
    const timer = setTimeout(() => reject(new Error("relay did not start")), 5000);
    const failed = code => { clearTimeout(timer); reject(new Error(`relay exited ${code}`)); };
    child.once("exit", failed);
    child.stdout.on("data", (chunk) => {
      output += String(chunk);
      if (output.includes("listening")) { clearTimeout(timer); child.off("exit", failed); resolve(); }
    });
  });
  return child;
};
const stopRelay = async child => {
  if (!child || child.exitCode !== null || child.signalCode) return;
  const exited = new Promise(resolve => child.once("exit", resolve));
  child.kill("SIGTERM");
  await exited;
};
let child = await startRelay();
const base = `http://127.0.0.1:${port}`, api = `${base}/api/cloud/services/hosting/v1`;
const call = async (method, path, body, auth = true) => fetch(`${api}${path}`, { method,
  headers: { ...(auth ? { authorization: `Bearer ${token}` } : {}), ...(body && !Buffer.isBuffer(body) ? { "content-type": "application/json" } : {}) },
  ...(body ? { body: Buffer.isBuffer(body) ? body : JSON.stringify(body) } : {}) });
try {
  if ((await call("GET", "/apps", null, false)).status !== 401) throw new Error("unauthorized API was accepted");
  for (const key of ["__proto__", "constructor", "prototype"]) {
    if ((await call("PUT", `/apps/${key}`, { title: "Reserved", files: [] })).status !== 400) throw new Error(`reserved key accepted: ${key}`);
  }
  const files = [
    ["index.html", Buffer.from("<!doctype html><title>Published</title><h1>woowtechbot app</h1>")],
    ["report.docx", Buffer.from("docx")],
    ["report.xlsx", Buffer.from("xlsx")],
    ["report.pptx", Buffer.from("pptx")],
  ].map(([path, bytes]) => ({ path, bytes, sha1: createHash("sha1").update(bytes).digest("hex"), size: bytes.length }));
  const [{ bytes: html, sha1 }] = files;
  let response = await call("PUT", "/apps/app-test", { title: "Test app", files: files.map(({ path, sha1, size }) => ({ path, sha1, size })) });
  let answer = await response.json();
  if (response.status !== 200 || answer.app.visibility !== "private" || answer.required[0]?.sha1 !== sha1) throw new Error(`start failed ${response.status}`);
  for (const file of files) {
    response = await call("PUT", `/apps/app-test/files/${file.sha1}`, file.bytes);
    if (response.status !== 200) throw new Error(`upload failed ${file.path}: ${response.status}`);
  }
  response = await fetch(`${base}/published/${answer.app.url.split("/").at(-2)}/`);
  if (response.status !== 404 || response.headers.get("cache-control") !== "no-store") throw new Error("private app was public or its cache policy changed");
  response = await call("PATCH", "/apps/app-test", { visibility: "public" }); answer = await response.json();
  response = await fetch(answer.app.url.replace("https://bot.example.test", base));
  const csp = response.headers.get("content-security-policy") || "";
  if (response.status !== 200 || response.headers.get("cache-control") !== "no-store, no-transform" || !csp.includes("sandbox allow-scripts") || csp.includes("allow-same-origin") || !(await response.text()).includes("woowtechbot app")) throw new Error("published app unavailable, transformable, stale-cacheable or not isolated");
  const site = answer.app.url.replace("https://bot.example.test", base);
  response = await fetch(site, { method: "HEAD" });
  if (response.status !== 200 || (await response.arrayBuffer()).byteLength !== 0 || response.headers.get("content-length") !== String(html.length)) throw new Error("HEAD contract failed");
  if (response.headers.get("cache-control") !== "no-store, no-transform" || response.headers.get("content-security-policy") !== csp) throw new Error("HEAD lost the HTML cache policy or sandbox");
  response = await fetch(site, { method: "POST", body: "no" });
  if (response.status !== 405 || response.headers.get("allow") !== "GET, HEAD" || response.headers.get("cache-control") !== "no-store") throw new Error("published app accepted a mutation method or its error cache policy changed");
  for (const [name, expected] of [
    ["report.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"],
    ["report.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"],
    ["report.pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"],
  ]) {
    response = await fetch(`${site}${name}`);
    if (response.status !== 200 || response.headers.get("content-type") !== expected || response.headers.get("cache-control") !== "no-store") throw new Error(`wrong content type or cache policy for ${name}`);
  }
  response = await fetch(`${api}/apps/app-test`, { method: "PATCH", headers: { authorization: `Bearer ${token}`, "content-type": "application/json" }, body: "{" });
  if (response.status !== 400 || (await response.json()).error !== "invalid_json") throw new Error("malformed PATCH was not rejected cleanly");
  const state = JSON.parse(await readFile(join(data, "apps.json"), "utf8"));
  if (state["app-test"].files["index.html"] !== sha1) throw new Error("state was not persisted");

  const replacement = Buffer.from("<!doctype html><title>Updated</title><h1>updated app</h1>");
  const replacementSha = createHash("sha1").update(replacement).digest("hex");
  response = await call("PUT", "/apps/app-test", { title: "Updated app", files: [{ path: "index.html", sha1: replacementSha, size: replacement.length }] });
  answer = await response.json();
  if (response.status !== 200 || answer.required[0]?.sha1 !== replacementSha) throw new Error("update manifest failed");
  response = await call("PUT", `/apps/app-test/files/${replacementSha}`, replacement);
  if (response.status !== 200) throw new Error("replacement upload failed");
  const afterUpdate = await readdir(join(data, "blobs"));
  if (afterUpdate.includes(sha1) || afterUpdate.filter(name => /^[a-f0-9]{40}$/.test(name)).length !== 1) throw new Error("unreferenced blobs were not collected");

  await writeFile(join(data, "blobs", replacementSha), Buffer.from("corrupt"));
  response = await call("PUT", "/apps/app-test", { title: "Updated app", files: [{ path: "index.html", sha1: replacementSha, size: replacement.length }] });
  answer = await response.json();
  if (response.status !== 200 || answer.required[0]?.sha1 !== replacementSha) throw new Error("wrong-sized blob was reused");
  response = await call("PUT", `/apps/app-test/files/${replacementSha}`, replacement);
  if (response.status !== 200) throw new Error("corrupt blob repair failed");

  const parallel = Array.from({ length: 4 }, (_, index) => {
    const key = `parallel-${index}`, bytes = Buffer.from(`<!doctype html><h1>parallel ${index}</h1>`);
    return { key, bytes, sha1: createHash("sha1").update(bytes).digest("hex") };
  });
  const created = await Promise.all(parallel.map(({ key, bytes, sha1: digest }) => call("PUT", `/apps/${key}`, {
    title: key, files: [{ path: "index.html", sha1: digest, size: bytes.length }],
  }).then(async result => ({ status: result.status, answer: await result.json() }))));
  if (created.some(result => result.status !== 200 || result.answer.required.length !== 1)) throw new Error("concurrent manifests lost a mutation");
  const uploads = await Promise.all(parallel.map(({ key, bytes, sha1: digest }) => call("PUT", `/apps/${key}/files/${digest}`, bytes)));
  if (uploads.some(result => result.status !== 200)) throw new Error("concurrent uploads failed");
  const publishes = await Promise.all(parallel.map(({ key }) => call("PATCH", `/apps/${key}`, { visibility: "public" })));
  if (publishes.some(result => result.status !== 200)) throw new Error("concurrent publishes failed");

  await stopRelay(child);
  child = await startRelay();
  response = await call("GET", "/apps/app-test");
  answer = await response.json();
  if (response.status !== 200 || answer.app.visibility !== "private") throw new Error("app metadata did not survive restart");
  response = await call("PATCH", "/apps/app-test", { visibility: "public" }); answer = await response.json();
  response = await fetch(answer.app.url.replace("https://bot.example.test", base));
  if (response.status !== 200 || !(await response.text()).includes("updated app")) throw new Error("published app did not survive restart");
  response = await call("GET", "/apps"); answer = await response.json();
  if (response.status !== 200 || answer.apps.length !== 5 || parallel.some(({ key }) => !answer.apps.some(app => app.key === key && app.visibility === "public"))) throw new Error("concurrent state did not survive restart");
  const deletes = await Promise.all(["app-test", ...parallel.map(({ key }) => key)].map(key => call("DELETE", `/apps/${key}`)));
  if (deletes.some(result => result.status !== 200) || (await call("GET", "/apps/app-test")).status !== 404) throw new Error("delete failed");
  if ((await readdir(join(data, "blobs"))).some(name => /^[a-f0-9]{40}$/.test(name))) throw new Error("deleted app blobs were not collected");
  await stopRelay(child); child = undefined;
  const sentinelSha = "f".repeat(40), sentinel = Buffer.from("must survive invalid state");
  await writeFile(join(data, "blobs", sentinelSha), sentinel);
  await writeFile(join(data, "apps.json"), `${JSON.stringify({ bad: { key: "bad", site: "a".repeat(24), title: "Bad",
    visibility: "public", files: { "index.html": "../../etc/passwd" }, pending: {}, createdAt: "bad", updatedAt: "bad", publishedAt: "bad" } })}\n`);
  const broken = spawn(process.execPath, [fileURLToPath(new URL("./hosting-relay.mjs", import.meta.url))], {
    env: { ...process.env, WOOWTECHBOT_HOSTING_PORT: String(port), WOOWTECHBOT_HOSTING_DATA: data,
      WOOWTECHBOT_HOSTING_PUBLIC_URL: "https://bot.example.test", WOOWTECHBOT_HOSTING_TOKEN: token },
    stdio: ["ignore", "ignore", "pipe"],
  });
  let diagnostic = ""; broken.stderr.on("data", chunk => diagnostic += String(chunk));
  const exitCode = await new Promise(resolve => broken.once("exit", resolve));
  if (exitCode === 0 || !diagnostic.includes("invalid hosting state")) throw new Error("invalid persisted state did not fail closed");
  if (!(await readFile(join(data, "blobs", sentinelSha))).equals(sentinel)) throw new Error("invalid state triggered destructive garbage collection");
  console.log("hosting relay contract: PASS");
} finally {
  await stopRelay(child);
}
