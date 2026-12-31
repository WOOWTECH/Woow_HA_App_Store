#!/usr/bin/env bash
# MagicDNS 網域（magic_dns_base_domain）的格式與 Podman 設定頁、PaaS 存檔時相同
# （rootfs/usr/lib/woow-headscale/magic-dns-domain.sh，0.1.9）。不需要 docker，只要 jq 與 yq（mikefarah v4）。
# Usage: bash headscale/tests/test-magic-dns-domain.sh
set -euo pipefail

addon_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
lib="${addon_dir}/rootfs/usr/lib/woow-headscale/magic-dns-domain.sh"
cont_init="${addon_dir}/rootfs/etc/cont-init.d/headscale.sh"
run_script="${addon_dir}/rootfs/etc/services.d/headscale/run"
work=$(mktemp -d)
trap 'rm -rf "${work}"' EXIT
fail=0

bashio::log.info() { printf 'INFO %s\n' "$*" >> "${work}/log"; }
bashio::log.warning() { printf 'WARN %s\n' "$*" >> "${work}/log"; }
bashio::exit.nok() { printf 'NOK %s\n' "$*" >> "${work}/log"; exit 1; }
# shellcheck source=/dev/null
source "${lib}"

ok() { # <輸入> <交給 Headscale 的值>
    local got
    if got=$(woow_magic_dns_domain "$1") && [[ "${got}" == "$2" ]]; then
        echo "PASS ok   [$1] -> [${got}]"
    else
        echo "FAIL ok   [$1]: got [${got:-}] (want [$2])"; fail=1
    fi
}
bad() { # <輸入> <原因中要出現的字>
    local got rc=0
    got=$(woow_magic_dns_domain "$1") || rc=$?
    if [[ ${rc} == 1 && "${got}" == *"$2"* ]]; then
        echo "PASS bad  [$1] -> ${got}"
    else
        echo "FAIL bad  [$1]: rc ${rc}, got [${got}] (want rc 1 containing [$2])"; fail=1
    fi
}

# 合格（大小寫、前後空白正規化）
ok 'ts.local' 'ts.local'
ok 'tailnet.internal' 'tailnet.internal'
ok 'Corp.Example.COM' 'corp.example.com'
ok '  ts.example.net  ' 'ts.example.net'
ok 'a.b' 'a.b'
ok 'a-b.c-d.example' 'a-b.c-d.example'
ok '1password.example' '1password.example'
ok 'ts.10.example' 'ts.10.example'
ok 'xn--fiqs8s.example' 'xn--fiqs8s.example'
ok "$(printf 'a%.0s' {1..63}).example" "$(printf 'a%.0s' {1..63}).example"

# 不合格
bad '' '不能留空'
bad '   ' '不能留空'
bad 'local' '至少兩段'
bad 'ts' '至少兩段'
bad 'ts.local.' '結尾不要加 .'
bad '.ts.local' '不是網域'
bad 'x..y' '不是網域'
bad '-x.y' '不是網域'
bad 'x-.y' '不是網域'
bad 'x_y.z' '不是網域'
bad 'ts local.x' '不是網域'
bad '10.0.0.1' '最後一段不能全是數字'
bad 'ts.123' '最後一段不能全是數字'
bad 'https://ts.local' '不是網域'
bad 'ts.local:443' '不是網域'
bad '*.ts.local' '不是網域'
bad 'bücher.example' 'punycode'
bad $'ts.local\nevil' '不是網域'
bad "$(printf 'a%.0s' {1..64}).example" '不是網域'
bad "$(printf 'a%.0s' {1..63}).$(printf 'b%.0s' {1..63}).$(printf 'c%.0s' {1..63}).$(printf 'd%.0s' {1..63}).com" '太長'

