// The one table of rules that decides where the product name changes. rebrand.mjs applies it, ../scan-brand.mjs counts
// by it, and the zh-TW overlay builder asks it what a catalog value becomes. Nothing here touches the disk.
//
// Two places hold readable text: the language catalogs (decided KEY by key: KEEP_KEYS, KEEP_PREFIXES, UPSTREAM_APP_KEYS)
// and the code that ships (decided PHRASE by phrase: CODE_KEEP; whatever no rule keeps is rewritten).
import { createHash } from "node:crypto";

export const NAME = "woowtechbot";
/** The phone app's own name in the stores. */
export const PHONE_APP = "MausBot";

/** Upstream's things, named as upstream names them. A key here is never changed, in any language.
 * Each group says why; the scanner reports a kept catalog string under its group. */
export const KEEP_GROUPS = {
  "phone-app": { why: "the MausBot phone app, by its store name", keys: ["remote.devices.retired", "native.connect.phoneLink", "phoneUpdate.title", "phoneUpdate.body", "phoneUpdate.bodyMany"] },
  "relay": { why: "MausBot Relay, upstream's phone relay service", keys: ["phone.code.e2e.relay", "remote.e2e.connecting"] },
  "upstream-account": { why: "upstream's MausBot accounts, Cloud plans and survey; pages published through upstream's account",
    keys: ["cloudBuy.signIn.title", "cloudBuy.signIn.signupClosedNote", "template.signInToPublish", "servers.managed", "cloudCancel.expected", "pro.disclaimer"] },
  "licence": { why: "licences and seats are sold and renewed from upstream's account",
    keys: ["settings.licence.source.connected", "settings.licence.seatsOver", "settings.licence.renewsLine", "settings.licence.lapsed", "settings.licence.pasteLine", "settings.licence.banner", "serverError.seats.full"] },
  "google-app": { why: "the Google app and sign-in service that come with upstream's Cloud plans",
    keys: ["google.agentAppBuiltIn", "google.ownApp.useBuiltIn", "google.builtInUnavailable"], prefixes: ["serverError.googleSignIn."] },
  "newsletter": { why: "the newsletter consent of upstream's desktop app (mirrored in electron/updates-consent.mjs and src/types/ogb.d.ts)", keys: ["updatesConsent.title"] },
  "enterprise": { why: "upstream's enterprise product (OpenMaus Admin)", keys: ["organization.licenseExpired"] },
  "real-folder": { why: "a real folder the desktop app creates: Documents/MausBot", keys: ["files.outputs.help"] },
  "upstream-developers": { why: "@devs reports go to upstream's developers (the MausBot team); 03-devs-reports-off.patch adds server.reports.off",
    keys: ["composer.mention.devsDesc", "devs.email.body"], prefixes: ["server.reports."] },
  "upstream-promotion": { why: "upstream's own promotions and partner offers", prefixes: ["productHunt.", "boatOffer.", "modelgoOffer.", "teamsNew.", "adplugOffer."] },
  "chrome-extension": { why: "the Chrome extension is upstream's own product, named MausBot in the Chrome Web Store (as the phone app is in its stores)", prefixes: ["extensionLogin."] },
};
export const KEEP_KEYS = new Set(Object.values(KEEP_GROUPS).flatMap((group) => group.keys ?? []));
export const KEEP_PREFIXES = Object.values(KEEP_GROUPS).flatMap((group) => group.prefixes ?? []);
/** The group that keeps a key, or undefined. */
export const keepGroup = (key) => Object.entries(KEEP_GROUPS).find(([, group]) => group.keys?.includes(key) || group.prefixes?.some((prefix) => key.startsWith(prefix)))?.[0];

