#!/usr/bin/env bash
set -Eeuo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
image="${1:?usage: test-candidate-lifecycle.sh IMAGE [OUTPUT_DIR]}"
output_dir="${2:-}"
expected_image="${EXPECTED_IMAGE_ID:-sha256:8ec97c8c53e4a795612f23f35590c613b62da363827bb9e19900bcc43d5f2702}"
if [[ ! "$expected_image" =~ ^sha256:[0-9a-f]{64}$ ]]; then
  printf '%s\n' '{"ok":false,"stage":"image-inspect","error":"EXPECTED_IMAGE_ID must be a full sha256 image id"}'
  exit 1
fi

if [[ "$(id -u)" != 0 ]]; then
  if command -v sudo >/dev/null 2>&1 && sudo -n true >/dev/null 2>&1; then
    exec sudo -n -- env EXPECTED_IMAGE_ID="$expected_image" bash "$0" "$@"
  fi
  printf '%s\n' '{"ok":false,"stage":"preflight-root-restore","error":"root or passwordless sudo required for root-owned cold restore fixture"}'
  exit 1
fi

actual_image="$(docker image inspect --format '{{.Id}}' "$image" 2>/dev/null)" || {
  printf '%s\n' '{"ok":false,"stage":"image-inspect","error":"image unavailable"}'
  exit 1
}
if [[ "$actual_image" != "$expected_image" ]]; then
  printf '%s\n' '{"ok":false,"stage":"image-inspect","error":"image id mismatch"}'
  exit 1
fi

if [[ -z "$output_dir" ]]; then
  output_dir="$(mktemp -d "${TMPDIR:-/tmp}/woowtechbot-candidate-evidence.XXXXXX")"
else
  mkdir -p -- "$output_dir"
  output_dir="$(cd -- "$output_dir" && pwd -P)"
fi
chmod 700 "$output_dir"
work="$(mktemp -d "${TMPDIR:-/tmp}/woowtechbot-candidate-lifecycle.XXXXXX")"
chmod 700 "$work"
name="woowtechbot-lifecycle-${work##*.}"
initial_data="$work/data-initial"
restored_data="$work/data-restored"
fixture_dir="$work/fixture"
mkdir -m 700 "$initial_data" "$fixture_dir"
options="$work/options.json"
archive="$work/cold-backup.tar"

stage='initialize'
cleanup() {
  local original_status=$?
  local cleanup_status=0
  trap - EXIT
  if docker inspect "$name" >/dev/null 2>&1; then
    docker rm -f "$name" >/dev/null 2>&1 || cleanup_status=1
    if docker inspect "$name" >/dev/null 2>&1; then cleanup_status=1; fi
  fi
  rm -rf -- "$work" || cleanup_status=1
  if [[ -e "$work" ]]; then cleanup_status=1; fi
  if (( cleanup_status != 0 )); then original_status=1; fi
  printf '{"ok":%s,"stage":"cleanup","temporary_data_removed":%s,"container_removed":%s}\n' \
    "$([[ $cleanup_status -eq 0 ]] && printf true || printf false)" \
    "$([[ ! -e "$work" ]] && printf true || printf false)" \
    "$([[ $cleanup_status -eq 0 ]] && printf true || printf false)" \
    | tee "$output_dir/cleanup.json" >/dev/null
  if (( original_status != 0 )); then
    printf '{"ok":false,"stage":"%s","cleanup_ok":%s}\n' "$stage" "$([[ $cleanup_status -eq 0 ]] && printf true || printf false)"
  fi
  exit "$original_status"
}
trap cleanup EXIT

printf '%s\n' '{"public_url":"","ingress_origin":"https://ha.example.invalid","llm_gw_enabled":false}' > "$options"
chmod 600 "$options"

run_phase() {
  local phase="$1"
  stage="$phase"
  if ! docker exec --user 0 "$name" node /test/test-candidate-lifecycle.mjs "$phase" /fixture/state.json | tee -a "$output_dir/phases.jsonl"; then
    return 1
  fi
}

docker run -d --name "$name" --network none --memory 4g --cpus 2 \
  --mount "type=bind,src=$initial_data,dst=/data" \
  --mount "type=bind,src=$options,dst=/data/options.json,readonly" \
  --mount "type=bind,src=$fixture_dir,dst=/fixture" \
  --mount "type=bind,src=$root/scripts/test-candidate-lifecycle.mjs,dst=/test/test-candidate-lifecycle.mjs,readonly" \
  -e OMB_CONTROL_PLANE_URL= -e OMB_DISABLE_MODEL_MANIFEST_FETCH=1 \
  -e OMB_DISABLE_MODEL_CATALOG_FETCH=1 "$image" >/dev/null
run_phase create
run_phase restart-checkpoint

stage='restart-stop'
docker stop --time 30 "$name" >/dev/null
stage='restart-start'
docker start "$name" >/dev/null
run_phase restart-verify

stage='stop-for-cold-backup'
docker stop --time 30 "$name" >/dev/null
stage='archive-cold-backup'
tar --numeric-owner -cpf "$archive" -C "$initial_data" .
archive_hash="$(sha256sum "$archive" | cut -d ' ' -f 1)"
docker rm "$name" >/dev/null

stage='cold-restore-extract'
mkdir -m 700 "$restored_data"
tar --numeric-owner -xpf "$archive" -C "$restored_data"
chown -R 0:0 "$restored_data"
if [[ "$(stat -c '%u:%g' "$restored_data")" != '0:0' ]]; then
  printf '%s\n' '{"ok":false,"stage":"cold-restore-extract","error":"restore directory is not root-owned"}'
  exit 1
fi

stage='cold-restore-boot'
docker run -d --name "$name" --network none --memory 4g --cpus 2 \
  --mount "type=bind,src=$restored_data,dst=/data" \
  --mount "type=bind,src=$options,dst=/data/options.json,readonly" \
  --mount "type=bind,src=$fixture_dir,dst=/fixture" \
  --mount "type=bind,src=$root/scripts/test-candidate-lifecycle.mjs,dst=/test/test-candidate-lifecycle.mjs,readonly" \
  -e OMB_CONTROL_PLANE_URL= -e OMB_DISABLE_MODEL_MANIFEST_FETCH=1 \
  -e OMB_DISABLE_MODEL_CATALOG_FETCH=1 "$image" >/dev/null
run_phase cold-restore-verify

stage='collect-runtime-state'
docker inspect --format '{{.State.Status}}' "$name" | grep -qx running
docker rm -f "$name" >/dev/null
stage='complete'
printf '{"ok":true,"image_id":"%s","cold_backup_sha256":"%s","runtime":"stopped after verification","coverage":{"api_records":true,"attachment_bytes":true,"paired_session_fixture":true,"app_file":true,"synthetic_claude_codex_fixtures":true,"same_data_restart":true,"cold_archive_restore":true,"supervisor_backup":false,"ha_host_restart":false}}\n' \
  "$actual_image" "$archive_hash" | tee "$output_dir/result.json"
