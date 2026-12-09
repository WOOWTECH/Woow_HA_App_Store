// pi-seed's settings.json seed and migration (PARITY_CONTRACT 1.4): runs the
// real rootfs/usr/local/bin/pi-seed against a temporary store.
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync, statSync, chmodSync, mkdirSync, symlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const SEED = fileURLToPath(new URL("../rootfs/usr/local/bin/pi-seed", import.meta.url));
const NODE_DIR = dirname(process.execPath);

function store(settings, mode = 0o600) {
  const dir = mkdtempSync(join(tmpdir(), "pi-seed-"));
  if (settings !== undefined) {
    const file = join(dir, "settings.json");
    writeFileSync(file, typeof settings === "string" ? settings : JSON.stringify(settings));
    chmodSync(file, mode);
  }
  return dir;
}

function seed(dir, env = {}) {
  const r = spawnSync("sh", [SEED], {
    env: { PATH: `${NODE_DIR}:/usr/bin:/bin`, PI_AGENT_DATA_DIR: dir, ...env },
    encoding: "utf8",
  });
  return { status: r.status, stderr: r.stderr };
}

const read = (dir) => JSON.parse(readFileSync(join(dir, "settings.json"), "utf8"));
const mode = (dir) => statSync(join(dir, "settings.json")).mode & 0o777;

test("fresh store with a default model: seeds the model and tuiMode regular, mode 600", () => {
  const dir = store();
  assert.equal(seed(dir, { PI_DEFAULT_PROVIDER: "openai-codex", PI_DEFAULT_MODEL: "gpt-5.6-sol" }).status, 0);
  assert.deepEqual(read(dir), { defaultProvider: "openai-codex", defaultModel: "gpt-5.6-sol", tuiMode: "regular" });
  assert.equal(mode(dir), 0o600);
});

test("fresh store without a default model: seeds tuiMode regular only", () => {
  const dir = store();
  assert.equal(seed(dir).status, 0);
  assert.deepEqual(read(dir), { tuiMode: "regular" });
  assert.equal(mode(dir), 0o600);
});

test("pre-1.x store: adds tuiMode, replaces openai-codex gpt-5.5, keeps other keys and mode", () => {
  const dir = store({ defaultProvider: "openai-codex", defaultModel: "gpt-5.5", defaultThinkingLevel: "high", packages: ["x"] });
  const r = seed(dir);
  assert.equal(r.status, 0);
  assert.match(r.stderr, /migrated .*tuiMode=regular, defaultModel gpt-5\.5 -> gpt-5\.6-sol/);
  assert.deepEqual(read(dir), {
    defaultProvider: "openai-codex", defaultModel: "gpt-5.6-sol", defaultThinkingLevel: "high", packages: ["x"], tuiMode: "regular",
  });
  assert.equal(mode(dir), 0o600);
});

test("a second run changes nothing (same bytes, same inode, no message)", () => {
  const dir = store({ defaultProvider: "openai-codex", defaultModel: "gpt-5.5" });
  seed(dir);
  const file = join(dir, "settings.json");
  const before = { bytes: readFileSync(file, "utf8"), ino: statSync(file).ino, mtime: statSync(file).mtimeMs };
  const r = seed(dir);
  assert.equal(r.status, 0);
  assert.equal(r.stderr, "");
  assert.deepEqual({ bytes: readFileSync(file, "utf8"), ino: statSync(file).ino, mtime: statSync(file).mtimeMs }, before);
});

test("a tuiMode the user set survives", () => {
  const dir = store({ defaultProvider: "openai-codex", defaultModel: "gpt-5.6-sol", tuiMode: "fullscreen" });
  const before = readFileSync(join(dir, "settings.json"), "utf8");
  assert.equal(seed(dir).status, 0);
  assert.equal(readFileSync(join(dir, "settings.json"), "utf8"), before);
});

test("gpt-5.5 under another provider is left alone", () => {
  const dir = store({ defaultProvider: "openrouter", defaultModel: "gpt-5.5", tuiMode: "regular" });
  assert.equal(seed(dir).status, 0);
  assert.equal(read(dir).defaultModel, "gpt-5.5");
});

test("a default model never overrides an existing settings.json", () => {
  const dir = store({ defaultProvider: "openrouter", defaultModel: "m" });
  assert.equal(seed(dir, { PI_DEFAULT_PROVIDER: "openai-codex", PI_DEFAULT_MODEL: "gpt-5.6-sol" }).status, 0);
  assert.deepEqual(read(dir), { defaultProvider: "openrouter", defaultModel: "m", tuiMode: "regular" });
});

test("invalid JSON: warning, exit 0, file untouched", () => {
  const dir = store("{ not json");
  const r = seed(dir);
  assert.equal(r.status, 0);
  assert.match(r.stderr, /warning: .*left unchanged/);
  assert.equal(readFileSync(join(dir, "settings.json"), "utf8"), "{ not json");
});

test("a JSON value that is not an object is left alone", () => {
  const dir = store("[1,2]");
  const r = seed(dir);
  assert.equal(r.status, 0);
  assert.match(r.stderr, /not a JSON object/);
  assert.equal(readFileSync(join(dir, "settings.json"), "utf8"), "[1,2]");
});

test("a symlinked settings.json is not followed or replaced", () => {
  const dir = store();
  const target = join(dir, "real.json");
  writeFileSync(target, "{}");
  symlinkSync(target, join(dir, "settings.json"));
  const r = seed(dir);
  assert.equal(r.status, 0);
  assert.match(r.stderr, /not a regular file/);
  assert.equal(readFileSync(target, "utf8"), "{}");
});

test("no node on PATH: warning, exit 0", () => {
  const dir = store({ defaultModel: "x" });
  const empty = mkdtempSync(join(tmpdir(), "pi-seed-path-"));
  mkdirSync(join(empty, "bin"));
  for (const tool of ["mkdir", "cp", "ln", "chmod", "printf"]) {
    const found = spawnSync("sh", ["-c", `command -v ${tool}`], { encoding: "utf8" }).stdout.trim();
    if (found.startsWith("/")) symlinkSync(found, join(empty, "bin", tool));
  }
  const r = spawnSync("/bin/sh", [SEED], { env: { PATH: join(empty, "bin"), PI_AGENT_DATA_DIR: dir }, encoding: "utf8" });
  assert.equal(r.status, 0);
  assert.match(r.stderr, /node not found/);
  assert.deepEqual(read(dir), { defaultModel: "x" });
});
