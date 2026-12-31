#!/command/with-contenv bashio
# shellcheck shell=bash
# ==============================================================================
# Woow Headscale VPN（WoowTech Home Assistant add-on）
# cont-init：由 add-on options 產生 Headscale / Headplane / nginx ingress shim 設定
#
# 流程：
#   1. bashio::addon.config → /tmp/options.json（給 tempio 用）
#   2. tempio render Headscale 與 Headplane 兩份 config
#      （1e：server_url 留空時用主機名稱，見 server-url.sh）
#   3. 驗證 server_url 的 hostname 不等於、也不在 magic_dns_base_domain 之下（Headscale 拒啟動）
#      （MagicDNS 網域的格式在 1d 檢查）
#   4. 產生（僅首次）並注入 Headplane cookie secret（32 字元，持久化於 data）
#   5. 初始化 /etc/headscale/dns_records.json（Headplane 熱更新 DNS 記錄用）
#   6. mkdir /var/run/headscale（/run 是 tmpfs，每次啟動必須重建）
#   7. 以 bashio::addon.ingress_entry 取代 %%INGRESS_ENTRY%% render nginx.conf
#
# 出處：AlessioBazzanella/homeassistant-headscale-addon（tempio cont-init 流程）
#       yuriy1337/headscale-ha（ingress shim 與 cookie secret 持久化模型）
# ==============================================================================
readonly DATA='/var/lib/headscale'
readonly OPTIONS='/tmp/options.json'
readonly HEADSCALE_CONFIG='/etc/headscale/config.yaml'
readonly HEADPLANE_CONFIG='/etc/headplane/config.yaml'
readonly COOKIE_SECRET_FILE="${DATA}/.headplane_cookie_secret"
readonly DNS_RECORDS='/etc/headscale/dns_records.json'
readonly NGINX_TEMPLATE='/etc/nginx/ingress.conf.tpl'
readonly NGINX_CONFIG='/etc/nginx/nginx.conf'

# ------------------------------------------------------------------------------
# 1. 取得 add-on options
#    bashio::addon.config 透過 Supervisor API 取得經 schema 驗證（含預設值）的
#    options JSON，落檔給 tempio 產 config 用；個別欄位下方仍以 bashio::config
#    讀取（bashio 內部讀 /data/options.json）。
# ------------------------------------------------------------------------------
bashio::addon.config > "${OPTIONS}"

# ------------------------------------------------------------------------------
# 1a. ngrok 網域的格式與 PaaS 的 ngrok.domain 相同（0.1.9）。細節見
#     /usr/lib/woow-headscale/ngrok-domain.sh。只有開了 ngrok 的 http 模式才會用到
#     這個值，格式不對時在這裡停下並說明（否則 ngrok 起不來，headscale 等 120 秒
#     才停）；沒用到時只寫 warning，不影響啟動。
# ------------------------------------------------------------------------------
# shellcheck source=/dev/null
source /usr/lib/woow-headscale/ngrok-domain.sh
if bashio::config.has_value 'ngrok_domain'; then
    if ! ngrok_domain_problem=$(woow_ngrok_url "$(bashio::config 'ngrok_domain')"); then
        if bashio::config.true 'ngrok_enabled' && [[ "$(bashio::config 'ngrok_mode')" == 'http' ]]; then
            bashio::exit.nok "設定錯誤：ngrok 網域 ${ngrok_domain_problem}。請改正後重新啟動 add-on（留空＝使用這個 ngrok 帳號的免費固定網域）。"
        fi
        bashio::log.warning "ngrok 網域 ${ngrok_domain_problem}。目前沒有用到（ngrok 未啟用或是 tcp 模式），開啟 ngrok 的 http 模式前請改正。"
    fi
    unset ngrok_domain_problem
fi

# ------------------------------------------------------------------------------
# 1b. IPv4／IPv6 網段只在第一次啟動時決定（必須在 render 之前：要讀上次的
#     config.yaml）。細節見 /usr/lib/woow-headscale/prefix-lock.sh。
# ------------------------------------------------------------------------------
# shellcheck source=/dev/null
source /usr/lib/woow-headscale/options.sh
# shellcheck source=/dev/null
source /usr/lib/woow-headscale/prefix-lock.sh
woow_prefix_lock "${OPTIONS}" "${DATA}" "${HEADSCALE_CONFIG}"

# ------------------------------------------------------------------------------
# 1c. 記錄等級 trace 以 debug 執行（Headscale 的 trace 會記下 pre-auth key 原文）。
#     細節見 /usr/lib/woow-headscale/options.sh。
# ------------------------------------------------------------------------------
woow_log_level_cap "${OPTIONS}"

# ------------------------------------------------------------------------------
# 1d. MagicDNS 網域的格式與 Podman 設定頁、PaaS 存檔時相同（必須在 render 之前：
#     要讀上次的 config.yaml）。剛改的值不合格就停下並說明；更新前就在使用的值
#     只寫 warning、照舊使用。細節見 /usr/lib/woow-headscale/magic-dns-domain.sh。
# ------------------------------------------------------------------------------
# shellcheck source=/dev/null
source /usr/lib/woow-headscale/magic-dns-domain.sh
woow_magic_dns_check "${OPTIONS}" "${HEADSCALE_CONFIG}"

