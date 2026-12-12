#!/usr/bin/env bash
# Renders rootfs/usr/share/tempio/headscale.config.gtpl with the image's own
# tempio for several option sets (the defaults, every DNS server choice, every
# node expiry, MagicDNS off, and options without the 0.1.5 keys) and checks
# the generated values, then runs `headscale configtest` on each result, so
# Headscale itself accepts what the add-on writes.
#
# Needs docker and a built image. Usage:
#   bash headscale/tests/test-config-render.sh <image>
set -euo pipefail

image=${1:?usage: test-config-render.sh <image>}

docker run --rm -i --entrypoint /bin/bash "${image}" -s <<'SCRIPT'
set -euo pipefail
mkdir -p /var/lib/headscale /etc/headscale /var/run/headscale
echo '[]' > /etc/headscale/dns_records.json

base='"server_url":"http://homeassistant.local:28080","log_level":"info","ipv4_prefix":"100.64.0.0/10","ipv6_prefix":"fd7a:115c:a1e0::/48","magic_dns_base_domain":"ts.local","create_default_user":true,"ngrok_enabled":false,"ngrok_authtoken":"","ngrok_mode":"http","ngrok_domain":""'

# check <options JSON extra> <magic_dns> <first nameserver> <node expiry>
check() {
    printf '{%s%s}' "${base}" "$1" > /tmp/options.json
    tempio -conf /tmp/options.json \
        -template /usr/share/tempio/headscale.config.gtpl \
        -out /tmp/config.yaml
    got="$(yq -r '.dns.magic_dns' /tmp/config.yaml)"
    got+=" $(yq -r '.dns.nameservers.global[0]' /tmp/config.yaml)"
    got+=" $(yq -r '.dns.nameservers.global | length' /tmp/config.yaml)"
    got+=" $(yq -r '.node.expiry' /tmp/config.yaml)"
    want="$2 $3 4 $4"
    if [[ "${got}" != "${want}" ]]; then
        echo "FAIL: options {$1}: got '${got}', want '${want}'" >&2
        exit 1
    fi
    headscale configtest -c /tmp/config.yaml
    echo "PASS: {$1} -> ${got}"
}

check ',"magic_dns":true,"dns_nameservers":"cloudflare","node_expiry":"0"' true 1.1.1.1 0
check ',"magic_dns":false,"dns_nameservers":"google","node_expiry":"90d"' false 8.8.8.8 90d
check ',"magic_dns":true,"dns_nameservers":"quad9","node_expiry":"180d"' true 9.9.9.9 180d
check ',"magic_dns":true,"dns_nameservers":"cloudflare","node_expiry":"365d"' true 1.1.1.1 365d
# Options written before 0.1.5 knew these keys: the defaults.
check '' true 1.1.1.1 0
SCRIPT
