#!/usr/bin/env bash
# Run a bounded, synthetic workload against an already-installed HA add-on.
# The caller must copy test-candidate-load.mjs to DRIVER_HOST_PATH first.
set -Eeuo pipefail

container="${CONTAINER:-app_local_woowtechbot}"
# The instances under test are named by the caller; no host is built in.
ha_origin="${HA_ORIGIN:?HA_ORIGIN is not set. Export HA_ORIGIN=<origin of the Home Assistant instance under test>, for example https://ha.example.com}"
public_url="${PUBLIC_URL:?PUBLIC_URL is not set. Export PUBLIC_URL=<public origin of the bot under test>, for example https://bot.example.com}"
host_driver="${DRIVER_HOST_PATH:-/tmp/woowtechbot-live-load.mjs}"
container_driver=/tmp/woowtechbot-live-load.mjs
work=/tmp/woowtechbot-live-load-work
report=/tmp/woowtechbot-live-load-report.json
errors=/tmp/woowtechbot-live-load.err
samples_file=/tmp/woowtechbot-live-load-samples.tsv

stage=initialize
token=''
driver_pid=''
session_revoked=false

cleanup() {
  set +e
  if [[ -n "$driver_pid" ]] && kill -0 "$driver_pid" 2>/dev/null; then
    kill "$driver_pid" 2>/dev/null
    wait "$driver_pid" 2>/dev/null
  fi
  if [[ -n "$token" ]]; then
    logout_code="$(docker exec -e FIXTURE_TOKEN="$token" "$container" node -e \
      "fetch('http://127.0.0.1:8080/api/auth/logout',{method:'POST',headers:{authorization:'Bearer '+process.env.FIXTURE_TOKEN}}).then(r=>process.stdout.write(String(r.status))).catch(()=>process.stdout.write('000'))" 2>/dev/null)"
    after_code="$(docker exec -e FIXTURE_TOKEN="$token" "$container" node -e \
      "fetch('http://127.0.0.1:8080/api/auth/session',{headers:{authorization:'Bearer '+process.env.FIXTURE_TOKEN}}).then(r=>process.stdout.write(String(r.status))).catch(()=>process.stdout.write('000'))" 2>/dev/null)"
    if [[ "$logout_code" == 200 && ( "$after_code" == 401 || "$after_code" == 403 ) ]]; then
      session_revoked=true
    fi
  fi
  token=''
  docker exec "$container" rm -rf "$work" "$container_driver" >/dev/null 2>&1 || true
  rm -f "$host_driver" "$report" "$errors" "$samples_file"
}

finish() {
  local rc=$?
  if (( rc != 0 )); then
    jq -n --arg stage "$stage" --argjson exit "$rc" \
      '{result:"FAIL",stage:$stage,exit:$exit}'
  fi
  cleanup
  exit "$rc"
}
trap finish EXIT INT TERM

stage=copy_driver
docker cp "$host_driver" "$container:$container_driver" >/dev/null
docker exec "$container" chmod 600 "$container_driver"

stage=create_pairing
pair_output="$(docker exec -u maus "$container" node /app/dist-server/pair-cli.js 2>/dev/null)"
# Do not use head here: under pipefail, sed receives SIGPIPE when pair-cli
# emits more than one matching line and the whole acceptance run exits 141.
pair_code="$(printf '%s\n' "$pair_output" |
  sed -nE 's/.*\b([A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4})\b.*/\1/p' |
  sed -n '1p')"
pair_output=''
[[ -n "$pair_code" ]]

stage=consume_pairing
token="$(docker exec -i -u maus -e FIXTURE_PAIR_CODE="$pair_code" "$container" node - <<'NODE'
const fs = require('node:fs');
const http = require('node:http');
const socket = fs.readdirSync('/tmp')
  .filter(name => name.startsWith('omb-edge-'))
  .map(name => `/tmp/${name}/http.sock`)
  .find(fs.existsSync);
if (!socket) process.exit(3);
const request = http.request({
  socketPath: socket,
  path: '/api/auth/pair',
  method: 'POST',
  headers: {'content-type': 'application/json'},
}, response => {
  let data = '';
  response.on('data', chunk => data += chunk);
  response.on('end', () => {
    let body = {};
    try { body = JSON.parse(data); } catch {}
    if (response.statusCode !== 200 || !body.token) process.exit(4);
    process.stdout.write(body.token);
  });
});
request.on('error', () => process.exit(5));
request.end(JSON.stringify({code: process.env.FIXTURE_PAIR_CODE}));
NODE
)"
pair_code=''
[[ -n "$token" ]]

stage=bounded_load
: > "$samples_file"
docker exec -e FIXTURE_TOKEN="$token" -e LOAD_WORKDIR="$work" \
  "$container" node "$container_driver" load >"$report" 2>"$errors" &
driver_pid=$!
peak=0
samples=0
min_available=999999999999
all_ha_200=true
all_public_200=true
oom=false

