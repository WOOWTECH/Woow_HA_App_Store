#!/usr/bin/env bash
# no_logs (0.1.8) decides whether tailscaled uploads its logs to Tailscale.
#
# Up to 0.1.7 the opt-out (--no-logs-no-support) followed log_level: it was
# passed unless bashio was at debug/trace. Now only an explicit
# `no_logs: false` turns it off, whatever the log level, and the MagicDNS
# proxies resolve log.tailscale.com exactly when logs are uploaded.
set -euo pipefail

addon_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
rc="${addon_dir}/rootfs/etc/s6-overlay/s6-rc.d"
tmpdir=$(mktemp -d)
trap 'rm -rf -- "${tmpdir}"' EXIT

fail() {
    printf 'FAIL: %s\n' "$*" >&2
    exit 1
}

cat > "${tmpdir}/bashio-stub" <<'STUB'
bashio::log.info() { :; }
bashio::log.notice() { printf 'NOTICE %s\n' "$*" >> "$TEST_DIR/log"; }
bashio::debug() { [[ "$TEST_DEBUG" == 1 ]]; }
bashio::addon.port() { printf '\n'; }
bashio::var.has_value() { [[ -n "${1:-}" && "$1" != null ]]; }
bashio::fs.file_exists() { [[ -e "$1" ]]; }
bashio::exit.nok() { printf 'ERROR %s\n' "$*" >&2; exit 1; }
# no_logs: TEST_NO_LOGS is true, false or empty (the key is missing).
bashio::config() {
    case "$1" in
        login_server) printf 'https://controlplane.tailscale.com\n' ;;
        no_logs) printf '%s\n' "${TEST_NO_LOGS:-null}" ;;
        *) printf '\n' ;;
    esac
}
bashio::config.true() {
    case "$1" in
        accept_dns) return 0 ;;
        no_logs) [[ "${TEST_NO_LOGS:-}" == true ]] ;;
        *) return 1 ;;
    esac
}
bashio::config.false() { [[ "$1" == no_logs && "${TEST_NO_LOGS:-}" == false ]]; }
STUB

cat > "${tmpdir}/tailscaled" <<'STUB'
#!/usr/bin/env bash
printf '%s\n' "$@" > "$TEST_DIR/argv"
STUB
chmod +x "${tmpdir}/tailscaled"

# tailscaled_flags <name> <no_logs> <debug>: the flags tailscaled was started with.
tailscaled_flags() {
    local case_dir="${tmpdir}/$1"
    mkdir -p "${case_dir}"
    sed -e "s#/opt/tailscaled#${tmpdir}/tailscaled#g" \
        -e "s#/etc/resolv\.#${case_dir}/resolv.#g" \
        -- "${rc}/tailscaled/run" > "${case_dir}/run"
    TEST_DIR="${case_dir}" TEST_NO_LOGS="$2" TEST_DEBUG="$3" BASH_ENV="${tmpdir}/bashio-stub" \
        bash "${case_dir}/run" > "${case_dir}/out" 2>&1 || fail "$1: tailscaled/run failed: $(<"${case_dir}/out")"
    for _ in $(seq 1 100); do [[ -s "${case_dir}/argv" ]] && break; sleep 0.05; done
    [[ -s "${case_dir}/argv" ]] || fail "$1: tailscaled was not started"
    cat -- "${case_dir}/argv"
}

# upstream_list <name> <no_logs> <debug>: the names the MagicDNS proxies resolve.
upstream_list() {
    local case_dir="${tmpdir}/$1-list"
    mkdir -p "${case_dir}"
    sed -e "s#/etc/dnsmasq-black-white-list#${case_dir}/list#g" \
        -- "${rc}/init-magicdns-proxies-upstream-list/run" > "${case_dir}/run"
    TEST_DIR="${case_dir}" TEST_NO_LOGS="$2" TEST_DEBUG="$3" BASH_ENV="${tmpdir}/bashio-stub" \
        bash "${case_dir}/run" > "${case_dir}/out" 2>&1 || fail "$1: upstream list failed: $(<"${case_dir}/out")"
    cat -- "${case_dir}/list"
}

for debug in 0 1; do
    for no_logs in '' true; do
        name="opt_out_${no_logs:-missing}_debug${debug}"
        grep -qx -- '--no-logs-no-support' <<<"$(tailscaled_flags "${name}" "${no_logs}" "${debug}")" \
            || fail "${name}: --no-logs-no-support was not passed"
        ! grep -qx 'log.tailscale.com' <<<"$(upstream_list "${name}" "${no_logs}" "${debug}")" \
            || fail "${name}: log.tailscale.com resolved although logs are not uploaded"
    done
    name="upload_debug${debug}"
    ! grep -qx -- '--no-logs-no-support' <<<"$(tailscaled_flags "${name}" false "${debug}")" \
        || fail "${name}: --no-logs-no-support was passed with no_logs: false"
    grep -q 'no_logs is off' "${tmpdir}/${name}/log" || fail "${name}: the upload was not logged"
    grep -qx 'log.tailscale.com' <<<"$(upstream_list "${name}" false "${debug}")" \
        || fail "${name}: log.tailscale.com is not resolved while logs are uploaded"
done

printf 'PASS: no_logs controls the Tailscale log upload\n'
