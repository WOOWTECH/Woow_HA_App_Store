// The woowtechbot branding as this add-on applies it: patches/0006-brand-code.patch and patches/0007-about-attribution.patch
// on the pinned source, then branding/rebrand.sh (language catalogs, the product name in the code and tests that ship,
// shared/settings-places.ts, icons). Run: node --test branding/test-branding.mjs with OMB_TEST_SOURCE set to the unmodified
// pinned source (scripts/check.sh does this). The tests that rewrite code need the source's installed packages (the
// TypeScript compiler and esbuild): set OMB_TEST_NODE_MODULES to the node_modules of a tree where `pnpm install` was run; without it
// those tests are skipped and the rest runs with --skip-code.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { cp, mkdtemp, readdir, readFile, rm, symlink } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, relative, resolve, sep } from "node:path";
import test from "node:test";

import { fixArticle, keepKey, keepReason, phoneAppSentenceMissed, rebrandValue, UPSTREAM_APP_KEYS } from "./rebrand/rules.mjs";

const root = resolve(process.env.OMB_TEST_ROOT ?? resolve(import.meta.dirname, ".."));
const source = resolve(process.env.OMB_TEST_SOURCE ?? "../build-context");
const packages = process.env.OMB_TEST_NODE_MODULES ? resolve(process.env.OMB_TEST_NODE_MODULES) : "";

// Byte for byte the files of the PaaS series and the Podman base. Change them there first, then copy them here with
// their new digests: `node branding/digests.mjs` prints this block.
const PAAS_FILES = {
  "branding/rebrand.sh": "c4659f447414827005f8e1d166976ab09ae65e93e46fa472e5ed127b94f60ebf",
  "branding/rebrand/rebrand.mjs": "19a71c5a6625a61e833910b2ff80c8365b1d0cf88a6b9ce99cdf2de0d720fef4",
  "branding/rebrand/rules.mjs": "37c3147fa5b64bc4d8ab89de8487cc7e92a814dc3dda0dc4360741449b49c05f",
  "branding/rebrand/literals.mjs": "2b77e4c12e8ca01724916de5cd10a09ecb1911b7c235347e9286b96744051de3",
  "branding/scan-brand.mjs": "a8e7c151c0f0b8602de52c7d9b7ec9680f27ea5502183507ec79863892d86dd8",
  "branding/assets/src/render-icons.sh": "dba6021d80126bdf33ee8fb19bb8ed810f0cbe0beeed9eb893cf6b7e7b296a58",
};
// The bubble helmet icons (owner 2026-11-29), which all three editions ship: byte for byte the files of
// Woow_podman_woowtechbot brand-blue-icons-20261201 image/rootfs/opt/woowtechbot-podman/brand/, drawn by its image/brand/make-icons.mjs.
// Since rc.27 the helmet stands alone on a transparent background (owner: "favicon圖例都要去用去背的"); the iPhone
// icon keeps its white square, because iOS fills transparent pixels with black. The SVG sources are the same
// drawings: the transparent icon (the same file as app-icon.svg) and the full-bleed white square.
const HELMET_ICON_FILES = {
  "icon.png": "64cca20e214e34f1405be66995501506ae2864fb279fb285d66be4b8b099d31b",
  "logo.png": "792ddd2eac191d518686cee4af78ae5fba2da98ad89d159f39d03be6430b4610",
  "branding/assets/app-icon.svg": "4a991ddc765b7965f9a8ce2b5fd4ccaaf72af25e431a9fa1a20e0437d66d0d60",
  "branding/assets/app-icon-192.png": "d9fbee8920207bb7785c687f420206e6d16f07d71cf8f0c583c336a2f51eb7a3",
  "branding/assets/app-icon-512.png": "b72b2084d7653dff9b74d643fcbe6653cee2d986f7fe2c93abb01ee507da8e0e",
  "branding/assets/apple-touch-icon.png": "20bc2578d17d24a762ac8e02999a4d53da4f3da8dc291a1a2605232927ca0a3b",
  "branding/assets/woowtechbot-icon.svg": "4a991ddc765b7965f9a8ce2b5fd4ccaaf72af25e431a9fa1a20e0437d66d0d60",
  "branding/assets/src/tile-square.svg": "968ea0f71d020cc3c97928349018f3d2f268d3981d3d96813a84745428f85e2a",
};
const ICONS = ["app-icon.svg", "app-icon-192.png", "app-icon-512.png", "apple-touch-icon.png"];

const sha256 = (data) => createHash("sha256").update(data).digest("hex");

