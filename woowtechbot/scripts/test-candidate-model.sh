#!/usr/bin/env bash
# Consumes an already-authorized TEST key on stdin; sends two small real model requests.
set -Eeuo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
image="${1:?IMAGE OUTPUT_DIR HTTPS_MODEL_ORIGIN PNG_FILE}"
output="${2:?}"; origin="${3:?}"; png="${4:?}"
expected="${EXPECTED_IMAGE_ID:?pin the image}"
[[ "$expected" =~ ^sha256:[0-9a-f]{64}$ ]]
if [[ $(id -u) != 0 ]]; then exec sudo -n -- env EXPECTED_IMAGE_ID="$expected" bash "$0" "$@"; fi
[[ $(docker image inspect -f '{{.Id}}' "$image") == "$expected" ]]
work="$(mktemp -d /tmp/woowtechbot-real-model.XXXXXX)"
app="woowtechbot-model-${work##*.}"; proxy="$app-proxy"; network="$app-net"
mkdir -p "$output"; output="$(cd -- "$output" && pwd -P)"
mkdir -m 700 "$work/data" "$work/evidence"
chown 1001:1001 "$work/evidence"
proxy_pid=''; stage=setup
cleanup() {
  local rc=$? clean=0
  trap - EXIT
  for name in "$app" "$proxy"; do
    if docker inspect "$name" >/dev/null 2>&1; then docker rm -f "$name" >/dev/null || clean=1; fi
  done
  if [[ -n "$proxy_pid" ]]; then wait "$proxy_pid" 2>/dev/null || :; fi
  if docker network inspect "$network" >/dev/null 2>&1; then docker network rm "$network" >/dev/null || clean=1; fi
  rm -rf "$work" || clean=1
  [[ ! -e "$work" ]] || clean=1
  printf '{"ok":%s,"stage":"%s","temporary_data_removed":%s}\n' "$([[ $clean == 0 ]] && printf true || printf false)" "$stage" "$([[ ! -e "$work" ]] && printf true || printf false)" > "$output/cleanup.json"
  if (( clean != 0 )); then rc=1; fi
  exit "$rc"
}
trap cleanup EXIT
docker network create --internal "$network" >/dev/null
exec 3<&0
docker run --rm -i --name "$proxy" --network "$network" --network-alias fixture-provider --memory 256m --cpus 0.5 \
  --user 1001 --mount "type=bind,src=$root/scripts/fixtures/model-proxy.cjs,dst=/fixture/proxy.cjs,readonly" \
  --mount "type=bind,src=$png,dst=/fixture/red.png,readonly" --mount "type=bind,src=$work/evidence,dst=/evidence" \
  -e "TEST_MODEL_ORIGIN=$origin" --entrypoint node "$image" /fixture/proxy.cjs <&3 > "$output/proxy.log" 2>&1 &
proxy_pid=$!
exec 3<&-
for attempt in $(seq 1 30); do
  if docker inspect "$proxy" >/dev/null 2>&1; then break; fi
  kill -0 "$proxy_pid"; sleep 0.2
done
docker network connect bridge "$proxy"
printf '%s\n' '{"public_url":"","ingress_origin":"https://ha.example.invalid","llm_gw_enabled":true,"llm_gw_upstream":"http://fixture-provider:9000","llm_gw_max_tokens":32000}' > "$work/options.json"
chmod 600 "$work/options.json"
docker run -d --name "$app" --network "$network" --memory 4g --cpus 2 \
  --mount "type=bind,src=$work/data,dst=/data" --mount "type=bind,src=$work/options.json,dst=/data/options.json,readonly" \
  --mount "type=bind,src=$root/scripts/test-candidate-model.cjs,dst=/fixture/app-test.cjs,readonly" \
  --mount "type=bind,src=$png,dst=/fixture/red.png,readonly" --mount "type=bind,src=$work/evidence,dst=/evidence" \
  -e OMB_CONTROL_PLANE_URL= -e OMB_DISABLE_MODEL_MANIFEST_FETCH=1 -e OMB_DISABLE_MODEL_CATALOG_FETCH=1 "$image" >/dev/null
for phase in create restart; do
  stage="$phase"
  if [[ "$phase" == restart ]]; then
    docker stop --time 30 "$app" >/dev/null
    [[ $(docker inspect -f '{{.State.ExitCode}} {{.State.OOMKilled}}' "$app") == '0 false' ]]
    docker start "$app" >/dev/null
  fi
  ready=0
  for attempt in $(seq 1 90); do
    if docker exec "$app" node -e "fetch('http://127.0.0.1:8799/api/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))" >/dev/null 2>&1; then ready=1; break; fi
    sleep 1
  done
  [[ "$ready" == 1 ]]
  timeout 150 docker exec --user 1001 "$app" node /fixture/app-test.cjs "$phase"
done
cp "$work/evidence/"*.json* "$output/"
python3 - "$output" "$expected" <<'PY'
import json,sys,pathlib
p=pathlib.Path(sys.argv[1])
for phase in ('create','restart'):
    assert json.loads((p/f'app-{phase}.json').read_text())['recognizedRed']
rows=[json.loads(x) for x in (p/'provider.jsonl').read_text().splitlines()]
chats=[r for r in rows if r.get('matchingImages',0)>0]
assert len(chats)>=2 and all(r['status']==200 and r['stream'] and r['maxTokens']==32000 for r in chats)
result={'ok':True,'image_id':sys.argv[2],'real_model_images_before_after_restart':True,'model_requests_with_image':len(chats),'claude_codex_account_login':False,'ha_native_phone':False}
(p/'result.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result))
PY
stage=complete
