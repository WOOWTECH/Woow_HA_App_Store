// Output-limit gateway between OpenMausBot and LiteLLM (OpenAI-compatible API).
// Why: OpenMausBot's OpenAI-compatible driver sends no max_tokens, and LiteLLM then asks Anthropic for its default of
// 4096 output tokens, so any reply or tool call longer than that is cut off. OpenMausBot reports that as
// "provider tool calls were truncated or malformed" or "provider did not finish the response (length)".
// Invariants: a request that already names an output limit is forwarded byte for byte; the gateway never logs headers or
// bodies (they carry the API key and the conversation), only path, model, the limit it added, status and duration.
import http from "node:http";
import https from "node:https";
import dns from "node:dns";
import os from "node:os";
import net from "node:net";

const UPSTREAM = new URL(process.env.UPSTREAM_BASE || "http://invalid.invalid");
if (!["http:", "https:"].includes(UPSTREAM.protocol) || UPSTREAM.username || UPSTREAM.password || UPSTREAM.search || UPSTREAM.hash) throw new Error("invalid upstream URL");
const DEFAULT_MAX_TOKENS = Number(process.env.DEFAULT_MAX_TOKENS || 32000);
const PORT = Number(process.env.PORT || 8092);
if (!Number.isSafeInteger(DEFAULT_MAX_TOKENS) || DEFAULT_MAX_TOKENS < 1 || DEFAULT_MAX_TOKENS > 1000000) throw new Error("invalid output limit");
if (!Number.isInteger(PORT) || PORT < 1 || PORT > 65535) throw new Error("invalid port");
const MAX_BODY = 48 * 1024 * 1024;
const LOOP_HEADER = "x-llm-gw-hop";
function localAddress(address) {
  const ip = address.toLowerCase().replace(/^::ffff:/, "");
  return ip === "::1" || ip === "::" || ip === "0.0.0.0" || ip.startsWith("127.") || Object.values(os.networkInterfaces()).flat().some(i => i && i.address.toLowerCase().replace(/^::ffff:/, "") === ip);
}
function lookup(host, options, callback) {
  dns.lookup(host, { ...options, all: true }, (err, entries) => {
    if (err) return callback(err);
    if (Number(UPSTREAM.port || (UPSTREAM.protocol === "https:" ? 443 : 80)) === PORT && entries.some(e => localAddress(e.address))) return callback(Object.assign(new Error("upstream loop"), { code: "ELOOP" }));
    if (!entries.length) return callback(Object.assign(new Error("no upstream address"), { code: "ENOTFOUND" }));
    if (options.all) return callback(null, entries);
    callback(null, entries[0].address, entries[0].family);
  });
}
if (net.isIP(UPSTREAM.hostname.replace(/^\[|\]$/g, "")) && Number(UPSTREAM.port || (UPSTREAM.protocol === "https:" ? 443 : 80)) === PORT && localAddress(UPSTREAM.hostname.replace(/^\[|\]$/g, ""))) throw new Error("upstream loop");
const HOP_BY_HOP = new Set(["connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer",
  "transfer-encoding", "upgrade", "host", "content-length"]);
const REDIRECTS = new Set([301, 302, 303, 307, 308]);
const agent = UPSTREAM.protocol === "https:" ? new https.Agent({ keepAlive: true }) : new http.Agent({ keepAlive: true });

function log(line) {
  process.stdout.write(`${new Date().toISOString()} ${line}\n`);
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on("data", (c) => {
      size += c.length;
      if (size > MAX_BODY) {
        reject(new Error("request body too large"));
        req.destroy();
      } else chunks.push(c);
    });
    req.on("end", () => resolve(Buffer.concat(chunks)));
    req.on("error", reject);
  });
}

/** Returns the body to send and what was added. Only a JSON chat or responses request without any output limit changes. */
function withOutputLimit(path, contentType, body) {
  const chat = /\/chat\/completions\/?$/.test(path);
  const responses = /\/responses\/?$/.test(path);
  if ((!chat && !responses) || !body.length || !(contentType || "").includes("application/json")) {
    return { body, added: null, model: null, stream: null };
  }
  let json;
  try {
    json = JSON.parse(body.toString("utf8"));
  } catch {
    return { body, added: null, model: null, stream: null };
  }
  if (!json || typeof json !== "object" || Array.isArray(json)) return { body, added: null, model: null, stream: null };
  const model = typeof json.model === "string" ? json.model : null;
  const stream = json.stream === true;
  if (chat && json.max_tokens == null && json.max_completion_tokens == null) {
    json.max_tokens = DEFAULT_MAX_TOKENS;
    return { body: Buffer.from(JSON.stringify(json)), added: `max_tokens=${DEFAULT_MAX_TOKENS}`, model, stream };
  }
  if (responses && json.max_output_tokens == null) {
    json.max_output_tokens = DEFAULT_MAX_TOKENS;
    return { body: Buffer.from(JSON.stringify(json)), added: `max_output_tokens=${DEFAULT_MAX_TOKENS}`, model, stream };
  }
  return { body, added: null, model, stream };
}

