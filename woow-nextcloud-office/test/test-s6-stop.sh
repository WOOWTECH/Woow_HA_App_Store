#!/bin/bash
# s6 startup and stop of a BUILT image, with Collabora enabled (pipeline unattended-pipeline/224).
# Usage: test-s6-stop.sh <image>
#
# Supervisor stops an add-on with SIGTERM and SIGKILLs it after 10 s (exit 137). s6-overlay's
# stop (rc.shutdown: s6-rc -b ... change) waits for a start transition that is still running,
# so any slow step that holds s6 startup (stage2) open also holds the stop. The richdocuments
# configuration waits for coolwsd and runs a dozen occ calls; on slow hardware that took
# minutes, and every stop during it ended in 137.
#
# The test slows down only the occ calls made by the richdocuments configuration (each holds a
# PostgreSQL connection for OCC_DELAY seconds before it runs) to stand in for slow hardware and
# for `occ app:install richdocuments` on a first install, and checks:
#   1. s6 startup finishes soon after nginx is up, while richdocuments is still being configured;
#   2. a stop while such an occ call is running finishes within the Supervisor limit, exit code 0,
#      postgres shut down. Before 0.2.10 the occ call outlived its service and PostgreSQL's default
#      (smart) shutdown waited for its connection: 7.5-11.2 s on the reference boxes, often 137
#      (pipeline unattended-pipeline/312);
#   3. on the next start (no delay) richdocuments ends up enabled with the WOPI settings, and
#      a stop after that is also clean;
#   4. before that stop: port 8000 answers 404 for Collabora's admin console (0.2.11).
set -euo pipefail
IMAGE=$1
OCC_DELAY=${OCC_DELAY:-20}
NAME=nc-s6-stop-$$
work=$(mktemp -d)
trap 'docker rm -f "$NAME" >/dev/null 2>&1 || true; docker run --rm -v "$work:/w" --entrypoint rm "$IMAGE" -rf /w/data /w/share >/dev/null 2>&1 || true; rm -rf "$work"' EXIT
mkdir -p "$work/data" "$work/share"
cat > "$work/data/options.json" <<JSON
{"TZ":"UTC","NEXTCLOUD_PUBLIC_URL":"https://nextcloud.ci.invalid","HA_PUBLIC_URL":"https://ha.ci.invalid","ADMIN_USER":"ci-admin","ADMIN_PASS":"$(openssl rand -hex 16)","NEXTCLOUD_DATADIR":"/share/nextcloud","DEFAULT_PHONE_REGION":"TW","COLLABORA_ADMIN_USER":"ci-code","COLLABORA_ADMIN_PASS":"$(openssl rand -hex 16)","ENABLE_COLLABORA":true,"ENABLE_COLLABORA_ADMIN":false,"trusted_domains":[],"trusted_proxies":[]}
JSON
echo "$OCC_DELAY" > "$work/data/test-occ-delay"
# Same as the image's occ, plus a delay for calls whose parent is the richdocuments configuration.
# During the delay the call holds a database connection, as a running occ call does.
cat > "$work/occ" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
if [[ -s /data/test-occ-delay ]] && grep -q richdocuments "/proc/$PPID/cmdline" 2>/dev/null; then
  echo "test-occ: holding a database connection for $(cat /data/test-occ-delay) s" >&2
  gosu postgres psql -h /run/postgresql -d postgres -qAtc "select pg_sleep($(cat /data/test-occ-delay))" >/dev/null
fi
cd /var/www/nextcloud
exec gosu www-data php occ "$@"
SH
chmod 0755 "$work/occ"

fail() { echo "FAIL: $*" >&2; docker logs "$NAME" 2>&1 | grep -E '^s6-rc|richdocuments|^Config value|LOG:' | tail -40 >&2; exit 1; }
# s6 and add-on lines only (coolwsd's trace output is very long).
logs_since() { docker logs --since "$1" "$NAME" 2>&1 | grep -vE '^(wsd|kit|frk)-|^\|' || true; }
wait_for() { # <since> <regex> <seconds>
  local i
  for ((i = 0; i < $3; i += 2)); do
    logs_since "$1" | grep -qE "$2" && return 0
    docker inspect -f '{{.State.Running}}' "$NAME" | grep -q true || return 1
    sleep 2
  done
  return 1
}
stop_clean() { # <since> <what>
  local t0 t1 code
  t0=$(date +%s)
  docker stop -t 10 "$NAME" >/dev/null
  t1=$(date +%s)
  code=$(docker inspect -f '{{.State.ExitCode}}' "$NAME")
  echo "stop ($2): $((t1 - t0)) s, exit code $code"
  [[ "$code" != 137 ]] || { echo "FAIL: stop ($2) was SIGKILLed (exit 137): s6 did not finish stopping within 10 s" >&2; return 1; }
  [[ "$code" == 0 ]] || { echo "FAIL: stop ($2) exit code $code, expected 0" >&2; return 1; }
  logs_since "$1" | grep -q 'database system is shut down' || { echo "FAIL: stop ($2): postgres did not shut down cleanly" >&2; return 1; }
}

