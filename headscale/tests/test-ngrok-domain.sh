#!/usr/bin/env bash
# ngrok 網域的格式與 PaaS 的 ngrok.domain（format domain）相同
# （rootfs/usr/lib/woow-headscale/ngrok-domain.sh，0.1.9）。不需要 docker。
# Usage: bash headscale/tests/test-ngrok-domain.sh
set -euo pipefail

addon_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
# shellcheck source=/dev/null
source "${addon_dir}/rootfs/usr/lib/woow-headscale/ngrok-domain.sh"
fail=0

ok() { # <輸入> <應交給 ngrok 的值>
    local got
    if got=$(woow_ngrok_url "$1") && [[ "${got}" == "$2" ]]; then
        echo "PASS ok   [$1] -> [${got}]"
    else
        echo "FAIL ok   [$1]: got [${got:-}] (want [$2])"; fail=1
    fi
}
bad() { # <輸入> <原因中要出現的字>
    local got rc=0
    got=$(woow_ngrok_url "$1") || rc=$?
    if [[ ${rc} == 1 && "${got}" == *"$2"* ]]; then
        echo "PASS bad  [$1] -> ${got}"
    else
        echo "FAIL bad  [$1]: rc ${rc}, got [${got}] (want rc 1 containing [$2])"; fail=1
    fi
}

# 合格（與 PaaS parse_domain 相同；大小寫、前後空白、結尾的 . 正規化）
ok 'headscale.example.ngrok.app' 'headscale.example.ngrok.app'
ok 'xxx.ngrok-free.app' 'xxx.ngrok-free.app'
ok '  XXX.Ngrok-Free.App  ' 'xxx.ngrok-free.app'
ok 'vpn.example.com.' 'vpn.example.com'
ok 'a-b.c-d.example' 'a-b.c-d.example'
ok "$(printf 'a%.0s' {1..63}).example.com" "$(printf 'a%.0s' {1..63}).example.com"
ok 'xn--fiqs8s.example' 'xn--fiqs8s.example'
# HA 0.1.8 以前 ngrok 也收的寫法：scheme 原樣保留，結尾的 / 去掉
ok 'https://xxx.ngrok-free.app' 'https://xxx.ngrok-free.app'
ok 'HTTPS://XXX.ngrok-free.app/' 'https://xxx.ngrok-free.app'
ok 'http://xxx.ngrok-free.app' 'http://xxx.ngrok-free.app'

# 不合格
bad 'localhost' '至少兩段'
bad 'xxx.ngrok-free.app:443' '不要加埠'
bad 'https://xxx.ngrok-free.app/path' '不要加路徑'
bad 'tcp://xxx.ngrok-free.app' '不要加 tcp://'
bad 'user@xxx.ngrok-free.app' '不要加路徑'
bad 'xxx.ngrok-free.app?x=1' '不要加路徑'
bad '*.ngrok-free.app' '不是網域'
bad '-x.ngrok-free.app' '不是網域'
bad 'x-.ngrok-free.app' '不是網域'
bad 'a..b' '不是網域'
bad '192.168.1.10' '不是網域'
bad 'xxx ngrok.app' '不是網域'
bad 'bücher.example' 'punycode'
bad "$(printf 'a%.0s' {1..64}).example.com" '不是網域'
bad "$(printf 'a%.0s' {1..63}).$(printf 'b%.0s' {1..63}).$(printf 'c%.0s' {1..63}).$(printf 'd%.0s' {1..63}).com" '太長'
ok '   ' ''
bad 'https://' '不是網域'
bad $'x.ngrok.app\nevil' '不是網域'

# cont-init 與 services.d/ngrok 都用這個檢查；schema 維持 str?（升級不會被 Supervisor 擋）
grep -q 'source /usr/lib/woow-headscale/ngrok-domain.sh' "${addon_dir}/rootfs/etc/cont-init.d/headscale.sh" \
    || { echo 'FAIL cont-init does not source ngrok-domain.sh'; fail=1; }
grep -q 'woow_ngrok_url' "${addon_dir}/rootfs/etc/services.d/ngrok/run" \
    || { echo 'FAIL services.d/ngrok does not use woow_ngrok_url'; fail=1; }
grep -qx '  ngrok_domain: str?' "${addon_dir}/config.yaml" \
    || { echo 'FAIL schema ngrok_domain must stay str?'; fail=1; }

