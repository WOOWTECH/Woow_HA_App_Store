#!/usr/bin/env bash
# The smtp_* options and GENERIC_TIMEZONE in the real init-addon-config script:
#   - no smtp_host: nothing mail-related is exported (env_vars SMTP still works)
#   - smtp_host set: N8N_EMAIL_MODE=smtp plus N8N_SMTP_*, empty ones left out
#   - the password never reaches the log; no lower-case smtp_* variable leaks
#   - env_vars still win over the options
#   - config.yaml and both translations cover the new options
set -euo pipefail

ADDON_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
INIT="${ADDON_DIR}/rootfs/etc/s6-overlay/s6-rc.d/init-addon-config/run"
PYTHON="${PYTHON:-python3}"

tmp="$(mktemp -d)"
trap 'rm -rf "${tmp}"' EXIT

fail() {
    printf 'FAIL: %s\n' "$*" >&2
    exit 1
}

# run_init <case> <options JSON>: run the script, keep its log and env dir.
run_init() {
    local dir="${tmp}/$1"
    mkdir -p "${dir}/env"
    printf '%s' "$2" >"${dir}/options.json"
    env -i PATH="${PATH}" HOME="${dir}/home" OPTIONS_SOURCE="${dir}/options.json" \
        S6_ENV_DIR="${dir}/env" bash "${INIT}" >"${dir}/log"
    printf '%s' "${dir}"
}

value() { cat "$1/env/$2"; }
absent() { [[ ! -e "$1/env/$2" ]] || fail "$2 exported in case $(basename "$1")"; }

# --- defaults: no host, nothing mail-related --------------------------------
dir="$(run_init defaults '{
  "N8N_LOG_LEVEL": "info", "GENERIC_TIMEZONE": "America/New_York",
  "N8N_SECURE_COOKIE": false, "smtp_host": "", "smtp_port": 465,
  "smtp_ssl": true, "smtp_user": "", "smtp_password": "", "smtp_sender": "",
  "env_vars": []}')"
for name in N8N_EMAIL_MODE N8N_SMTP_HOST N8N_SMTP_PORT N8N_SMTP_SSL N8N_SMTP_USER \
    N8N_SMTP_PASS N8N_SMTP_SENDER; do
    absent "${dir}" "${name}"
done
[[ "$(value "${dir}" GENERIC_TIMEZONE)" == "America/New_York" ]] || fail "GENERIC_TIMEZONE not exported"
if compgen -G "${dir}/env/smtp_*" >/dev/null; then fail "lower-case smtp_* option exported"; fi

# --- host set: every value mapped, the password masked -----------------------
dir="$(run_init full '{
  "N8N_LOG_LEVEL": "info", "N8N_SECURE_COOKIE": false,
  "smtp_host": " smtp.example.test ", "smtp_port": 587, "smtp_ssl": false,
  "smtp_user": "mailer@example.test", "smtp_password": "smtp-secret-value",
  "smtp_sender": "n8n <mailer@example.test>", "env_vars": []}')"
[[ "$(value "${dir}" N8N_EMAIL_MODE)" == "smtp" ]] || fail "N8N_EMAIL_MODE is not smtp"
[[ "$(value "${dir}" N8N_SMTP_HOST)" == "smtp.example.test" ]] || fail "host not trimmed/exported"
[[ "$(value "${dir}" N8N_SMTP_PORT)" == "587" ]] || fail "port not exported"
[[ "$(value "${dir}" N8N_SMTP_SSL)" == "false" ]] || fail "ssl=false lost"
[[ "$(value "${dir}" N8N_SMTP_USER)" == "mailer@example.test" ]] || fail "user not exported"
[[ "$(value "${dir}" N8N_SMTP_PASS)" == "smtp-secret-value" ]] || fail "password not exported"
[[ "$(value "${dir}" N8N_SMTP_SENDER)" == "n8n <mailer@example.test>" ]] || fail "sender not exported"
[[ "$(stat -c '%a' "${dir}/env/N8N_SMTP_PASS")" == "600" ]] || fail "password env file is not 600"
grep -q -- 'smtp-secret-value' "${dir}/log" && fail "the SMTP password reached the log"
grep -q '    N8N_SMTP_PASS=\*\*\*\*\*\*' "${dir}/log" || fail "the SMTP password is not shown masked"
if compgen -G "${dir}/env/smtp_*" >/dev/null; then fail "lower-case smtp_* option exported"; fi

