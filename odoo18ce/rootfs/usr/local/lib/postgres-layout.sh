#!/usr/bin/env bash
# Check the persistent layout before initdb, ownership repair or server start.
# This is deliberately read-only. A migration journal/staging directory is
# never interpreted as permission to select a cluster automatically.
set -eu
data=${1:?data directory required}
mode=${2:?init or run required}
case "$mode" in init|run) ;; *) exit 2 ;; esac
fail() { printf 'PostgreSQL startup blocked: %s\n' "$*" >&2; exit 1; }

for path in "$data/postgres-init-in-progress" "$data/postgres-upgrade-hold" "$data/postgres-lab-writer-active" "$data/postgres-migration" "$data/postgres17-staging"; do
    if [ -e "$path" ] || [ -L "$path" ]; then
        fail "migration is incomplete ($path); preserve all directories and recover manually"
    fi
done
cluster=$data/postgres
if [ ! -e "$cluster" ] && [ ! -L "$cluster" ]; then
    [ "$mode" = init ] || fail 'data directory is missing'
    for path in "$data/postgres16-preserved" "$data/postgres16-backup"; do
        if [ -e "$path" ] || [ -L "$path" ]; then
            fail "old data exists at $path; refusing to initialize"
        fi
    done
    printf 'new\n'
    exit 0
fi
if [ ! -d "$cluster" ] || [ -L "$cluster" ]; then fail 'data path is not a real directory'; fi
if [ ! -f "$cluster/PG_VERSION" ] || [ -L "$cluster/PG_VERSION" ]; then
    fail 'existing data directory has no valid PG_VERSION; refusing to initialize'
fi
version=$(cat "$cluster/PG_VERSION") || fail 'cannot read PG_VERSION'
case "$version" in
    17|16) ;;
    *) fail "unsupported PostgreSQL data version: $version" ;;
esac
if [ ! -f "$cluster/global/pg_control" ] || [ -L "$cluster/global/pg_control" ]; then fail 'missing pg_control'; fi
for path in "$cluster/global" "$cluster/base" "$cluster/pg_wal"; do
    if [ ! -d "$path" ] || [ -L "$path" ]; then fail "incomplete or unsupported cluster layout: $path"; fi
done
if [ "$version" = 16 ]; then
    [ "$mode" = init ] || fail 'PostgreSQL 16 data must complete migration before services start'
    printf 'pg16\n'
    exit 0
fi
printf 'existing\n'