echo "== boot 1 (first install, richdocuments occ calls delayed ${OCC_DELAY}s each)"
since1=$(date -u +%Y-%m-%dT%H:%M:%SZ)
docker run -d --name "$NAME" --cap-add SYS_ADMIN --tmpfs /tmp -v "$work/data:/data" -v "$work/share:/share" \
  -v "$work/occ:/usr/local/bin/occ:ro" "$IMAGE" >/dev/null
wait_for "$since1" 'service svc-nginx successfully started' 900 || fail "nginx did not start"
# On failure, still stop now: the stop result is the second half of the check.
stage2=ok
wait_for "$since1" 'legacy-services successfully started' 30 || stage2=
# Stop while a richdocuments occ call is running (it starts once coolwsd answers).
wait_for "$since1" '^test-occ: holding' 300 || fail "the richdocuments configuration made no occ call"
sleep 2
stopped=ok
stop_clean "$since1" "during richdocuments configuration" || stopped=
[[ -n "$stage2" ]] || fail "s6 startup did not finish within 30 s of nginx starting (a slow step holds stage2 open)"
echo "s6 startup finished"
[[ -n "$stopped" ]] || fail "stop during richdocuments configuration was not clean"

echo "== boot 2 (no delay): richdocuments configured, then stop"
rm -f "$work/data/test-occ-delay" 2>/dev/null || docker run --rm -v "$work/data:/data" --entrypoint rm "$IMAGE" -f /data/test-occ-delay
since2=$(date -u +%Y-%m-%dT%H:%M:%SZ)
sleep 1
docker start "$NAME" >/dev/null
wait_for "$since2" 'legacy-services successfully started' 600 || fail "boot 2: s6 startup did not finish"
ok=
for _ in $(seq 1 90); do
  if docker exec "$NAME" occ app:list --output=json 2>/dev/null | jq -e '.enabled.richdocuments' >/dev/null \
     && [[ "$(docker exec "$NAME" occ config:app:get richdocuments wopi_url 2>/dev/null)" == "http://127.0.0.1:9980" ]] \
     && [[ "$(docker exec "$NAME" occ config:app:get richdocuments public_wopi_url 2>/dev/null)" == "https://nextcloud.ci.invalid" ]] \
     && [[ "$(docker exec "$NAME" occ config:app:get richdocuments wopi_callback_url 2>/dev/null)" == "https://nextcloud.ci.invalid" ]]; then
    ok=1; break
  fi
  sleep 2
