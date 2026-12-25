#!/usr/bin/env bash
# Boots the BUILT add-on image under a stand-in Supervisor once per log_level and checks:
#  - the container keeps running (warn used to stop it: "FATAL: Unknown log_level: warn");
#  - Headscale's config.yaml gets the chosen level, except trace, which runs as debug
#    (Headscale's own trace logs a pre-auth key in full when a node registers with it) and
#    is written back to the settings page as debug;
#  - a fake ngrok authtoken never appears in the container log (trace used to print the
#    whole options JSON through bashio::config / bashio::jq);
#  - a real node (tailscale client) registers with a pre-auth key and the key never
#    appears in the container log.
# Needs docker. Usage: bash headscale/tests/test-log-level.sh <image> [level ...]
set -euo pipefail

image=${1:?usage: test-log-level.sh <image> [level ...]}
shift
levels=("$@")
[[ ${#levels[@]} -gt 0 ]] || levels=(trace debug info warn error)

TAILSCALE_IMAGE=${TAILSCALE_IMAGE:-tailscale/tailscale:v1.90.6}
work=$(mktemp -d)
chmod 700 "${work}"
tag="woow-headscale-loglevel-$$"
cleanup() {
    docker rm -f "${tag}-app" "${tag}-sup" "${tag}-node" > /dev/null 2>&1 || true
    docker network rm "${tag}" > /dev/null 2>&1 || true
    rm -rf "${work}"
}
trap cleanup EXIT

fake_token="woowfake$(head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n')"
cat > "${work}/supervisor.py" <<'PYTHON'
import json, os
from http.server import BaseHTTPRequestHandler, HTTPServer

OPTIONS = {
    "server_url": os.environ["SERVER_URL"],
    "log_level": os.environ["LEVEL"],
    "ipv4_prefix": "100.64.0.0/10",
    "ipv6_prefix": "fd7a:115c:a1e0::/48",
    "magic_dns_base_domain": "ts.local",
    "magic_dns": True,
    "dns_nameservers": "cloudflare",
    "node_expiry": "0",
    "create_default_user": True,
    "ngrok_enabled": False,
    "ngrok_authtoken": os.environ["FAKE_TOKEN"],
    "ngrok_mode": "http",
    "ngrok_domain": "",
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/addons/self/options/config":
            data = OPTIONS
        elif self.path == "/addons/self/info":
            data = {"ingress_entry": "/api/hassio_ingress/test", "options": OPTIONS,
                    "name": "Woow Headscale VPN", "version": "test", "update_available": False}
        else:
            data = {}
        body = json.dumps({"result": "ok", "data": data}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path == "/addons/self/options":
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            with open("/work/posted.json", "wb") as posted:
                posted.write(body)
        self.do_GET()


HTTPServer(("0.0.0.0", 80), Handler).serve_forever()
PYTHON

docker network create "${tag}" > /dev/null
for level in "${levels[@]}"; do
    docker rm -f "${tag}-app" "${tag}-sup" "${tag}-node" > /dev/null 2>&1 || true
    rm -f "${work}/posted.json" "${work}/node.env"
    docker run -d --name "${tag}-sup" --network "${tag}" --network-alias supervisor \
        -e LEVEL="${level}" -e FAKE_TOKEN="${fake_token}" -e SERVER_URL="http://${tag}-app:8080" \
        -v "${work}:/work" python:3.12-alpine python -u /work/supervisor.py > /dev/null
    for _ in $(seq 1 30); do
        docker exec "${tag}-sup" wget -qO /dev/null http://127.0.0.1/ 2> /dev/null && break
        sleep 1
    done
    docker run -d --name "${tag}-app" --network "${tag}" -e SUPERVISOR_TOKEN=test "${image}" > /dev/null

    ok=false
    for _ in $(seq 1 60); do
        if docker exec "${tag}-app" curl -fs http://127.0.0.1:8080/health > /dev/null 2>&1; then
            ok=true
            break
        fi
        [[ "$(docker inspect -f '{{.State.Running}}' "${tag}-app")" == true ]] || break
        sleep 2
    done
    if ! ${ok}; then
        docker logs "${tag}-app" 2>&1 | sed "s/${fake_token}/<FAKE>/g; s/^/  log: /" >&2
        echo "FAIL: ${level}: add-on did not come up" >&2
        exit 1
    fi
    want=${level}
    [[ "${level}" != trace ]] || want=debug
    got=$(docker exec "${tag}-app" yq -r '.log.level' /etc/headscale/config.yaml)
    [[ "${got}" == "${want}" ]] || { echo "FAIL: ${level}: config.yaml log.level=${got}, want ${want}" >&2; exit 1; }
    if [[ "${level}" == trace ]]; then
        [[ -s "${work}/posted.json" ]] || { echo "FAIL: trace: settings page not set to debug" >&2; exit 1; }
        posted=$(jq -r '.options.log_level' "${work}/posted.json")
        [[ "${posted}" == debug ]] || { echo "FAIL: trace: wrote back log_level=${posted}" >&2; exit 1; }
        # read the whole log first: with pipefail, `docker logs | grep -q` fails when grep exits early (SIGPIPE)
        warned=false
        for _ in 1 2 3 4 5; do
            app_log=$(docker logs "${tag}-app" 2>&1)
            if grep -q '記錄等級 trace 改以 debug 執行' <<< "${app_log}"; then warned=true; break; fi
            sleep 1
        done
        ${warned} || { echo "FAIL: trace: no warning in the log" >&2; exit 1; }
    else
        [[ ! -e "${work}/posted.json" ]] || { echo "FAIL: ${level}: settings page must not be rewritten" >&2; exit 1; }
    fi

    # A node registers with a pre-auth key (Headscale's own trace logged it: hscontrol/auth.go TRC).
    uid=''
    for _ in $(seq 1 30); do
        uid=$(docker exec "${tag}-app" headscale users list -o json 2> /dev/null \
            | jq -r 'first(.[]? | select(.name == "default") | .id) // empty' 2> /dev/null || true)
        [[ -n "${uid}" ]] && break
        sleep 2
    done
    [[ -n "${uid}" ]] || { echo "FAIL: ${level}: default user not created" >&2; exit 1; }
    pak=$(docker exec "${tag}-app" headscale preauthkeys create --user "${uid}" --expiration 10m -o json 2> /dev/null \
        | jq -r '.key // empty')
    [[ -n "${pak}" ]] || { echo "FAIL: ${level}: could not create a pre-auth key" >&2; exit 1; }
    (umask 077; printf 'TS_AUTHKEY=%s\n' "${pak}" > "${work}/node.env")
    node="ci-node-${level}"
    docker run -d --name "${tag}-node" --network "${tag}" --env-file "${work}/node.env" \
        -e TS_USERSPACE=true -e TS_STATE_DIR=/tmp/ts -e TS_HOSTNAME="${node}" \
        -e TS_EXTRA_ARGS="--login-server=http://${tag}-app:8080" "${TAILSCALE_IMAGE}" > /dev/null
    rm -f "${work}/node.env"
    registered=false
    for _ in $(seq 1 45); do
        if docker exec "${tag}-app" headscale nodes list -o json 2> /dev/null \
            | jq -e --arg n "${node}" 'any(.[]?; .name == $n or .given_name == $n)' > /dev/null 2>&1; then
            registered=true
            break
        fi
        sleep 2
    done
    if ! ${registered}; then
        docker logs "${tag}-node" 2>&1 | sed "s/${pak}/<PAK>/g; s/^/  node: /" | tail -n 20 >&2
        echo "FAIL: ${level}: node did not register with the pre-auth key" >&2
        exit 1
    fi
    sleep 5

    logs=$(docker logs "${tag}-app" 2>&1)
    hits=$(grep -c -F "${fake_token}" <<< "${logs}" || true)
    [[ "${hits}" == 0 ]] || { echo "FAIL: ${level}: fake ngrok authtoken in the container log ${hits} times" >&2; exit 1; }
    pak_hits=$(grep -c -F "${pak}" <<< "${logs}" || true)
    [[ "${pak_hits}" == 0 ]] || { echo "FAIL: ${level}: pre-auth key in the container log ${pak_hits} times" >&2; exit 1; }
    docker exec "${tag}-app" test ! -e /tmp/options.json || { echo "FAIL: ${level}: /tmp/options.json left behind" >&2; exit 1; }
    echo "PASS: ${level}: running, config.yaml log.level=${got}, node registered, token 0 / pre-auth key 0 in the log"
    docker rm -f "${tag}-node" > /dev/null 2>&1 || true
done
