# shellcheck shell=bash
# ==============================================================================
# Woow Headscale VPN：IPv4／IPv6 網段只在第一次啟動時決定
#
# 與 PaaS（create_only，開通後 API 拒改）和 Podman（安裝後唯讀）相同：裝置位址
# 都從這兩個網段分配，裝好之後改網段會讓已登入裝置的位址錯亂。HA 設定頁不能把
# 欄位設成唯讀，所以：
#   - Headscale 的資料庫（db.sqlite）還沒建立前（全新安裝、第一次啟動還沒成功）：
#     檢查格式（與 PaaS 的 tailnet_prefix_v4／v6 相同），照設定頁的值使用，並記在
#     data 的 .woow_prefixes.json（隨備份走）。格式不對就停下，訊息給正確寫法。
#     config.yaml 的 schema 刻意維持 str（與 0.1.7 相同）：用 match() 擋格式的話，
#     0.1.7 已在使用 Headscale 接受、但不合 PaaS 規則的網段（例如 /26、10.0.0.0/8）
#     的安裝，升級後會被 Supervisor 以 "has invalid options" 拒絕啟動。所以格式只在
#     這裡、只在資料庫建立前檢查。
#   - 資料庫已建立：設定頁的值和記錄的值不同 → 不套用，寫 warning，產生設定一律
#     用記錄的值，並把設定頁改回記錄的值（POST /addons/self/options，失敗只寫 warning）。
#     不檢查格式、不停機：記錄的值就是 Headscale 正在用的值。
#   - 0.1.7 以前已安裝（有 db.sqlite、還沒有記錄檔）→ 記錄上次實際生效的網段，
#     也就是現有 /etc/headscale/config.yaml 的 prefixes（本次 render 之前讀）。
#
# 不用 bashio::addon.option：它經 bashio::api.supervisor 送出，debug 等級會把
# 整份 options（含 ngrok_authtoken）印進日誌（api.sh "Request data"）。
# ==============================================================================

# woow_prefix_lock <options.json> <data dir> <current headscale config.yaml>
# 會就地改寫 <options.json> 的 ipv4_prefix／ipv6_prefix 為實際使用的值。
woow_prefix_lock() {
    local options=${1} data=${2} config=${3}
    local lock="${data}/.woow_prefixes.json"
    local want_v4 want_v6 lock_v4='' lock_v6='' problem

    want_v4=$(jq -r '.ipv4_prefix // ""' "${options}")
    want_v6=$(jq -r '.ipv6_prefix // ""' "${options}")

    if [[ ! -e "${data}/db.sqlite" ]]; then
        # 還沒有任何裝置位址：照設定頁的值，但格式要對（PaaS 在開通時擋同樣的值）。
        if ! problem=$(woow_prefix_check 4 "${want_v4}"); then
            bashio::exit.nok "設定錯誤：IPv4 網段 ${problem}。請改正後重新啟動 add-on。"
            return 1
        fi
        if ! problem=$(woow_prefix_check 6 "${want_v6}"); then
            bashio::exit.nok "設定錯誤：IPv6 網段 ${problem}。請改正後重新啟動 add-on。"
            return 1
        fi
        jq -n --arg v4 "${want_v4}" --arg v6 "${want_v6}" '{v4: $v4, v6: $v6}' \
            > "${lock}.tmp" && mv -f "${lock}.tmp" "${lock}"
        bashio::log.info "VPN 網段：IPv4 ${want_v4}、IPv6 ${want_v6}（Headscale 建立資料庫後就不能再改）"
        return 0
    fi

    if [[ ! -s "${lock}" ]]; then
        if [[ -f "${config}" ]]; then
            lock_v4=$(yq -r '.prefixes.v4 // ""' "${config}")
            lock_v6=$(yq -r '.prefixes.v6 // ""' "${config}")
        fi
        lock_v4=${lock_v4:-${want_v4}}
        lock_v6=${lock_v6:-${want_v6}}
        jq -n --arg v4 "${lock_v4}" --arg v6 "${lock_v6}" '{v4: $v4, v6: $v6}' \
            > "${lock}.tmp" && mv -f "${lock}.tmp" "${lock}"
        bashio::log.info "已記錄目前使用的 VPN 網段（之後不能修改）：IPv4 ${lock_v4}、IPv6 ${lock_v6}"
    fi

    lock_v4=$(jq -r '.v4' "${lock}")
    lock_v6=$(jq -r '.v6' "${lock}")

    if [[ "${want_v4}" != "${lock_v4}" || "${want_v6}" != "${lock_v6}" ]]; then
        bashio::log.warning "IPv4／IPv6 網段只能在第一次啟動前設定：這次的修改（${want_v4}、${want_v6}）不會套用，繼續使用 ${lock_v4}、${lock_v6}，並把設定頁改回原值。要換網段請先備份，再移除並重新安裝 add-on。"
        if woow_prefix_revert_options "${lock_v4}" "${lock_v6}"; then
            bashio::log.info '設定頁的網段已改回原值（重新整理設定頁即可看到）'
        else
            bashio::log.warning '無法把設定頁的網段改回原值；設定頁顯示的網段不是實際使用的網段'
        fi
    fi

    jq --arg v4 "${lock_v4}" --arg v6 "${lock_v6}" \
        '.ipv4_prefix = $v4 | .ipv6_prefix = $v6' "${options}" > "${options}.tmp" \
        && mv -f "${options}.tmp" "${options}"
}

