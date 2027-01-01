#!/bin/sh
# The add-on keeps code-server's 3-hour reconnection grace time (0.1.27
# behaviour, owner decision 2027-01-01): the Dockerfile must replace the
# upstream 8.0.0 run script's 600-second line with 10800, exactly once, and the
# replacement must work on that upstream line.
set -eu
repo=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd -P)
df="$repo/Dockerfile"
grep -Fq "old='options+=(--reconnection-grace-time 600)'" "$df"
grep -Fq "new='options+=(--reconnection-grace-time 10800)'" "$df"
[ "$(grep -c -- "--reconnection-grace-time 10800" "$df")" = 1 ]
# Run the Dockerfile's own replacement on a copy of the upstream lines.
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
printf '%s\n' '#!/command/with-contenv bashio' 'options+=(--disable-workspace-trust)' \
    '# of closed sessions after 10 minutes, instead of the default of 3 hours.' \
    'options+=(--reconnection-grace-time 600)' 'exec code-server "${options[@]}"' > "$tmp/run"
cmd=$(sed -n '/old=.options+=(--reconnection-grace-time 600)/,/bash -n "\$run"/p' "$df" | sed 's/\\$//')
[ -n "$cmd" ]
# Same shell as the Dockerfile RUN (set -euo pipefail), in its own process so set -e applies.
patch() { { printf 'set -euo pipefail; run=%s;\n' "$tmp/run"; printf '%s\n' "$cmd"; } > "$tmp/patch.sh"; bash "$tmp/patch.sh"; }
patch >/dev/null
grep -Fxq 'options+=(--reconnection-grace-time 10800)' "$tmp/run"
if grep -Fq -- '--reconnection-grace-time 600' "$tmp/run"; then echo 'the 600-second line is still there' >&2; exit 1; fi
# The replacement must fail when upstream changes the line.
sed -i 's/--reconnection-grace-time 10800/--reconnection-grace-time 900/' "$tmp/run"
if patch >/dev/null 2>&1; then
    echo 'the grace-time patch did not fail on a changed upstream line' >&2; exit 1
fi
echo 'reconnection grace: the Dockerfile keeps code-server at 3 hours (10800 s)'
