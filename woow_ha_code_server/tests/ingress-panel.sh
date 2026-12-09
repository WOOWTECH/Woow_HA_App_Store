#!/bin/sh
# woow-ingress-panel must POST ingress_panel=true only when the Supervisor
# says the panel is off. A POST while it is already on makes HA Core log
# "ValueError: Overwriting panel ..." on every start (pipeline #279).
set -eu
repo=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd -P)
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
mkdir -p "$scratch/bin"
# Fake curl: logs each call's method and URL, answers from FAKE_INFO /
# FAKE_POST_CODE. FAKE_INFO=fail makes the info call fail like curl -f does.
cat > "$scratch/bin/curl" <<'FAKE'
#!/bin/sh
method=GET url=
for a in "$@"; do
    case "$a" in POST) method=POST ;; http://*) url=$a ;; esac
done
echo "$method $url" >> "$FAKE_LOG"
if [ "$method" = POST ]; then
    printf '%s' "${FAKE_POST_CODE:-200}"
    exit 0
fi
[ "$FAKE_INFO" = fail ] && exit 22
printf '%s' "$FAKE_INFO"
FAKE
chmod +x "$scratch/bin/curl"
export PATH="$scratch/bin:$PATH" FAKE_LOG="$scratch/calls" SUPERVISOR_TOKEN=t

run() {
    : > "$FAKE_LOG"
    FAKE_INFO=$1 sh "$repo/rootfs/usr/local/bin/woow-ingress-panel"
}
posts() { grep -c '^POST http://supervisor/addons/self/options$' "$FAKE_LOG" || true; }

[ "$(run '{"result":"ok","data":{"ingress_panel":true}}')" = already ]
[ "$(posts)" = 0 ]
grep -qx 'GET http://supervisor/addons/self/info' "$FAKE_LOG"

[ "$(run '{"result":"ok","data":{"ingress_panel":false}}')" = enabled ]
[ "$(posts)" = 1 ]

[ "$(FAKE_POST_CODE=500 run '{"result":"ok","data":{"ingress_panel":false}}')" = failed ]
[ "$(posts)" = 1 ]

[ "$(run fail)" = unknown ]
[ "$(posts)" = 0 ]
[ "$(run 'not json')" = unknown ]
[ "$(posts)" = 0 ]
[ "$(run '{"result":"ok","data":{}}')" = unknown ]
[ "$(posts)" = 0 ]

[ "$(SUPERVISOR_TOKEN= run fail)" = no-token ]
[ ! -s "$FAKE_LOG" ]
echo 'Ingress panel: POSTs only when the Supervisor reports it off'