# woow_prefix_check <4|6> <prefix>
# 與 PaaS 的 tailnet_prefix_v4／v6 相同：要有前綴長度、不能有主機位元、要在
# 100.64.0.0/10（前綴長度 ≤ /24）或 fd7a:115c:a1e0::/48（≤ /120）之內。
# 合格不印東西、回 0；不合格印出原因（給 exit.nok 的訊息）、回 1。
woow_prefix_check() {
    local version=${1} value=${2} addr len
    if [[ "${value}" != */* ]]; then
        echo "「${value}」要寫成網段（例如 $([[ ${version} == 4 ]] && echo 100.64.0.0/10 || echo fd7a:115c:a1e0::/48)）"
        return 1
    fi
    addr=${value%/*}
    len=${value##*/}
    if [[ "${len}" =~ ^0[0-9]{1,2}$ ]]; then
        # PaaS 會正規化成 /16 再交給 Headscale；HA 直接交給 Headscale（Go netip 不收 /016），所以請使用者改
        echo "「${value}」的前綴長度不能有前導 0，應寫成 ${addr}/$((10#${len}))"
        return 1
    fi
    if [[ ! "${len}" =~ ^(0|[1-9][0-9]{0,2})$ ]]; then
        echo "「${value}」的前綴長度不正確（例如 $([[ ${version} == 4 ]] && echo 100.64.0.0/10 || echo fd7a:115c:a1e0::/48)）"
        return 1
    fi
    if [[ ${version} == 4 ]]; then
        _woow_prefix_check_v4 "${value}" "${addr}" "${len}"
    else
        _woow_prefix_check_v6 "${value}" "${addr}" "${len}"
    fi
}

_woow_prefix_check_v4() {
    local value=${1} addr=${2} len=${3} ip=0 octet mask network
    local -a octets
    if [[ ! "${addr}" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; then
        echo "「${value}」不是 IPv4 網段（例如 100.64.0.0/10）"
        return 1
    fi
    IFS=. read -r -a octets <<< "${addr}"
    # 與 PaaS（Python ipaddress）相同：八位組不能有前導 0（100.100.00.0 不收）
    if [[ ! "${addr}" =~ ^(0|[1-9][0-9]{0,2})(\.(0|[1-9][0-9]{0,2})){3}$ ]]; then
        if ((10#${octets[0]} <= 255 && 10#${octets[1]} <= 255 && 10#${octets[2]} <= 255 && 10#${octets[3]} <= 255)); then
            echo "「${value}」各段不能有前導 0，應寫成 $((10#${octets[0]})).$((10#${octets[1]})).$((10#${octets[2]})).$((10#${octets[3]}))/${len}"
        else
            echo "「${value}」不是 IPv4 網段（例如 100.64.0.0/10）"
        fi
        return 1
    fi
    for octet in "${octets[@]}"; do
        octet=$((10#${octet}))
        if ((octet > 255)); then
            echo "「${value}」不是 IPv4 網段（例如 100.64.0.0/10）"
            return 1
        fi
        ip=$(((ip << 8) | octet))
    done
    if ((len > 32)); then
        echo "「${value}」的前綴長度不正確（IPv4 最多 /24，例如 100.100.0.0/16）"
        return 1
    fi
    mask=$(((0xFFFFFFFF << (32 - len)) & 0xFFFFFFFF))
    network=$((ip & mask))
    if ((network != ip)); then
        echo "「${value}」有主機位元，網段應寫成 $((network >> 24 & 255)).$((network >> 16 & 255)).$((network >> 8 & 255)).$((network & 255))/${len}"
        return 1
    fi
    # 100.64.0.0/10 = 0x64400000，遮罩 0xFFC00000
    if ((len < 10 || (ip & 0xFFC00000) != 0x64400000)); then
        echo "「${value}」必須在 100.64.0.0/10 之內（例如 100.64.0.0/10、100.100.0.0/16）"
        return 1
    fi
    if ((len > 24)); then
        network=$((ip & 0xFFFFFF00))
        echo "「${value}」太小，前綴長度最多 /24（例如 $((network >> 24 & 255)).$((network >> 16 & 255)).$((network >> 8 & 255)).0/24）"
        return 1
    fi
}

_woow_prefix_check_v6() {
    local value=${1} addr=${2} len=${3} head tail i bits keep g
    local -a h=() t=() groups=() net=()
    addr=${addr,,}
    if [[ ! "${addr}" =~ ^[0-9a-f:]+$ || "${addr}" == *:::* || "${addr}" == *::*::* ]]; then
        echo "「${value}」不是 IPv6 網段（例如 fd7a:115c:a1e0::/48）"
        return 1
    fi
    if [[ "${addr}" == *::* ]]; then
        head=${addr%%::*}
        tail=${addr#*::}
        [[ -z "${head}" ]] || IFS=: read -r -a h <<< "${head}"
        [[ -z "${tail}" ]] || IFS=: read -r -a t <<< "${tail}"
        if ((${#h[@]} + ${#t[@]} > 7)); then
            echo "「${value}」不是 IPv6 網段（例如 fd7a:115c:a1e0::/48）"
            return 1
        fi
        groups=("${h[@]}")
        for ((i = ${#h[@]} + ${#t[@]}; i < 8; i++)); do groups+=(0); done
        groups+=("${t[@]}")
    else
        IFS=: read -r -a groups <<< "${addr}"
        if ((${#groups[@]} != 8)) || [[ "${addr}" == :* || "${addr}" == *: ]]; then
            echo "「${value}」不是 IPv6 網段（例如 fd7a:115c:a1e0::/48）"
            return 1
        fi
    fi
    for g in "${groups[@]}"; do
        if [[ ! "${g}" =~ ^[0-9a-f]{1,4}$ ]]; then
            echo "「${value}」不是 IPv6 網段（例如 fd7a:115c:a1e0::/48）"
            return 1
        fi
    done
    if ((len > 128)); then
        echo "「${value}」的前綴長度不正確"
        return 1
    fi
    for ((i = 0; i < 8; i++)); do
        bits=$((len - i * 16))
        ((bits < 0)) && bits=0
        ((bits > 16)) && bits=16
        keep=$(((0xFFFF << (16 - bits)) & 0xFFFF))
        net+=($((16#${groups[i]} & keep)))
    done
    for ((i = 0; i < 8; i++)); do
        if ((net[i] != 16#${groups[i]})); then
            echo "「${value}」有主機位元，網段應寫成 $(_woow_prefix_v6_text "${net[@]}")/${len}"
            return 1
        fi
    done
    if ((len < 48 || net[0] != 0xfd7a || net[1] != 0x115c || net[2] != 0xa1e0)); then
        echo "「${value}」必須在 fd7a:115c:a1e0::/48 之內（例如 fd7a:115c:a1e0::/48、fd7a:115c:a1e0:ab12::/64）"
        return 1
    fi
    if ((len > 120)); then
        net[7]=$((net[7] & 0xFF00))
        echo "「${value}」太小，前綴長度最多 /120（例如 $(_woow_prefix_v6_text "${net[@]}")/120）"
        return 1
    fi
}

# 8 個 16 位元整數 → 壓縮寫法（最長一段連續 0 換成 ::）
_woow_prefix_v6_text() {
    local -a g=("$@")
    local i best=-1 best_len=1 run_start=-1 run_len=0 out=''
    for ((i = 0; i < 8; i++)); do
        if ((g[i] == 0)); then
            ((run_start < 0)) && run_start=${i}
            run_len=$((i - run_start + 1))
            if ((run_len > best_len)); then best=${run_start}; best_len=${run_len}; fi
        else
            run_start=-1
        fi
    done
    for ((i = 0; i < 8; i++)); do
        if ((i == best)); then
            out+='::'
            i=$((best + best_len - 1))
            continue
        fi
        [[ -z "${out}" || "${out}" == *:: ]] || out+=':'
        out+=$(printf '%x' "${g[i]}")
    done
    echo "${out}"
}

# 把 Supervisor 存的使用者設定改回記錄的網段（woow_options_patch 在 options.sh）。
woow_prefix_revert_options() {
    woow_options_patch "$(jq -cn --arg v4 "${1}" --arg v6 "${2}" '{ipv4_prefix: $v4, ipv6_prefix: $v6}')"
}