while kill -0 "$driver_pid" 2>/dev/null; do
  state="$(docker inspect --format '{{.State.Status}} {{.State.OOMKilled}}' "$container")"
  if [[ "$state" != 'running false' ]]; then
    [[ "${state#* }" == true ]] && oom=true
    break
  fi
  raw="$(docker stats --no-stream --format '{{.MemUsage}}' "$container" | awk '{print $1}')"
  case "$raw" in
    *GiB) n=${raw%GiB}; current=$(awk -v n="$n" 'BEGIN{printf "%.0f",n*1073741824}') ;;
    *MiB) n=${raw%MiB}; current=$(awk -v n="$n" 'BEGIN{printf "%.0f",n*1048576}') ;;
    *KiB) n=${raw%KiB}; current=$(awk -v n="$n" 'BEGIN{printf "%.0f",n*1024}') ;;
    *GB) n=${raw%GB}; current=$(awk -v n="$n" 'BEGIN{printf "%.0f",n*1000000000}') ;;
    *MB) n=${raw%MB}; current=$(awk -v n="$n" 'BEGIN{printf "%.0f",n*1000000}') ;;
    *) current=0 ;;
  esac
  (( current > peak )) && peak=$current
  available="$(awk '/MemAvailable:/{printf "%.0f",$2*1024}' /proc/meminfo)"
  (( available < min_available )) && min_available=$available
  ha_sample="$(curl -sS -o /dev/null -w $'%{http_code}\t%{time_total}' "$ha_origin/" || printf $'000\t0')"
  public_sample="$(curl -sS -o /dev/null -w $'%{http_code}\t%{time_total}' "$public_url/api/health" || printf $'000\t0')"
  [[ "${ha_sample%%$'\t'*}" == 200 ]] || all_ha_200=false
  [[ "${public_sample%%$'\t'*}" == 200 ]] || all_public_200=false
  printf '%s\t%s\n' "${ha_sample#*$'\t'}" "${public_sample#*$'\t'}" >> "$samples_file"
  samples=$((samples + 1))
  sleep 1
done

set +e
wait "$driver_pid"
driver_status=$?
set -e
driver_pid=''
[[ "$driver_status" -eq 0 && "$oom" == false ]]
driver="$(jq -c '{result,mode,checks,artifacts,workload,http,durationMs}' "$report")"
[[ "$(jq -r .result <<<"$driver")" == PASS ]]
max_ha_ms="$(awk -F '\t' 'BEGIN{m=0}{v=$1*1000;if(v>m)m=v}END{printf "%.2f",m}' "$samples_file")"
max_public_ms="$(awk -F '\t' 'BEGIN{m=0}{v=$2*1000;if(v>m)m=v}END{printf "%.2f",m}' "$samples_file")"

stage=revoke_session
logout_code="$(docker exec -e FIXTURE_TOKEN="$token" "$container" node -e \
  "fetch('http://127.0.0.1:8080/api/auth/logout',{method:'POST',headers:{authorization:'Bearer '+process.env.FIXTURE_TOKEN}}).then(r=>process.stdout.write(String(r.status)))")"
after_code="$(docker exec -e FIXTURE_TOKEN="$token" "$container" node -e \
  "fetch('http://127.0.0.1:8080/api/auth/session',{headers:{authorization:'Bearer '+process.env.FIXTURE_TOKEN}}).then(r=>process.stdout.write(String(r.status)))")"
if [[ "$logout_code" == 200 && ( "$after_code" == 401 || "$after_code" == 403 ) ]]; then
  session_revoked=true
fi
[[ "$session_revoked" == true ]]
token=''

stage=cleanup
docker exec "$container" rm -rf "$work" "$container_driver"
temporary_removed="$(docker exec "$container" sh -c \
  'test ! -e "$1" && test ! -e "$2"' sh "$work" "$container_driver" && echo true || echo false)"
[[ "$temporary_removed" == true ]]
container_state="$(docker inspect "$container" --format '{{json .State}}' |
  jq -c '{Status,Running,Restarting,OOMKilled,ExitCode,Health:(.Health.Status // null)}')"

stage=complete
jq -n \
  --argjson driver "$driver" \
  --argjson container "$container_state" \
  --argjson peak "$peak" \
  --argjson samples "$samples" \
  --argjson minAvailable "$min_available" \
  --argjson allHa "$all_ha_200" \
  --argjson allPublic "$all_public_200" \
  --arg maxHa "$max_ha_ms" \
  --arg maxPublic "$max_public_ms" \
  --argjson revoked "$session_revoked" \
  --argjson removed "$temporary_removed" \
  '{
    result:"PASS",
    scope:"real woowtech HA; bounded synthetic document/data/OCR plus four SSE streams; no external model",
    driver:$driver,
    containerMemoryPeakBytes:$peak,
    memorySamples:$samples,
    minHostAvailableMemoryBytes:$minAvailable,
    haCoreAll200:$allHa,
    publicUrlAll200:$allPublic,
    maxHaCoreLatencyMs:($maxHa|tonumber),
    maxPublicHealthLatencyMs:($maxPublic|tonumber),
    ownSessionRevoked:$revoked,
    temporaryFilesRemoved:$removed,
    container:$container
  }'