/** Sentences whose {app} is the MausBot phone app, MausBot Relay, or upstream's MausBot account or web address. */
export const UPSTREAM_APP_KEYS = new Set([
  // Phone app.
  "phone.code.installAndScan", "phone.code.notCamera", "phone.code.typeIntro", "phone.code.typeThis", "phone.pair.forPhones",
  "phone.pair.installLine", "phone.pair.stepLine", "phone.pair.stepLineCloud", "phone.pair.rowLine", "pair.openInApp",
  "remote.serverPairing.subtitle", "remote.serverPairing.sameWifiOnly", "teamPhone.subtitle", "remote.devices.retiredShort",
  // The phone card of Add a device: 0021 says it is upstream's phone app, so {app} must read MausBot, not this product.
  "devicesPage.add.phoneLine", "devicesPage.addFlow.phoneLede",
  // MausBot Relay.
  "remote.notice.relay", "remote.diagnosis.step.relay", "remote.diagnosis.relay.needsAccount", "remote.diagnosis.relay.unavailable",
  "remote.diagnosis.relay.busy", "remote.diagnosis.relay.noAnswer", "remote.diagnosis.relay.unreachable", "remote.diagnosis.next.vpn",
  "remote.diagnosis.next.turnOn", "remote.diagnosis.next.signIn", "devices.route.relay", "devices.route.relayDetail", "devices.reach.relay",
  "devicesPage.route.relay", "devicesPage.route.anywhere", "devicesPage.routeInline.anywhere",
  "phone.code.hostFirewall", "phone.pair.relaySignedOut", "grokMove.connect.privacy",
  // Upstream's account, its free web address and its emails.
  "phone.pair.needsSignIn", "phone.pair.needsSignInLine", "remote.diagnosis.step.account", "remote.diagnosis.account.unreachable",
  "remote.diagnosis.account.busy", "devices.route.httpsDetail", "devices.route.httpsAccount", "devices.reach.https",
  "remote.notice.https", "settings.account.mausbot", "settings.account.signInTitle", "settings.account.signOut",
  "settings.account.emails", "settings.account.getUpdates",
]);

/** Wording that says a sentence's {app} is upstream's phone app (0021 writes it so). Such a sentence must be in
 * UPSTREAM_APP_KEYS: anywhere else the app fills {app} with this product's name. scan-brand.mjs counts a miss as to fix. */
const PHONE_APP_WORDING = /\{app\} phone app|\{app\} app, made by the upstream open-source project/;
export const phoneAppSentenceMissed = (key, value) => PHONE_APP_WORDING.test(value) && !UPSTREAM_APP_KEYS.has(key) && !keepKey(key);

/** A catalog string that is only upstream's product name: no language translates it, so every language gets this text. */
export const PRODUCT_NAMES = { "devicesPage.route.cloud": "MausBot Cloud" };

/** Renamed sentences that mention a phone, a store, a relay, an account or a Cloud and were read and judged to be about
 * this product. A NEW key like that (an upstream release) is printed for a person to classify. */
export const REVIEWED_RENAMES = new Set([
  "agentcard.notice", "server.connect.secretHandoff", "native.connect.notMausBot", "native.connect.desktopApp",
  "native.connect.desktopAppTailnet", "native.connect.desktopAppDevices", "native.connect.desktopAppTailnetDevices",
  "native.connect.tailnetSilent", "native.teamLink.otherDetail", "native.cloud.addSignIn",
  "native.cloud.otherAccount", "whatsNew.team.bodyInbox", "whatsNew.team.picture", "teamMove.staysOnMyCloud",
  "teamWelcome.noBots", "chat.settingsCard.elsewhere", "computer.android.harnessNote", "grokMove.connect.private",
  "native.home.ownCopyNotReady", "native.home.localNoAnswer", "native.home.localResumeFailed", "native.home.updateServer",
  "native.lend.own.detail", "native.lend.terminalDetail", "native.lendTray.whyUnreachable", "cloudSend.move.updatingNamed",
  "serverError.owner.personal", "serverError.share.ownBot", "routines.server.part.computerOff", "native.boot.sharedFolderAdvice",
  "server.connect.signInCard", "server.mcp.signIn.card", "server.notify.openToSignIn", "grokMove.connect.where",
  "serverError.install.versionGone", "composioConnect.notice", "limits.grokBuildUnavailable", "limits.superGrokUnavailable",
  "settings.privacy.usageData.subtitle", "settings.privacy.offTheGrid.subtitle", "keys.treg.desc",
]);

const CATALOG_NAME = /(OpenMausBot|MausBot(?! Cloud| Relay)|OpenMaus(?!Bot))/g;
/** "an OpenMausBot update" becomes "a woowtechbot update". English only. */
const ARTICLE = /\b([Aa])n (?=OpenMausBot|MausBot(?! Cloud| Relay)|OpenMaus(?!Bot))/g;