let draining = false;

const handler = async (req, res) => {
  if (req.url === "/healthz") {
    res.writeHead(draining ? 503 : 200, { "content-type": "text/plain" }).end(draining ? "draining" : "ok");
    return;
  }
  if (req.headers[LOOP_HEADER] !== undefined) { res.writeHead(508).end("upstream loop"); return; }
  const started = Date.now();
  const path = (req.url || "/").split("?")[0];
  let body;
  try {
    body = ["GET", "HEAD"].includes(req.method || "GET") ? Buffer.alloc(0) : await readBody(req);
  } catch (e) {
    if (!res.headersSent) res.writeHead(413, { "content-type": "text/plain" });
    res.end("request body too large");
    return;
  }
  const out = withOutputLimit(path, req.headers["content-type"], body);
  const headers = {};
  for (const [name, value] of Object.entries(req.headers)) {
    if (!HOP_BY_HOP.has(name.toLowerCase())) headers[name] = value;
  }
  if (out.body.length || !["GET", "HEAD"].includes(req.method || "GET")) headers["content-length"] = String(out.body.length);
  headers[LOOP_HEADER] = "1";
  const target = new URL(UPSTREAM);
  const requestUrl = new URL(req.url || "/", "http://gateway.invalid");
  target.pathname = UPSTREAM.pathname.replace(/\/$/, "") + requestUrl.pathname;
  target.search = requestUrl.search;
  const lib = target.protocol === "https:" ? https : http;
  const upstream = lib.request(target, { method: req.method, headers, agent, lookup }, (up) => {
    const resHeaders = {};
    for (const [name, value] of Object.entries(up.headers)) {
      if (!HOP_BY_HOP.has(name.toLowerCase()) || name.toLowerCase() === "content-length") resHeaders[name] = value;
    }
    res.writeHead(up.statusCode || 502, resHeaders);
    up.pipe(res);
    up.on("end", () => {
      const what = out.model ? ` model=${out.model}${out.stream ? " stream" : ""}` : "";
      // OpenMausBot does not follow a redirect on a request that carries the API key, so the request fails there.
      const redirect = REDIRECTS.has(up.statusCode) ? "; redirect passed on, not followed: use the final address as the upstream" : "";
      log(`${req.method} ${path}${what} ${out.added ? `added ${out.added}` : "unchanged"} -> ${up.statusCode} in ${((Date.now() - started) / 1000).toFixed(1)}s${redirect}`);
    });
    up.on("error", () => res.destroy());
  });
  upstream.on("error", (e) => {
    log(`${req.method} ${path} upstream error ${e.code || e.message}`);
    if (!res.headersSent) res.writeHead(502, { "content-type": "text/plain" });
    res.end("upstream error");
  });
  // The person pressed stop or the bot's turn ended early: stop the generation upstream too, so it is not paid for.
  res.on("close", () => {
    if (!res.writableEnded) {
      log(`${req.method} ${path} client went away after ${((Date.now() - started) / 1000).toFixed(1)}s; upstream cancelled`);
      upstream.destroy();
    }
  });
  upstream.end(out.body);
};

const server = http.createServer(handler);
server.requestTimeout = 0;
server.headersTimeout = 60_000;
server.keepAliveTimeout = 65_000;
// A rollout sends SIGTERM: stop taking new connections and let replies that are still streaming finish (the pod's
// terminationGracePeriodSeconds is 600), so updating the gateway never cuts a bot off mid-reply.
process.on("SIGTERM", () => {
  if (draining) return;
  draining = true;
  log("SIGTERM: draining in-flight requests");
  server.close(() => {
    log("drained; exiting");
    process.exit(0);
  });
  server.closeIdleConnections?.();
  setTimeout(() => process.exit(0), 570_000).unref();
});

server.listen(PORT, "127.0.0.1", () => log(`llm-gw listening on 127.0.0.1:${PORT}; default max_tokens ${DEFAULT_MAX_TOKENS}`));
