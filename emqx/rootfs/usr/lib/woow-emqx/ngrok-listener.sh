# shellcheck shell=bash
# ==============================================================================
# Woow EMQX: the listener the ngrok tunnel forwards to
#
# Sourced by the emqx and ngrok services. With ngrok on (and PROXY protocol
# on), the emqx service adds one EMQX listener, tcp:ngrok, that listens only on
# 127.0.0.1:11883:
#   - PROXY protocol on: ngrok puts each client's real source address in front
#     of the connection, so EMQX sees that address instead of 127.0.0.1 (which
#     EMQX's built-in authorization rules trust with every topic);
#   - enable_authn = quick_deny_anonymous: a client without a username is
#     refused before authentication runs; the others go through EMQX's
#     authentication chain like on every other listener.
# The LAN listeners (1883, 8883, 8083, 8084) and the authorization rules are not
# changed. 11883 is not used by the usual add-ons on the host network
# (Mosquitto: 1883, 1884, 8883, 8884).
# ==============================================================================

readonly WOOW_EMQX_NGROK_HOST=127.0.0.1
readonly WOOW_EMQX_NGROK_PORT="${WOOW_EMQX_NGROK_PORT:-11883}"
readonly WOOW_EMQX_NGROK_LISTENER="${WOOW_EMQX_NGROK_HOST}:${WOOW_EMQX_NGROK_PORT}"

# True when the tunnel, and with it the listener, is wanted.
woow_emqx::ngrok_listener_wanted() {
    bashio::config.true 'ngrok_enabled' && bashio::config.true 'ngrok_proxy_protocol'
}

# The listener, as EMQX configuration overrides. The emqx service exports them
# after env_vars, so env_vars cannot weaken them.
woow_emqx::export_ngrok_listener() {
    export EMQX_LISTENERS__TCP__NGROK__ENABLE=true
    export EMQX_LISTENERS__TCP__NGROK__BIND="\"${WOOW_EMQX_NGROK_LISTENER}\""
    export EMQX_LISTENERS__TCP__NGROK__PROXY_PROTOCOL=true
    export EMQX_LISTENERS__TCP__NGROK__ENABLE_AUTHN=quick_deny_anonymous
}

