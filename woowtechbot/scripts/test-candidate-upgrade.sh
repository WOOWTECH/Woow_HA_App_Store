#!/usr/bin/env bash
set -Eeuo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
old_image="${1:?usage: test-candidate-upgrade.sh OLD_IMAGE NEW_IMAGE OUTPUT_DIR}"
new_image="${2:?new image required}"
output="${3:?output directory required}"
old_id="${EXPECTED_OLD_IMAGE_ID:?pin the old image id}"
new_id="${EXPECTED_IMAGE_ID:?pin the candidate image id}"
[[ "$old_id" =~ ^sha256:[0-9a-f]{64}$ && "$new_id" =~ ^sha256:[0-9a-f]{64}$ ]]
if [[ $(id -u) != 0 ]]; then
  exec sudo -n -- env EXPECTED_IMAGE_ID="$new_id" EXPECTED_OLD_IMAGE_ID="$old_id" bash "$0" "$@"
fi
[[ $(docker image inspect -f '{{.Id}}' "$old_image") == "$old_id" ]]
[[ $(docker image inspect -f '{{.Id}}' "$new_image") == "$new_id" ]]
mkdir -p -- "$output"
output="$(cd -- "$output" && pwd -P)"
chmod 700 "$output"
work_base="${UPGRADE_WORK_ROOT:-/tmp}"
host_work_base="${UPGRADE_HOST_WORK_ROOT:-$work_base}"
host_root="${UPGRADE_HOST_ROOT:-$root}"
work="$(mktemp -d "$work_base/woowtechbot-upgrade.XXXXXX")"
host_work="$host_work_base/${work##*/}"
name="woowtechbot-upgrade-${work##*.}"
stage=setup
cleanup() {
  local rc=$? clean=0
  trap - EXIT
  if docker inspect "$name" >/dev/null 2>&1; then docker rm -f "$name" >/dev/null || clean=1; fi
  rm -rf -- "$work" || clean=1
  [[ ! -e "$work" ]] || clean=1
  if docker inspect "$name" >/dev/null 2>&1; then clean=1; fi
  printf '{"ok":%s,"stage":"cleanup","container_and_data_removed":%s}\n' \
    "$([[ $clean == 0 ]] && printf true || printf false)" "$([[ $clean == 0 ]] && printf true || printf false)" > "$output/cleanup.json"
  if (( clean != 0 )); then rc=1; fi
  if (( rc != 0 )); then printf '{"ok":false,"stage":"%s"}\n' "$stage"; fi
  exit "$rc"
}
trap cleanup EXIT
mkdir -m 700 "$work/data" "$work/fixture" "$work/restored"
printf '%s\n' '{"public_url":"","ingress_origin":"https://ha.example.invalid","llm_gw_enabled":false}' > "$work/old-options.json"
printf '%s\n' '{"public_url":"","ingress_origin":"https://ha.example.invalid","llm_gw_enabled":false,"first_admin_email":"new-option@upgrade.example.invalid"}' > "$work/new-options.json"
chmod 600 "$work/"*options.json
boot() {
  docker run -d --name "$name" --network none --memory 4g --cpus 2 \
    --mount "type=bind,src=${2/#$work/$host_work},dst=/data" \
    --mount "type=bind,src=${3/#$work/$host_work},dst=/data/options.json,readonly" \
    --mount "type=bind,src=$host_work/fixture,dst=/fixture" \
    --mount "type=bind,src=$host_root/scripts,dst=/test,readonly" \
    -e OMB_CONTROL_PLANE_URL= -e OMB_DISABLE_MODEL_MANIFEST_FETCH=1 \
    -e OMB_DISABLE_MODEL_CATALOG_FETCH=1 "$1" >/dev/null
}
phase() {
  stage="$1"
  timeout 90 docker exec --user 0 "$name" node "/test/$2.mjs" "$3" /fixture/state.json | tee -a "$output/phases.jsonl"
}
stop_instance() {
  docker stop --time 30 "$name" >/dev/null
  docker inspect -f '{"image":"{{.Image}}","exitCode":{{.State.ExitCode}},"oomKilled":{{.State.OOMKilled}}}' "$name" | tee -a "$output/container-stops.jsonl"
  [[ $(docker inspect -f '{{.State.OOMKilled}} {{.State.ExitCode}}' "$name") == 'false 0' ]]
  docker rm "$name" >/dev/null
}
boot "$old_image" "$work/data" "$work/old-options.json"
phase create-old test-candidate-lifecycle create
phase configure-old-admin test-candidate-upgrade old-admin
stage=cold-backup-before-upgrade
stop_instance
tar --numeric-owner -cpf "$work/pre-upgrade.tar" -C "$work/data" .
backup_hash="$(sha256sum "$work/pre-upgrade.tar" | cut -d ' ' -f 1)"
# Data in the first format (a marker that says 1, or none) was left by the server before the one-way format change: the
# first start on it says that only a backup leads back.
notice_expected=true
marker="$work/data/.openmausbot/data-format.json"
if [[ -e $marker ]] && ! python3 -c 'import json, sys; sys.exit(0 if json.load(open(sys.argv[1])).get("format", 1) < 2 else 1)' "$marker"; then
  notice_expected=false
fi
boot "$new_image" "$work/data" "$work/new-options.json"
phase verify-upgraded-records test-candidate-lifecycle restart-verify
notice_logged=false
if [[ $notice_expected == true ]]; then
  stage=one-way-notice-in-log
  start_log="$(docker logs "$name" 2>&1)"
  grep -q 'only way back is a Home Assistant backup' <<<"$start_log"
  notice_logged=true
fi
phase verify-upgraded-admin-and-write test-candidate-upgrade new-admin
stage=stop-upgraded-version
stop_instance
# Roll back from the untouched pre-upgrade archive, never by running old code on newer data.
stage=restore-pre-upgrade-data
tar --numeric-owner -xpf "$work/pre-upgrade.tar" -C "$work/restored"
chown -R 0:0 "$work/restored"
boot "$old_image" "$work/restored" "$work/old-options.json"
phase verify-restored-old-records test-candidate-lifecycle cold-restore-verify
phase verify-restored-old-admin test-candidate-upgrade restored-old
stage=stop-restored-old-version
stop_instance
stage=complete
printf '{"ok":true,"old_image_id":"%s","new_image_id":"%s","pre_upgrade_archive_sha256":"%s","coverage":{"old_to_new_upgrade":true,"existing_admin_preserved":true,"pre_upgrade_rollback":true,"records_files_sessions_preserved":true,"one_way_notice_logged":%s,"real_model_auth":false,"supervisor_upgrade":false,"supervisor_backup":false,"ha_host_reboot":false}}\n' "$old_id" "$new_id" "$backup_hash" "$notice_logged" | tee "$output/result.json"
