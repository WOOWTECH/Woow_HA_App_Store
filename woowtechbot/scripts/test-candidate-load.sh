#!/usr/bin/env bash
# Bounded resource/load validation for an exact locally available candidate image.
set -Eeuo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
image="${1:?usage: test-candidate-load.sh IMAGE EVIDENCE_DIR}"
out_arg="${2:?usage: test-candidate-load.sh IMAGE EVIDENCE_DIR}"
expected="${EXPECTED_IMAGE_ID:?set EXPECTED_IMAGE_ID to the full sha256 image id}"
if [[ ! "$expected" =~ ^sha256:[0-9a-f]{64}$ ]]; then
  printf '%s\n' '{"result":"FAIL","stage":"preflight","error":"EXPECTED_IMAGE_ID must be a full sha256 image id"}'
  exit 1
fi
mkdir -p -- "$out_arg"
out="$(cd -- "$out_arg" && pwd -P)"
chmod 700 "$out"
for evidence_file in result.json load.json restart.json; do
  if [[ -e "$out/$evidence_file" ]]; then
    printf '%s\n' '{"result":"FAIL","stage":"preflight","error":"evidence output files already exist; choose a fresh directory"}'
    exit 1
  fi
done

actual="$(docker image inspect --format '{{.Id}}' "$image" 2>/dev/null)" || {
  printf '%s\n' '{"result":"FAIL","stage":"image-inspect","error":"image unavailable"}' | tee "$out/result.json"
  exit 1
}
if [[ "$actual" != "$expected" ]]; then
  printf '%s\n' '{"result":"FAIL","stage":"image-inspect","error":"image id mismatch"}' | tee "$out/result.json"
  exit 1
fi
source_sha256="$(sha256sum "$root/scripts/test-candidate-load.sh" | cut -d ' ' -f 1)"
driver_sha256="$(sha256sum "$root/scripts/test-candidate-load.mjs" | cut -d ' ' -f 1)"

work="$(mktemp -d "${TMPDIR:-/tmp}/woowtechbot-load.XXXXXX")"
chmod 700 "$work"
name="woowtechbot-load-${work##*.}"
fixture="$root/scripts/test-candidate-load.mjs"
options="$work/options.json"
driver_report="$work/driver-report.json"
restart_report="$work/restart-report.json"
stage='initialize'
started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
peak_bytes=0
samples=0
oom_killed=false
token=''
driver_pid=''
watchdog_pid=''

python3 -c 'import os,signal,sys,time; time.sleep(360); os.kill(int(sys.argv[1]), signal.SIGTERM)' "$$" &
watchdog_pid=$!
trap 'exit 124' TERM

cleanup() {
  local status=$?
  trap - EXIT
  stage_cleanup=PASS
  if [[ -n "$driver_pid" ]] && kill -0 "$driver_pid" 2>/dev/null; then
    kill "$driver_pid" 2>/dev/null || :
    wait "$driver_pid" 2>/dev/null || :
  fi
  if [[ -n "$watchdog_pid" ]]; then kill "$watchdog_pid" 2>/dev/null || :; wait "$watchdog_pid" 2>/dev/null || :; fi
  if docker inspect "$name" >/dev/null 2>&1; then
    docker rm -fv "$name" >/dev/null 2>&1 || stage_cleanup=FAIL
  fi
  if docker inspect "$name" >/dev/null 2>&1; then stage_cleanup=FAIL; fi
  unset token
  [[ "$stage_cleanup" == PASS ]] || status=1
  python3 - "$out/result.json" "$image" "$expected" "$actual" "$stage" "$status" \
    "$peak_bytes" "$samples" "$oom_killed" "$stage_cleanup" "$started_at" "$out/load.json" "$out/restart.json" "$work" "$source_sha256" "$driver_sha256" <<'PY'
import datetime, json, pathlib, shutil, sys
path, image, expected, actual, stage, status, peak, samples, oom, container_cleanup, started, report_path, restart_path, work, source_hash, driver_hash = sys.argv[1:]
driver = None
try:
    driver = json.loads(pathlib.Path(report_path).read_text())
except (OSError, json.JSONDecodeError):
    pass
restart = None
try:
    restart = json.loads(pathlib.Path(restart_path).read_text())
except (OSError, json.JSONDecodeError):
    pass
container_removed = container_cleanup == "PASS"
try:
    shutil.rmtree(work)
except FileNotFoundError:
    pass
except OSError:
    pass
temporary_data_removed = not pathlib.Path(work).exists()
cleanup_ok = container_removed and temporary_data_removed
result = {
    "scope": "external builder, full candidate; synthetic workload; no HA, external network or real model",
    "result": "PASS" if status == "0" and stage == "complete" and driver and driver.get("result") == "PASS" and restart and restart.get("result") == "PASS" and cleanup_ok and oom == "false" else "FAIL",
    "stage": stage,
    "image": {"reference": image, "expectedId": expected, "actualId": actual},
    "sourceSha256": {"shell": source_hash, "driver": driver_hash},
    "limits": {"cpus": 4, "memoryBytes": 8589934592, "stopBeforeBytes": 7516192768, "loadDriverTimeoutSeconds": 150, "overallWallClockSeconds": 360, "readinessTimeoutPerBootSeconds": 60},
    "containerMemoryPeakBytes": int(peak),
    "containerMemorySamples": int(samples),
    "oomKilled": oom == "true",
    "driver": driver,
    "restartVerification": restart,
    "secretsOrPayloadsRecorded": False,
    "cleanup": {"containerRemoved": container_removed, "temporaryDataRemoved": temporary_data_removed},
    "startedAt": started,
    "finishedAt": datetime.datetime.now(datetime.timezone.utc).isoformat(),
}
pathlib.Path(path).write_text(json.dumps(result, indent=2) + "\n")
if not cleanup_ok:
    raise SystemExit(1)
PY
  if (( status == 0 )) && [[ "$stage_cleanup" != PASS ]]; then status=1; fi
  exit "$status"
}
trap cleanup EXIT