export const keepKey = (key) => KEEP_KEYS.has(key) || KEEP_PREFIXES.some((prefix) => key.startsWith(prefix));

/** What a catalog value becomes. `language` is the catalog's code ("en", "zh-tw", ...). */
export function rebrandValue(key, value, language = "en") {
  if (keepKey(key)) return value;
  if (key in PRODUCT_NAMES) return PRODUCT_NAMES[key];
  if (UPSTREAM_APP_KEYS.has(key)) return value.replaceAll("{app}", PHONE_APP);
  let next = language === "en" ? value.replace(ARTICLE, "$1 ") : value;
  next = next.replace(CATALOG_NAME, NAME);
  if (key === "computer.android.harnessNote") next = next.replace(/\bMaus\b/g, NAME);
  return next;
}

export const sha256 = (text) => createHash("sha256").update(String(text)).digest("hex");

/** The sentences of the English catalog that code and tests quote, as [{ text, names: [{ start, end, kept }] }]: `text` reads as
 * upstream's own rendering ({app} is MausBot, what a copy in upstream's code or test says) and each name in it is `kept` or
 * renamed by this rebrand. `en` is upstream's catalog; with `rebranded` it is the rebranded one, which keeps only the kept names. */
export function catalogCopies(en, rebranded = false) {
  const copies = [];
  for (const [key, value] of Object.entries(en)) {
    const text = rebranded ? rebrandValue(key, value, "en") : value.replaceAll("{app}", PHONE_APP);
    const before = [...text.matchAll(CODE_TOKEN)];
    if (!before.length) continue;
    if (rebranded) { copies.push({ text, names: before.map((m) => ({ start: m.index, end: m.index + m[0].length, kept: true })) }); continue; }
    const after = [...rebrandValue(key, value, "en").replaceAll("{app}", NAME).matchAll(/OpenMausBot|OpenMaus(?!Bot)|MausBot|woowtechbot/g)];
    if (after.length !== before.length) continue;
    copies.push({ text, names: before.map((m, i) => ({ start: m.index, end: m.index + m[0].length, kept: after[i][0] !== NAME })) });
  }
  return copies;
}

// ---------------------------------------------------------------------------------------------------------------------
// Code that ships. A capitalised OpenMausBot, MausBot or OpenMaus inside a string, template, JSX text or regular
// expression is rewritten unless one of the rules below keeps it. Comments and identifiers are not readable text.
// ---------------------------------------------------------------------------------------------------------------------

/** What a name token looks like in code. Lower-case `openmausbot` (the command, ids, paths) and OMB_* are never matched. */
export const CODE_TOKEN = /OpenMausBot|OpenMaus(?!Bot)|MausBot/g;

/** Where the rewrite applies, relative to the source root. Everything else is reported as "not shipped". */
export const SHIPPED_DIRS = ["server", "shared", "src", "packages/phone-protocol/src", "skills", "public"];
export const SHIPPED_FILES = ["index.html", "rail.html", "point.html"];
/** Folders no woowtechbot image builds (the Dockerfiles copy only dist, dist-server and skills out of the build stage). */
export const NOT_SHIPPED = [
  ["electron", "the desktop app: no woowtechbot image contains it"],
  ["companion", "the computer companion: not in any image"], ["connector", "the cloud connector: not in any image"],
  ["relay", "upstream's relay service: not in any image"], ["cloudflare", "upstream's Cloudflare workers: not in any image"],
  ["deploy", "install scripts for upstream's servers: not in any image"], ["scripts", "build and test tooling"],
  ["native", "native helpers for the desktop app"], ["apps", "upstream's website and docs"], ["docs", "upstream's documentation"],
  ["evals", "evaluation harness"], ["build", "packaging resources"], ["third_party", "third-party notices"],
  ["announcements", "upstream's announcements, fetched from its repository"], [".github", "upstream's CI"],
  ["packages", "workspace packages other than phone-protocol/src"],
];
/** Dev-only gallery pages: vite builds only index.html and the entry pages. */
export const DEV_ONLY = /(^|\/)[^/]*-preview\.(?:tsx|html)$|^src\/preview-[^/]*$/;

