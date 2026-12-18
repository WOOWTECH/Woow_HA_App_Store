#!/usr/bin/env bash
# Uses a private test certificate and an in-container mail substitute, no internet.
set -Eeuo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
image="${1:?IMAGE OUTPUT_DIR}"; out="${2:?}"; expected="${EXPECTED_IMAGE_ID:?pin image id}"
[[ "$expected" =~ ^sha256:[0-9a-f]{64}$ ]]
if [[ $(id -u) != 0 ]]; then exec sudo -n -- env EXPECTED_IMAGE_ID="$expected" bash "$0" "$@"; fi
[[ $(docker image inspect -f '{{.Id}}' "$image") == "$expected" ]]
mkdir -p "$out"; out="$(cd -- "$out" && pwd -P)"
work="$(mktemp -d /tmp/woowtechbot-signin.XXXXXX)"; name="woowtechbot-signin-${work##*.}"
mkdir -m 700 "$work/data" "$work/tls"
stage=setup
cleanup() {
  local rc=$? clean=0
  trap - EXIT
  if docker inspect "$name" >/dev/null 2>&1; then docker rm -fv "$name" >/dev/null || clean=1; fi
  rm -rf "$work" || clean=1
  [[ ! -e "$work" ]] || clean=1
  printf '{"ok":%s,"stage":"%s","temporary_data_removed":%s}\n' "$([[ $clean == 0 ]] && printf true || printf false)" "$stage" "$([[ ! -e "$work" ]] && printf true || printf false)" > "$out/cleanup.json"
  if (( clean != 0 )); then rc=1; fi
  exit "$rc"
}
trap cleanup EXIT
openssl req -x509 -newkey rsa:2048 -nodes -keyout "$work/tls/key.pem" -out "$work/tls/cert.pem" -days 1 \
  -subj /CN=localhost -addext subjectAltName=DNS:localhost >/dev/null 2>&1
chmod 600 "$work/tls/key.pem"
chown -R 1001:1001 "$work"
for phase in trusted restart untrusted wrong-hostname; do
  stage="$phase"
  if [[ "$phase" == restart ]]; then
    docker stop --time 30 "$name" >/dev/null
    [[ $(docker inspect -f '{{.State.ExitCode}} {{.State.OOMKilled}}' "$name") == '0 false' ]]
    docker start "$name" >/dev/null
  else
    if docker inspect "$name" >/dev/null 2>&1; then docker rm -fv "$name" >/dev/null; fi
    python3 - "$work/options.json" "$phase" <<'PY'
import json,sys
host='127.0.0.1' if sys.argv[2]=='wrong-hostname' else 'localhost'
with open(sys.argv[1],'w') as f: json.dump({'public_url':'','ingress_origin':'https://ha.example.invalid','llm_gw_enabled':False,'first_admin_email':'seed@fixture.example.invalid','signin_relay_url':f'https://{host}:8444/api/woowtechbot/signin-mail','signin_relay_token':'wtbha1.11111111-1111-4111-8111-111111111111.'+'A'*43,'signin_access_client_id':'fixture-ha.access','signin_access_client_secret':'cfast_synthetic_fixture_only_not_a_real_service_token'},f)
PY
    chmod 600 "$work/options.json"
    ca=(); if [[ "$phase" != untrusted ]]; then ca=(-e NODE_EXTRA_CA_CERTS=/fixture/tls/cert.pem); fi
    docker run -d --name "$name" --network none --memory 4g --cpus 2 \
      --mount "type=bind,src=$work/data,dst=/data" --mount "type=bind,src=$work/options.json,dst=/data/options.json,readonly" \
      --mount "type=bind,src=$work,dst=/fixture" --mount "type=bind,src=$root/scripts/test-candidate-signin.mjs,dst=/test/signin.mjs,readonly" \
      "${ca[@]}" -e OMB_CONTROL_PLANE_URL= -e OMB_DISABLE_MODEL_MANIFEST_FETCH=1 -e OMB_DISABLE_MODEL_CATALOG_FETCH=1 "$image" >/dev/null
  fi
  ready=0
  for attempt in $(seq 1 90); do
    if docker exec "$name" node -e "fetch('http://127.0.0.1:8799/api/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))" >/dev/null 2>&1; then ready=1; break; fi
    sleep 0.5
  done
  [[ "$ready" == 1 ]]
  timeout 90 docker exec --user 1001 "$name" node /test/signin.mjs "$phase" | tee -a "$out/phases.jsonl"
done
stage=complete
printf '{"ok":true,"image_id":"%s","realApp":true,"httpsTransport":true,"mailSubstitute":true,"mailcowDelivery":false,"phaseCount":4}\n' "$expected" | tee "$out/result.json"
