#!/bin/sh
# log_level must reach code-server as --log, mapped from bashio's levels to
# code-server's own (code-server 4.139.1 accepts only trace, debug, info, warn,
# error and refuses to start on anything else), and the Dockerfile must add
# that flag to the upstream run script.
set -eu
repo=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd -P)
map() { sh "$repo/rootfs/usr/local/bin/woow-code-server-log-level" "$@"; }

[ "$(map trace)" = trace ]
[ "$(map debug)" = debug ]
[ "$(map info)" = info ]
[ "$(map notice)" = info ]
[ "$(map warning)" = warn ]
[ "$(map error)" = error ]
[ "$(map fatal)" = error ]
[ "$(map)" = info ]
[ "$(map bogus)" = info ]

# Every level the option's schema allows maps to a level code-server accepts.
levels=$(yq -r '.schema.log_level' "$repo/config.yaml" | sed -n 's/^list(\(.*\))?$/\1/p' | tr '|' ' ')
[ -n "$levels" ]
for level in $levels; do
    case "$(map "$level")" in
        trace | debug | info | warn | error) ;;
        *) echo "log_level $level maps to no code-server level" >&2; exit 1 ;;
    esac
done

# The Dockerfile inserts the flag after upstream's --disable-update-check line.
grep -Fq "old='options+=(--disable-update-check)'" "$repo/Dockerfile"
grep -Fq 'options+=(--log \"\$(/usr/local/bin/woow-code-server-log-level \"\$(bashio::config '"'log_level' 'info'"')\")\")' "$repo/Dockerfile"
echo 'log_level: every add-on level reaches code-server as a valid --log level'
