#!/usr/bin/env bash
# Actual app config writes/restarts/cold restore; synthetic emails; no sending.
set -Eeuo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
image="${1:?image required}"
out="${2:?evidence directory required}"
test "$(docker image inspect "$image" --format '{{.Id}}')" = "${EXPECTED_IMAGE_ID:?exact id required}"
run=$(mktemp -d /tmp/woowtechbot-seed.XXXXXX)
name="woowtechbot-seed-${run##*.}"
mkdir -p "$out" "$run/data"
cleanup() {
  status=$?
  docker rm -f "$name" >/dev/null 2>&1 || :
  sudo -n rm -rf -- "$run"
  if docker inspect "$name" >/dev/null 2>&1 || test -e "$run"; then exit 1; fi
  printf 'cleanup=PASS\n'
  exit "$status"
}
trap cleanup EXIT
printf '%s\n' '{"first_admin_email":"seed@example.test","public_url":"","ingress_origin":"https://ha.example.test","llm_gw_enabled":false}' > "$run/data/options.json"
start() {
 docker run -d --name "$name" --network none --memory 3g --memory-swap 3g --cpus 2 \
  --mount "type=bind,src=$1,dst=/data" --mount "type=bind,src=$root/scripts,dst=/test,readonly" \
  -e OMB_DISABLE_MODEL_MANIFEST_FETCH=1 -e OMB_DISABLE_MODEL_CATALOG_FETCH=1 "$image" >/dev/null
}
check() { docker exec -u 1001 "$name" node /test/test-candidate-email-seed.mjs "$1" > "$out/$1.json"; }
start "$run/data"
check initial
# Use a replacement container so the changed HA option is actually reloaded.
docker stop "$name" >/dev/null
docker rm "$name" >/dev/null
sudo -n python3 - "$run/data/options.json" <<'PY'
import json,sys
p=sys.argv[1]
x=json.load(open(p));x['first_admin_email']='new-option@example.test'
with open(p,'w') as f: json.dump(x,f)
PY
start "$run/data"
check changed-option
# Only this synthetic fixture is cold-archived/restored, with its seed marker.
docker stop "$name" >/dev/null
docker rm "$name" >/dev/null
sudo -n tar -cf "$run/backup.tar" -C "$run/data" .
sudo -n mkdir "$run/restored"
sudo -n tar -xf "$run/backup.tar" -C "$run/restored"
sudo -n chown -R 0:0 "$run/restored"
start "$run/restored"
check cold-restore
