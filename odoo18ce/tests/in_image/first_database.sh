#!/usr/bin/env bash
# ==============================================================================
# Build tier: a new install opens on the login page of a finished database.
#
# One data volume, all in the image under test:
#   1. A start on empty data is stopped while it installs the first database.
#      Nothing that looks like a finished database may be left. (A kill is not
#      used: 00-postgres-init.sh holds any start after an unclean PostgreSQL
#      stop for the operator, whatever Odoo was doing.)
#   2. The next start finishes one. `/` leads to the login page, which offers
#      no database manager; `admin` signs in with the Admin Master Password
#      and not with `admin`; the modules, language, time zone, country and
#      currency are the ones a new Woow PaaS Odoo has; the self-check passes.
#   3. Another start serves the same database and creates nothing, and
#      keeps a password that was changed inside Odoo.
#   3b. After admin_passwd is changed, a start makes it the login password.
#   4. With a database that carries no marker, as an install from
#      before 0.5.0 has, a start creates nothing and keeps the manager link.
#
# supervisor_stub.py answers the Supervisor reads. The containers sit in
# 172.30.32.0/23, the network Supervisor gives add-ons, because the
# self-check is about what that address is allowed.
#
# Usage: first_database.sh <image>
# ENGINE names the container CLI (default docker). The last line is
# `first-database: ok` on a pass; a failure exits non-zero with a
# `first-database: FAIL:` line.
# ==============================================================================
set -euo pipefail

IMAGE="${1:?usage: first_database.sh <image>}"
ENGINE="${ENGINE:-docker}"
HERE="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
CONFIG="${HERE}/../../config.yaml"
LOCK="${HERE}/../../woow-addons.lock.json"
RUN="first-database-$$"
STUB="${RUN}-supervisor"
ADDRESS=172.30.33.10
# Not a port the add-on listens on; it shares the stub's network namespace.
STUB_PORT=18099
CREATED_WITHIN=1500
SERVED_WITHIN=300

say() { printf 'first-database: %s\n' "$*"; }
fail() { say "FAIL: $*"; exit 1; }

cleanup() {
    local name
    for name in "${RUN}-stopped" "${RUN}-created" "${RUN}-again" "${RUN}-password" "${RUN}-older" "${STUB}"; do
        "${ENGINE}" rm -f "${name}" >/dev/null 2>&1 || true
    done
    "${ENGINE}" volume rm -f "${RUN}" >/dev/null 2>&1 || true
    "${ENGINE}" network rm "${RUN}" >/dev/null 2>&1 || true
}
trap cleanup EXIT

start() {
    "${ENGINE}" run -d --name "$1" --no-healthcheck --network "container:${STUB}" \
        -e "SUPERVISOR_API=http://127.0.0.1:${STUB_PORT}" -e SUPERVISOR_TOKEN=stub \
        -v "${RUN}:/data" "${IMAGE}" >/dev/null
}

logs() { "${ENGINE}" logs "$1" 2>&1 | sed 's/\x1b\[[0-9;]*m//g'; }

sql() { "${ENGINE}" exec -u postgres "$1" psql -X -q -t -A -v ON_ERROR_STOP=1 -d "$2" -c "$3"; }

databases() {
    sql "$1" postgres "SELECT string_agg(datname, ' ' ORDER BY datname) FROM pg_database
        WHERE NOT datistemplate AND datname <> 'postgres'"
}

# wait_until <container> <seconds> <what> <command...>
wait_until() {
    local name=$1 deadline=$((SECONDS + $2)) what=$3
    until "${@:4}" >/dev/null 2>&1; do
        if [ "$("${ENGINE}" inspect -f '{{.State.Running}}' "${name}")" != "true" ]; then
            logs "${name}" | tail -n 60
            fail "${name} stopped before: ${what}"
        fi
        if [ "${SECONDS}" -ge "${deadline}" ]; then
            logs "${name}" | tail -n 60
            fail "${name}: not within the time limit: ${what}"
        fi
        sleep 2
    done
}

