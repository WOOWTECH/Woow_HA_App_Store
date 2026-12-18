#!/usr/bin/env bash
# Run the pairing acceptance without a bridge that overlaps HA's real network.
# Real app/Chromium, synthetic HA auth; no external connectivity or image build.
set -Eeuo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
image="${1:?exact base image required}"
out="${2:?evidence directory required}"
expected="${EXPECTED_IMAGE_ID:?record the immutable base image id}"
use_image="${PAIRING_USE_IMAGE:-0}"
[[ "$use_image" == 0 || "$use_image" == 1 ]]
portal_mount=()
candidate_version="${CANDIDATE_VERSION:-mounted-pairing-portal}"
test "$(docker image inspect "$image" --format '{{.Id}}')" = "$expected"
mkdir -p "$out"
out=$(realpath "$out")
hostroot="${PAIRING_HOST_ROOT:-$root}"
hostout="${PAIRING_HOST_OUT:-$out}"
if [[ "$use_image" == 0 ]]; then
  portal_mount=(--mount "type=bind,src=$hostroot/addon/pairing-portal.cjs,dst=/opt/omb-addon/pairing-portal.cjs,readonly")
else
  candidate_version="$(docker image inspect "$image" --format '{{index .Config.Labels "io.hass.version"}}')"
fi
name="woow-pairing-loopback-$(date +%s)-$$"
cleanup() {
  status=$?
  docker inspect --format '{{.State.OOMKilled}}' "$name" > "$out/oom.txt" 2>/dev/null || :
  docker rm -f "$name" >/dev/null 2>&1 || :
  # The invitation has been cancelled (or its entire disposable app removed).
  rm -f -- "$out/qr.png" "$out/qr.sha256"
  if docker inspect "$name" >/dev/null 2>&1; then exit 1; fi
  printf 'cleanup=PASS\n'
  exit "$status"
}
trap cleanup EXIT
# NET_ADMIN applies only to the network-none namespace, to add a loopback alias
# for the unmodified launcher's fixed Supervisor source address. Never host-net.
docker run -d --name "$name" --network none --cap-add NET_ADMIN \
  --memory 3g --memory-swap 3g --cpus 2 --tmpfs /data:rw,size=512m \
  --add-host ha.test:172.30.32.2 --add-host openmausbot:127.0.0.1 \
  "${portal_mount[@]}" \
  --mount "type=bind,src=$hostroot/scripts,dst=/test,readonly" \
  --mount "type=bind,src=$hostout,dst=/results" \
  -e OMB_CONTROL_PLANE_URL= -e OMB_DISABLE_MODEL_MANIFEST_FETCH=1 -e OMB_DISABLE_MODEL_CATALOG_FETCH=1 \
  --entrypoint sh "$image" -c '
    printf "%s" '\''{"public_url":"https://phone.test","first_admin_email":"seed@example.test","ingress_origin":"http://ha.test:8123","llm_gw_enabled":false}'\'' > /data/options.json
    exec node /opt/omb-addon/supervisor.cjs
  ' >/dev/null
docker exec -i -u 0 "$name" python3 - <<'PY'
import fcntl,socket,struct
s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
fcntl.ioctl(s.fileno(),0x8916,struct.pack('16sH2x4s8x',b'lo:qr',socket.AF_INET,socket.inet_aton('172.30.32.2')))
PY
docker exec -d -u 0 -e PAIRING_AUTH_FIXTURE=1 \
  -e INGRESS_PATH=/api/hassio_ingress/candidate-pairing-1120 \
  -e ADDON_LOCAL_ADDRESS=172.30.32.2 "$name" node /test/fixtures/simulated-supervisor.mjs
docker exec -i "$name" node --input-type=module <<'JS'
let ready=false;
for(let n=0;n<120;n++){
  try {ready=(await fetch('http://127.0.0.1:8799/api/health')).ok}catch{}
  if(ready)break;
  await new Promise(r=>setTimeout(r,500));
}
if(!ready)throw new Error('isolated app startup failed');
JS
docker exec -u 0 -e PHONE_PUBLIC_URL=https://phone.test \
  -e CANDIDATE_VERSION="$candidate_version" -e CANDIDATE_IMAGE_ID="$expected" \
  "$name" node /test/test-candidate-pairing.mjs
docker exec -i -u 0 "$name" python3 - <<'PY' > "$out/qr-decode.json"
import cv2,hashlib,json
from pathlib import Path
value,_,_=cv2.QRCodeDetector().detectAndDecode(cv2.imread('/results/qr.png'))
assert value and value.startswith('https://phone.test/pair#code=')
assert hashlib.sha256(value.encode()).hexdigest()==Path('/results/qr.sha256').read_text()
print(json.dumps({'qr_decoded_matches_public_pairing_link':True,'native_phone_tested':False}))
PY
docker exec "$name" sha256sum /opt/omb-addon/pairing-portal.cjs > "$out/portal.sha256"
