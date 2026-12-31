#!/bin/sh
# Offline check of the "Base URL" block in init-addon-config/run (pipeline simon-shipping/414).
#
# An empty base_url means http://<host name>.local:8000, with the host name the Supervisor reports
# (GET /info, .data.hostname). The official image's host is "homeassistant", so it gets the same URL as
# 0.1.33 and earlier; a brand box renamed to "simon" gets http://simon.local:8000. When the host name
# cannot be read, or is not a valid name, the add-on falls back to http://homeassistant.local:8000 with a
# WARNING and keeps starting. A value set on the Configuration tab is used as it is, without a Supervisor call.
#
# The real script reads fixed paths, so this runs a copy whose paths point into a temp directory and which
# keeps only the helpers and the Base URL block. A stand-in curl plays the Supervisor.
#
# Red proof: the same harness run against the 0.1.33 block (rebuilt from the current one) must fail the
# renamed-host case.
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
SCRIPT="$ROOT/rootfs/etc/s6-overlay/s6-rc.d/init-addon-config/run"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
fail=0

# Copy: helpers (everything before "Admin identity") + the Base URL block (up to "Native MCP public URL").
cut_script() { # out_file [source]
    src=${2:-$SCRIPT}
    sed -e "s#^OPTIONS_FILE=.*#OPTIONS_FILE=$TMP/options.json#" \
        -e "s#^CONFIG_ENV=.*#CONFIG_ENV=$TMP/omnigent.env#" \
        -e "s#^S6_ENV_DIR=.*#S6_ENV_DIR=$TMP/s6env#" \
        -e "s#^PG_VERSION_FILE=.*#PG_VERSION_FILE=$TMP/PG_VERSION#" \
        -e "s#^SUPERVISOR_URL=.*#SUPERVISOR_URL=http://supervisor.test#" \
        "$src" | sed -e '/^# --- Admin identity/,/^# --- Base URL/{/^# --- Base URL/!d}' -e '/^# --- Native MCP public URL/,$d' > "$1"
    grep -q 'set_env OMNIGENT_ACCOUNTS_BASE_URL' "$1" || { echo "FAIL harness: the Base URL block is not in the copied part; update this test"; exit 1; }
    ! grep -q 'OMNIGENT_ADMIN_PASSWORD' "$1" || { echo "FAIL harness: the admin block was not cut out; update this test"; exit 1; }
}

mkdir -p "$TMP/supbin"
cat > "$TMP/supbin/curl" <<'STUB'
#!/bin/sh
printf '%s\n' "$@" > "$CURL_ARGS"
[ "${CURL_EXIT:-0}" = 0 ] || exit "$CURL_EXIT"
printf '%s' "$CURL_OUT"
STUB
chmod +x "$TMP/supbin/curl"

# run LABEL COPY OPTIONS_JSON WANT_URL [MUST_CONTAIN]
# Knobs: HOSTNAME_JSON (the /info answer body), CURL_EXIT, TOKEN (default a test token, '' = none),
# SOCK (SUPERVISOR_SOCKET), CALLED=yes|no.
run() {
    label=$1; copy=$2; options=$3; want=$4; must=${5:-}
    rm -rf "$TMP/s6env" "$TMP/omnigent.env" "$TMP/curl.args"
    printf '%s' "$options" > "$TMP/options.json"
    rc=0; env PATH="$TMP/supbin:$PATH" SUPERVISOR_TOKEN="${TOKEN-test-token}" SUPERVISOR_SOCKET="${SOCK:-}" \
        CURL_EXIT="${CURL_EXIT:-0}" CURL_OUT="${HOSTNAME_JSON:-}" CURL_ARGS="$TMP/curl.args" \
        sh "$copy" > "$TMP/out.log" 2>&1 || rc=$?
    got=$(cat "$TMP/s6env/OMNIGENT_ACCOUNTS_BASE_URL" 2>/dev/null || true)
    sourced=$(sh -c '. "$1"; printf "%s" "$OMNIGENT_ACCOUNTS_BASE_URL"' _ "$TMP/omnigent.env" 2>/dev/null || true)
    called=no; [ -e "$TMP/curl.args" ] && called=yes
    ok=yes
    [ "$rc" = 0 ] || ok=no
    [ "$got" = "$want" ] || ok=no
    [ "$sourced" = "$want" ] || ok=no
    if [ -n "$must" ] && ! grep -qF -- "$must" "$TMP/out.log"; then ok=no; fi
    if [ -n "${CALLED:-}" ] && [ "$called" != "$CALLED" ]; then ok=no; fi
    if [ "$ok" = yes ]; then
        echo "PASS $label"
    else
        echo "FAIL $label: exit $rc; got '$got' (sourced '$sourced'), want '$want'; must contain '$must'; Supervisor called: $called (want ${CALLED:-either})"
        sed 's/^/    | /' "$TMP/out.log"
        fail=1
    fi
}
info() { printf '{"result":"ok","data":{"hostname":%s,"supervisor":"2026.12.0"}}' "$1"; }

