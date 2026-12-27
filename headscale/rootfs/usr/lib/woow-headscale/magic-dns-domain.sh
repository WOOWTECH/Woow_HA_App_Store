# shellcheck shell=bash
# ==============================================================================
# Woow Headscale VPN：MagicDNS 網域（magic_dns_base_domain）的格式
#
# 三平台同一套規則（Podman 設定頁、PaaS 存檔時、HA 啟動時）：
#   - 前後空白去掉；大小寫不分（改成小寫交給 Headscale）。
#   - 不能留空（預設 ts.local）。
#   - ASCII 英文字母、數字、- 與 .；至少兩段；每段 1–63 字、不能以 - 開頭或結尾；
#     總長 ≤ 253；最後一段不能全是數字（擋 IP 位址）；結尾不加 .。
#   - 不能等於伺服器網址的主機名稱，也不能是它的上層網域（Headscale 會拒絕啟動，
#     cont-init 第 3 段與 services.d/headscale/run 檢查）。
#
# schema 刻意維持 str：用 match() 的話，已存了 Supervisor 不收的值的安裝在升級後
# 會被以 "has invalid options" 拒絕啟動，而且看不出原因（37/38 網段的同一個教訓）。
#
# HA 沒有「存檔時」的檢查點，所以在 cont-init 比照存檔：
#   - 這次的值和上次實際交給 Headscale 的值（現有 /etc/headscale/config.yaml 的
#     dns.base_domain，render 之前讀）不同，或是第一次啟動 → 視為剛存的新值：
#     不合格就停下並說明。
#   - 和上次交給 Headscale 的值相同 → 是升級前就在使用、Headscale 也接受的舊值：
#     不合格只寫 warning、照舊使用。不換成預設值，因為換網域會讓所有裝置改名
#     （正是 PaaS 不再「自動改成 tailnet.internal」的原因）。
# ==============================================================================

# woow_magic_dns_domain <value>
# 合格：印出交給 Headscale 的值（去前後空白、小寫），回 0。
# 不合格：印出原因（給 bashio::exit.nok／warning 的訊息），回 1。
woow_magic_dns_domain() {
    local LC_ALL=C raw=${1} value low label
    label='[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?'
    value="${raw#"${raw%%[![:space:]]*}"}"
    value="${value%"${value##*[![:space:]]}"}"
    if [[ -z "${value}" ]]; then
        echo '不能留空（預設 ts.local）'
        return 1
    fi
    if [[ ! "${value}" =~ ^[[:print:]]+$ ]] || [[ "${value}" == *[![:ascii:]]* ]]; then
        echo "「${raw}」不是網域：只能用英文字母、數字、- 與 .（國際化網域請填 punycode，例如 xn--...）"
        return 1
    fi
    low="${value,,}"
    if [[ "${low}" == *. ]]; then
        echo "「${raw}」結尾不要加 .（例如 ts.local）"
        return 1
    fi
    if (( ${#low} > 253 )); then
        echo "「${raw}」太長：網域最多 253 個字元"
        return 1
    fi
    if [[ ! "${low}" =~ ^${label}(\.${label})+$ ]] || [[ "${low##*.}" =~ ^[0-9]+$ ]]; then
        if [[ "${low}" != *.* && "${low}" =~ ^${label}$ ]]; then
            echo "「${raw}」要有至少兩段（例如 ts.local、tailnet.example.com）"
        else
            echo "「${raw}」不是網域：每段 1–63 個英文字母、數字或 -（不能以 - 開頭或結尾），段與段之間用 .，最後一段不能全是數字（例如 ts.local）"
        fi
        return 1
    fi
    printf '%s' "${low}"
}

# woow_magic_dns_overlaps <server host> <MagicDNS 網域>
# 主機名稱等於網域，或是網域底下的名稱（Headscale isSafeServerURL 拒絕的兩種）→ 回 0。
# 大小寫不分。
woow_magic_dns_overlaps() {
    local host=${1,,} base=${2,,}
    [[ -n "${base}" ]] || return 1
    [[ "${host}" == "${base}" || "${host}" == *".${base}" ]]
}

# woow_magic_dns_check <options.json> <current headscale config.yaml>
# 會就地把 <options.json> 的 magic_dns_base_domain 改成交給 Headscale 的值。
woow_magic_dns_check() {
    local options=${1} config=${2} want previous='' value
    want=$(jq -r '.magic_dns_base_domain // ""' "${options}")
    if value=$(woow_magic_dns_domain "${want}"); then
        jq --arg v "${value}" '.magic_dns_base_domain = $v' "${options}" > "${options}.tmp" \
            && mv -f "${options}.tmp" "${options}"
        return 0
    fi
    if [[ -f "${config}" ]]; then
        previous=$(yq -r '.dns.base_domain // ""' "${config}" 2> /dev/null) || previous=''
    fi
    if [[ -n "${previous}" && "${want}" == "${previous}" ]]; then
        bashio::log.warning "MagicDNS 網域${value}。這是更新前就在使用的值，這次照舊使用（換掉會讓所有裝置改名）；之後到設定頁改成合格的網域（例如 ts.local），新的值要符合格式才能啟動。"
        return 0
    fi
    bashio::exit.nok "設定錯誤：MagicDNS 網域${value}。請改正後重新啟動 add-on。"
    return 1
}