# ------------------------------------------------------------------------------
# 1e. 伺服器 URL 留空（或是 0.1.9 的預設值 http://homeassistant.local:28080）時
#     用這台的主機名稱，Headscale 建立資料庫後固定（必須在 render 之前）。
#     細節見 /usr/lib/woow-headscale/server-url.sh。
# ------------------------------------------------------------------------------
# shellcheck source=/dev/null
source /usr/lib/woow-headscale/server-url.sh
woow_server_url "${OPTIONS}" "${DATA}" "${HEADSCALE_CONFIG}"

# ------------------------------------------------------------------------------
# 2. tempio render 兩份 config
# ------------------------------------------------------------------------------
bashio::log.info "Rendering Headscale configuration: ${HEADSCALE_CONFIG}"
tempio \
    -conf "${OPTIONS}" \
    -template /usr/share/tempio/headscale.config.gtpl \
    -out "${HEADSCALE_CONFIG}"

mkdir -p /etc/headplane "${DATA}/headplane"
bashio::log.info "Rendering Headplane configuration: ${HEADPLANE_CONFIG}"
tempio \
    -conf "${OPTIONS}" \
    -template /usr/share/tempio/headplane.config.gtpl \
    -out "${HEADPLANE_CONFIG}"
# options 含 ngrok_authtoken；render 完就不再需要
rm -f "${OPTIONS}"

# ------------------------------------------------------------------------------
# 3. 驗證：server_url 的 hostname 不可等於 MagicDNS base_domain
#    （相同時 Headscale 會拒絕啟動；ngrok 動態 URL 另由
#      services.d/headscale/run 在覆寫 server_url 前再驗一次）
# ------------------------------------------------------------------------------
# 1e 決定的值（設定頁留空時是 http://<主機名稱>.local:28080），也就是剛交給 Headscale 的值。
server_url=$(yq -r '.server_url // ""' "${HEADSCALE_CONFIG}")
# 1d 正規化過的值（去前後空白、小寫），也就是剛交給 Headscale 的值。
base_domain=$(yq -r '.dns.base_domain // ""' "${HEADSCALE_CONFIG}")
server_host="${server_url#*://}"   # 去掉 scheme
server_host="${server_host%%/*}"   # 去掉 path
server_host="${server_host%%:*}"   # 去掉 port
server_host="${server_host,,}"     # 網域大小寫不分
base_domain="${base_domain,,}"
# bashio::exit.nok 只 log 第一個參數，故訊息合併成單一字串。
# v0.29.3 isSafeServerURL：hostname == base_domain（errServerURLSame）
# 或 hostname 是 base_domain 的子網域（errServerURLSuffix）皆直接 fatal，
# 兩種都在此 fail-fast + 給中文修復指引，而非讓 headscale crash-loop。
if [[ "${server_host}" == "${base_domain}" ]]; then
    bashio::exit.nok \
        "設定錯誤：server_url 的網域（${server_host}）不可與 magic_dns_base_domain（${base_domain}）相同，否則 Headscale 會拒絕啟動。請把 magic_dns_base_domain 改成別的網域（例如 ts.local）後重啟 add-on。"
fi
if [[ "${server_host}" == *".${base_domain}" ]]; then
    bashio::exit.nok \
        "設定錯誤：server_url 的網域（${server_host}）不可是 magic_dns_base_domain（${base_domain}）的子網域，否則 Headscale 會拒絕啟動。請改用互不重疊的網域後重啟 add-on。"
fi

# ------------------------------------------------------------------------------
# 4. Headplane cookie secret（32 字元；只在不存在時產生，session 跨重啟存活）
# ------------------------------------------------------------------------------
if ! bashio::fs.file_exists "${COOKIE_SECRET_FILE}"; then
    bashio::log.info 'Generating Headplane cookie secret (32 chars, persisted)'
    head -c 100 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' \
        | head -c 32 > "${COOKIE_SECRET_FILE}"
fi
cookie_secret=$(< "${COOKIE_SECRET_FILE}")
yq -i ".server.cookie_secret = \"${cookie_secret}\"" "${HEADPLANE_CONFIG}"

# ------------------------------------------------------------------------------
# 5. 額外 DNS 記錄檔（dns.extra_records_path）：Headplane 直接編輯此檔，
#    Headscale 熱載入，毋須重啟
# ------------------------------------------------------------------------------
if ! bashio::fs.file_exists "${DNS_RECORDS}"; then
    echo '[]' > "${DNS_RECORDS}"
fi

# ------------------------------------------------------------------------------
# 6. Headscale CLI 走 unix socket；/var/run 是 tmpfs，每次啟動重建目錄
# ------------------------------------------------------------------------------
mkdir -p /var/run/headscale

# ------------------------------------------------------------------------------
# 7. Render nginx ingress shim：以 Supervisor 提供的 ingress entry
#    取代模板中的 %%INGRESS_ENTRY%%（例如 /api/hassio_ingress/<token>）
# ------------------------------------------------------------------------------
ingress_entry=$(bashio::addon.ingress_entry)
bashio::log.info "Rendering nginx ingress shim (ingress entry: ${ingress_entry})"
sed "s|%%INGRESS_ENTRY%%|${ingress_entry}|g" "${NGINX_TEMPLATE}" > "${NGINX_CONFIG}"

bashio::log.info 'Configuration generation complete'