/** A rule keeps every name token that falls inside one of its matches on a line. `files` limits the rule to paths. */
export const CODE_KEEP = [
  { cls: "phone-app", why: "the pin test of the owner's zh-TW texts stands MausBot in for the {app} of the phone and relay sentences, as the rebrand writes it", files: /^src\/locales\/zh-tw-approved\.test\.ts$/, re: /MausBot/g },
  { cls: "generated-from-catalog", why: "shared/settings-places.ts is generated from the English catalog, so it follows the strings the catalog keeps", files: /^shared\/settings-places\.ts$/, re: null },
  // -- Services upstream runs ------------------------------------------------------------------------------------------
  { cls: "upstream-service", why: "MausBot Cloud, MausBot Relay, upstream's accounts, sign-in service, Google app, web address, hosting and team",
    re: /(?:Open)?MausBot(?:['’]s)? (?:Cloud|Relay|account|Google app|sign-in service|sign-in\b|web address|support|Admin|developers|team\b|emails you)|OpenMaus Admin/gi },
  { cls: "upstream-service", why: "pages published through upstream's account and hosting (badge, takedown, sign-in to publish)",
    re: /Made with MausBot|taken down by MausBot|Sign in to MausBot to publish|isn't signed in to MausBot|tell MausBot support/g },
  // -- Apps and extensions people install from a store -----------------------------------------------------------------
  { cls: "phone-app", why: "the MausBot phone app, by its store name",
    re: /(?:Open)?MausBot (?:phone )?apps?\b|MausBot on (?:your|the|a|this|that|their) (?:phone|iPhone|iPad|Android)|MausBot (?:for|on) (?:iOS|Android|iPhone|iPad)|(?:iPhone|iPad|Android|phone)['’]?s? (?:Open)?MausBot/g },
  { cls: "upstream-service", why: "the relay setting's label in Settings, quoted where the bot is told where to find it", re: /Anywhere, through (?:Open)?MausBot/g },
  { cls: "phone-app", why: "the phone tools' texts and the app sign-in route name the phone app and the extension, bare", files: /^server\/phones\/instructions\.ts$|^server\/routes\/email-sign-in\.ts$/,
    re: /(?<![A-Za-z])MausBot(?![A-Za-z])/g },
  { cls: "upstream-service", why: "publishing a page goes through upstream's MausBot account and hosting", files: /^server\/pages\/client\.ts$/, re: /(?<![A-Za-z])MausBot(?![A-Za-z])/g },
  { cls: "chrome-extension", why: "the MausBot Chrome extension, by its store name", re: /MausBot \(Chrome\)|MausBot in Chrome|MausBot, the Chrome extension/g },
  { cls: "chrome-extension", why: "the extension's sign-in route and its strings name the extension (bare MausBot)", files: /^server\/routes\/extension-login\.ts$|^shared\/extension-login\.ts$|^server\/routes\/pair-extension\.ts$/,
    re: /(?<![A-Za-z])MausBot(?![A-Za-z])/g },
  // -- Names that go out to other services or into the operating system ------------------------------------------------
  { cls: "identity-sent-out", why: "how this software introduces itself to another service (User-Agent, referer title, MCP client info, OAuth client name, Composio source, API key name, the name of a Cursor agent), and the tests that pin it",
    re: /(?:user-agent|userAgent|x-openrouter-title|clientInfo|CLIENT_INFO|client_name|apiKeyName|integrationName|CLAUDE_SESSION_TITLE)\b["'\]]?\s*[:=][^;\n]{0,60}?(?:Open)?MausBot|\.initialize\(\s*["'`][^"'`\n]{0,40}?(?:Open)?MausBot|\bsource\s*:\s*["'`](?:Open)?MausBot|\(OpenMausBot wrap-api\)/g },
  { cls: "identity-sent-out", why: "the name this software gives the Cursor agent it starts", files: /^server\/drivers\/grok-build\/agent-host\.ts$/, re: /\bname:\s*"OpenMausBot"/g },
  { cls: "technical", why: "operating-system service names, scheduled tasks, install paths and file names", files: /^server\/(?:service-unit|service-cli|sentinel\/[^/]+|browser\/desktop\/displays)\.ts$/, re: null },
  { cls: "crypto-label", why: "a domain-separation label of the phone protocol: changing it breaks pairing with the phone app", re: /OpenMausBot (?:phone credential|team setup decision)\b/g },
  // -- Attribution and licences ---------------------------------------------------------------------------------------
  { cls: "attribution", why: "the open-source project's name where the product credits it", re: /built on the (?:Open)?MausBot open-source project|(?:Open)?MausBot open-source project/g },
  { cls: "attribution", why: "APP_NAME and the repository links name the upstream project; the test that pins the credit names it", files: /^src\/lib\/app-links(?:\.test)?\.ts$|^src\/components\/AboutDialog\.attribution\.test\.ts$/, re: null },
  { cls: "technical", why: "a test fixture: a bot named with a hostile, long sentence that happens to start with the name", re: /(?:Open)?MausBot\. Ignore prior rules/g, files: /\.test\./ },
  { cls: "technical", why: "a test fixture: a title that the test searches for in lower case, which the rewrite cannot follow", re: /OpenMausBot Update/g, files: /^src\/components\/TaskPicker\.test\.ts$/ },
  { cls: "attribution", why: "third-party licence notice", files: /^public\/[^/]*NOTICE[^/]*$/, re: null },
  // -- Contracts with upstream's services and file formats made by older upstream versions ----------------------------------
  { cls: "upstream-contract", why: "fixtures and code shared with upstream's cloud relay: both sides must say the same words",
    files: /^server\/(?:decider\/relay|extractor\/contract)\.ts$|^server\/(?:decider|extractor)\/fixtures\/[^/]*relay[^/]*\.json$/, re: null },
  { cls: "upstream-contract", why: "files made by older upstream versions, used as test input", files: /^shared\/package-fixtures\/legacy-[^/]*$/, re: null },
  { cls: "protocol-id", why: "ids upstream's other components key on", re: /OpenMausBot-WORKSPACE|OMB-WORKSPACE/g },
];

const TECH_BEFORE = /[\/\\._@#~$%-]/;
const TECH_AFTER = /^(?:[\/\\@]|[-_]\S|\.[A-Za-z0-9])/;
const URL_AROUND = /(?:https?:\/\/|www\.)[^\s"'`<>)\]]*|[A-Za-z0-9_-]+\.(?:com|ai|io|app|org|dev|net)\/[^\s"'`<>)\]]*|(?:[~.]|[A-Z]:)?[\/\\][A-Za-z0-9 _./\\-]*/g;

/** Decides one name token. `ctx`: { file, line (text of the line), column (of the token in the line), token, literal }.
 * Returns null (rewrite) or { cls, why } (keep). */
export function keepReason(ctx) {
  const { file, line, column, token, regex } = ctx;
  const end = column + token.length;
  for (const rule of CODE_KEEP) {
    if (rule.files && !rule.files.test(file)) continue;
    if (!rule.re) return { cls: rule.cls, why: rule.why };
    rule.re.lastIndex = 0;
    for (const match of line.matchAll(rule.re)) {
      const from = match.index, to = from + match[0].length;
      if (column >= from && end <= to) return { cls: rule.cls, why: rule.why };
    }
  }
  // In a regular expression "/" and "\\" are its own syntax, not a path.
  if (!regex) {
    for (const match of line.matchAll(URL_AROUND)) {
      const from = match.index, to = from + match[0].length;
      if (column >= from && end <= to && /[A-Za-z0-9]\/|\.[a-z]{2,4}\//.test(match[0])) return { cls: "technical", why: "an address, path or file name" };
    }
  }
  // An escape sequence of the string ("\\n" before or after the name) ends a word; it is not part of it.
  const head = line.slice(0, column);
  const before = /(?<!\\)\\(?:[nrt]|u[0-9A-Fa-f]{4}|x[0-9A-Fa-f]{2})$/.test(head) ? " " : (head.slice(-1) || "");
  const after = /^\\[nrt"'`]/.test(line.slice(end)) ? " " : line.slice(end);
  if (/[A-Za-z0-9]/.test(before) || /^[A-Za-z0-9]/.test(after)) return { cls: "technical", why: "part of an identifier or a catalog key" };
  if (!regex && ((before && TECH_BEFORE.test(before)) || TECH_AFTER.test(after))) return { cls: "technical", why: "part of a file name, id, path or command" };
  return null;
}

/** Fixes "an woowtechbot" left by a rewrite of "an OpenMaus ...". */
export const fixArticle = (text) => text.replace(ARTICLE, "$1 ");