served() { "${ENGINE}" exec "$1" curl -fsS -o /dev/null --max-time 5 http://127.0.0.1:8069/web/login; }

installing() {
    [ "$(sql "$1" woow_first_setup \
        "SELECT count(*) > 3 FROM ir_module_module WHERE state = 'installed'")" = "t" ]
}

self_checked() { logs "$1" | grep "Self-check: .*the restricted tier" >/dev/null; }

# Prints what a browser gets: where `/` ends, whether the login page offers
# the database manager, and what each sign-in answers.
browse() {
    "${ENGINE}" exec -i "$1" python3 - <<'PY'
import http.cookiejar, json, re, urllib.parse, urllib.request

BASE = "http://127.0.0.1:8069"
with open("/data/options.json", encoding="utf-8") as handle:
    password = json.load(handle)["admin_passwd"]


def browser():
    return urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def sign_in(secret):
    opener = browser()
    page = opener.open(f"{BASE}/web/login", timeout=60).read().decode()
    token = re.search(r'name="csrf_token" value="([^"]+)"', page)[1]
    form = urllib.parse.urlencode({"csrf_token": token, "login": "admin", "password": secret})
    opener.open(f"{BASE}/web/login", form.encode(), timeout=120).read()
    call = urllib.request.Request(
        f"{BASE}/web/session/get_session_info", b'{"jsonrpc":"2.0","params":{}}',
        {"Content-Type": "application/json"})
    answer = json.load(opener.open(call, timeout=60)).get("result") or {}
    return f'{answer.get("username")} {answer.get("db")}' if answer.get("uid") else "refused"


front = browser().open(BASE, timeout=60)
page = front.read().decode()
print("front=" + urllib.parse.urlsplit(front.geturl()).path)
print("form=" + str('name="login"' in page and 'name="password"' in page))
print("manager=" + str("/web/database/manager" in page))
print("own=" + sign_in(password))
print("default=" + sign_in("admin"))
PY
}

# What the administrator does under Preferences; the password is on stdin.
change_in_odoo() {
    # shellcheck disable=SC2016 # expanded by the sh in the container
    "${ENGINE}" exec -i "$1" sh -c 'WOOW_ADMIN_PASSWORD="$(cat)"; export WOOW_ADMIN_PASSWORD
        s6-setuidgid odoo /usr/bin/odoo shell \
        -c /data/odoo.conf -d odoo --no-http < /usr/local/lib/admin_password.py' >/dev/null 2>&1
}

expect() {
    local what=$1 got=$2 want=$3
    [ "${got}" = "${want}" ] || fail "${what}: got '${got}', expected '${want}'"
}

say "image ${IMAGE}, engine ${ENGINE}"
"${ENGINE}" volume create "${RUN}" >/dev/null
"${ENGINE}" network create --subnet 172.30.32.0/23 "${RUN}" >/dev/null

# What Supervisor hands a new install: the defaults of config.yaml and the
# two required passwords, generated here and never printed.
"${ENGINE}" run --rm -i --no-healthcheck -v "${RUN}:/data" --entrypoint python3 "${IMAGE}" \
    - "$(cat "${CONFIG}")" <<'PY'
import json, os, secrets, sys
import yaml
options = {key: value for key, value in yaml.safe_load(sys.argv[1])["options"].items()
           if value is not None}
options["admin_passwd"] = secrets.token_urlsafe(24)
options["db_password"] = secrets.token_urlsafe(24)
os.umask(0o077)
with open("/data/options.json", "w", encoding="utf-8") as handle:
    json.dump(options, handle)
PY

"${ENGINE}" run -d --name "${STUB}" --no-healthcheck --stop-timeout 1 -v "${RUN}:/data:ro" \
    --network "${RUN}" --ip "${ADDRESS}" -e "STUB_ADDRESS=${ADDRESS}" \
    --entrypoint python3 "${IMAGE}" -c "$(cat "${HERE}/supervisor_stub.py")" "${STUB_PORT}" >/dev/null
wait_until "${STUB}" 30 "the Supervisor stub answers" \
    "${ENGINE}" exec "${STUB}" curl -fsS "http://127.0.0.1:${STUB_PORT}/addons/self/info"

# ---------- 1. Stopped while it installs ----------
start "${RUN}-stopped"
wait_until "${RUN}-stopped" "${SERVED_WITHIN}" "modules are being installed" installing "${RUN}-stopped"
expect "databases while installing" "$(databases "${RUN}-stopped")" "woow_first_setup"
"${ENGINE}" stop -t 120 "${RUN}-stopped" >/dev/null
say "stopped while installing: only the unfinished database exists"

# ---------- 2. Finished by the next start ----------
began=${SECONDS}
start "${RUN}-created"
wait_until "${RUN}-created" "${CREATED_WITHIN}" "the login page answers" served "${RUN}-created"
say "login page after $((SECONDS - began)) s"
expect "databases" "$(databases "${RUN}-created")" "odoo"
expect "browser" "$(browse "${RUN}-created" | tr '\n' ';')" \
    "front=/web/login;form=True;manager=False;own=admin odoo;default=refused;"
expect "administrator" "$(sql "${RUN}-created" odoo \
    "SELECT u.login, p.lang, p.tz FROM res_users u JOIN res_partner p ON p.id = u.partner_id
     WHERE u.id = 2")" "admin|zh_TW|Asia/Taipei"
expect "company" "$(sql "${RUN}-created" odoo \
    "SELECT n.code, c.name FROM res_company o JOIN res_partner p ON p.id = o.partner_id
     JOIN res_country n ON n.id = p.country_id JOIN res_currency c ON c.id = o.currency_id")" "TW|TWD"
wanted="$(python3 -c 'import json, sys; print(" ".join(sorted(["base", "web", *json.load(open(sys.argv[1]))["install"]])))' "${LOCK}")"
expect "modules" "$(sql "${RUN}-created" odoo \
    "SELECT string_agg(name, ' ' ORDER BY name COLLATE \"C\") FROM ir_module_module
     WHERE state = 'installed' AND name = ANY(string_to_array('${wanted}', ' '))")" "${wanted}"
# A new database starts as Odoo 18 itself does: the shipped modules wait in Apps.
shipped="$(python3 -c 'import json, sys; print(" ".join(sorted(n for s in json.load(open(sys.argv[1]))["sources"] for n in s["modules"])))' "${LOCK}")"
expect "shipped modules offered in Apps" "$(sql "${RUN}-created" odoo \
    "SELECT string_agg(name, ' ' ORDER BY name COLLATE \"C\") FROM ir_module_module
     WHERE state = 'uninstalled' AND name = ANY(string_to_array('${shipped}', ' '))")" "${shipped}"
# Apps lists a shipped module by its Traditional Chinese name before it is
# installed, when its own zh_TW.po translates the name.
named="$("${ENGINE}" exec "${RUN}-created" sh -c \
    'cd /opt/woow/addons && grep -l "ir.module.module,shortdesc:base.module_" */i18n/zh_TW.po | cut -d/ -f1 | sort | tr "\n" " "' \
    | sed 's/ $//')"
[ "$(wc -w <<<"${named}")" -ge 6 ] || fail "only these shipped modules translate their name: ${named}"
expect "shipped modules listed by their Chinese name" "$(sql "${RUN}-created" odoo \
    "SELECT string_agg(name, ' ' ORDER BY name COLLATE \"C\") FROM ir_module_module
     WHERE name = ANY(string_to_array('${shipped}', ' ')) AND coalesce(shortdesc->>'zh_TW', '') <> ''")" "${named}"
expect "modules installed that Odoo itself does not start with" "$(sql "${RUN}-created" odoo \
    "SELECT count(*) FROM ir_module_module WHERE state = 'installed'
     AND (name LIKE 'woow%' OR name IN ('mail', 'im_livechat', 'portal', 'mail_fetchmail_durable'))")" "0"
expect "demo data or unfinished modules" "$(sql "${RUN}-created" odoo \
    "SELECT count(*) FROM ir_module_module WHERE demo OR state IN ('to install', 'to upgrade')")" "0"
wait_until "${RUN}-created" 120 "the self-check passes" self_checked "${RUN}-created"
created="$(sql "${RUN}-created" postgres "SELECT oid FROM pg_database WHERE datname = 'odoo'")"
"${ENGINE}" stop -t 60 "${RUN}-created" >/dev/null
say "created: login page, sign-in, modules and Taiwan defaults are right"

# ---------- 3. Not created again ----------
start "${RUN}-again"
wait_until "${RUN}-again" "${SERVED_WITHIN}" "the login page answers" served "${RUN}-again"
expect "database after a restart" \
    "$(sql "${RUN}-again" postgres "SELECT oid FROM pg_database WHERE datname = 'odoo'")" "${created}"
if logs "${RUN}-again" | grep "Creating database" >/dev/null; then fail "a restart created a database"; fi
expect "browser after a restart" "$(browse "${RUN}-again" | tr '\n' ';')" \
    "front=/web/login;form=True;manager=False;own=admin odoo;default=refused;"
printf 'changed inside odoo' | change_in_odoo "${RUN}-again"
"${ENGINE}" restart -t 60 "${RUN}-again" >/dev/null
wait_until "${RUN}-again" "${SERVED_WITHIN}" "the login page answers" served "${RUN}-again"
expect "the setting after a change inside Odoo" "$(browse "${RUN}-again" | grep ^own=)" "own=refused"
"${ENGINE}" stop -t 60 "${RUN}-again" >/dev/null
say "restarted: the same database, nothing created, a password set inside Odoo is kept"

# ---------- 3b. A changed setting ----------
"${ENGINE}" run --rm -i --no-healthcheck -v "${RUN}:/data" --entrypoint python3 "${IMAGE}" - <<'PY'
import json, secrets
with open("/data/options.json", encoding="utf-8") as handle:
    options = json.load(handle)
options["admin_passwd"] = secrets.token_urlsafe(24)
with open("/data/options.json", "w", encoding="utf-8") as handle:
    json.dump(options, handle)
PY
start "${RUN}-password"
wait_until "${RUN}-password" "${SERVED_WITHIN}" "the login page answers" served "${RUN}-password"
expect "browser after the setting changed" "$(browse "${RUN}-password" | tr '\n' ';')" \
    "front=/web/login;form=True;manager=False;own=admin odoo;default=refused;"
say "setting changed: it is the login password now"
sql "${RUN}-password" odoo "DELETE FROM ir_config_parameter WHERE key = 'woow.first_database'"
"${ENGINE}" stop -t 60 "${RUN}-password" >/dev/null

# ---------- 4. A database from before 0.5.0 ----------
start "${RUN}-older"
wait_until "${RUN}-older" "${SERVED_WITHIN}" "the login page answers" served "${RUN}-older"
expect "databases of an older install" "$(databases "${RUN}-older")" "odoo"
if logs "${RUN}-older" | grep "Creating database" >/dev/null; then fail "an older install got a database"; fi
browse "${RUN}-older" | grep -x "manager=True" >/dev/null \
    || fail "an older install lost the database manager link"
say "older install: nothing created, database manager still offered"
say "ok"
