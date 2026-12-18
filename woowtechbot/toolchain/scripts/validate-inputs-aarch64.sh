#!/bin/sh
# Same checks as validate-inputs.sh for the aarch64 bundle (toolchain/vendor-aarch64, see scripts/fetch-vendor.py).
set -eu
script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "${1:-/tmp/build/vendor}"
for file in micromamba libreoffice.tar.gz sans.ttf serif.ttf package.json package-lock.json requirements-hashed.txt tessdata/chi_tra.traineddata tessdata/chi_tra_vert.traineddata tessdata/chi_sim.traineddata tessdata/eng.traineddata tessdata/osd.traineddata; do
  test -s "$file" || { echo "Missing vendor/$file" >&2; exit 1; }
done
# Reject unlisted inputs, duplicate entries, and unsafe paths. SHA256SUMS is not self-hashing.
node "$script_dir/validate-manifest.cjs" .
printf '%s  %s\n' 3bb56786e21b9b24024f599fe9185b4a59dc3f9f59937a42311ee583adbbb23c micromamba d871da75fe387f9dab5acb7569d46d1098835c25b53695c89152f5194ad34411 libreoffice.tar.gz 864727d210d54f2537bbe23b3a839436c3992af72de9322af5270897246bd44f sans.ttf 0077e18f57c6908f4a000969880940bdb0dad057c0e8d98b49dc364c3d1b09c6 serif.ttf | sha256sum -c -
node - <<'NODE'
const lock = require(process.cwd() + '/package-lock.json');
const pkg = require(process.cwd() + '/package.json');
if (![2,3].includes(lock.lockfileVersion) || !lock.packages) throw Error('npm lockfile v2/v3 required');
const same = (a, b) => JSON.stringify(Object.entries(a || {}).sort()) === JSON.stringify(Object.entries(b || {}).sort());
for (const section of ['dependencies', 'devDependencies', 'optionalDependencies']) {
  if (!same(pkg[section], lock.packages[''][section])) throw Error(`npm root ${section} differs from lock`);
}
for (const [name, pkg] of Object.entries(lock.packages)) {
  if (name && (!pkg.resolved || !/^https:\/\//.test(pkg.resolved) || !/^sha(256|384|512)-/.test(pkg.integrity || ''))) throw Error(`npm dependency missing HTTPS source or integrity: ${name}`);
}
NODE