# 重疊（Headscale isSafeServerURL：相同或主機在網域之下），大小寫不分
overlap() { # <host> <base> <0|1>
    local rc=0
    woow_magic_dns_overlaps "$1" "$2" || rc=$?
    if [[ ${rc} == "$3" ]]; then echo "PASS overlap [$1] [$2] -> ${rc}"; else echo "FAIL overlap [$1] [$2]: rc ${rc} (want $3)"; fail=1; fi
}
overlap 'example.com' 'example.com' 0
overlap 'vpn.example.com' 'example.com' 0
overlap 'VPN.Example.com' 'example.COM' 0
overlap 'homeassistant.local' 'ts.local' 1
overlap 'myexample.com' 'example.com' 1
overlap 'example.com' 'vpn.example.com' 1
overlap 'example.com' '' 1

# woow_magic_dns_check：剛改的值（或第一次啟動）不合格就停；更新前就在使用的值只寫 warning
check() { # <options 的值> <上次 config.yaml 的 base_domain，- = 沒有 config.yaml> -> rc in ${rc}
    rm -f "${work}/log" "${work}/config.yaml"
    jq -n --arg v "$1" '{magic_dns_base_domain: $v, ngrok_authtoken: "fake-token"}' > "${work}/options.json"
    [[ "$2" == - ]] || printf 'dns:\n  base_domain: "%s"\n' "$2" > "${work}/config.yaml"
    rc=0
    ( woow_magic_dns_check "${work}/options.json" "${work}/config.yaml" ) || rc=$?
    touch "${work}/log"
}
expect() { # <label> <want rc> <want options value> <log must contain> [log must not contain]
    local got log
    got=$(jq -r .magic_dns_base_domain "${work}/options.json")
    log=$(< "${work}/log")
    if [[ ${rc} == "$2" && "${got}" == "$3" && "${log}" == *"$4"* && ( -z "${5:-}" || "${log}" != *"$5"* ) \
        && "${log}" != *fake-token* && "$(jq -r .ngrok_authtoken "${work}/options.json")" == fake-token ]]; then
        echo "PASS $1"
    else
        echo "FAIL $1: rc ${rc} (want $2), value [${got}] (want [$3]), log: ${log}"; fail=1
    fi
}
check 'ts.local' -;                    expect 'first start, default: silent' 0 'ts.local' '' 'WARN'
check ' Corp.Example.COM ' 'ts.local'; expect 'new valid value is normalised' 0 'corp.example.com' '' 'WARN'
check 'local' -;                       expect 'first start, bad value stops' 1 'local' 'NOK 設定錯誤：MagicDNS 網域「local」要有至少兩段'
check 'ts_new.x' 'ts.local';           expect 'changed to a bad value stops' 1 'ts_new.x' 'NOK 設定錯誤：MagicDNS 網域'
check '' 'ts.local';                   expect 'cleared value stops' 1 '' 'NOK 設定錯誤：MagicDNS 網域不能留空'
check 'home' 'home';                   expect 'bad value already in use only warns' 0 'home' 'WARN MagicDNS 網域「home」' 'NOK'
check 'ts.local.' 'ts.local.';         expect 'in-use trailing dot only warns, kept as is' 0 'ts.local.' 'WARN' 'NOK'
check 'home' 'ts.local';               expect 'in-use value differs: stops' 1 'home' 'NOK'

# 靜態：cont-init 在 render 前呼叫；schema 維持 str（升級不會被 Supervisor 擋）
grep -q 'source /usr/lib/woow-headscale/magic-dns-domain.sh' "${cont_init}" \
    || { echo 'FAIL cont-init does not source magic-dns-domain.sh'; fail=1; }
check_line=$(grep -n 'woow_magic_dns_check "${OPTIONS}" "${HEADSCALE_CONFIG}"' "${cont_init}" | cut -d: -f1)
render_line=$(grep -n -- '-template /usr/share/tempio/headscale.config.gtpl' "${cont_init}" | cut -d: -f1)
[[ -n "${check_line}" && -n "${render_line}" && ${check_line} -lt ${render_line} ]] \
    || { echo 'FAIL cont-init must check the MagicDNS domain before rendering'; fail=1; }