cut_script "$TMP/current.sh"
LEGACY=http://homeassistant.local:8000

echo "== empty base_url: the host name the Supervisor reports =="
HOSTNAME_JSON=$(info '"homeassistant"') CALLED=yes run 'official host: same URL as 0.1.33' "$TMP/current.sh" '{"base_url":""}' "$LEGACY"
check_info() { grep -qx 'http://supervisor.test/info' "$TMP/curl.args" && grep -qx 'Authorization: Bearer test-token' "$TMP/curl.args"; }
if check_info; then echo "PASS GET /info with the token"; else echo "FAIL GET /info with the token"; fail=1; fi
HOSTNAME_JSON=$(info '"simon"')    CALLED=yes run 'renamed brand host'        "$TMP/current.sh" '{"base_url":""}' http://simon.local:8000 'http://simon.local:8000'
HOSTNAME_JSON=$(info '"Woowtech"') CALLED=yes run 'host name is lower-cased'  "$TMP/current.sh" '{"base_url":""}' http://woowtech.local:8000
HOSTNAME_JSON=$(info '"apporo"')   CALLED=yes run 'missing key counts as empty' "$TMP/current.sh" '{}'             http://apporo.local:8000
HOSTNAME_JSON=$(info '"apporo"')   CALLED=yes run 'null counts as empty'      "$TMP/current.sh" '{"base_url":null}' http://apporo.local:8000
python3 -c 'import socket, sys; socket.socket(socket.AF_UNIX).bind(sys.argv[1])' "$TMP/supervisor.sock"
TOKEN='' SOCK="$TMP/supervisor.sock" HOSTNAME_JSON=$(info '"simon"') CALLED=yes run 'over the Supervisor socket, no token' "$TMP/current.sh" '{"base_url":""}' http://simon.local:8000
if grep -qx -- --unix-socket "$TMP/curl.args" && grep -qx 'http://localhost/info' "$TMP/curl.args" && ! grep -q Authorization "$TMP/curl.args"; then
    echo "PASS socket: GET /info over the Unix socket"; else echo "FAIL socket: GET /info over the Unix socket"; fail=1; fi

echo "== no usable host name: fall back with a warning, keep starting =="
CURL_EXIT=22 CALLED=yes run 'the Supervisor refuses'        "$TMP/current.sh" '{"base_url":""}' "$LEGACY" 'WARNING: base_url is empty'
TOKEN='' CALLED=no       run 'no token and no socket'         "$TMP/current.sh" '{"base_url":""}' "$LEGACY" 'WARNING: base_url is empty'
for bad in 'null' '""' '"bad_name"' '"-simon"' '"a.b"' '"x y"'; do
    HOSTNAME_JSON=$(info "$bad") run "host name $bad"           "$TMP/current.sh" '{"base_url":""}' "$LEGACY" 'WARNING: base_url is empty'
done
HOSTNAME_JSON='not json' run 'an answer that is not JSON'     "$TMP/current.sh" '{"base_url":""}' "$LEGACY" 'WARNING: base_url is empty'

echo "== a value set on the Configuration tab is used as it is =="
HOSTNAME_JSON=$(info '"simon"') CALLED=no run 'explicit https URL' "$TMP/current.sh" '{"base_url":"https://omni.example.com"}' https://omni.example.com
HOSTNAME_JSON=$(info '"simon"') CALLED=no run 'explicit LAN IP'    "$TMP/current.sh" '{"base_url":"http://192.168.2.25:8000"}' http://192.168.2.25:8000

echo "== red proof: the 0.1.33 block ignores the host name =="
awk '
    /^# --- Base URL/ { print; print "BASE_URL=\"$(optget base_url '"''"')\""; print "if [ -z \"${BASE_URL}\" ]; then"; print "    BASE_URL=\"http://homeassistant.local:8000\""; print "fi"; print "set_env OMNIGENT_ACCOUNTS_BASE_URL \"${BASE_URL}\""; skip=1; next }
    /^# --- Native MCP public URL/ { skip=0 }
    !skip { print }
' "$SCRIPT" > "$TMP/old-run"
cut_script "$TMP/old.sh" "$TMP/old-run"
before=$fail
HOSTNAME_JSON=$(info '"simon"') run 'RED (expected FAIL): 0.1.33 on a renamed host' "$TMP/old.sh" '{"base_url":""}' http://simon.local:8000 > "$TMP/red.log"
if [ "$fail" = 1 ] && [ "$before" = 0 ] && grep -q '^FAIL RED' "$TMP/red.log"; then
    fail=0; echo "PASS red proof: the 0.1.33 block fails the renamed-host case"
elif [ "$before" = 1 ]; then
    : # already failing above; keep it failed
else
    echo "FAIL red proof: the 0.1.33 block passed the renamed-host case"; fail=1
fi

[ "$fail" = 0 ] && echo "ALL PASS" || { echo "SOME FAILED"; exit 1; }
