# shellcheck shell=bash
# ==============================================================================
# Woow Headscale VPN：ngrok 網域（ngrok_domain）的格式
#
# 與 PaaS 的 ngrok.domain（format domain）相同：一個完整網域名稱，ASCII、每段
# 1–63 字（英文字母、數字與 -，不能以 - 開頭或結尾）、至少兩段、總長 ≤ 253、
# 最後一段不能全是數字（擋 IP）；不收埠、路徑、query、user@、萬用字元、空白。
# 大小寫不分（改成小寫），結尾的一個 . 去掉。
#
# 與 PaaS 不同：PaaS 存檔時就擋下 https://；HA 0.1.8 以前 ngrok_domain 原樣交給
# `ngrok http --url=`，而 ngrok 也收 https://網域，已在使用這種寫法的安裝不能在
# 升級後停掉，所以前面的 https:// 或 http:// 與結尾一個 / 照收，scheme 原樣保留。
#
# schema 刻意維持 str?：用 match() 的話，已存了 Supervisor 不收的值的安裝在升級後
# 會被以 "has invalid options" 拒絕啟動（37/38 網段的同一個教訓），而且看不出原因。
# 檢查放在 cont-init（開了 ngrok 的 http 模式才會停下並說明）與 services.d/ngrok。
# ==============================================================================

# woow_ngrok_url <ngrok_domain>
# 合格：印出要交給 `ngrok http --url=` 的值，回 0。只有空白：不印、回 0（＝未設定，
# 與 PaaS 留空相同：用這個 ngrok 帳號的免費固定網域）。
# 不合格：印出原因（給 bashio::exit.nok 的訊息），回 1。
woow_ngrok_url() {
    local LC_ALL=C raw=${1} value scheme='' low label
    label='[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?'
    value="${raw#"${raw%%[![:space:]]*}"}"
    value="${value%"${value##*[![:space:]]}"}"
    [[ -n "${value}" ]] || return 0
    if [[ ! "${value}" =~ ^[[:print:]]+$ ]] || [[ "${value}" == *[![:ascii:]]* ]]; then
        echo "「${raw}」不是網域：只能用英文字母、數字、- 與 .（國際化網域請填 punycode，例如 xn--...）"
        return 1
    fi
    low="${value,,}"
    case "${low}" in
        https://*) scheme='https://'; value="${value:8}" ;;
        http://*) scheme='http://'; value="${value:7}" ;;
        *://*)
            echo "「${raw}」只填網域，不要加 ${low%%://*}://（例如 xxx.ngrok-free.app）"
            return 1
            ;;
    esac
    value="${value%/}"
    if [[ "${value}" == *[/?#@]* ]]; then
        echo "「${raw}」只填網域，不要加路徑、?、# 或 @（例如 xxx.ngrok-free.app）"
        return 1
    fi
    if [[ "${value}" == *:* ]]; then
        echo "「${raw}」只填網域，不要加埠（例如 xxx.ngrok-free.app）"
        return 1
    fi
    low="${value,,}"
    low="${low%.}"
    if (( ${#low} > 253 )); then
        echo "「${raw}」太長：網域最多 253 個字元"
        return 1
    fi
    if [[ ! "${low}" =~ ^${label}(\.${label})+$ ]] || [[ "${low##*.}" =~ ^[0-9]+$ ]]; then
        if [[ "${low}" != *.* && "${low}" =~ ^${label}$ ]]; then
            echo "「${raw}」要填完整網域（至少兩段，例如 xxx.ngrok-free.app）"
        else
            echo "「${raw}」不是網域：每段 1–63 個英文字母、數字或 -（不能以 - 開頭或結尾），段與段之間用 .，最後一段不能全是數字（例如 xxx.ngrok-free.app）"
        fi
        return 1
    fi
    printf '%s%s' "${scheme}" "${low}"
}
