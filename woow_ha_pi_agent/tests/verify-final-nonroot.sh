#!/usr/bin/env bash
# GitHub CI only. No image build/push; owned synthetic volume, no host accounts.
set -euo pipefail
image_id=$1
context=$2
arch=$3
[[ "$image_id" =~ ^sha256:[0-9a-f]{64}$ ]]
name="ha-nonroot-${arch}-${GITHUB_RUN_ID:?}-${GITHUB_RUN_ATTEMPT:?}"
payload="$(mktemp -d "${RUNNER_TEMP:?}/ha-nonroot-${arch}.XXXXXX")"
cp "$context"/tests/ha-nonroot/* "$payload/"
cp "$context/tests/paseo-native-runtime.mjs" "$payload/"
python3 -I -B tests/timezone.test.py
# Use the default from the actual staged add-on, including on ARM runners.
jq -er '.options.timezone | select(. == "Asia/Taipei")' "$context/config.yaml" > "$payload/timezone"
chmod -R a+rX "$payload"
docker volume create "$name-data" >/dev/null
cleanup() {
  docker rm -f "$name" >/dev/null 2>&1 || true
  docker volume rm "$name-data" >/dev/null 2>&1 || true
}
trap cleanup EXIT
docker run --detach --name "$name" --network none --add-host supervisor:127.0.0.1 --memory 2g --pids-limit 256 \
  --mount "type=volume,source=$name-data,target=/data" \
  --mount "type=bind,source=${payload},target=/ha-nonroot,readonly" \
  --entrypoint /usr/bin/python3 "$image_id" -I -B /ha-nonroot/prepare.py >/dev/null
status=0
overall=0
docker exec "$name" /usr/bin/python3 -I -B /ha-nonroot/verify.py \
  > "$RUNNER_TEMP/ha-nonroot-${arch}.json" 2> "$RUNNER_TEMP/ha-nonroot-${arch}.log" || status=$?
docker logs "$name" >> "$RUNNER_TEMP/ha-nonroot-${arch}.log" 2>&1
cat "$RUNNER_TEMP/ha-nonroot-${arch}.log"
cat "$RUNNER_TEMP/ha-nonroot-${arch}.json"
# Keep ordinary seam failures, and collect restart diagnostics too. Identity,
# missing marker/health or guard failures remain a hard stop before more work.
test "$status" -eq 0 || overall=1
/usr/bin/python3 -I -c 'import json,sys; r=json.load(open(sys.argv[1])); sys.exit(0 if r["hardPrerequisitesPassed"] is True else 1)' \
  "$RUNNER_TEMP/ha-nonroot-${arch}.json"
# Restart the same container with its owned synthetic volume, without reseeding.
docker stop --time 10 "$name" >/dev/null
docker start "$name" >/dev/null
status=0
docker exec "$name" /usr/bin/python3 -I -B /ha-nonroot/verify.py \
  > "$RUNNER_TEMP/ha-nonroot-${arch}-restart.json" 2>> "$RUNNER_TEMP/ha-nonroot-${arch}.log" || status=$?
docker logs "$name" >> "$RUNNER_TEMP/ha-nonroot-${arch}.log" 2>&1
cat "$RUNNER_TEMP/ha-nonroot-${arch}-restart.json"
test "$status" -eq 0 || overall=1
/usr/bin/python3 -I - "$RUNNER_TEMP/ha-nonroot-${arch}.json" "$RUNNER_TEMP/ha-nonroot-${arch}-restart.json" <<'PY' || overall=1
import json, sys
first, second = (json.load(open(p))['prerequisites']['previewHashes'] for p in sys.argv[1:])
assert first.keys() == second.keys() and len(first) == 3
assert all(first[k] != second[k] for k in first), 'preview keys must rotate again after restart'
print('All three private preview keys changed on restart')
PY
# log_level warn is on the settings page; the base log-level oneshot used to stop the container on it
# ("FATAL: Unknown log_level: warn"). Boot once more with warn: still running, pi-web gets LOG_LEVEL=warn.
docker exec "$name" /usr/bin/python3 -I -c 'import json,pathlib; p=pathlib.Path("/data/options.json"); o=json.loads(p.read_text()); o["log_level"]="warn"; p.write_text(json.dumps(o))'
docker stop --time 10 "$name" >/dev/null
docker start "$name" >/dev/null
warn_ok=false
for _ in $(seq 1 90); do
  [[ "$(docker inspect -f '{{.State.Running}}' "$name")" == true ]] || break
  # pi-web/run exports LOG_LEVEL and execs pi-agent-as-user -> runtime start -> node launch.mjs (pi-web);
  # nothing else sets LOG_LEVEL=warn. Read /proc with python: no pgrep dependency, no self-match.
  # As uid 1000: pi-web runs as 1000 and root without CAP_SYS_PTRACE cannot read another uid's environ.
  if docker exec -u 1000 "$name" /usr/bin/python3 -I -c '
import pathlib, sys
for d in pathlib.Path("/proc").glob("[0-9]*"):
    try:
        cmd = (d / "cmdline").read_bytes()
        env = (d / "environ").read_bytes().split(b"\0")
    except OSError:
        continue
    if cmd.split(b"\0")[0].rsplit(b"/", 1)[-1] == b"node" and b"LOG_LEVEL=warn" in env:
        sys.exit(0)
sys.exit(1)'; then
    warn_ok=true
    break
  fi
  sleep 2
done
docker logs "$name" >> "$RUNNER_TEMP/ha-nonroot-${arch}.log" 2>&1
if $warn_ok && ! docker logs "$name" 2>&1 | grep -q 'Unknown log_level'; then
  echo 'log_level warn: container running, pi-web LOG_LEVEL=warn'
else
  echo 'FAIL: log_level warn did not boot (see ha-nonroot log)' >&2
  overall=1
fi
exit "$overall"