async function treeDigest(dir) {
  const digests = {};
  async function walk(path) {
    for (const entry of await readdir(path, { withFileTypes: true })) {
      const child = join(path, entry.name);
      if (entry.name === "node_modules" || entry.name === ".git") continue;
      if (entry.isDirectory()) await walk(child);
      else digests[relative(dir, child)] = sha256(await readFile(child));
    }
  }
  await walk(dir);
  return digests;
}

/** The pinned source with patches 0006, 0007 and 0020 applied, in a throwaway folder. */
async function patchedSource() {
  const temp = await mkdtemp(join(tmpdir(), "woowtechbot-branding-"));
  // Screenshots under docs/ are large and neither step reads them.
  await cp(source, temp, { recursive: true, filter: (path) => {
    const parts = relative(source, path).split(sep);
    return parts[0] !== "docs" && !parts.includes("node_modules") && !parts.includes(".git");
  } });
  const env = { ...process.env, GIT_CEILING_DIRECTORIES: tmpdir() };
  for (const patch of ["0006-brand-code.patch", "0007-about-attribution.patch", "0020-zh-tw-translations.patch"]) {
    for (const args of [["apply", "--check"], ["apply"]]) {
      const applied = spawnSync("git", [...args, resolve(root, "patches", patch)], { cwd: temp, env, encoding: "utf8" });
      assert.equal(applied.status, 0, `${patch}: ${applied.stderr}`);
    }
  }
  if (packages) await symlink(packages, join(temp, "node_modules"));
  return temp;
}

const rebrand = (temp, ...extra) => spawnSync("sh", [resolve(root, "branding/rebrand.sh"), temp, ...extra], { encoding: "utf8" });
const read = (temp, file) => readFile(resolve(temp, file), "utf8");
const json = async (temp, file) => JSON.parse(await read(temp, file));

test("the branding files are PaaS's, byte for byte", async () => {
  for (const [file, digest] of Object.entries(PAAS_FILES)) assert.equal(sha256(await readFile(resolve(root, file))), digest, file);
});

test("the icons are the shared bubble helmet ones, byte for byte", async () => {
  for (const [file, digest] of Object.entries(HELMET_ICON_FILES)) assert.equal(sha256(await readFile(resolve(root, file))), digest, file);
});

test("a catalog string takes the product name, keeps the phone app's, and says a before a name", () => {
  assert.equal(rebrandValue("native.connect.notMausBot", "That address answers, but it isn't a MausBot server."), "That address answers, but it isn't a woowtechbot server.");
  assert.equal(rebrandValue("native.connect.notMausBot", "這個位址有回應，但它不是 MausBot 伺服器。", "zh-tw"), "這個位址有回應，但它不是 woowtechbot 伺服器。");
  assert.equal(rebrandValue("x.update", "an OpenMausBot update", "en"), "a woowtechbot update");
  assert.equal(rebrandValue("x.cloud", "Open it with MausBot Cloud", "en"), "Open it with MausBot Cloud");
  assert.equal(rebrandValue("x.relay", "Through MausBot Relay", "en"), "Through MausBot Relay");
  assert.equal(rebrandValue("phone.pair.installLine", "On your phone, install {app} from the {appStore}.", "en"), "On your phone, install MausBot from the {appStore}.");
  assert.ok(UPSTREAM_APP_KEYS.has("phone.pair.installLine") && keepKey("extensionLogin.title") && keepKey("settings.licence.lapsed"));
  assert.equal(rebrandValue("extensionLogin.title", "Connect MausBot?"), "Connect MausBot?");
  assert.equal(fixArticle("an OpenMausBot update"), "a OpenMausBot update");
  assert.equal(fixArticle("an account"), "an account");
});

