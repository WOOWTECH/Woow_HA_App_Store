#!/usr/bin/env bash
# Runs the BUILT add-on image's real log-level oneshot (base-addon-log-level) and
# then reads the options the way the services do, under a stand-in Supervisor,
# once per log_level. Checks (0.1.9):
#  - a fake auth_key never appears in the output (at trace, bashio::config used to
#    hand the whole options JSON to bashio::jq, which traced it: auth_key in the log);
#  - trace and all stop at bashio DEBUG, and bashio::debug stays true at debug and
#    trace, so tailscaled still logs in full (tailscaled/run).
# Needs docker. Usage: bash tailscale/tests/test-log-level.sh <image> [level ...]
set -euo pipefail

image=${1:?usage: test-log-level.sh <image> [level ...]}
shift
levels=("$@")
[[ ${#levels[@]} -gt 0 ]] || levels=(trace all debug info notice warning error fatal)

work=$(mktemp -d)
tag="woow-tailscale-loglevel-$$"
cleanup() {
    docker rm -f "${tag}-sup" > /dev/null 2>&1 || true
    docker network rm "${tag}" > /dev/null 2>&1 || true
    rm -rf "${work}"
}
trap cleanup EXIT

fail() {
    printf 'FAIL: %s\n' "$*" >&2
    exit 1
}

fake_key="tskey-auth-woowfake$(head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n')"

cat > "${work}/supervisor.py" <<'PYTHON'
import json, os
from http.server import BaseHTTPRequestHandler, HTTPServer

OPTIONS = {
    "accept_dns": True,
    "accept_routes": True,
    "advertise_exit_node": True,
    "advertise_connector": True,
    "advertise_routes": ["local_subnets"],
    "hostname": "",
    "log_level": os.environ["LEVEL"],
    "login_server": "http://127.0.0.1:9",
    "auth_key": os.environ["FAKE_KEY"],
    "no_logs": True,
    "share_homeassistant": "disabled",
    "share_on_port": 443,
    "snat_subnet_routes": True,
    "stateful_filtering": False,
    "tags": [],
    "taildrop": True,
    "userspace_networking": True,
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/addons/self/options/config":
            data = OPTIONS
        else:
            data = {}
        body = json.dumps({"result": "ok", "data": data}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_POST = do_GET


HTTPServer(("0.0.0.0", 80), Handler).serve_forever()
PYTHON

# What the services do with the options (post-tailscaled, tailscaled, stage2_hook):
# read them through bashio::config, then branch on bashio::debug.
cat > "${work}/probe.sh" <<'PROBE'
set -euo pipefail
script=$(echo /package/admin/s6-overlay-*/etc/s6-rc/scripts/base-addon-log-level)
mkdir -p /var/run/s6/container_environment
bashio "${script}"
LOG_LEVEL=$(cat /var/run/s6/container_environment/LOG_LEVEL)
export LOG_LEVEL
echo "PROBE LOG_LEVEL=${LOG_LEVEL}"
cat > /tmp/probe <<'INNER'
auth_key=$(bashio::config 'auth_key')
[[ -n "${auth_key}" && "${auth_key}" != null ]] || bashio::exit.nok "auth_key not read"
bashio::config.true "accept_dns" || true
bashio::config.has_value "hostname" || true
login_server=$(bashio::config "login_server")
tags=$(bashio::config "tags | join(\",\")")
if bashio::debug; then echo "PROBE debug=on"; else echo "PROBE debug=off"; fi
INNER
bashio /tmp/probe
PROBE

declare -A want_level=([trace]=6 [all]=6 [debug]=6 [info]=5 [notice]=4 [warning]=3 [error]=2 [fatal]=1)
declare -A want_debug=([trace]=on [all]=on [debug]=on [info]=off [notice]=off [warning]=off [error]=off [fatal]=off)

docker network create "${tag}" > /dev/null
for level in "${levels[@]}"; do
    docker rm -f "${tag}-sup" > /dev/null 2>&1 || true
    docker run -d --name "${tag}-sup" --network "${tag}" --network-alias supervisor \
        -e LEVEL="${level}" -e FAKE_KEY="${fake_key}" \
        python:3.12-alpine python -u -c "$(cat "${work}/supervisor.py")" > /dev/null
    for _ in $(seq 1 30); do
        docker exec "${tag}-sup" wget -qO /dev/null http://127.0.0.1/ 2> /dev/null && break
        sleep 1
    done

    # Scripts go in through -c / stdin, not bind mounts, so the test also runs where
    # the docker daemon does not share this file system (e.g. a HAOS SSH add-on).
    out=$(docker run --rm -i --network "${tag}" -e SUPERVISOR_TOKEN=test \
        --entrypoint /bin/bash "${image}" -s < "${work}/probe.sh" 2>&1) || {
        sed "s/${fake_key}/<FAKE>/g; s/^/  out: /" <<< "${out}" >&2
        fail "${level}: the probe failed"
    }
    hits=$(grep -c -F "${fake_key}" <<< "${out}" || true)
    [[ "${hits}" == 0 ]] || fail "${level}: fake auth_key in the output ${hits} times"
    got_level=$(sed -n 's/^PROBE LOG_LEVEL=//p' <<< "${out}")
    [[ "${got_level}" == "${want_level[${level}]}" ]] || fail "${level}: bashio level ${got_level}, want ${want_level[${level}]}"
    got_debug=$(sed -n 's/^PROBE debug=//p' <<< "${out}")
    [[ "${got_debug}" == "${want_debug[${level}]}" ]] || fail "${level}: bashio::debug ${got_debug}, want ${want_debug[${level}]}"
    echo "PASS: ${level}: bashio level ${got_level}, bashio::debug ${got_debug}, auth_key in output 0"
done