[[ "$(yq -r '.schema.magic_dns_base_domain' "${addon_dir}/config.yaml")" == str ]] \
    || { echo 'FAIL schema magic_dns_base_domain must stay str'; fail=1; }
default=$(yq -r '.options.magic_dns_base_domain' "${addon_dir}/config.yaml")
woow_magic_dns_domain "${default}" > /dev/null || { echo "FAIL default ${default} must pass the rule"; fail=1; }

# 實際的 cont-init 第 3 段（server_url 與 MagicDNS 網域重疊，大小寫不分）
cat > "${work}/bashio.sh" <<STUB
bashio::config() { jq -r --arg k "\$1" '.[\$k] // empty' "${work}/options.json"; }
bashio::log.info() { echo "INFO \$*"; }
bashio::log.warning() { echo "WARN \$*"; }
bashio::exit.nok() { echo "FATAL \$*"; exit 1; }
STUB
sed -n '/^# 3\. 驗證/,/^# 4\./p' "${cont_init}" > "${work}/init-3.sh"
grep -q 'server_host' "${work}/init-3.sh" || { echo 'FAIL harness: no section 3 in cont-init'; exit 1; }
sed -n '/已知坑：server_url 網域等於/,/以 ngrok public URL 覆寫 server_url/p' "${run_script}" | sed '$d' > "${work}/run-ngrok.sh"
grep -q 'ngrok_host' "${work}/run-ngrok.sh" || { echo 'FAIL harness: no ngrok overlap block in services.d/headscale/run'; exit 1; }

section3() { # <server_url> <rendered base_domain>
    jq -n --arg u "$1" '{server_url: $u}' > "${work}/options.json"
    # 0.1.10：第 3 段讀 render 後的 server_url（留空時已換成主機名稱的網址），不再讀設定頁
    printf 'server_url: "%s"\ndns:\n  base_domain: "%s"\n' "$1" "$2" > "${work}/rendered.yaml"
    rc=0
    out=$(HEADSCALE_CONFIG="${work}/rendered.yaml" bash -c "set -euo pipefail; source '${work}/bashio.sh'; source '${work}/init-3.sh'" 2>&1) || rc=$?
}
ngrokrun() { # <ngrok server_url> <rendered base_domain>
    printf 'dns:\n  base_domain: "%s"\n' "$2" > "${work}/rendered.yaml"
    rc=0
    out=$(CONFIG="${work}/rendered.yaml" server_url="$1" bash -c "set -euo pipefail; source '${work}/bashio.sh'; source '${work}/run-ngrok.sh'" 2>&1) || rc=$?
}
want() { # <label> <want rc> <must contain>
    if [[ ${rc} == "$2" && "${out}" == *"$3"* ]]; then echo "PASS $1"; else echo "FAIL $1: rc ${rc} (want $2), output: ${out}"; fail=1; fi
}
section3 'http://homeassistant.local:28080' 'ts.local';     want 'section 3: unrelated domains pass' 0 ''
section3 'https://VPN.Example.com' 'example.com';           want 'section 3: server host under the domain stops (any case)' 1 'FATAL 設定錯誤'
section3 'https://example.com:8443/' 'example.com';         want 'section 3: same host stops' 1 'FATAL 設定錯誤'
ngrokrun 'https://abc.ngrok-free.app' 'ts.local';           want 'run: ngrok host unrelated passes' 0 ''
ngrokrun 'https://abc.ngrok-free.app' 'ngrok-free.app';     want 'run: ngrok host under the domain stops' 1 'FATAL ngrok public URL 的網域（abc.ngrok-free.app）在 magic_dns_base_domain'
ngrokrun 'https://ABC.ngrok-free.app' 'abc.ngrok-free.app'; want 'run: ngrok host equal (any case) stops' 1 'FATAL ngrok public URL 的網域（abc.ngrok-free.app）與 magic_dns_base_domain 相同'

if [[ ${fail} == 0 ]]; then echo 'ALL PASS'; else echo 'SOME FAILED'; exit 1; fi