done
[[ -n "$ok" ]] || fail "boot 2: richdocuments not enabled or WOPI settings wrong"
echo "richdocuments enabled, WOPI settings OK"
# 4. Collabora's admin console is not served on port 8000, the public URL, even with its own login
# (0.2.11), with leading slashes, in absolute form and hex-encoded; editing paths reach coolwsd unchanged (same status
# as asking coolwsd directly) and the editor keeps hex URLs off; with ENABLE_COLLABORA_ADMIN false
# Collabora does not accept COLLABORA_ADMIN_PASS. Status codes, plus one attribute of cool.html.
code() { docker exec "$NAME" curl -s --path-as-is -o /dev/null -w '%{http_code}' "$@"; }
ws=(-H 'Connection: Upgrade' -H 'Upgrade: websocket' -H 'Sec-WebSocket-Version: 13' -H 'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==')
admin="$(jq -r '.COLLABORA_ADMIN_USER + ":" + .COLLABORA_ADMIN_PASS' "$work/data/options.json")"
hash=$(docker exec "$NAME" curl -fsS http://127.0.0.1:9980/hosting/discovery | grep -oE '/browser/[0-9a-f]+/cool\.html' | sort -u | head -n1 | cut -d/ -f3 || true)
[[ -n "$hash" ]] || fail "no /browser/<hash>/cool.html in coolwsd's discovery"
for path in /collabora-admin/ /browser/dist/admin/admin.html "/browser/$hash/admin/admin.html" "/browser/$hash/admin/adminSettings.html" \
            /cool/getMetrics '/cool/?getMetrics' /cool/0x6765744d657472696373 /cool/0xabc/getMetrics \
            /browser/dist/cool/0x2e2e2f61646d696e/admin.html "/browser/$hash/cool/0x2e2e2f61646d696e/adminSettings.html" \
            //cool/getMetrics ///cool/getMetrics //collabora-admin/ "//browser/$hash/admin/admin.html"; do
  [[ "$(code -u "$admin" "http://127.0.0.1:8000$path")" == 404 ]] || fail "port 8000 $path is not 404"
done
for path in /cool/adminws '/cool/?adminws' /cool/0x61646d696e7773 /cool/adminws/../../hosting/discovery /cool/0x1/adminws \
            //cool/adminws //cool//adminws ///cool/adminws; do
  [[ "$(code "${ws[@]}" "http://127.0.0.1:8000$path")" == 404 ]] || fail "port 8000 $path (websocket) is not 404"
done
# The same leading slashes in absolute form (GET http://host//cool/... HTTP/1.1), over HTTP/1.0 and as POST.
[[ "$(code -u "$admin" --request-target 'http://localhost//cool/getMetrics' http://127.0.0.1:8000/)" == 404 ]] || fail "absolute-form //cool/getMetrics is not 404"
[[ "$(code "${ws[@]}" --request-target 'http://localhost//cool/adminws' http://127.0.0.1:8000/)" == 404 ]] || fail "absolute-form //cool/adminws (websocket) is not 404"
[[ "$(code -u "$admin" --http1.0 http://127.0.0.1:8000//cool/getMetrics)" == 404 ]] || fail "HTTP/1.0 //cool/getMetrics is not 404"
[[ "$(code -u "$admin" -X POST http://127.0.0.1:8000//cool/getMetrics)" == 404 ]] || fail "POST //cool/getMetrics is not 404"
# Port 8000 refuses cool/0x<hex> URIs; the editor uses them only with hexify_embedded_urls, kept off by svc-coolwsd.
page=$(docker exec "$NAME" curl -fsS "http://127.0.0.1:9980/browser/$hash/cool.html") || fail "coolwsd's cool.html did not load"
grep -qE 'data-hexify-url[[:space:]]*=[[:space:]]*"false"' <<<"$page" || fail "coolwsd's cool.html does not say data-hexify-url=\"false\""
for path in /hosting/discovery /hosting/capabilities; do
  [[ "$(code "http://127.0.0.1:8000$path")" == 200 ]] || fail "port 8000 $path is not 200"
done
for path in "/browser/$hash/admin/adminIntegratorSettings.html" "/browser/$hash/admin-bundle.js" "/browser/$hash/admin/css/admin.css"; do
  a=$(code "http://127.0.0.1:8000$path"); b=$(code "http://127.0.0.1:9980$path")
  [[ "$a" == "$b" ]] || fail "port 8000 $path: $a, coolwsd directly: $b"
done
[[ "$(code -u "$admin" http://127.0.0.1:9980/cool/getMetrics)" == 401 ]] || fail "ENABLE_COLLABORA_ADMIN is false, but Collabora accepts COLLABORA_ADMIN_PASS"
# 0.2.13: no password of the options and no Collabora admin password in the container log
# (coolconfig set prints old and new values; up to 0.2.12 init-collabora-config logged them).
# The log is read once into a variable: with pipefail, `docker logs | grep -q` can lose a match when
# grep exits early and docker logs gets SIGPIPE.
container_log="$(docker logs "$NAME" 2>&1)"
for key in ADMIN_PASS COLLABORA_ADMIN_PASS; do
  value="$(jq -r --arg k "$key" '.[$k]' "$work/data/options.json")"
  if grep -qF -- "$value" <<<"$container_log"; then fail "$key is in the container log"; fi
done
# ENABLE_COLLABORA_ADMIN is false here: the password is 64 random hex digits, logged as coolconfig's
# 'Changing value to: "<value>"' up to 0.2.12.
if grep -qE 'Changing value to: "[0-9a-f]{64}"' <<<"$container_log"; then fail "the Collabora admin password is in the container log"; fi
echo "container log: no admin password"
echo "Collabora admin console: 404 on port 8000, editing paths proxied, admin login off"
stop_clean "$since2" "after richdocuments configuration" || fail "stop after richdocuments configuration was not clean"
echo "s6 stop OK: $IMAGE"
