#!/usr/bin/env bash
# Test an already running, disposable HA smoke container. A Pi-capable image
# must prove both its inherited default and a separate OpenCode daemon boot.
set -Eeuo pipefail
primary=${1:?expected a disposable HA smoke container}

check_storage() {
  local target=$1
  # The marker is only a prefix. The random test key stays in the Node process.
  # Consume the entire log stream under pipefail, including Docker read errors.
  docker logs "$target" 2>&1 | python3 -c '
import sys
found = False
for line in sys.stdin.buffer:
    if b"sk-woow-ha-byok-" in line:
        found = True
if found:
    sys.exit("fake BYOK key leaked to container logs")
'
  # Include hidden files, ignored files, SQLite and other binary artifacts.
  # rg is part of the core contract. Only exit 1 means a complete clean scan.
  # Expand status only in the container shell.
  # shellcheck disable=SC2016
  docker exec "$target" env -u SUPERVISOR_TOKEN -u HASSIO_TOKEN sh -ceu '
    status=0
    rg --no-config --no-ignore --hidden -a -F -q -- "sk-woow-ha-byok-" /data /tmp >/dev/null 2>&1 || status=$?
    case "$status" in
      1) exit 0 ;;
      0) echo "fake BYOK key leaked to /data or /tmp" >&2 ;;
      *) echo "BYOK file scan failed" >&2 ;;
    esac
    exit 1
  '
}

run_byok() {
  local target=$1
  shift
  # No script or key on disk. Never give the probe the launcher's HA tokens.
  docker exec -i --user 1001:1001 "$target" env -u SUPERVISOR_TOKEN -u HASSIO_TOKEN \
    node --input-type=module - "$@" < tests/container-opencode-byok-e2e.mjs
}

engine=$(run_byok "$primary")
check_storage "$primary"
case "$engine" in
  opencode) exit 0 ;; # Existing core without the selector.
  pi) ;;
  *) echo 'Unknown BYOK smoke result' >&2; exit 1 ;;
esac

# docker exec cannot change the environment of the running daemon. Start
# the same image ID with an empty anonymous /data volume and loopback only.
image=$(docker inspect --format '{{.Image}}' "$primary")
rollback=$(docker run -d --platform linux/amd64 --network none -v /data \
  -e OD_BYOK_RUNTIME=opencode -e OPENCODE_PURE=1 \
  -e OPENCODE_DISABLE_AUTOUPDATE=true -e OPENCODE_DISABLE_MODELS_FETCH=true \
  -e OPENCODE_DISABLE_DEFAULT_PLUGINS=true "$image")
trap 'docker rm -fv "$rollback" >/dev/null' EXIT
for attempt in {1..90}; do
  if docker exec "$rollback" curl -fs --max-time 5 http://127.0.0.1:8099/api/health >/dev/null; then
    break
  fi
  if (( attempt == 90 )) || [[ $(docker inspect --format '{{.State.Running}}' "$rollback") != true ]]; then
    echo 'OpenCode rollback container did not become healthy' >&2
    exit 1
  fi
  sleep 1
done
result=$(run_byok "$rollback" --rollback)
[[ "$result" == opencode ]]
check_storage "$rollback"