printf '%s\n' '{"public_url":"","ingress_origin":"https://ha.example.invalid","llm_gw_enabled":false}' > "$options"
chmod 644 "$options"

stage='start'
docker run -d --name "$name" --network none --cpus 4 --memory 8g --memory-swap 8g \
  --tmpfs /data:uid=1001,gid=1001,mode=700,size=512m \
  --mount "type=bind,src=$options,dst=/data/options.json,readonly" \
  --mount "type=bind,src=$fixture,dst=/test/test-candidate-load.mjs,readonly" \
  -e OMB_CONTROL_PLANE_URL= -e OMB_DISABLE_MODEL_MANIFEST_FETCH=1 \
  -e OMB_DISABLE_MODEL_CATALOG_FETCH=1 "$image" >/dev/null

stage='readiness'
ready=false
for _ in $(seq 1 120); do
  state="$(docker inspect --format '{{.State.Status}} {{.State.OOMKilled}}' "$name" 2>/dev/null || true)"
  [[ "$state" == 'running false' ]] || { stage='startup-exit-or-oom'; exit 1; }
  if docker exec "$name" node -e "fetch('http://127.0.0.1:8799/api/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))" >/dev/null 2>&1; then ready=true; break; fi
  sleep 0.5
done
[[ "$ready" == true ]] || { stage='readiness-timeout'; exit 1; }

stage='synthetic-pairing'
pair_output="$work/pair.out"
timeout 15s docker exec -u maus "$name" node /app/dist-server/pair-cli.js >"$pair_output" 2>/dev/null
pair_code="$(sed -nE 's/.*\b([A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4})\b.*/\1/p' "$pair_output" | head -1)"
rm -f -- "$pair_output"
[[ -n "$pair_code" ]] || { stage='synthetic-pairing-failed'; exit 1; }
token="$(docker exec -i -u maus -e "FIXTURE_PAIR_CODE=$pair_code" "$name" node - <<'NODE'
const fs = require('node:fs');
const http = require('node:http');
const socket = fs.readdirSync('/tmp').filter(n => n.startsWith('omb-edge-')).map(n => `/tmp/${n}/http.sock`).find(fs.existsSync);
if (!socket) process.exit(3);
const req = http.request({ socketPath: socket, path: '/api/auth/pair', method: 'POST', headers: { 'content-type': 'application/json' } }, res => {
  let data = '';
  res.on('data', chunk => data += chunk);
  res.on('end', () => {
    let body = {};
    try { body = JSON.parse(data); } catch {}
    if (res.statusCode !== 200 || typeof body.token !== 'string' || !body.token) process.exit(4);
    process.stdout.write(body.token);
  });
});
req.on('error', () => process.exit(5));
req.end(JSON.stringify({ code: process.env.FIXTURE_PAIR_CODE }));
NODE
)"
unset pair_code
[[ -n "$token" ]] || { stage='synthetic-pairing-failed'; exit 1; }

stage='concurrent-load'
set +e
timeout 150s docker exec -e "FIXTURE_TOKEN=$token" -e LOAD_WORKDIR="/tmp/${name}" \
  "$name" node /test/test-candidate-load.mjs load >"$driver_report" 2>/dev/null &