# 實際的 cont-init 1a 段與 services.d/ngrok/run（假 bashio、假 ngrok）
work=$(mktemp -d)
trap 'rm -rf "${work}"' EXIT
cat > "${work}/bashio.sh" <<STUB
bashio::config() { jq -r --arg k "\$1" '.[\$k] // empty' "${work}/options.json"; }
bashio::config.has_value() { [[ -n "\$(bashio::config "\$1")" ]]; }
bashio::config.true() { [[ "\$(bashio::config "\$1")" == true ]]; }
bashio::log.info() { echo "INFO \$*"; }
bashio::log.notice() { echo "NOTICE \$*"; }
bashio::log.warning() { echo "WARN \$*"; }
bashio::exit.nok() { echo "FATAL \$*"; exit 1; }
STUB
mkdir -p "${work}/bin"
printf '#!/bin/sh\necho "NGROK $*"\n' > "${work}/bin/ngrok"
chmod +x "${work}/bin/ngrok"
lib="${addon_dir}/rootfs/usr/lib/woow-headscale/ngrok-domain.sh"
sed -n '/^# 1a\. ngrok 網域/,/^# 1b\./p' "${addon_dir}/rootfs/etc/cont-init.d/headscale.sh" \
    | sed "s#source /usr/lib/woow-headscale/ngrok-domain.sh#source ${lib}#" > "${work}/init-1a.sh"
grep -q woow_ngrok_url "${work}/init-1a.sh" || { echo 'FAIL harness: no 1a block in cont-init'; exit 1; }
sed -e '1d' -e "s#source /usr/lib/woow-headscale/ngrok-domain.sh#source ${lib}#" \
    "${addon_dir}/rootfs/etc/services.d/ngrok/run" > "${work}/ngrok-run.sh"

runit() { # <script> <enabled> <mode> <domain> -> stdout, rc in ${rc}
    jq -n --argjson e "$2" --arg m "$3" --arg d "$4" \
        '{ngrok_enabled: $e, ngrok_authtoken: "fake-token", ngrok_mode: $m, ngrok_domain: $d}' > "${work}/options.json"
    rc=0
    out=$(PATH="${work}/bin:${PATH}" bash -c "set -euo pipefail; source '${work}/bashio.sh'; source '$1'" 2>&1) || rc=$?
}
expect() { # <label> <want rc> <must contain> [must not contain]
    if [[ ${rc} == "$2" && "${out}" == *"$3"* && ( -z "${4:-}" || "${out}" != *"$4"* ) ]]; then
        echo "PASS $1"
    else
        echo "FAIL $1: rc ${rc} (want $2), output: ${out}"; fail=1
    fi
}
runit "${work}/init-1a.sh" true http 'xxx.ngrok-free.app:443'; expect 'cont-init: ngrok http on, bad domain stops' 1 'FATAL 設定錯誤：ngrok 網域' 'fake-token'
runit "${work}/init-1a.sh" false http 'xxx.ngrok-free.app:443'; expect 'cont-init: ngrok off, bad domain only warns' 0 'WARN ngrok 網域' 'FATAL'
runit "${work}/init-1a.sh" true tcp 'not a domain'; expect 'cont-init: tcp mode, bad domain only warns' 0 'WARN ngrok 網域' 'FATAL'
runit "${work}/init-1a.sh" true http 'https://XXX.ngrok-free.app/'; expect 'cont-init: accepted domain is silent' 0 '' 'WARN'
runit "${work}/init-1a.sh" true http ''; expect 'cont-init: empty domain is silent' 0 '' 'WARN'
runit "${work}/ngrok-run.sh" true http ' XXX.Ngrok-Free.App '; expect 'ngrok: normalised domain is handed to ngrok' 0 'NGROK http 8080 --log stdout --url=xxx.ngrok-free.app'
runit "${work}/ngrok-run.sh" true http 'https://xxx.ngrok-free.app/'; expect 'ngrok: https:// form keeps working' 0 'NGROK http 8080 --log stdout --url=https://xxx.ngrok-free.app'
runit "${work}/ngrok-run.sh" true http ''; expect 'ngrok: no domain, no --url' 0 'NGROK http 8080 --log stdout' '--url'
runit "${work}/ngrok-run.sh" true http '   '; expect 'ngrok: only blanks, no --url' 0 'NGROK http 8080 --log stdout' '--url'
runit "${work}/init-1a.sh" true http '   '; expect 'cont-init: only blanks is silent' 0 '' 'WARN'
runit "${work}/ngrok-run.sh" true http 'x;touch /tmp/x'; expect 'ngrok: bad domain is never handed to ngrok' 1 'FATAL' 'NGROK'

if [[ ${fail} == 0 ]]; then echo 'ALL PASS'; else echo 'SOME FAILED'; exit 1; fi
