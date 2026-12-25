# shellcheck shell=bash
# ==============================================================================
# Woow Headscale VPN：啟動時調整 options（記錄等級 trace → debug）與回寫設定頁
#
# 記錄等級：PaaS、Podman 只提供 debug／info／warn／error。Headscale 本身的 trace
# 會在裝置用 pre-auth key 登入時，把 key 原文寫進記錄（hscontrol/auth.go 的 TRC
# 行，v0.29.4 實測），HA 的記錄分頁與診斷包都看得到。
# HA 的設定頁選項不能直接拿掉 trace：Supervisor 遇到已存的值不在新 schema 裡，
# 會讓 add-on 無法啟動（"has invalid options"，更新後 state error；沙盒實測）。
# 所以 schema 仍接受 trace（舊設定升級後照常啟動），但實際以 debug 執行、寫
# warning，並把設定頁改成 debug。
#
# 不用 bashio::addon.option：它經 bashio::api.supervisor 送出，debug 等級會把
# 整份 options（含 ngrok_authtoken）印進日誌（api.sh "Request data"）。
# ==============================================================================

# woow_log_level_cap <options.json>
# log_level 是 trace 時就地改成 debug，寫 warning，並把設定頁改成 debug。
woow_log_level_cap() {
    local options=${1} level
    level=$(jq -r '.log_level // ""' "${options}")
    [[ "${level}" == 'trace' ]] || return 0

    bashio::log.warning "記錄等級 trace 改以 debug 執行：Headscale 的 trace 會把裝置登入用的 pre-auth key 原文寫進記錄。可選的等級與 PaaS、Podman 相同（debug、info、warn、error），設定頁改成 debug。"
    jq '.log_level = "debug"' "${options}" > "${options}.tmp" \
        && mv -f "${options}.tmp" "${options}"
    if woow_options_patch '{"log_level":"debug"}'; then
        bashio::log.info '設定頁的記錄等級已改成 debug（重新整理設定頁即可看到）'
    else
        bashio::log.warning '無法把設定頁的記錄等級改成 debug；Headscale 仍以 debug 執行'
    fi
}

# woow_options_patch '<JSON object>'
# 把 Supervisor 存的使用者設定合併上指定的鍵值；不經 bashio、不印任何內容。
woow_options_patch() {
    local patch=${1} info payload
    local -a curl_args=(-fsS --max-time 10 -H "Authorization: Bearer ${SUPERVISOR_TOKEN:-}")
    local api='http://supervisor'
    if [[ -n "${SUPERVISOR_SOCKET:-}" && -S "${SUPERVISOR_SOCKET}" ]]; then
        curl_args+=(--unix-socket "${SUPERVISOR_SOCKET}")
    fi
    info=$(curl "${curl_args[@]}" "${api}/addons/self/info" 2>/dev/null) || return 1
    payload=$(jq -c --argjson patch "${patch}" \
        '{options: (.data.options + $patch)}' <<< "${info}" 2>/dev/null) || return 1
    curl "${curl_args[@]}" -X POST -H 'Content-Type: application/json' \
        --data-binary @- "${api}/addons/self/options" <<< "${payload}" > /dev/null 2>&1
}