# --- host only (keys missing as well): defaults, no empty credentials --------
dir="$(run_init host-only '{"N8N_LOG_LEVEL": "info", "N8N_SECURE_COOKIE": false,
  "smtp_host": "smtp.example.test", "smtp_user": "", "env_vars": []}')"
[[ "$(value "${dir}" N8N_SMTP_PORT)" == "465" ]] || fail "port default is not 465"
[[ "$(value "${dir}" N8N_SMTP_SSL)" == "true" ]] || fail "ssl default is not true"
for name in N8N_SMTP_USER N8N_SMTP_PASS N8N_SMTP_SENDER; do absent "${dir}" "${name}"; done

# --- a blank host is no host ---------------------------------------------------
dir="$(run_init blank-host '{"N8N_LOG_LEVEL": "info", "N8N_SECURE_COOKIE": false,
  "smtp_host": "   ", "smtp_password": "x", "env_vars": []}')"
absent "${dir}" N8N_EMAIL_MODE
absent "${dir}" N8N_SMTP_PASS

# --- env_vars keep working and still win ---------------------------------------
dir="$(run_init env-vars-only '{"N8N_LOG_LEVEL": "info", "N8N_SECURE_COOKIE": false,
  "smtp_host": "", "env_vars": [{"key": "N8N_SMTP_HOST", "value": "legacy.example.test"}]}')"
[[ "$(value "${dir}" N8N_SMTP_HOST)" == "legacy.example.test" ]] || fail "env_vars SMTP host lost"
absent "${dir}" N8N_EMAIL_MODE
dir="$(run_init env-vars-win '{"N8N_LOG_LEVEL": "info", "N8N_SECURE_COOKIE": false,
  "smtp_host": "option.example.test",
  "env_vars": [{"key": "N8N_SMTP_HOST", "value": "override.example.test"}]}')"
[[ "$(value "${dir}" N8N_SMTP_HOST)" == "override.example.test" ]] || fail "env_vars no longer override"

# --- config.yaml and translations --------------------------------------------
"${PYTHON}" - "${ADDON_DIR}" <<'PY'
import pathlib
import sys

import yaml

addon = pathlib.Path(sys.argv[1])
config = yaml.safe_load((addon / "config.yaml").read_text())
schema, options = config["schema"], config["options"]
expected = {
    "smtp_host": ("str?", ""),
    "smtp_port": ("int(1,65535)", 465),
    "smtp_ssl": ("bool", True),
    "smtp_user": ("str?", ""),
    "smtp_password": ("password?", ""),
    "smtp_sender": ("str?", ""),
}
for key, (kind, default) in expected.items():
    assert schema.get(key) == kind, (key, schema.get(key))
    assert options.get(key) == default, (key, options.get(key))
# Shown by default, with n8n's own default: an install that never set it keeps
# the same time zone.
assert options["GENERIC_TIMEZONE"] == "America/New_York", options.get("GENERIC_TIMEZONE")
for lang in ("en", "zh-Hant"):
    conf = yaml.safe_load((addon / "translations" / f"{lang}.yaml").read_text())["configuration"]
    missing = sorted(set(schema) - set(conf))
    assert not missing, (lang, "untranslated options", missing)
    unknown = sorted(set(conf) - set(schema))
    assert not unknown, (lang, "translations for unknown options", unknown)
    for key, entry in conf.items():
        assert isinstance(entry.get("name"), str) and entry["name"].strip(), (lang, key)
print("config.yaml and translations cover every option")
PY

printf 'smtp options test passed\n'
