#!/usr/bin/env bash
# External builder only. The transport fixture is not a Home Assistant instance.
set -Eeuo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
image="${1:?exact candidate image required}"
out="${2:?evidence directory required}"
expected="${EXPECTED_IMAGE_ID:?supply the recorded immutable candidate image id}"
test "$(docker image inspect "$image" --format '{{.Id}}')" = "$expected"
version="$(docker image inspect "$image" --format '{{index .Config.Labels "org.opencontainers.image.version"}}')"
mkdir -p "$out"
out=$(realpath "$out")
run=$(mktemp -d /tmp/woowtechbot-browser.XXXXXX)
name="woowtechbot-pairing-${run##*.}"
cleanup() {
  status=$?
  docker inspect --format '{{.State.OOMKilled}}' "$name-app" > "$out/oom.txt" 2>/dev/null || :
  docker rm -f "$name-driver" "$name-supervisor" "$name-app" >/dev/null 2>&1 || :
  docker network rm "$name" >/dev/null 2>&1 || :
  sudo -n rm -rf -- "$run"
  if docker inspect "$name-app" >/dev/null 2>&1 || docker network inspect "$name" >/dev/null 2>&1 || test -e "$run"; then
    printf 'cleanup=FAIL\n'; exit 1
  fi
  printf 'cleanup=PASS\n'
  exit "$status"
}
trap cleanup EXIT
chmod 755 "$run"
mkdir -p "$run/data"
printf '%s\n' '{"public_url":"http://phone.test:8080","first_admin_email":"seed@example.test","ingress_origin":"http://ha.test:8123","llm_gw_enabled":false}' > "$run/data/options.json"
docker network create --internal --subnet 172.30.32.0/24 "$name" >/dev/null
docker run -d --name "$name-app" --network "$name" --ip 172.30.32.3 --network-alias openmausbot \
  --memory 4g --memory-swap 4g --cpus 2 --mount "type=bind,src=$run/data,dst=/data" \
  -e OMB_CONTROL_PLANE_URL= -e OMB_DISABLE_MODEL_MANIFEST_FETCH=1 -e OMB_DISABLE_MODEL_CATALOG_FETCH=1 "$image" >/dev/null
docker exec -i "$name-app" node --input-type=module > /dev/null <<'NODE'
import assert from 'node:assert/strict';
import {setTimeout} from 'node:timers/promises';
let ready=false;
for(let n=0;n<120;n++){try{ready=(await fetch('http://127.0.0.1:8799/api/health')).ok}catch{}if(ready)break;await setTimeout(250)}
assert(ready,'app startup failed');
NODE
docker run -d --name "$name-supervisor" --network "$name" --ip 172.30.32.2 --network-alias ha.test \
  --memory 256m --cpus 0.5 -e PAIRING_AUTH_FIXTURE=1 -e INGRESS_PATH=/api/hassio_ingress/candidate-pairing-1120 \
  --mount "type=bind,src=$root/scripts/fixtures,dst=/e2e,readonly" --entrypoint node "$image" /e2e/simulated-supervisor.mjs >/dev/null
docker run --name "$name-driver" --network "$name" --memory 2g --memory-swap 2g --cpus 1 \
  -e CANDIDATE_IMAGE_ID="$expected" -e CANDIDATE_VERSION="$version" \
  --tmpfs /data:size=128m --mount "type=bind,src=$root/scripts,dst=/test,readonly" \
  --mount "type=bind,src=$out,dst=/results" --entrypoint node "$image" /test/test-candidate-pairing.mjs

docker run --rm --network none --memory 512m --cpus 1 \
  --mount "type=bind,src=$out,dst=/results,readonly" --entrypoint python3 "$image" -c '
import cv2,hashlib,json
from pathlib import Path
v,_,_=cv2.QRCodeDetector().detectAndDecode(cv2.imread("/results/qr.png"))
assert v and hashlib.sha256(v.encode()).hexdigest()==Path("/results/qr.sha256").read_text()
print(json.dumps({"local_qr_decoded_matches_public_pairing_link":True}))
' > "$out/qr-decode.json"
# The transient code was already cancelled; keep only the decoder result.
rm -- "$out/qr.png" "$out/qr.sha256"
