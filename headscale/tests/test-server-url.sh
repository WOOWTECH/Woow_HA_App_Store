#!/usr/bin/env bash
# 伺服器 URL 留空（或是 0.1.9 以前的預設值）時用這台的主機名稱，並在有裝置之前
# 決定下來（rootfs/usr/lib/woow-headscale/server-url.sh）。
# 不需要 docker：用假的 bashio::log.*／bashio::exit.nok、假的主機名稱與假的裝置數，只要 jq。
# 真的 bashio、curl 與 Headscale 資料庫：tests/test-server-url-boot.sh。
# Usage: bash headscale/tests/test-server-url.sh
set -euo pipefail

addon_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "${work}"' EXIT

bashio::log.info() { printf 'INFO %s\n' "$*" >> "${work}/log"; }
bashio::log.warning() { printf 'WARN %s\n' "$*" >> "${work}/log"; }
bashio::exit.nok() { printf 'NOK %s\n' "$*" >> "${work}/log"; exit 1; }
# shellcheck source=/dev/null
source "${addon_dir}/rootfs/usr/lib/woow-headscale/server-url.sh"
# 主機名稱（Supervisor /info）：host_rc≠0 模擬讀不到。裝置數：nodes_rc≠0 模擬數不出來。
host='homeassistant'; host_rc=0; nodes=0; nodes_rc=0
woow_server_url_hostname() { [[ "${host_rc}" == 0 ]] || return 1; printf '%s' "${host}"; }
woow_server_url_nodes() { [[ "${nodes_rc}" == 0 ]] || return 1; printf '%s' "${nodes}"; }
# 寫不進去／刪不掉（唯讀的 /data）：fail_mv／fail_rm 是要失敗的檔名（basename，空白分隔）
fail_mv=''; fail_rm=''
mv() { local dst=${!#}; [[ " ${fail_mv} " != *" ${dst##*/} "* ]] || return 1; command mv "$@"; }
rm() { local f; for f in "$@"; do [[ "${f}" == -* || " ${fail_rm} " != *" ${f##*/} "* ]] || return 1; done; command rm "$@"; }

LEGACY='http://homeassistant.local:28080'
passed=0
fail() { echo "FAIL: $*" >&2; exit 1; }
pass() { passed=$((passed + 1)); }
# opts <server_url JSON value>：其他設定照預設，帶一個 token 確認不會進記錄
opts() { jq -n --argjson v "$1" '{server_url: $v, magic_dns_base_domain: "ts.local", ngrok_authtoken: "fake-token"} | with_entries(select(.value != "__absent__"))' > "${work}/options.json"; }
reset() { rm -rf "${work}/data" "${work}/log" "${work}/config.yaml"; mkdir -p "${work}/data"; host='homeassistant'; host_rc=0; nodes=0; nodes_rc=0; fail_mv=''; fail_rm=''; }
resolve() { ( woow_server_url "${work}/options.json" "${work}/data" "${work}/config.yaml" ); }
start() { opts "${1:-\"\"}"; resolve; }   # 一次啟動：設定頁的值不變（Supervisor 每次重寫 options.json）
got() { jq -r '.server_url' "${work}/options.json"; }
locked() { cat "${work}/data/.woow_server_url" 2>/dev/null || true; }
marked() { [[ -e "${work}/data/.woow_server_url_fallback" ]]; }
db() { : > "${work}/data/db.sqlite"; }
warns() { grep -c '^WARN' "${work}/log" || true; }

# 1. 全新安裝、留空、官方機（主機名稱 homeassistant）：和 0.1.9 的預設值完全相同
reset; start
[[ "$(got)" == "${LEGACY}" ]] || fail "empty on homeassistant: got $(got)"
[[ "$(locked)" == "${LEGACY}" ]] || fail 'empty on homeassistant: record'
! marked || fail 'empty on homeassistant: no marker'
pass

# 2. 全新安裝、留空、品牌機（主機名稱 simon）
reset; host='simon'; start
[[ "$(got)" == 'http://simon.local:28080' ]] || fail "empty on simon: got $(got)"
[[ "$(locked)" == 'http://simon.local:28080' ]] || fail 'empty on simon: record'
grep -q '^INFO .*http://simon.local:28080' "${work}/log" || fail 'empty on simon: info line'
[[ "$(warns)" == 0 ]] || fail 'empty on simon: no warning'
pass

# 3. 出貨備份還原到品牌機：設定頁存的是 0.1.9 的預設值、data 已清空 → 也用主機名稱
reset; host='simon'; start "\"${LEGACY}\""
[[ "$(got)" == 'http://simon.local:28080' ]] || fail "legacy on fresh simon: got $(got)"
pass

# 4. 欄位不存在、null、只有空白也算留空
for v in '"__absent__"' 'null' '"   "'; do
    reset; host='woowtech'; start "${v}"
    [[ "$(got)" == 'http://woowtech.local:28080' ]] || fail "value ${v}: got $(got)"
done
pass

# 5. 主機名稱大小寫：mDNS 不分大小寫，寫成小寫
reset; host='Simon'; start
[[ "$(got)" == 'http://simon.local:28080' ]] || fail "upper-case host: got $(got)"
pass

# 6. 資料庫建立後主機名稱改了：沿用第一次的值，裝置不必重新登入
reset; host='simon'; start; db
host='apporo'; start
[[ "$(got)" == 'http://simon.local:28080' ]] || fail "renamed after db: got $(got)"
start "\"${LEGACY}\""
[[ "$(got)" == 'http://simon.local:28080' ]] || fail "renamed after db, legacy value: got $(got)"
pass

# 7. 第一次啟動沒成功（還沒有資料庫）：還可以跟著主機名稱改
reset; host='simon'; start
host='apporo'; start
[[ "$(got)" == 'http://apporo.local:28080' ]] || fail "no db yet: got $(got)"
[[ "$(locked)" == 'http://apporo.local:28080' ]] || fail 'no db yet: record'
pass

# 8. 0.1.9 以前就裝好的（有資料庫、沒有記錄檔、沒有暫用標記）：不論主機名稱，沿用 homeassistant.local
for v in '""' "\"${LEGACY}\"" '"__absent__"'; do
    reset; db; host='simon'; start "${v}"
    [[ "$(got)" == "${LEGACY}" ]] || fail "existing install ${v}: got $(got)"
    [[ "$(locked)" == "${LEGACY}" ]] || fail "existing install ${v}: record"
    host='apporo'; start "${v}"
    [[ "$(got)" == "${LEGACY}" ]] || fail "existing install ${v}, second start: got $(got)"
done
pass

# 9. 設定頁填的值（去掉前後空白）照用，不論有沒有資料庫、主機名稱是什麼；
#    還沒有資料庫時記下主機名稱的網址，已有資料庫時不寫記錄檔
for withdb in no yes; do
    reset; [[ "${withdb}" == yes ]] && db
    host='simon'; start '"  https://vpn.example.com  "'
    [[ "$(got)" == 'https://vpn.example.com' ]] || fail "explicit (db ${withdb}): got '$(got)'"
    want_record='http://simon.local:28080'; [[ "${withdb}" == yes ]] && want_record=''
    [[ "$(locked)" == "${want_record}" ]] || fail "explicit (db ${withdb}): record '$(locked)'"
done
reset; start '"http://192.168.2.25:28080"'
[[ "$(got)" == 'http://192.168.2.25:28080' ]] || fail "explicit IP: got $(got)"
pass

# 10. 讀不到主機名稱或不是合格的名稱：這次暫用 homeassistant.local，一行 warning，不停機，
#     不寫記錄檔、改寫暫用標記
for bad in rc '' 'bad_name' '-simon' 'a.b' 'x y' "$(printf 'x%.0s' {1..64})"; do
    reset
    if [[ "${bad}" == rc ]]; then host_rc=1; else host="${bad}"; fi
    start
    [[ "$(got)" == "${LEGACY}" ]] || fail "bad host '${bad}': got $(got)"
    [[ "$(warns)" == 1 ]] && grep -q '^WARN 讀不到合格的主機名稱' "${work}/log" || fail "bad host '${bad}': one warning"
    [[ -z "$(locked)" ]] || fail "bad host '${bad}': must not record the fallback"
    marked || fail "bad host '${bad}': marker"
done
pass

# 11. 暫用之後：資料庫建立了、還沒有裝置，下次讀得到主機名稱 → 改用主機名稱並記下
reset; host_rc=1; start; db
host_rc=0; host='simon'; nodes=0; start
[[ "$(got)" == 'http://simon.local:28080' ]] || fail "fallback then host, no nodes: got $(got)"
[[ "$(locked)" == 'http://simon.local:28080' ]] || fail 'fallback then host: record'
! marked || fail 'fallback then host: marker removed'
host='apporo'; start
[[ "$(got)" == 'http://simon.local:28080' ]] || fail "fallback then host, later rename: got $(got)"
pass

# 12. 暫用期間已有裝置登入 → 固定用暫用的值（裝置正在用它），移除標記
reset; host_rc=1; start; db
host_rc=0; host='simon'; nodes=2; start
[[ "$(got)" == "${LEGACY}" ]] || fail "fallback with nodes: got $(got)"
[[ "$(locked)" == "${LEGACY}" ]] || fail 'fallback with nodes: record'
! marked || fail 'fallback with nodes: marker removed'
pass

# 13. 暫用期間還是讀不到主機名稱、或數不出裝置數 → 照舊暫用，標記留著
reset; host_rc=1; start; db; start
[[ "$(got)" == "${LEGACY}" ]] && marked && [[ -z "$(locked)" ]] || fail 'fallback twice'
reset; host_rc=1; start; db
host_rc=0; host='simon'; nodes_rc=1; rm -f "${work}/log"; start
[[ "$(got)" == "${LEGACY}" ]] && marked && [[ -z "$(locked)" ]] || fail 'fallback, nodes unknown'
grep -q '^WARN 數不出已登入的裝置數' "${work}/log" || fail 'fallback, nodes unknown: warning'
pass

# 14. 記錄檔損壞（有資料庫、沒有標記）：warning，依序用上次的 config.yaml、目前的主機名稱、0.1.9 的預設值
for junk in 'garbage' '' 'http://'; do
    reset; db; printf '%s' "${junk}" > "${work}/data/.woow_server_url"; host='simon'; nodes=1; start
    [[ "$(got)" == 'http://simon.local:28080' ]] || fail "bad record '${junk}': got $(got)"
    grep -q '^WARN 記錄的伺服器 URL 不是合格的網址' "${work}/log" || fail "bad record '${junk}': warning"
    [[ "$(locked)" == 'http://simon.local:28080' ]] || fail "bad record '${junk}': record rewritten"
done
for quoted in '"http://woowtech.local:28080"' 'http://woowtech.local:28080'; do
    reset; db; printf 'garbage' > "${work}/data/.woow_server_url"; host='simon'; nodes=3
    printf '# x\nserver_url: %s\nlisten_addr: 0.0.0.0:8080\n' "${quoted}" > "${work}/config.yaml"
    start
    [[ "$(got)" == 'http://woowtech.local:28080' ]] || fail "bad record, previous config ${quoted}: got $(got)"
    [[ "$(locked)" == 'http://woowtech.local:28080' ]] || fail "bad record, previous config ${quoted}: record"
done
# ngrok 開著時上次的 config.yaml 是 ngrok 網址，不採用
reset; db; printf 'garbage' > "${work}/data/.woow_server_url"; host='simon'; nodes=3
printf 'server_url: "https://abc.ngrok-free.app"\n' > "${work}/config.yaml"
opts '""'; jq '.ngrok_enabled = true' "${work}/options.json" > "${work}/o" && command mv "${work}/o" "${work}/options.json"; resolve
[[ "$(got)" == 'http://simon.local:28080' ]] || fail "bad record, ngrok: got $(got)"
reset; db; printf 'garbage' > "${work}/data/.woow_server_url"; host_rc=1; nodes=3; start
[[ "$(got)" == "${LEGACY}" ]] || fail "bad record, nothing else: got $(got)"
pass

# 15. 記錄檔寫不進去：不用沒記下的網址（0.1.9 的預設值，沒有記錄檔時下次也是它），寫 warning，不停機
reset; host='simon'; fail_mv='.woow_server_url'; start
[[ "$(got)" == "${LEGACY}" ]] || fail "unsaved derive: got $(got)"
grep -q '^WARN 無法記下 http://simon.local:28080，伺服器 URL 這次暫用' "${work}/log" || fail 'unsaved derive: warning'
marked || fail 'unsaved derive: marker'
# 之後一直寫不進去也刪不掉：資料庫建立後仍是 0.1.9 的預設值
db; fail_rm='.woow_server_url_fallback'; start
[[ "$(got)" == "${LEGACY}" ]] || fail "unsaved derive, db: got $(got)"
# 標記也寫不進去：有資料庫、沒有記錄檔、沒有標記 → 0.1.9 的預設值，一致
reset; host='simon'; fail_mv='.woow_server_url'; start; command rm -f "${work}/data/.woow_server_url_fallback"; db; fail_mv=''; start
[[ "$(got)" == "${LEGACY}" ]] || fail "no record, no marker: got $(got)"
# 有資料庫、暫用標記、沒有裝置：記錄寫進去了但標記刪不掉 → 這次暫用（標記優先，下次再試）
reset; host_rc=1; start; db; host_rc=0; host='simon'; fail_rm='.woow_server_url_fallback'; start
[[ "$(got)" == "${LEGACY}" ]] || fail "marker not removable: got $(got)"
grep -q '^WARN 無法刪除' "${work}/log" || fail 'marker not removable: warning'
nodes=2; fail_rm=''; start
[[ "$(got)" == "${LEGACY}" && "$(locked)" == "${LEGACY}" ]] || fail "marker not removable, then devices: got $(got) / $(locked)"
pass

# 18. 標記＋合格的記錄＋資料庫＋已有裝置 → 0.1.9 的預設值，不用記錄的值
reset; db; printf 'http://simon.local:28080' > "${work}/data/.woow_server_url"; : > "${work}/data/.woow_server_url_fallback"
host='simon'; nodes=2; start
[[ "$(got)" == "${LEGACY}" ]] || fail "marker wins over record: got $(got)"
[[ "$(locked)" == "${LEGACY}" ]] && ! marked || fail 'marker wins over record: record rewritten, marker removed'
pass

# 19. 記錄了主機名稱、還沒有資料庫就失敗；下次讀不到主機名稱 → 用記錄的值（不暫用），資料庫建立後仍是它
reset; host='simon'; start
host_rc=1; start
[[ "$(got)" == 'http://simon.local:28080' ]] || fail "recorded, then no host: got $(got)"
! marked || fail 'recorded, then no host: no marker'
db; nodes=1; start
[[ "$(got)" == 'http://simon.local:28080' ]] || fail "recorded, then db: got $(got)"
pass

# 20. 刪不掉暫用時的舊記錄（唯讀）：只寫 warning，不中止
reset; printf 'garbage' > "${work}/data/.woow_server_url"; host_rc=1; fail_rm='.woow_server_url'; start
[[ "$(got)" == "${LEGACY}" ]] || fail "rm fails: got $(got)"
grep -q '^WARN 無法刪除' "${work}/log" || fail 'rm fails: warning'
pass

# 16. 填的值不是網址（schema 從 url 改成 str? 後由這裡擋，規則同 Supervisor 的 url）：停下並說明
for bad in 'homeassistant.local:28080' 'http://' 'http:///x' 'just text' 'http://a b'; do
    reset; opts "$(jq -n --arg v "${bad}" '$v')"
    if resolve; then fail "not a URL '${bad}': must stop"; fi
    grep -q '^NOK 設定錯誤：伺服器 URL' "${work}/log" || fail "not a URL '${bad}': message"
done
pass

# 17. 其他設定不動，token 不進記錄
reset; host='simon'; start
[[ "$(jq -r .ngrok_authtoken "${work}/options.json")" == fake-token ]] || fail 'other options kept'
[[ "$(jq -r .magic_dns_base_domain "${work}/options.json")" == ts.local ]] || fail 'other options kept'
! grep -q fake-token "${work}/log" || fail 'token must never reach the log'
pass

# 21. 新機第一次啟動就填值、裝置登入後清空 → 第一次啟動時的主機名稱，不是 homeassistant.local
for cleared in '""' "\"${LEGACY}\""; do
    reset; host='simon'; start '"http://192.168.1.5:28080"'
    [[ "$(got)" == 'http://192.168.1.5:28080' ]] || fail "typed on a new box: got $(got)"
    db; nodes=2; start '"http://192.168.1.5:28080"'
    host='apporo'; start "${cleared}"
    [[ "$(got)" == 'http://simon.local:28080' ]] || fail "typed on a new box, then cleared to ${cleared}: got $(got)"
    [[ "$(warns)" == 0 ]] || fail 'typed on a new box, then cleared: no warning'
done
pass

# 22. 0.1.9 以前就裝好的，填值後清空 → 仍是 homeassistant.local（不論填值前有沒有先用 0.1.10 啟動過）
for first in no yes; do
    reset; db; host='simon'; nodes=2
    [[ "${first}" == no ]] || start
    start '"http://192.168.1.5:28080"'
    [[ "$(got)" == 'http://192.168.1.5:28080' ]] || fail "typed on an old install: got $(got)"
    start
    [[ "$(got)" == "${LEGACY}" && "$(locked)" == "${LEGACY}" ]] || fail "typed on an old install, then cleared: got $(got) / $(locked)"
done
pass

# 23. 新機填值，但記錄寫不進去、標記刪不掉、或讀不到主機名稱 → 填的值照用，不停機
reset; host='simon'; fail_mv='.woow_server_url'; start '"http://192.168.1.5:28080"'
[[ "$(got)" == 'http://192.168.1.5:28080' ]] || fail "typed, record not writable: got $(got)"
[[ -z "$(locked)" ]] || fail 'typed, record not writable: no record'
[[ "$(warns)" == 1 ]] && grep -q '^WARN 無法寫入 .*http://simon.local:28080' "${work}/log" || fail 'typed, record not writable: one warning'
reset; host='simon'; : > "${work}/data/.woow_server_url_fallback"; fail_rm='.woow_server_url_fallback'; start '"http://192.168.1.5:28080"'
[[ "$(got)" == 'http://192.168.1.5:28080' ]] || fail "typed, marker not removable: got $(got)"
reset; host_rc=1; start '"http://192.168.1.5:28080"'
[[ "$(got)" == 'http://192.168.1.5:28080' && -z "$(locked)" && "$(warns)" == 0 ]] || fail "typed, no host name: got $(got)"
pass

echo "PASS: server_url (${passed} cases)"
