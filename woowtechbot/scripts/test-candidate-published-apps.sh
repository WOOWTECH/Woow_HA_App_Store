#!/usr/bin/env bash
set -Eeuo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
image="${1:?usage: test-candidate-published-apps.sh IMAGE [OUTPUT_DIR]}"
output_dir="${2:-}"
expected_image="${EXPECTED_IMAGE_ID:?EXPECTED_IMAGE_ID must be the exact candidate sha256 image id}"
publication_mode="${WTB_PUBLICATION_MODE:-legacy}"
[[ "$publication_mode" == legacy || "$publication_mode" == isolated ]] || { echo 'invalid WTB_PUBLICATION_MODE' >&2; exit 1; }
[[ "$expected_image" =~ ^sha256:[0-9a-f]{64}$ ]] || { echo 'invalid EXPECTED_IMAGE_ID' >&2; exit 1; }
actual_image="$(docker image inspect --format '{{.Id}}' "$image")"
[[ "$actual_image" == "$expected_image" ]] || { echo 'candidate image id mismatch' >&2; exit 1; }

if [[ -z "$output_dir" ]]; then output_dir="$(mktemp -d "${TMPDIR:-/tmp}/woowtechbot-published-evidence.XXXXXX")";
else mkdir -p -- "$output_dir"; output_dir="$(cd -- "$output_dir" && pwd -P)"; fi
chmod 700 "$output_dir"
work="$(mktemp -d "${TMPDIR:-/tmp}/woowtechbot-published.XXXXXX")"
name="woowtechbot-published-${work##*.}"
network="woowtechbot-published-${work##*.}"
data="$work/data"; mkdir -m 700 "$data"
options="$work/options.json"
if [[ "$publication_mode" == isolated ]]; then
  printf '%s\n' '{"public_url":"https://bot.example.test","ingress_origin":"https://ha.example.test","published_url":"https://apps.example.test","llm_gw_enabled":false}' > "$options"
else
  printf '%s\n' '{"public_url":"https://bot.example.test","ingress_origin":"https://ha.example.test","llm_gw_enabled":false}' > "$options"
fi
chmod 600 "$options"

stage=initialize
cleanup() {
  status=$?; trap - EXIT
  docker rm -f "$name" >/dev/null 2>&1 || :
  docker network rm "$network" >/dev/null 2>&1 || :
  if ! rm -rf -- "$work" 2>/dev/null; then sudo -n rm -rf -- "$work" || status=1; fi
  if (( status != 0 )); then printf '{"ok":false,"stage":"%s"}\n' "$stage"; fi
  exit "$status"
}
trap cleanup EXIT

stage=network
docker network create --driver bridge --subnet 172.30.32.0/24 --gateway 172.30.32.1 "$network" >/dev/null
stage=start
# SYS_PTRACE is test-only: the white-box assertion reads the relay and launcher
# process environments to prove their one-time token matches and never reaches disk.
docker run -d --name "$name" --network "$network" --ip 172.30.32.3 --memory 4g --cpus 2 --cap-add SYS_PTRACE \
  --mount "type=bind,src=$data,dst=/data" \
  --mount "type=bind,src=$options,dst=/data/options.json,readonly" \
  --mount "type=bind,src=$root/scripts/test-candidate-published-apps.mjs,dst=/test/test-candidate-published-apps.mjs,readonly" \
  -e OMB_CONTROL_PLANE_URL= -e OMB_DISABLE_MODEL_MANIFEST_FETCH=1 -e OMB_DISABLE_MODEL_CATALOG_FETCH=1 \
  "$image" >/dev/null

wait_ready() {
  for _ in $(seq 1 160); do
    if docker exec "$name" node -e "fetch('http://127.0.0.1:8799/api/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"; then return; fi
    sleep .25
  done
  docker logs "$name" >&2
  return 1
}
wait_ready

stage=publish
docker exec --user 0 "$name" node /test/test-candidate-published-apps.mjs publish | tee "$output_dir/publish.jsonl"
json_field() { python3 -c 'import json,sys; print(json.loads(open(sys.argv[1], encoding="utf-8").read().strip().splitlines()[-1])[sys.argv[2]])' "$1" "$2"; }
route="$(json_field "$output_dir/publish.jsonl" route)"
key="$(json_field "$output_dir/publish.jsonl" key)"
token_hash="$(json_field "$output_dir/publish.jsonl" tokenSha256)"

edge() {
  local kind="$1" port="$2"
  docker run --rm --network "$network" --ip 172.30.32.2 \
    --mount "type=bind,src=$root/scripts/test-candidate-published-apps.mjs,dst=/test.mjs,readonly" \
    --entrypoint node node:24-bookworm-slim@sha256:dc26ae92c9fb15cf6b1d63e20f0944b2efe0f115b20e00be48fb23fceb061c54 \
    /test.mjs edge "http://172.30.32.3:$port" "$route" "$kind" "$publication_mode"
}
stage=public-edge; edge public 8080 | tee "$output_dir/public-edge.jsonl"
stage=ingress-edge; edge ingress 8099 | tee "$output_dir/ingress-edge.jsonl"
if [[ "$publication_mode" == isolated ]]; then
  stage=published-edge; edge published 8081 | tee "$output_dir/published-edge.jsonl"
fi

stage=restart
docker restart --time 30 "$name" >/dev/null
wait_ready
docker exec --user 0 "$name" node /test/test-candidate-published-apps.mjs restart "$token_hash" "$key" | tee "$output_dir/restart.jsonl"
stage=public-edge-after-restart; edge public 8080 | tee "$output_dir/public-edge-after-restart.jsonl"
stage=ingress-edge-after-restart; edge ingress 8099 | tee "$output_dir/ingress-edge-after-restart.jsonl"
if [[ "$publication_mode" == isolated ]]; then
  stage=published-edge-after-restart; edge published 8081 | tee "$output_dir/published-edge-after-restart.jsonl"
fi

stage=complete
printf '{"ok":true,"image_id":"%s","publication_mode":"%s","hosting":{"actual_relay":true,"public_edge":true,"ha_ingress_edge":true,"office_mime":true,"restart_persistence":true,"ephemeral_token":true,"relay_api_private":true}}\n' \
  "$actual_image" "$publication_mode" | tee "$output_dir/result.json"
