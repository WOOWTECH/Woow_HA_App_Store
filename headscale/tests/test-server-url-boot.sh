#!/usr/bin/env bash
# Boots the BUILT add-on image with an empty server_url under a stand-in Supervisor (real bashio,
# real curl, a real Headscale database) and checks how the URL is decided (server-url.sh):
#  A. /info fails (HTTP 500): the add-on comes up on http://homeassistant.local:28080, the add-on's
#     own start (from cont-init on) logs exactly one warning about the host name and no ERROR line
#     (bashio::info.hostname used to log two), and only the fallback marker is written, not the record.
#     The base image's banner (before cont-init) also reads /info and logs its own ERROR lines when
#     /info fails; those are not this add-on's and are left out of the check.
#  B. the same container restarts and /info now answers "simon": no device has logged in yet
#     (counted in the real db.sqlite with node:sqlite), so it switches to http://simon.local:28080,
#     records it and drops the marker.
#  C. /info answers a null host name, a real node (tailscale client) logs in, then the container
#     restarts with /info answering "simon": a device uses the fallback URL, so it stays
#     http://homeassistant.local:28080 and that is recorded.
# The containers run on their own docker network (no host networking).
# Logs are read into a variable before grep: with pipefail, `docker logs | grep -q` fails when grep
# exits before docker logs has written everything (SIGPIPE).
# Needs docker. Usage: bash headscale/tests/test-server-url-boot.sh <image>
set -euo pipefail

image=${1:?usage: test-server-url-boot.sh <image>}
TAILSCALE_IMAGE=${TAILSCALE_IMAGE:-tailscale/tailscale:v1.90.6}
LEGACY='http://homeassistant.local:28080'
work=$(mktemp -d)
chmod 755 "${work}"
tag="woow-headscale-serverurl-$$"
cleanup() {
    docker rm -f "${tag}-app" "${tag}-sup" "${tag}-node" > /dev/null 2>&1 || true
    docker network rm "${tag}" > /dev/null 2>&1 || true
    rm -rf "${work}"
}
trap cleanup EXIT

cat > "${work}/supervisor.py" <<'PYTHON'
import json
from http.server import BaseHTTPRequestHandler, HTTPServer

