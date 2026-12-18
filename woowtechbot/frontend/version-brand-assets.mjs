// Run after the HA ingress transform. Artwork stays byte-identical to PaaS;
// references use its content hash so browsers/CDNs request the new artwork.
import { createHash } from "node:crypto";
import { readFile, writeFile } from "node:fs/promises";
import { resolve } from "node:path";

const root = resolve(process.argv[2] ?? "");
if (!process.argv[2]) throw new Error("usage: node version-brand-assets.mjs PREPARED_SOURCE");
const assets = resolve(import.meta.dirname, "../branding/assets");
const hash = (bytes) => createHash("sha256").update(bytes).digest("hex").slice(0, 12);
const versions = Object.fromEntries(await Promise.all(
  ["app-icon.svg", "apple-touch-icon.png", "app-icon-192.png", "app-icon-512.png"]
    .map(async (name) => [name, hash(await readFile(resolve(assets, name)))]),
));
const writes = new Map();
async function replace(file, edits) {
  let text = await readFile(resolve(root, file), "utf8");
  for (const [name, version] of edits) {
    const pattern = new RegExp(`(["'])(\\.?/${name.replaceAll(".", "\\.")})(?:\\?v=[a-f0-9]{12})?\\1`, "g");
    if ([...text.matchAll(pattern)].length !== 1) throw new Error(`Expected one icon reference: ${file}: ${name}`);
    text = text.replace(pattern, (_, quote, path) => `${quote}${path}?v=${version}${quote}`);
  }
  writes.set(file, text);
  return text;
}
const manifest = await replace("public/manifest.webmanifest", [
  ["app-icon-192.png", versions["app-icon-192.png"]], ["app-icon-512.png", versions["app-icon-512.png"]],
]);
await replace("index.html", [
  ["app-icon.svg", versions["app-icon.svg"]], ["apple-touch-icon.png", versions["apple-touch-icon.png"]],
  ["manifest.webmanifest", hash(manifest)],
]);
for (const file of ["src/components/AboutDialog.tsx", "src/components/settings/SettingsNav.tsx"]) {
  await replace(file, [["app-icon.svg", versions["app-icon.svg"]]]);
}
// Preflight every reference before writing any of them.
for (const [file, text] of writes) await writeFile(resolve(root, file), text);
console.log("Versioned HA icon references from the PaaS artwork hashes");
