#!/bin/sh
# reset_pi_state must run once per request and turn itself off by saving the
# add-on's full options. The fake curl below answers like the Supervisor for
# GET /addons/self/info and POST /addons/self/options: a POSTed options object
# must hold every option config.yaml's schema requires (Supervisor's
# _check_missing_options: a list counts by its element, and only a string
# ending in "?" is optional), otherwise HTTP 400. Earlier versions POSTed only
# {"reset_pi_state": false}, were rejected, and wiped the store at every start.
set -eu
repo=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd -P)
scratch=$(mktemp -d)
trap 'chmod -R u+rwX "$scratch" 2>/dev/null; rm -rf "$scratch"' EXIT
mkdir -p "$scratch/bin"
yq -o=json '.schema' "$repo/config.yaml" | jq -c '[to_entries[]
    | select((.value | if type == "array" then .[0] else . end) as $v
             | ($v | type) != "string" or ($v | endswith("?") | not))
    | .key]' > "$scratch/required.json"
# The required options this test relies on are the ones that broke the old POST.
jq -e 'index("packages") and index("init_commands") and index("env_vars") and index("reset_pi_state")' \
    "$scratch/required.json" >/dev/null

cat > "$scratch/bin/curl" <<'FAKE'
#!/bin/sh
method=GET url=
for a in "$@"; do
    case "$a" in POST) method=POST ;; http://*) url=$a ;; esac
done
echo "$method $url" >> "$FAKE_DIR/calls"
printf '%s\n' "$*" >> "$FAKE_DIR/argv"
case "$method $url" in
    "GET http://supervisor/addons/self/info")
        [ "${FAKE_INFO:-}" = fail ] && exit 22
        jq -c '{result: "ok", data: {options: .}}' "$FAKE_DIR/options.json"
        exit 0 ;;
    "POST http://supervisor/addons/self/options")
        cat > "$FAKE_DIR/posted.json"
        if [ -n "${FAKE_POST_CODE:-}" ]; then
            printf '%s' "$FAKE_POST_CODE"
            exit 0
        fi
        if jq -e --slurpfile req "$FAKE_DIR/required.json" \
            '.options | type == "object" and (keys as $k | all($req[0][]; . as $r | $k | index($r)))' \
            "$FAKE_DIR/posted.json" >/dev/null 2>&1; then
            if [ -z "${FAKE_IGNORE_POST:-}" ]; then
                jq '.options' "$FAKE_DIR/posted.json" > "$FAKE_DIR/options.new"
                mv "$FAKE_DIR/options.new" "$FAKE_DIR/options.json"
            fi
            printf 200
        else
            printf 400
        fi
        exit 0 ;;
esac
exit 7
FAKE
chmod +x "$scratch/bin/curl"

d=$scratch/run
export PATH="$scratch/bin:$PATH" FAKE_DIR="$d"
export PI_AGENT_DATA_DIR="$d/data/pi-agent" CLAUDE_LEGACY_DIR="$d/data/claude"
export WOOW_RESET_RECEIPT="$d/data/.woow-reset-pi-state"
# The options as a user left them: a custom folder, an env var, both passwords
# set, and the reset switched on.
cat > "$scratch/options.json" <<'JSON'
{"log_level":"info","config_path":"/share/custom","packages":[],"init_commands":["echo hi"],
 "timezone":"Asia/Taipei","pi_default_provider":"","pi_default_model":"",
 "direct_password":"direct-pw-do-not-leak","anthropic_api_key":"sk-ant-do-not-leak",
 "reset_pi_state":true,"env_vars":[{"name":"FOO","value":"bar"}]}
JSON

fresh() {
    rm -rf "$d"
    mkdir -p "$d/data/pi-agent/claude" "$d/data/pi-agent/codex" "$d/data/pi-agent/sessions" \
        "$d/data/pi-agent/home/.pi" "$d/data/pi-agent/connectors/omnigent" "$d/data/claude" \
        "$d/data/vscode/User"
    echo login > "$d/data/pi-agent/auth.json"
    echo login > "$d/data/pi-agent/claude/.credentials.json"
    echo login > "$d/data/pi-agent/codex/auth.json"
    echo old-login > "$d/data/claude/.credentials.json"
    echo '{"editor.fontSize": 15}' > "$d/data/vscode/User/settings.json"
    cp "$scratch/required.json" "$d/required.json"
    cp "$scratch/options.json" "$d/options.json"
    : > "$d/calls"
    : > "$d/argv"
}
reset() { SUPERVISOR_TOKEN=${TOKEN-t} sh "$repo/rootfs/usr/local/bin/woow-reset-pi-state" "$@"; }
option() { jq -r '.reset_pi_state' "$d/options.json"; }
posts() { grep -c '^POST http://supervisor/addons/self/options$' "$d/calls" || true; }
# A new login after the reset, to see whether a later start wipes it again.
relogin() { mkdir -p "$d/data/pi-agent"; echo new-login > "$d/data/pi-agent/auth.json"; }

