#!/usr/bin/env node
import { copyFile, mkdir, readFile, writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const SOURCE_VERSION = "0.1.219";
const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(process.argv[2] ?? "");
if (!process.argv[2]) throw new Error(`usage: node transform.mjs /path/to/OpenMausBot-${SOURCE_VERSION}`);
const pkg = JSON.parse(await readFile(resolve(root, "package.json"), "utf8"));
if (pkg.name !== "openmausbot" || pkg.version !== SOURCE_VERSION) throw new Error(`expected openmausbot ${SOURCE_VERSION}, got ${pkg.name} ${pkg.version}`);

async function replace(file, edits) {
  const path = resolve(root, file);
  let text = await readFile(path, "utf8");
  for (const [before, after, expected = 1] of edits) {
    const count = text.split(before).length - 1;
    if (count !== expected) throw new Error(`${file}: expected ${expected} occurrence(s) of ${JSON.stringify(before)}, found ${count}`);
    text = text.split(before).join(after);
  }
  await writeFile(path, text);
}

await mkdir(resolve(root, "src/lib"), { recursive: true });
await copyFile(resolve(here, "runtime/ingress-runtime.ts"), resolve(root, "src/lib/ingress-runtime.ts"));

await replace("vite.config.ts", [
  ["export default defineConfig({\n", "export default defineConfig({\n  base: \"./\",\n"],
]);
await replace("index.html", [
  ['    <link rel="icon"', '    <script>\n      const ingress = location.pathname.match(/^\\/api\\/hassio_ingress\\/[A-Za-z0-9_-]+(?=\\/|$)/)?.[0];\n      const base = document.createElement("base");\n      base.href = ingress ? `${ingress}/` : "/";\n      document.head.append(base);\n    </script>\n    <link rel="icon"'],
  ['href="/app-icon.svg"', 'href="./app-icon.svg"'],
  ['href="/apple-touch-icon.png"', 'href="./apple-touch-icon.png"'],
  ['href="/manifest.webmanifest"', 'href="./manifest.webmanifest"'],
  ['src="/src/main.tsx"', 'src="./src/main.tsx"'],
]);
await replace("rail.html", [['src="/src/rail.tsx"', 'src="./src/rail.tsx"']]);
await replace("point.html", [['src="/src/point.tsx"', 'src="./src/point.tsx"']]);
await replace("public/manifest.webmanifest", [
  ['"start_url": "/"', '"start_url": "."'],
  ['"scope": "/"', '"scope": "."'],
  ['"src": "/', '"src": "./', 2],
]);
await replace("src/main.tsx", [
  ['import { StrictMode } from "react";\n', 'import "./lib/ingress-runtime";\nimport { routePath } from "./lib/ingress-runtime";\nimport { StrictMode } from "react";\n'],
  ['PAGES_WITHOUT_THE_APP.has(location.pathname)', 'PAGES_WITHOUT_THE_APP.has(routePath())'],
  ['if (location.pathname === "/home"', 'if (routePath() === "/home"'],
  ['if (location.pathname === "/pair")', 'if (routePath() === "/pair")'],
  ['if (location.pathname === "/desktop-viewer")', 'if (routePath() === "/desktop-viewer")'],
  ['if (location.pathname === "/local-app")', 'if (routePath() === "/local-app")'],
]);
// Opened anywhere but in the desktop app, these two pages send the person to the app itself.
for (const file of ["src/rail.tsx", "src/point.tsx"]) {
  await replace(file, [
    ['import { StrictMode } from "react";\n', 'import "./lib/ingress-runtime";\nimport { appRoute } from "./lib/ingress-runtime";\nimport { StrictMode } from "react";\n'],
    ['location.replace(`/${location.search}${location.hash}`)', 'location.replace(appRoute(`/${location.search}${location.hash}`))'],
  ]);
}
// React can assign image.src directly, bypassing setAttribute in the adapter.
// AboutDialog also imports productLinks (patch 0006: the edition's own releases and issues).
for (const [file, brandImport] of [
  ["src/components/settings/SettingsNav.tsx", 'import { productName } from "@/lib/brand";\n'],
  ["src/components/AboutDialog.tsx", 'import { productLinks, productName } from "@/lib/brand";\n'],
]) {
  await replace(file, [
    [brandImport, `${brandImport}import { appPath } from "@/lib/ingress-runtime";\n`],
    ['src="/app-icon.svg"', 'src={appPath("/app-icon.svg")}'],
  ]);
}
// Patch 0006's test reads both files for the icon the rebrand replaces; behind Ingress the page asks for it through appPath
// (version-brand-assets.mjs then adds the artwork's version to the address).
await replace("src/lib/brand.test.ts", [
  [`expect(source).toContain('src="/app-icon.svg"');`, `expect(source).toContain('src={appPath("/app-icon.svg');`],
]);
await replace("src/lib/brand.ts", [
  ['export interface Brand {', 'import { appUrl } from "./ingress-runtime";\n\nexport interface Brand {'],
  ['touch.href = favicon;', 'touch.href = String(appUrl(favicon));'],
]);
await replace("src/pair/PairPage.tsx", [
  ['import { productName } from "../lib/brand";\n', 'import { productName } from "../lib/brand";\nimport { appRoute } from "../lib/ingress-runtime";\n'],
  // 0.1.219 picks the destination in two steps (a browser changing customers lands on CUSTOMERS_LINK); the comparison
  // with "/" reads the plain route, so only the final destination is put below the Ingress path.
  ['const next = customers ? CUSTOMERS_LINK : asked;', 'const next = appRoute(customers ? CUSTOMERS_LINK : asked);'],
  ['location.replace(pairedDestination(location.search))', 'location.replace(appRoute(pairedDestination(location.search)))'],
  ['<a href="/" className="text-accent underline">', '<a href={appRoute("/")} className="text-accent underline">'],
]);
await replace("src/components/remote-desktop-panel.tsx", [
  ['import { usePageVisible } from "@/lib/page-visible";\n', 'import { usePageVisible } from "@/lib/page-visible";\nimport { appPath } from "@/lib/ingress-runtime";\n'],
  ['new URL(raw, window.location.origin).toString()', 'new URL(appPath(raw), window.location.origin).toString()'],
]);
await replace("src/components/WorkspaceBackupSettings.tsx", [
  ['import { intlLocale, t } from "@/lib/i18n";\n', 'import { intlLocale, t } from "@/lib/i18n";\nimport { appUrl } from "@/lib/ingress-runtime";\n'],
  ['link.href = downloadPath(job.id);', 'link.href = String(appUrl(downloadPath(job.id)));'],
]);
await replace("src/components/browser/StreamSurface.tsx", [
  ['import { t } from "@/lib/i18n";\n', 'import { t } from "@/lib/i18n";\nimport { appUrl } from "@/lib/ingress-runtime";\n'],
  ['anchor.href = download.url;\n  anchor.download = download.fileName;', 'anchor.href = String(appUrl(download.url));\n  anchor.download = download.fileName;'],
]);
await replace("src/lib/theme/runtime.ts", [
  ['import { applyThemeCss } from "./theme-css";\n', 'import { applyThemeCss } from "./theme-css";\nimport { ingressCss } from "../ingress-runtime";\n'],
  ['applyThemeCss(theme.css ?? "")', 'applyThemeCss(ingressCss(theme.css ?? ""))'],
]);
await replace("src/pair/BrowserSignInPage.tsx", [
  ['import { t } from "../lib/i18n";\n', 'import { t } from "../lib/i18n";\nimport { appRoute } from "../lib/ingress-runtime";\n'],
  ['location.replace("/")', 'location.replace(appRoute("/"))'],
]);

console.log(`OpenMausBot ${pkg.version} ingress frontend transformation applied to ${root}`);