driver_pid=$!
set -e
load_started=$SECONDS
while kill -0 "$driver_pid" 2>/dev/null; do
  state="$(docker inspect --format '{{.State.Status}}' "$name" 2>/dev/null || true)"
  oom_value="$(docker inspect --format '{{.State.OOMKilled}}' "$name" 2>/dev/null || true)"
  [[ "$oom_value" == true ]] && { oom_killed=true; stage='oom-killed'; kill "$driver_pid" 2>/dev/null || :; break; }
  [[ "$state" == running ]] || { stage='container-exited-during-load'; kill "$driver_pid" 2>/dev/null || :; break; }
  usage="$(docker stats --no-stream --format '{{.MemUsage}}' "$name" 2>/dev/null | cut -d/ -f1 | xargs || true)"
  if [[ -n "$usage" ]]; then
    current="$(python3 -c 'import re,sys; s=sys.stdin.read().strip(); m=re.fullmatch(r"([0-9.]+)\s*(B|kB|MB|GB|KiB|MiB|GiB)",s); scale={"B":1,"kB":1000,"MB":1000000,"GB":1000000000,"KiB":1024,"MiB":1048576,"GiB":1073741824}; print(int(float(m.group(1))*scale[m.group(2)]) if m else 0)' <<<"$usage")"
    if (( current <= 0 )); then stage='memory-stats-unparseable'; kill "$driver_pid" 2>/dev/null || :; break; fi
    ((samples+=1))
    (( current > peak_bytes )) && peak_bytes=$current
    if (( current >= 7516192768 )); then
      stage='memory-ceiling'; kill "$driver_pid" 2>/dev/null || :
      break
    fi
  fi
  if (( SECONDS - load_started >= 155 )); then stage='load-watchdog'; kill "$driver_pid" 2>/dev/null || :; break; fi
  sleep 1
done
set +e
wait "$driver_pid"
driver_status=$?
set -e
driver_pid=''
unset token
if [[ "$stage" != concurrent-load || "$driver_status" -ne 0 ]]; then
  [[ "$stage" != concurrent-load ]] || stage='load-driver-failed'
  exit 1
fi
if (( samples == 0 || peak_bytes == 0 )); then stage='memory-stats-unavailable'; exit 1; fi
python3 - "$driver_report" "$out/load.json" <<'PY'
import json, pathlib, sys
x=json.loads(pathlib.Path(sys.argv[1]).read_text())
assert x.get('result') == 'PASS'
assert x.get('checks', {}).get('documentConversion') is True
assert x.get('checks', {}).get('dataProcessing') is True
assert x.get('checks', {}).get('ocr') is True
assert x.get('checks', {}).get('httpHealth') is True
assert x.get('checks', {}).get('sse') is True
safe={k:x[k] for k in ('result','mode','checks','artifacts','workload','http','durationMs') if k in x}
pathlib.Path(sys.argv[2]).write_text(json.dumps(safe,indent=2)+'\n')
PY

stage='stop-restart'
state="$(docker inspect --format '{{.State.Status}} {{.State.OOMKilled}}' "$name")"
[[ "$state" == 'running false' ]] || { stage='container-not-healthy-after-load'; exit 1; }
docker stop --time 20 "$name" >/dev/null
state="$(docker inspect --format '{{.State.Status}} {{.State.OOMKilled}}' "$name")"
[[ "$state" == 'exited false' ]] || { stage='stop-state-invalid'; exit 1; }
docker start "$name" >/dev/null
ready=false
for _ in $(seq 1 120); do
  state="$(docker inspect --format '{{.State.Status}} {{.State.OOMKilled}}' "$name" 2>/dev/null || true)"
  [[ "$state" == 'running false' ]] || { stage='restart-exit-or-oom'; exit 1; }
  if docker exec "$name" node -e "fetch('http://127.0.0.1:8799/api/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))" >/dev/null 2>&1; then ready=true; break; fi
  sleep 0.5
done
[[ "$ready" == true ]] || { stage='restart-readiness-timeout'; exit 1; }
docker exec "$name" env LOAD_WORKDIR="/tmp/${name}" node /test/test-candidate-load.mjs restart-verify >"$restart_report" 2>/dev/null
python3 - "$restart_report" "$out/restart.json" <<'PY'
import json, pathlib, sys
x=json.loads(pathlib.Path(sys.argv[1]).read_text())
assert x.get('result') == 'PASS'
safe={k:x[k] for k in ('result','mode','checks','artifacts') if k in x}
pathlib.Path(sys.argv[2]).write_text(json.dumps(safe,indent=2)+'\n')
PY
stage='complete'
exit 0
