#!/bin/sh
# woowtechbot rebrand of an OpenMausBot source tree: language catalogs, their source hashes, the product name in the
# readable text of the code and tests that ship, shared/settings-places.ts and the app icons. Run it after the numbered
# patches (see series) and after `pnpm install`: the code step needs the installed TypeScript compiler and esbuild.
# Needs node 24. Idempotent.
# Usage: rebrand.sh <src-root> [--report <file>] [--skip-code]
set -eu
if [ "$#" -lt 1 ] || [ ! -f "$1/package.json" ]; then
  echo "usage: $0 <OpenMausBot source root> [--report <file>] [--skip-code]" >&2
  exit 2
fi
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$1" && pwd)
shift
exec node "$here/rebrand/rebrand.mjs" "$root" "$@"