# printf format text (not bytes) for one MQTT string: 2-byte length + ASCII.
# Callers pass only [0-9a-z-], so the text holds no % or backslash.
woow_emqx::mqtt_string_format() {
    printf '\\x%02x\\x%02x%s' $(( ${#1} >> 8 )) $(( ${#1} & 255 )) "$1"
}

# woow_emqx::mqtt_connack <client-id> [<username> <password>]
# Sends one MQTT 3.1.1 CONNECT to the ngrok listener the way ngrok delivers a
# client (a PROXY protocol header first) and prints the CONNACK return code:
# 0 accepted, 1 protocol version, 2 client id, 3 server unavailable, 4 bad
# username or password, 5 not authorized. An accepted connection is closed
# again with DISCONNECT. Returns 2 when nothing listens, 1 when no CONNACK
# comes back (within WOOW_EMQX_PROBE_TIMEOUT seconds).
woow_emqx::mqtt_connack() {
    local client_id="$1" username="${2:-}" password="${3:-}"
    local flags=2 payload length header fd reply
    payload=$(woow_emqx::mqtt_string_format "${client_id}")
    length=$(( 10 + 2 + ${#client_id} ))
    if [[ -n "${username}" ]]; then
        flags=$(( flags | 192 ))
        payload+=$(woow_emqx::mqtt_string_format "${username}")
        payload+=$(woow_emqx::mqtt_string_format "${password}")
        length=$(( length + 4 + ${#username} + ${#password} ))
    fi
    # One-byte remaining length: the strings passed here are short.
    (( length < 128 )) || return 1
    # Fixed header, protocol name MQTT, level 4, connect flags, keep-alive 60 s:
    # rendered as printf escape text first, written as bytes below.
    printf -v header '\\x10\\x%02x\\x00\\x04MQTT\\x04\\x%02x\\x00\\x3c' "${length}" "${flags}"
    if ! { exec {fd}<>"/dev/tcp/${WOOW_EMQX_NGROK_HOST}/${WOOW_EMQX_NGROK_PORT}"; } 2>/dev/null; then
        return 2
    fi
    # shellcheck disable=SC2059 # The format is built above from fixed escapes and [0-9a-z-] text.
    if ! printf "PROXY TCP4 127.0.0.1 127.0.0.1 40000 ${WOOW_EMQX_NGROK_PORT}\r\n${header}${payload}" \
        1>&"${fd}" 2>/dev/null; then
        exec {fd}>&-
        return 1
    fi
    reply=$(timeout "${WOOW_EMQX_PROBE_TIMEOUT:-5}" head -c 4 <&"${fd}" | od -An -tx1 | tr -d ' \n') || reply=''
    if [[ "${reply}" =~ ^200200([0-9a-f]{2})$ ]]; then
        if [[ "${BASH_REMATCH[1]}" == '00' ]]; then
            printf '\xe0\x00' 1>&"${fd}" 2>/dev/null || true
        fi
        exec {fd}>&-
        echo $(( 16#${BASH_REMATCH[1]} ))
        return 0
    fi
    exec {fd}>&-
    return 1
}

# woow_emqx::connack_verdict <code> <reason-if-accepted>: true only for an
# authentication verdict, CONNACK 4 (bad username or password) or 5 (not
# authorized). Anything else fails closed and prints why: the given reason for
# 0 (accepted), refused-<code> for a refusal that does not come from checking
# credentials (protocol, client id, server state).
woow_emqx::connack_verdict() {
    case "$1" in
        4 | 5) return 0 ;;
        0) echo "$2" ;;
        *) echo "refused-$1" ;;
    esac
    return 1
}

# woow_emqx::ngrok_listener_check: true when the ngrok listener refuses a client
# without a username AND a client with a made-up username and password, both
# with an authentication verdict (CONNACK 4 or 5), i.e. EMQX checks the
# credentials of everyone who comes in through ngrok. Anything else fails
# closed and prints why: unreachable, no-reply (no CONNACK, or none in time),
# anonymous, no-auth or refused-<code>.
woow_emqx::ngrok_listener_check() {
    local token code status
    token=$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n') || token="${RANDOM}${RANDOM}"
    if code=$(woow_emqx::mqtt_connack "woow-check-a-${token}"); then
        woow_emqx::connack_verdict "${code}" anonymous || return 1
    else
        status=$?
        if [[ "${status}" == 2 ]]; then echo unreachable; else echo no-reply; fi
        return 1
    fi
    if code=$(woow_emqx::mqtt_connack "woow-check-b-${token}" "woow-check-${token}" "x${token}${token}"); then
        woow_emqx::connack_verdict "${code}" no-auth || return 1
    else
        echo no-reply
        return 1
    fi
    return 0
}

# woow_emqx::ngrok_remote_addr <ngrok_tcp_addr>
# The reserved TCP address as host:port, with the rule PaaS checks when the
# service settings are saved (ngrok.remoteAddr, format host_port): host of at
# least two labels (letters, digits and '-', not at either end of a label; an
# IPv4 address has this form too), at most 253 characters; port 1-65535; no
# path, no blanks. Lower case. Like the PaaS chart's ngrok sidecar, what people
# paste is accepted: surrounding blanks, upper case, a leading tcp:// and one
# trailing '/'. Prints host:port and returns 0, or prints nothing and returns 1.
# Only blanks: prints nothing and returns 0 (not set, as an empty value on PaaS).
# The Supervisor schema stays str?: a match() pattern would make Supervisor
# refuse to start EMQX itself over this optional ngrok field after an update.
woow_emqx::ngrok_remote_addr() {
    local LC_ALL=C value="$1" label='[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?' host port
    value="${value//[[:space:]]/}"
    [[ -n "${value}" ]] || return 0
    [[ "${value}" =~ ^[A-Za-z0-9.:/-]+$ ]] || return 1
    value="${value,,}"
    value="${value#tcp://}"
    value="${value%/}"
    [[ "${value}" =~ ^(${label}(\.${label})+):([0-9]{1,5})$ ]] || return 1
    host="${value%:*}"
    port="${value##*:}"
    (( ${#host} <= 253 )) || return 1
    (( 10#${port} >= 1 && 10#${port} <= 65535 )) || return 1
    printf '%s' "${value}"
}