OPTIONS = {
    "server_url": "",
    "log_level": "info",
    "ipv4_prefix": "100.64.0.0/10",
    "ipv6_prefix": "fd7a:115c:a1e0::/48",
    "magic_dns_base_domain": "ts.local",
    "magic_dns": True,
    "dns_nameservers": "cloudflare",
    "node_expiry": "0",
    "create_default_user": True,
    "ngrok_enabled": False,
    "ngrok_authtoken": "",
    "ngrok_mode": "http",
    "ngrok_domain": "",
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, data):
        body = json.dumps({"result": "ok" if code == 200 else "error", "data": data}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/info":
            mode = open("/work/info").read().strip()
            if mode == "fail":
                return self.reply(500, {})
            return self.reply(200, {"hostname": None if mode == "null" else mode, "supervisor": "test"})
        if self.path == "/addons/self/options/config":
            return self.reply(200, OPTIONS)
        if self.path == "/addons/self/info":
            return self.reply(200, {"ingress_entry": "/api/hassio_ingress/test", "options": OPTIONS,
                                    "name": "Woow Headscale VPN", "version": "test", "update_available": False})
        return self.reply(200, {})

    def do_POST(self):
        self.do_GET()


HTTPServer(("0.0.0.0", 80), Handler).serve_forever()
PYTHON

fail() { echo "FAIL: $*" >&2; docker logs "${tag}-app" 2>&1 | sed 's/^/  log: /' | tail -n 40 >&2; exit 1; }
info() { printf '%s\n' "$1" > "${work}/info"; chmod 644 "${work}/info"; }
up() { # wait until Headscale answers; $1 = how many "Configuration generation complete" lines to wait for
    for _ in $(seq 1 60); do
        boot_log=$(docker logs "${tag}-app" 2>&1 || true)
        if [[ "$(grep -c 'Configuration generation complete' <<< "${boot_log}" || true)" -ge "$1" ]] \
            && docker exec "${tag}-app" curl -fs http://127.0.0.1:8080/health > /dev/null 2>&1; then
            return 0
        fi
        [[ "$(docker inspect -f '{{.State.Running}}' "${tag}-app")" == true ]] || break
        sleep 2
    done
    fail "add-on did not come up (start $1)"
}
url() { docker exec "${tag}-app" yq -r '.server_url' /etc/headscale/config.yaml; }
record() { docker exec "${tag}-app" cat /var/lib/headscale/.woow_server_url 2> /dev/null || true; }
marker() { docker exec "${tag}-app" test -e /var/lib/headscale/.woow_server_url_fallback; }
app() { docker rm -f "${tag}-app" > /dev/null 2>&1 || true; docker run -d --name "${tag}-app" --network "${tag}" -e SUPERVISOR_TOKEN=test "${image}" > /dev/null; }

docker network create "${tag}" > /dev/null
info fail
docker run -d --name "${tag}-sup" --network "${tag}" --network-alias supervisor \
    -v "${work}:/work:ro" python:3.12-alpine python -u /work/supervisor.py > /dev/null
for _ in $(seq 1 30); do
    docker exec "${tag}-sup" wget -qO /dev/null http://127.0.0.1/ 2> /dev/null && break
    sleep 1
done

# A. /info fails
app; up 1
# from the add-on's own cont-init on (the base image banner before it reads /info too)
own() { docker logs "${tag}-app" 2>&1 | sed -n '/running \/etc\/cont-init.d\/headscale.sh/,$p'; }
logs=$(own)
[[ -n "${logs}" ]] || fail 'A: no cont-init output in the log'
[[ "$(url)" == "${LEGACY}" ]] || fail "A: server_url $(url), want ${LEGACY}"
! grep -n 'ERROR' <<< "${logs}" || fail 'A: ERROR line in the log'
[[ "$(grep -c '讀不到合格的主機名稱' <<< "${logs}")" == 1 ]] || fail 'A: want exactly one host-name warning'
[[ -z "$(record)" ]] || fail 'A: the fallback must not be recorded'
marker || fail 'A: no fallback marker'
echo "PASS A: /info fails -> ${LEGACY}, one warning, no ERROR line, marker only"

# B. restart, /info answers simon, no device yet
info simon
docker restart "${tag}-app" > /dev/null; up 2
[[ "$(url)" == 'http://simon.local:28080' ]] || fail "B: server_url $(url)"
[[ "$(record)" == 'http://simon.local:28080' ]] || fail "B: record '$(record)'"
! marker || fail 'B: marker must be gone'
logs=$(own); ! grep -q 'ERROR' <<< "${logs}" || fail 'B: ERROR line in the log'
echo "PASS B: restart with host simon and no device -> http://simon.local:28080, recorded"

# C. null host name, a device logs in, restart with simon -> stays on the fallback URL
info null
app; up 1
[[ "$(url)" == "${LEGACY}" ]] && marker || fail "C: first start server_url $(url)"
uid=''
for _ in $(seq 1 30); do
    uid=$(docker exec "${tag}-app" headscale users list -o json 2> /dev/null \
        | jq -r 'first(.[]? | select(.name == "default") | .id) // empty' 2> /dev/null || true)
    [[ -n "${uid}" ]] && break
    sleep 2
done
[[ -n "${uid}" ]] || fail 'C: default user not created'
pak=$(docker exec "${tag}-app" headscale preauthkeys create --user "${uid}" --expiration 10m -o json 2> /dev/null | jq -r '.key // empty')
[[ -n "${pak}" ]] || fail 'C: no pre-auth key'
(umask 077; printf 'TS_AUTHKEY=%s\n' "${pak}" > "${work}/node.env")
docker run -d --name "${tag}-node" --network "${tag}" --env-file "${work}/node.env" \
    -e TS_USERSPACE=true -e TS_STATE_DIR=/tmp/ts -e TS_HOSTNAME=ci-serverurl \
    -e TS_EXTRA_ARGS="--login-server=http://${tag}-app:8080" "${TAILSCALE_IMAGE}" > /dev/null
rm -f "${work}/node.env"
registered=false
for _ in $(seq 1 45); do
    if docker exec "${tag}-app" headscale nodes list -o json 2> /dev/null | jq -e 'length > 0' > /dev/null 2>&1; then
        registered=true; break
    fi
    sleep 2
done
${registered} || fail 'C: node did not register'
docker rm -f "${tag}-node" > /dev/null
info simon
docker restart "${tag}-app" > /dev/null; up 2
[[ "$(url)" == "${LEGACY}" ]] || fail "C: with a device, server_url $(url), want ${LEGACY}"
[[ "$(record)" == "${LEGACY}" ]] || fail "C: record '$(record)'"
! marker || fail 'C: marker must be gone'
logs=$(own)
grep -q '暫用時已有 1 個裝置登入' <<< "${logs}" || fail 'C: no info line about the device'
! grep -q 'ERROR' <<< "${logs}" || fail 'C: ERROR line in the log'
echo "PASS C: null host name, a device logged in, restart with simon -> stays ${LEGACY}, recorded"
echo "PASS: server_url boot (3 scenarios)"
