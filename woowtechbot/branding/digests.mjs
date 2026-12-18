#!/usr/bin/env node
// Prints the PAAS_FILES block of test-branding.mjs for this repository: the digests of the branding files that the
// PaaS series, the Podman base and this add-on must carry byte for byte. Run it after any change to one of them,
// then paste the output into test-branding.mjs and into the same test of the other repositories.
// usage: node branding/digests.mjs [<repository root>]
import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";

const root = resolve(process.argv[2] ?? join(import.meta.dirname, ".."));
const FILES = [
  "patches/0006-brand-code.patch", "patches/0007-about-attribution.patch", "patches/0020-zh-tw-translations.patch",
  "branding/rebrand.sh", "branding/rebrand/rebrand.mjs", "branding/rebrand/rules.mjs", "branding/rebrand/literals.mjs",
  "branding/scan-brand.mjs", "branding/assets/src/render-icons.sh",
];
for (const file of FILES) {
  if (!existsSync(join(root, file))) { console.error(`# ${file}: not in ${root}`); continue; }
  console.log(`  ${JSON.stringify(file)}: ${JSON.stringify(createHash("sha256").update(readFileSync(join(root, file))).digest("hex"))},`);
}