test("the phone card of Add a device names the MausBot phone app, never this product", () => {
  // AddDevicePanel fills {app} with productName(); only a key in UPSTREAM_APP_KEYS gets MausBot written in instead.
  for (const key of ["devicesPage.add.phoneLine", "devicesPage.addFlow.phoneLede"]) assert.ok(UPSTREAM_APP_KEYS.has(key), key);
  assert.equal(rebrandValue("devicesPage.add.phoneLine", "Scan a code with the {app} phone app"), "Scan a code with the MausBot phone app");
  assert.equal(rebrandValue("devicesPage.add.phoneLine", "用 {app} 手機 App 掃描 QR 碼", "zh-tw"), "用 MausBot 手機 App 掃描 QR 碼");
  assert.equal(rebrandValue("devicesPage.addFlow.phoneLede", "Your phone gets the {app} app, made by the upstream open-source project, and talks to the bots here."),
    "Your phone gets the MausBot app, made by the upstream open-source project, and talks to the bots here.");
  assert.equal(rebrandValue("devicesPage.addFlow.phoneLede", "你的手機安裝 {app} App（由上游開源專案提供）後，即可與這裡的機器人對話。", "zh-tw"),
    "你的手機安裝 MausBot App（由上游開源專案提供）後，即可與這裡的機器人對話。");
  // scan-brand.mjs counts a phone-app sentence left out of UPSTREAM_APP_KEYS as to fix, so a new one stops the build.
  assert.equal(phoneAppSentenceMissed("devicesPage.add.phoneLine", "Scan a code with the {app} phone app"), false);
  assert.equal(phoneAppSentenceMissed("x.new", "Scan a code with the {app} phone app"), true);
  assert.equal(phoneAppSentenceMissed("x.new", "Your phone gets the {app} app, made by the upstream open-source project."), true);
  assert.equal(phoneAppSentenceMissed("x.new", "Updates come from the {app} app on the computer these bots run on"), false);
  assert.equal(phoneAppSentenceMissed("x.new", "Scan a code with the MausBot phone app"), false);
});

test("a name in code is kept where it is upstream's, another service's or technical, and rewritten where a person reads it", () => {
  const verdict = (line, token, extra = {}) => keepReason({ file: "server/example.ts", line, column: line.indexOf(token), token, ...extra });
  assert.equal(verdict('const m = "OpenMausBot restarted while this routine was running";', "OpenMausBot"), null);
  assert.equal(verdict('const m = "Welcome to OpenMausBot\\n";', "OpenMausBot"), null);
  assert.equal(verdict('const m = "\\nOpenMausBot note: your last turn failed";', "OpenMausBot"), null);
  assert.equal(verdict("expect(run()).toThrow(/MausBot can't be deleted/);", "MausBot", { regex: true }), null);
  assert.equal(verdict("expect(run()).toThrow(/^Hi! I'm MausBot/u);", "MausBot", { regex: true }), null);
  assert.equal(verdict('headers: { "user-agent": "OpenMausBot" },', "OpenMausBot")?.cls, "identity-sent-out");
  assert.equal(verdict('client_name: "OpenMausBot",', "OpenMausBot")?.cls, "identity-sent-out");
  assert.equal(verdict('"Sign in to MausBot Cloud again in Settings."', "MausBot")?.cls, "upstream-service");
  assert.equal(verdict('"Open the MausBot app on your phone."', "MausBot")?.cls, "phone-app");
  assert.equal(verdict('"Turn on Anywhere, through MausBot."', "MausBot")?.cls, "upstream-service");
  assert.equal(verdict('const url = "https://github.com/milind-soni/OpenMausBot/releases";', "OpenMausBot")?.cls, "technical");
  assert.equal(verdict('const dir = "/opt/OpenMausBot/resources";', "OpenMausBot")?.cls, "technical");
  assert.equal(verdict("const id = OpenMausBotFoo;", "OpenMausBot")?.cls, "technical");
});

