#!/bin/sh
# Offline check of the features option in init-addon-config/run (0.1.32): the PaaS rule for
# server.features (format feature_list). Runs the "Feature flags" block of the real script with
# stand-ins for optget, set_env and log. Cases: accepted values are normalised (blanks, upper case,
# full-width commas, repeats, empty items) and exported as OMNIGENT_FEATURES; a wrong name or more
# than 32 names stops with exit 1 and a FATAL message naming the item; empty exports nothing;
# session_orchestration stays allowed (HA has no separate switch for it, unlike PaaS).
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
SCRIPT="$ROOT/rootfs/etc/s6-overlay/s6-rc.d/init-addon-config/run"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
fail=0

sed -n '/^# --- Feature flags/,/^# --- Postgres wiring/p' "$SCRIPT" > "$TMP/block.sh"
grep -q 'set_env OMNIGENT_FEATURES' "$TMP/block.sh" || { echo "FAIL harness: no Feature flags block in init-addon-config/run; update this test"; exit 1; }
cat > "$TMP/run.sh" <<STUB
set -e
log() { echo "[init-addon-config] \$*" >&2; }
set_env() { printf '%s' "\$2" > "$TMP/\$1"; }
optget() { if [ -n "\${FEATURES_OPTION}" ]; then printf '%s' "\${FEATURES_OPTION}"; else printf '%s' "\$2"; fi; }
. "$TMP/block.sh"
STUB

# run LABEL OPTION WANT_EXIT WANT_EXPORT(- = none) [MUST_CONTAIN]
run() {
    label=$1; option=$2; want=$3; export_want=$4; must=${5:-}
    rm -f "$TMP/OMNIGENT_FEATURES"
    rc=0; FEATURES_OPTION="$option" sh "$TMP/run.sh" > "$TMP/out.log" 2>&1 || rc=$?
    got=-; [ -f "$TMP/OMNIGENT_FEATURES" ] && got=$(cat "$TMP/OMNIGENT_FEATURES")
    ok=yes
    [ "$rc" = "$want" ] || ok=no
    [ "$got" = "$export_want" ] || ok=no
    if [ -n "$must" ] && ! grep -qF -- "$must" "$TMP/out.log"; then ok=no; fi
    if [ "$ok" = yes ]; then echo "PASS $label"; else
        echo "FAIL $label: exit $rc (want $want), exported '$got' (want '$export_want'), must contain '$must'"
        sed 's/^/    | /' "$TMP/out.log"; fail=1
    fi
}

echo '== accepted values =='
run 'default value'                       ''                                   0 'usage_page,harness_install'
run 'one name'                            'usage_page'                         0 'usage_page'
run 'a disabled default'                  'usage_page,-claude_osc_status'      0 'usage_page,-claude_osc_status'
run 'blanks around names are dropped'     ' usage_page , harness_install '     0 'usage_page,harness_install'
run 'upper case becomes lower case'       'Usage_Page,HARNESS_INSTALL'         0 'usage_page,harness_install'
run 'full-width comma separates'          'usage_page，harness_install'        0 'usage_page,harness_install'
run 'repeats and empty items are dropped' 'usage_page,,usage_page,'            0 'usage_page'
run 'session_orchestration stays allowed' '-session_orchestration'             0 '-session_orchestration'
run 'a 64-character name'                 "a$(printf '%063d' 0 | tr 0 b)"      0 "a$(printf '%063d' 0 | tr 0 b)"
names32=$(i=1; while [ $i -le 32 ]; do printf 'f%s,' $i; i=$((i+1)); done)
run '32 names'                            "$names32"                           0 "${names32%,}"
run 'only separators export nothing'      ' , ，'                              0 '-'

echo '== refused values (exit 1, nothing exported) =='
run 'a space inside a name'               'usage page'                         1 '-' '「usage page」'
run 'a digit first'                       '1usage'                             1 '-' '「1usage」'
run 'a dot'                               'usage.page'                         1 '-' '「usage.page」'
run 'a double minus'                      '--usage_page'                       1 '-' '「--usage_page」'
run 'a semicolon'                         'usage_page;touch /tmp/x'            1 '-' 'FATAL'
run 'non-ASCII letters'                   'usagé'                              1 '-' '「usagé」'
run 'a 65-character name'                 "a$(printf '%064d' 0 | tr 0 b)"      1 '-' 'FATAL'
run 'the second item is named'            'usage_page,Bad-Name'                1 '-' '「bad-name」'
run '33 names'                            "${names32}f33"                      1 '-' '目前 33 個'

[ "$fail" = 0 ] && echo 'ALL PASS' || { echo 'SOME FAILED'; exit 1; }