# The fake really is strict: the body earlier versions sent is refused.
fresh
[ "$(printf '{"options": {"reset_pi_state": false}}' | curl -sS -o /dev/null -w '%{http_code}' \
    -X POST --data-binary @- http://supervisor/addons/self/options)" = 400 ]

# Option off: nothing happens, no API call.
fresh
[ "$(reset false)" = idle ]
[ -f "$d/data/pi-agent/auth.json" ]
[ -f "$d/data/claude/.credentials.json" ]
[ ! -s "$d/calls" ]
# Option off with a receipt left by an earlier request: the receipt goes.
date > "$WOOW_RESET_RECEIPT"
[ "$(reset false)" = cleared ]
[ ! -e "$WOOW_RESET_RECEIPT" ]
[ -f "$d/data/pi-agent/auth.json" ]
[ ! -s "$d/calls" ]

# A request: the store and the 0.1.6 Claude leftover go, the option is turned
# off by saving the FULL options, the IDE settings stay.
fresh
[ "$(reset true)" = "wiped reverted" ]
[ ! -e "$d/data/pi-agent" ]
[ ! -e "$d/data/claude" ]
[ ! -e "$WOOW_RESET_RECEIPT" ]
[ -f "$d/data/vscode/User/settings.json" ]
[ "$(option)" = false ]
[ "$(posts)" = 1 ]
jq -S 'del(.reset_pi_state)' "$scratch/options.json" > "$d/before"
jq -S 'del(.reset_pi_state)' "$d/options.json" > "$d/after"
cmp -s "$d/before" "$d/after"
if grep -q 'do-not-leak' "$d/argv"; then exit 1; fi
# migrate-claude-state now has nothing to copy back into the new store.
mkdir -p "$d/data/pi-agent"
[ "$(CLAUDE_CANONICAL_DIR="$d/data/pi-agent/claude" sh "$repo/rootfs/usr/local/bin/migrate-claude-state")" = unchanged ]
[ ! -e "$d/data/pi-agent/claude/.credentials.json" ]

# The Supervisor refuses the save: the store goes once, the receipt stays, and
# later starts with the option still on do not wipe the new login.
fresh
[ "$(FAKE_POST_CODE=400 reset true)" = "wiped revert-failed" ]
[ ! -e "$d/data/pi-agent" ]
[ -e "$WOOW_RESET_RECEIPT" ]
[ "$(option)" = true ]
relogin
[ "$(FAKE_POST_CODE=400 reset true)" = "skipped revert-failed" ]
[ "$(cat "$d/data/pi-agent/auth.json")" = new-login ]
[ -e "$WOOW_RESET_RECEIPT" ]
[ "$(reset true)" = "skipped reverted" ]
[ "$(cat "$d/data/pi-agent/auth.json")" = new-login ]
[ ! -e "$WOOW_RESET_RECEIPT" ]
[ "$(option)" = false ]
[ "$(reset false)" = idle ]
# The next request after that runs again.
[ "$(reset true)" = "wiped reverted" ]
[ ! -e "$d/data/pi-agent" ]

# A 200 that did not stick, or an info call that fails, is a failure, not a
# success: the option is read back.
fresh
[ "$(FAKE_IGNORE_POST=1 reset true)" = "wiped revert-failed" ]
[ -e "$WOOW_RESET_RECEIPT" ]
[ "$(option)" = true ]
fresh
[ "$(FAKE_INFO=fail reset true)" = "wiped revert-failed" ]
[ "$(posts)" = 0 ]
[ -e "$WOOW_RESET_RECEIPT" ]

# Outside Home Assistant (no token): one wipe, no API call, no second wipe.
fresh
[ "$(TOKEN= reset true)" = "wiped no-token" ]
[ ! -e "$d/data/pi-agent" ]
[ -e "$WOOW_RESET_RECEIPT" ]
[ ! -s "$d/calls" ]
relogin
[ "$(TOKEN= reset true)" = "skipped no-token" ]
[ "$(cat "$d/data/pi-agent/auth.json")" = new-login ]

# A store that cannot be removed stops the start (exit 1) and leaves no
# receipt, so the request is not marked as done. Root ignores the permission.
if [ "$(id -u)" != 0 ]; then
    fresh
    chmod 0555 "$d/data"
    if out=$(reset true 2>/dev/null); then exit 1; fi
    chmod 0755 "$d/data"
    [ -z "$out" ]
    [ ! -e "$WOOW_RESET_RECEIPT" ]
    [ -e "$d/data/pi-agent" ]
fi

# Anything but true or false is a usage error.
if reset 2>/dev/null; then exit 1; fi
echo 'reset_pi_state: runs once per request, turns itself off with the full options, leaves no old Claude login'