test("0006, 0007, 0020 and rebrand.sh rename the product, keep the credit and the phone app's name and swap the icons, once", async () => {
  const temp = await patchedSource();
  try {
    const skip = packages ? [] : ["--skip-code"];
    const first = rebrand(temp, ...skip);
    assert.equal(first.status, 0, first.stderr + first.stdout);
    assert.match(first.stdout, /icons copied: app-icon\.svg, app-icon-192\.png, app-icon-512\.png, apple-touch-icon\.png/);

    for (const icon of ICONS) assert.deepEqual(await readFile(resolve(temp, "public", icon)), await readFile(resolve(root, "branding/assets", icon)), icon);
    assert.match(await read(temp, "src/lib/brand.ts"), /export const PRODUCT_NAME = "woowtechbot";/);
    assert.match(await read(temp, "packages/phone-protocol/src/default-bot.ts"), /export const DEFAULT_BOT_NAME = "woowtechbot";/);
    const manifest = await json(temp, "public/manifest.webmanifest");
    assert.equal(manifest.name, "woowtechbot");
    assert.equal(manifest.short_name, "woowtechbot");
    const en = await json(temp, "src/locales/en.json");
    const zhTw = await json(temp, "src/locales/zh-tw.json");
    assert.equal(en["native.connect.notMausBot"], "That address answers, but it isn't a woowtechbot server.");
    assert.equal(zhTw["native.connect.notMausBot"], "這個位址有回應，但它不是 woowtechbot 伺服器。");
    // The phone app people download is still called MausBot.
    assert.equal(en["phone.pair.installLine"], "On your phone, install MausBot from the {appStore}, or download it for {android}.");
    assert.equal(zhTw["phone.pair.installLine"], "在手機上從 {appStore} 安裝 MausBot，或下載 {android} 版。");
    assert.equal(zhTw["pair.team.open"], "用 MausBot Cloud 開啟 {team}");
    for (const key of ["devicesPage.add.phoneLine", "devicesPage.addFlow.phoneLede"]) {
      for (const [language, catalog] of [["en", en], ["zh-tw", zhTw]]) {
        assert.match(catalog[key], /MausBot/, `${language} ${key}`);
        assert.doesNotMatch(catalog[key], /\{app\}|woowtechbot/, `${language} ${key}`);
      }
    }
    // The owner's Traditional Chinese (0020) reads as approved, and every translation still matches its English hash.
    assert.equal(zhTw["chat.startFresh.hint"], "為這個對話開啟新的工作階段。所有訊息都會保留顯示，機器人的指示、技能和記憶都不會改變。");
    const locales = spawnSync(process.execPath, ["scripts/generate-locale.mjs", "--check"], { cwd: temp, encoding: "utf8" });
    assert.equal(locales.status, 0, locales.stdout + locales.stderr);
    assert.match(locales.stdout, /locale catalogs valid/);
    // The credit to the open-source project stays.
    assert.equal(en["about.builtOn"], "{product} is built on the {project} open-source project (Apache License 2.0).");
    assert.match(await read(temp, "src/lib/app-links.ts"), /export const APP_NAME = "OpenMausBot";/);

    const before = await treeDigest(temp);
    const second = rebrand(temp, ...skip);
    assert.equal(second.status, 0, second.stderr + second.stdout);
    assert.deepEqual(await treeDigest(temp), before, "a second rebrand must change nothing");
  } finally {
    await rm(temp, { recursive: true, force: true });
  }
});

test("the rebrand rewrites the name in code and tests, keeps what is upstream's, and leaves nothing unexplained", { skip: !packages && "needs OMB_TEST_NODE_MODULES" }, async () => {
  const temp = await patchedSource();
  try {
    const run = rebrand(temp);
    assert.equal(run.status, 0, run.stderr + run.stdout);
    assert.match(run.stdout, /readable names rewritten in \d+ shipped files/);
    // Rewritten where a person reads it, in the code and in the test beside it.
    assert.match(await read(temp, "server/routines.ts"), /ROUTINE_RESTARTED = "woowtechbot restarted while this routine was running"/);
    assert.match(await read(temp, "server/cli-setup.ts"), /Welcome to woowtechbot\\n/);
    assert.match(await read(temp, "server/default-bot.test.ts"), /toThrow\(\/woowtechbot can't be deleted or archived\/\)/);
    // The note openers the harness defends are the new name too.
    assert.match(await read(temp, "server/peer-provenance.ts"), /HEADER_WORDS = new Set\(\["openmausbot", "woowtechbot", "omb"\]\)/);
    // Kept: names another service sees, upstream's account and the phone app.
    assert.match(await read(temp, "server/mcp-client-metadata.ts"), /client_name: "OpenMausBot"/);
    assert.match(await read(temp, "server/pages/client.ts"), /Publishing a page needs a MausBot account\. Sign in to MausBot in the app's Settings/);
    assert.match(await read(temp, "server/cli-pairing.ts"), /Scan with the MausBot app\. It connects through MausBot Relay/);
    // Generated from the rebranded catalog: the Settings places say what the catalog says.
    assert.match(await read(temp, "shared/settings-places.ts"), /Anywhere, through MausBot/);

    const scan = spawnSync(process.execPath, [resolve(root, "branding/scan-brand.mjs"), temp, "--expect-clean"], { encoding: "utf8" });
    assert.equal(scan.status, 0, scan.stdout + scan.stderr);
    assert.match(scan.stdout, /to fix: 0/);

    const before = await treeDigest(temp);
    const second = rebrand(temp);
    assert.equal(second.status, 0, second.stderr + second.stdout);
    assert.deepEqual(await treeDigest(temp), before, "a second rebrand must change nothing");
  } finally {
    await rm(temp, { recursive: true, force: true });
  }
});

test("without installed packages the code step stops instead of passing", { skip: Boolean(packages) && "OMB_TEST_NODE_MODULES is set" }, async () => {
  const temp = await patchedSource();
  try {
    const run = rebrand(temp);
    assert.notEqual(run.status, 0);
    assert.match(run.stderr, /no TypeScript compiler API/);
  } finally {
    await rm(temp, { recursive: true, force: true });
  }
});
