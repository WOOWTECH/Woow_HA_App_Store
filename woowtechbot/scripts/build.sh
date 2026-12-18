#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$root"
# OMB_ARCH picks the Home Assistant architecture to build: amd64 (the default) or aarch64.
# amd64 builds the full image from the audited bundle (toolchain/vendor, assembled by fetch-vendor.py when absent).
# aarch64 builds the full image (document/data tool layer from toolchain/aarch64 and the bundle that
# toolchain/scripts/fetch-vendor.py assembles); OMB_VARIANT=lite builds the aarch64 image without
# that tool layer. See docs/aarch64.md. Build aarch64 on an arm64 host; QEMU emulation works but is slow.
arch="${OMB_ARCH:-amd64}"
variant="${OMB_VARIANT:-full}"
case "$arch" in
  amd64) platform=linux/amd64; suffix=""; oss_suffix=""; test "$variant" = full || { printf 'OMB_VARIANT=%s needs OMB_ARCH=aarch64\n' "$variant" >&2; exit 2; } ;;
  aarch64)
    platform=linux/arm64; oss_suffix="-aarch64"
    case "$variant" in
      full) suffix="-aarch64" ;;
      lite) suffix="-aarch64-lite" ;;
      *) printf 'unsupported OMB_VARIANT: %s (use full or lite)\n' "$variant" >&2; exit 2 ;;
    esac ;;
  *) printf 'unsupported OMB_ARCH: %s (use amd64 or aarch64)\n' "$arch" >&2; exit 2 ;;
esac
source_dir="${OMB_BUILD_SOURCE:-$root/.build/upstream}"
core_labels=()
core_metadata=$(python3 -B "$root/scripts/check-core.py" ha --labels)
while IFS= read -r label; do core_labels+=(--label "$label"); done <<< "$core_metadata"
version=$(python3 scripts/check-release-inputs.py --arch "$arch")
engines=$(python3 -c 'import json; print(json.load(open("source.lock.json"))["engines"])')
node_base=$(python3 -c 'import json; print(json.load(open("source.lock.json"))["node_base"])')
image="${OMB_BUILD_IMAGE:-woowtechbot-candidate:$version$suffix}"
oss_image="woowtechbot-oss:$version$oss_suffix"
test -f "$source_dir/Dockerfile"
test ! -e "$source_dir/enterprise"
docker buildx version >/dev/null
if test "$arch" = amd64; then
  # The audited amd64 tool bundle: a hand-supplied toolchain/vendor is used as it is; without one it is assembled from
  # pinned public sources. Either way its manifest must be exactly toolchain/locks/SHA256SUMS.
  if test ! -f toolchain/vendor/SHA256SUMS; then python3 toolchain/scripts/fetch-vendor.py --arch amd64; fi
  cmp toolchain/locks/SHA256SUMS toolchain/vendor/SHA256SUMS || {
    printf 'toolchain/vendor does not match toolchain/locks/SHA256SUMS: remove it and run toolchain/scripts/fetch-vendor.py --arch amd64\n' >&2; exit 1; }
  docker run --rm --network none --mount "type=bind,src=$root/toolchain,dst=/checks,readonly" \
    "$node_base" bash /checks/scripts/validate-inputs.sh /checks/vendor
elif test "$variant" = full; then
  # The aarch64 bundle is assembled from pinned public sources and checked against its manifest.
  python3 toolchain/scripts/fetch-vendor.py --arch aarch64
  cmp toolchain/aarch64/locks/SHA256SUMS toolchain/vendor-aarch64/SHA256SUMS
  docker run --rm --network none --mount "type=bind,src=$root/toolchain,dst=/checks,readonly" \
    "$node_base" bash /checks/scripts/validate-inputs-aarch64.sh /checks/vendor-aarch64
fi
docker build --platform "$platform" --target oss-server --build-arg "ENGINES=$engines" \
  --tag "$oss_image" "$source_dir"
if test "$arch" = amd64; then
  # OMB_TOOLS_IMAGE reuses an already verified tools base (for example one built
  # for an earlier release); the final stage still overlays this release's /app.
  tools_image="${OMB_TOOLS_IMAGE:-}"
  if test -z "$tools_image"; then
    tools_image="woowtechbot-tools:$version"
    docker build --platform linux/amd64 --build-arg "OSS_BASE_IMAGE=$oss_image" \
      --tag "$tools_image" toolchain
  fi
  docker image inspect "$tools_image" >/dev/null
  docker build --platform linux/amd64 --build-arg "TOOLS_IMAGE=$tools_image" \
    --build-arg "APP_IMAGE=$oss_image" \
    "${core_labels[@]}" --build-arg "BUILD_VERSION=$version" \
    --tag "$image" .
elif test "$variant" = full; then
  tools_image="${OMB_TOOLS_IMAGE:-}"
  if test -z "$tools_image"; then
    tools_image="woowtechbot-tools:$version$oss_suffix"
    docker build --platform "$platform" --file toolchain/Dockerfile.aarch64 \
      --build-arg "OSS_BASE_IMAGE=$oss_image" --tag "$tools_image" toolchain
  fi
  docker image inspect "$tools_image" >/dev/null
  docker build --platform "$platform" --file Dockerfile.aarch64 \
    --build-arg "TOOLS_IMAGE=$tools_image" \
    --build-arg "APP_IMAGE=$oss_image" \
    "${core_labels[@]}" --build-arg "BUILD_VERSION=$version" \
    --tag "$image" .
else
  # Lite: the arm64 oss-server image is the base, so there is no tools image to build.
  docker build --platform "$platform" --file Dockerfile.aarch64-lite \
    --build-arg "APP_IMAGE=$oss_image" \
    "${core_labels[@]}" --build-arg "BUILD_VERSION=$version" \
    --tag "$image" .
fi
inspect_file=$(mktemp)
trap 'rm -f "$inspect_file"' EXIT
docker image inspect "$image" > "$inspect_file"
python3 scripts/check-release-inputs.py --arch "$arch" --image-inspect "$inspect_file"
docker run --rm --network none --entrypoint node "$image" -e \
  'const fs=require("fs"); if(fs.existsSync("/app/dist-server/enterprise")) process.exit(1); console.log("OSS edition files verified");'
printf 'Built candidate: %s\n' "$image"
