#!/usr/bin/env bash
# 記錄等級 trace 以 debug 執行（rootfs/usr/lib/woow-headscale/options.sh）。
# 不需要 docker：用假的 bashio::log.* 與假的 Supervisor 回寫，只要 jq。
# Usage: bash headscale/tests/test-options.sh
set -euo pipefail

addon_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "${work}"' EXIT

bashio::log.info() { printf 'INFO %s\n' "$*" >> "${work}/log"; }
bashio::log.warning() { printf 'WARN %s\n' "$*" >> "${work}/log"; }
# shellcheck source=/dev/null
source "${addon_dir}/rootfs/usr/lib/woow-headscale/options.sh"
patch_rc=0
woow_options_patch() { printf '%s\n' "$1" >> "${work}/patched"; return "${patch_rc}"; }

fail() { echo "FAIL: $*" >&2; exit 1; }
opts() { jq -n --arg l "$1" '{log_level: $l, ngrok_authtoken: "fake-token", ipv4_prefix: "100.64.0.0/10"}' > "${work}/options.json"; }
reset() { rm -f "${work}/log" "${work}/patched"; }

# 1. trace：以 debug 執行、寫 warning、設定頁改成 debug，其他設定不動
reset; opts trace
woow_log_level_cap "${work}/options.json"
[[ "$(jq -r .log_level "${work}/options.json")" == debug ]] || fail 'trace: must run as debug'
[[ "$(jq -r .ngrok_authtoken "${work}/options.json")" == fake-token ]] || fail 'trace: other options kept'
[[ "$(jq -r .ipv4_prefix "${work}/options.json")" == 100.64.0.0/10 ]] || fail 'trace: other options kept'
[[ "$(jq -c . "${work}/patched")" == '{"log_level":"debug"}' ]] || fail 'trace: settings page set to debug'
grep -q '^WARN 記錄等級 trace 改以 debug 執行.*pre-auth key' "${work}/log" || fail 'trace: warning'
grep -q '^INFO 設定頁的記錄等級已改成 debug' "${work}/log" || fail 'trace: info after write-back'
! grep -q fake-token "${work}/log" || fail 'token must never reach the log'

# 2. 回寫失敗：仍以 debug 執行，另寫 warning（不停機）
reset; opts trace; patch_rc=1
woow_log_level_cap "${work}/options.json"
[[ "$(jq -r .log_level "${work}/options.json")" == debug ]] || fail 'write-back failed: still debug'
grep -q '^WARN 無法把設定頁的記錄等級改成 debug' "${work}/log" || fail 'write-back failed: warning'
patch_rc=0

# 3. 其他等級：完全不動、不回寫、不寫記錄
for level in debug info warn error; do
    reset; opts "${level}"
    woow_log_level_cap "${work}/options.json"
    [[ "$(jq -r .log_level "${work}/options.json")" == "${level}" ]] || fail "${level}: must stay"
    [[ ! -e "${work}/patched" ]] || fail "${level}: must not write back"
    [[ ! -e "${work}/log" ]] || fail "${level}: must not log"
done

# 4. 真的 woow_options_patch：只合併指定的鍵，送出的是完整 options（假 curl）
unset -f woow_options_patch
# shellcheck source=/dev/null
source "${addon_dir}/rootfs/usr/lib/woow-headscale/options.sh"
curl() {
    local arg data=''
    for arg in "$@"; do [[ "${arg}" == '-X' ]] && data=post; done
    if [[ -z "${data}" ]]; then
        printf '%s' '{"result":"ok","data":{"options":{"log_level":"trace","ngrok_authtoken":"fake-token","ipv4_prefix":"100.64.0.0/10"}}}'
    else
        cat > "${work}/posted"
    fi
}
woow_options_patch '{"log_level":"debug"}' || fail 'patch: rc'
[[ "$(jq -c '.options | to_entries | map(.key + "=" + .value) | sort' "${work}/posted")" \
    == '["ipv4_prefix=100.64.0.0/10","log_level=debug","ngrok_authtoken=fake-token"]' ]] || fail 'patch: payload'
unset -f curl

echo 'PASS: options (log level cap)'
