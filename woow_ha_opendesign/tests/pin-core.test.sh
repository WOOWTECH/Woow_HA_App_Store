#!/usr/bin/env bash
# .github/scripts/pin-core.sh rewrites every core pin on a copy of the repository and refuses bad input.
set -Eeuo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/.github/scripts" "$work/.github/workflows" "$work/tests"
cp "$root/Dockerfile" "$root/build.yaml" "$root/README.md" "$root/README_zh-TW.md" "$root/DOCS.md" "$root/CHANGELOG.md" "$work/"
cp "$root/.github/scripts/pin-core.sh" "$work/.github/scripts/"
cp "$root/.github/workflows/build.yml" "$work/.github/workflows/"
cp "$root/tests/validate.py" "$root/tests/core-base.test.mjs" "$work/tests/"
digest=sha256:$(printf '%064d' 7)
# A fake docker: `pull` succeeds unless STUB_PULL=fail, `run` prints STUB_WORLD; calls are logged.
mkdir -p "$work/bin"
cat >"$work/bin/docker" <<'STUB'
#!/usr/bin/env bash
echo "$*" >>"$STUB_LOG"
case $1 in
  pull) [[ ${STUB_PULL:-ok} == ok ]] ;;
  run) printf '%s\n' "$STUB_WORLD" ;;
  *) exit 2 ;;
esac
STUB
chmod +x "$work/bin/docker"
export PATH="$work/bin:$PATH" STUB_LOG="$work/docker.log"

# A core whose /etc/apk/world pins an exact version (`=`) is refused before anything is rewritten.
cp "$work/Dockerfile" "$work/Dockerfile.before"
if STUB_WORLD=$'tmux~3.5\nicu-libs=76.1-r0' bash "$work/.github/scripts/pin-core.sh" 20991231.2359 "$digest" >/dev/null 2>"$work/err"; then
  echo "accepted a core whose world has an exact pin"; exit 1
fi
grep -qF "icu-libs=76.1-r0" "$work/err" || { echo "exact world pin not reported"; exit 1; }
cmp -s "$work/Dockerfile" "$work/Dockerfile.before" || { echo "rewrote files for a refused core"; exit 1; }

# Only `~` ranges: the world check passes on the exact image being pinned.
: >"$STUB_LOG"
STUB_WORLD=$'abseil-cpp~20250127\ntmux~3.5' bash "$work/.github/scripts/pin-core.sh" 20991231.2359 "$digest" >"$work/out"
grep -qxF "run --rm --entrypoint cat ghcr.io/woowtech/open-design-core:20991231.2359@$digest /etc/apk/world" "$STUB_LOG" \
  || { echo "world not read from the new core"; cat "$STUB_LOG"; exit 1; }
grep -qF "/etc/apk/world: no exact" "$work/out" || { echo "world check result not reported"; exit 1; }
for file in Dockerfile build.yaml .github/workflows/build.yml tests/validate.py tests/core-base.test.mjs; do
  grep -qF "ghcr.io/woowtech/open-design-core:20991231.2359" "$work/$file" || { echo "not re-pinned: $file"; exit 1; }
done
grep -qF "ARG BUILD_FROM=ghcr.io/woowtech/open-design-core:20991231.2359@$digest" "$work/Dockerfile"
grep -qF "amd64: ghcr.io/woowtech/open-design-core:20991231.2359" "$work/build.yaml"
if grep -qF "20991231.2359@" "$work/build.yaml"; then  # Supervisor local builds take the tag only
  echo "build.yaml got a digest"; exit 1
fi
# The docs name the current core by tag only: the full reference is re-pinned, never given a
# digest, and history (bare tags, CHANGELOG) is left alone.
for doc in README.md README_zh-TW.md DOCS.md; do
  grep -qF "ghcr.io/woowtech/open-design-core:20991231.2359\`" "$work/$doc" || { echo "doc not re-pinned: $doc"; exit 1; }
  if grep -qF "20991231.2359@" "$work/$doc"; then echo "doc got a digest: $doc"; exit 1; fi
  for history in 20261101.2319 20261125.0309; do
    grep -qF "\`$history\`" "$work/$doc" || { echo "history changed in $doc: $history"; exit 1; }
  done
done
cmp -s "$root/CHANGELOG.md" "$work/CHANGELOG.md" || { echo "CHANGELOG changed"; exit 1; }
# A core that cannot be pulled is still re-pinned, with a warning that world was not checked.
STUB_PULL=fail bash "$work/.github/scripts/pin-core.sh" 20991231.2358 "$digest" >/dev/null 2>"$work/err"
grep -qF "ARG BUILD_FROM=ghcr.io/woowtech/open-design-core:20991231.2358@$digest" "$work/Dockerfile" || { echo "unpullable core not re-pinned"; exit 1; }
grep -qF "/etc/apk/world NOT checked" "$work/err" || { echo "no warning for unchecked world"; exit 1; }

for bad in "latest $digest" "20991231.2359 sha256:abc" "20991231.2359-pending $digest"; do
  # shellcheck disable=SC2086
  if bash "$work/.github/scripts/pin-core.sh" $bad >/dev/null 2>&1; then echo "accepted: $bad"; exit 1; fi
done
echo "pin-core: ok"
