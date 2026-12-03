#!/usr/bin/with-contenv bashio
# ==============================================================================
# 00-postgres-init.sh
# Initialize PostgreSQL 17 cluster, configure auth, sync password
# ==============================================================================
set -e

declare PG_DATA="/data/postgres"
declare PG_BIN="/usr/lib/postgresql/17/bin"
declare DB_PASSWORD

# This must precede every write, including ownership repair and config changes.
PG_LAYOUT=$(/usr/local/lib/postgres-layout.sh /data init)

# Only the init stage may migrate a clean, stopped PG16 cluster. The helper
# upgrades a separate working copy, preserves the original and keeps a durable
# hold on every interrupted attempt. Odoo and supervised PostgreSQL have not
# started yet. The operator must retain an independently verified backup before
# updating a real installation; the local preserved copy is not that backup.
if [ "${PG_LAYOUT}" = "pg16" ]; then
    python3 /usr/local/lib/postgres-migrate.py --data-root /data
    PG_LAYOUT=$(/usr/local/lib/postgres-layout.sh /data init)
    [ "${PG_LAYOUT}" = "existing" ] || exit 1
fi

# Keep a durable marker throughout initialization, including configuration
# and temporary role synchronization. PG_VERSION and pg_control can already
# exist when initdb is interrupted; their presence alone is not completion.
INIT_MARKER=/data/postgres-init-in-progress
mkdir "${INIT_MARKER}"
sync -f /data

DB_PASSWORD=$(bashio::config 'db_password')

# Read timezone
TZ=$(bashio::config 'TZ')
TZ="${TZ:-Asia/Taipei}"

# ---------- 1. initdb if cluster does not exist ----------
if [ "${PG_LAYOUT}" = "new" ]; then
    bashio::log.info "PostgreSQL cluster not found, initializing..."
    mkdir "${PG_DATA}"
    chown postgres:postgres "${PG_DATA}"
    chmod 0700 "${PG_DATA}"

    s6-setuidgid postgres \
        "${PG_BIN}/initdb" \
            --pgdata="${PG_DATA}" \
            --auth-local=peer \
            --encoding=UTF8 \
            --locale=C

    bashio::log.info "PostgreSQL cluster initialized at ${PG_DATA}"
fi

# ---------- 1b. Give an existing cluster back to postgres ----------
# A Home Assistant restore wipes /data and copies the backup back as root
# (Supervisor's shutil.copytree keeps no owner), so every file of the cluster
# arrives owned by root and PostgreSQL, which runs as postgres, cannot open
# its own data directory. Only what is wrong is changed: on an ordinary
# start, and after initdb above, nothing matches and this is one walk of the
# directory. find does not follow symbolic links (-P is its default) and
# chown -h changes a link itself, never what it points to. PostgreSQL
# refuses a data directory whose mode is neither 0700 nor 0750; initdb makes
# it 0700, and that is the mode it is given back.
REPAIRED=""
NOT_OWNED=$(find "${PG_DATA}" \( ! -user postgres -o ! -group postgres \) -printf '.' | wc -c)
if [ "${NOT_OWNED}" -gt 0 ]; then
    find "${PG_DATA}" \( ! -user postgres -o ! -group postgres \) \
        -exec chown -h postgres:postgres {} +
    REPAIRED="${NOT_OWNED} files given back to postgres:postgres"
fi
PG_DATA_MODE=$(stat -c '%a' "${PG_DATA}")
if [ "${PG_DATA_MODE}" != "700" ]; then
    chmod 0700 "${PG_DATA}"
    REPAIRED="${REPAIRED:+${REPAIRED}, }mode ${PG_DATA_MODE} -> 700"
fi
if [ -n "${REPAIRED}" ]; then
    bashio::log.info "Repaired ${PG_DATA} (a restore copies it back owned by root): ${REPAIRED}"
fi

# ---------- 2. Write pg_hba.conf ----------
bashio::log.info "Writing pg_hba.conf..."
cat > "${PG_DATA}/pg_hba.conf" <<'EOF'
# TYPE  DATABASE  USER  ADDRESS        METHOD
local   all       all                  peer
host    all       all   127.0.0.1/32   scram-sha-256
EOF
chown postgres:postgres "${PG_DATA}/pg_hba.conf"

# ---------- 3. Write postgresql.conf override ----------
bashio::log.info "Writing postgresql.conf overrides..."
mkdir -p "${PG_DATA}/conf.d"
chown postgres:postgres "${PG_DATA}/conf.d"

cat > "${PG_DATA}/conf.d/ha-override.conf" <<EOF
listen_addresses = '127.0.0.1'
port = 5432
timezone = '${TZ}'
log_timezone = '${TZ}'
EOF
chown postgres:postgres "${PG_DATA}/conf.d/ha-override.conf"

if ! grep -q "include_dir = 'conf.d'" "${PG_DATA}/postgresql.conf"; then
    echo "include_dir = 'conf.d'" >> "${PG_DATA}/postgresql.conf"
fi

# ---------- 4. Start PG temporarily, create/update odoo role ----------
# A failed pg_ctl start can leave a detached server. Mark this invocation in
# its command line so even that failure never authorizes stopping an existing
# postmaster. No persistent PostgreSQL setting is changed by this token.
TEMP_PG_TOKEN="ha_init_${BASHPID}_${RANDOM}_${RANDOM}"

stop_temp_postgres() {
    # Read /proc and run pg_ctl as postgres: container root need not have
    # SYS_PTRACE or CAP_KILL. Cleanup needs no new files or writable logs.
    s6-setuidgid postgres python3 - "${PG_DATA}" "${PG_BIN}" "${TEMP_PG_TOKEN}" "${1:-cleanup}" <<'PY'
import os
from pathlib import Path
import stat
import subprocess
import sys

data, bindir, token, purpose = sys.argv[1:]
pidfile = Path(data) / 'postmaster.pid'

def identity():
    fd = os.open(pidfile, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        meta = os.fstat(fd)
        if not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.geteuid() or meta.st_size > 8192:
            raise ValueError()
        lines = os.read(fd, 8193).decode().splitlines()
    finally:
        os.close(fd)
    if len(lines) < 2 or not lines[0].isdigit() or int(lines[0]) <= 1 or lines[1] != data:
        raise ValueError()
    proc = Path('/proc') / lines[0]
    args = (proc / 'cmdline').read_bytes().split(b'\0')
    start = (proc / 'stat').read_text().rsplit(')', 1)[1].split()[19]
    setting = os.fsencode('cluster_name=' + token)
    if (proc.stat().st_uid != os.geteuid()
            or (proc / 'exe').resolve(strict=True) != (Path(bindir) / 'postgres').resolve(strict=True)
            or args.count(b'-D') != 1 or args[args.index(b'-D') + 1] != os.fsencode(data)
            or args.count(setting) != 1 or args[args.index(setting) - 1] != b'-c'):
        raise ValueError()
    return lines[0], start

try:
    owned = identity()
    # An immediate stop belongs only to failure cleanup. It must not convert a
    # failed normal shutdown into successful init and clear the durable marker.
    for mode in (('fast',) if purpose == 'normal' else ('fast', 'immediate')):
        # Recheck before fallback; a replacement process/PID file is not ours.
        if identity() != owned:
            raise ValueError()
        try:
            stopped = subprocess.run(
                [str(Path(bindir) / 'pg_ctl'), 'stop', '-D', data,
                 '-m', mode, '-w', '-t', '30'],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=35, check=False)
            if stopped.returncode == 0 and not os.path.lexists(pidfile):
                sys.exit(0)
        except subprocess.TimeoutExpired:
            pass
except (OSError, ValueError, IndexError):
    pass
sys.exit(1)
PY
}

cleanup_temp_postgres() {
    local status=$1
    trap - EXIT
    # Do not interrupt an already bounded cleanup or recursively re-enter it.
    trap '' TERM INT
    if ! stop_temp_postgres; then
        bashio::log.error "Temporary PostgreSQL shutdown unconfirmed; startup marker retained for operator recovery"
        [ "${status}" -ne 0 ] || status=1
    fi
    exit "${status}"
}

# Refuse even a stale PID file; this attempt must never adopt another server.
# The durable init marker remains for inspection, including on this refusal.
if [ -e "${PG_DATA}/postmaster.pid" ] || [ -L "${PG_DATA}/postmaster.pid" ]; then
    bashio::log.error "PostgreSQL PID file already exists; startup marker retained for operator recovery"
    exit 1
fi
trap 'cleanup_temp_postgres $?' EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
bashio::log.info "Starting PostgreSQL temporarily to sync role..."
s6-setuidgid postgres \
    "${PG_BIN}/pg_ctl" start \
        -D "${PG_DATA}" \
        -w -t 30 \
        -o "-c listen_addresses='' -c logging_collector=off -c cluster_name=${TEMP_PG_TOKEN}"

# Escape single quotes in password for SQL safety
SAFE_PW="${DB_PASSWORD//\'/\'\'}"

# Use local socket connection (matched by 'local trust' in pg_hba.conf)
s6-setuidgid postgres psql -v ON_ERROR_STOP=1 <<EOSQL
DO \$\$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'odoo') THEN
        CREATE ROLE odoo WITH LOGIN CREATEDB PASSWORD '${SAFE_PW}';
    ELSE
        ALTER ROLE odoo WITH PASSWORD '${SAFE_PW}';
    END IF;
END
\$\$;
EOSQL

bashio::log.info "PostgreSQL role 'odoo' synchronized"

# Stop temporary PG — the real one starts via services.d
stop_temp_postgres normal
trap - EXIT TERM INT

# Flush the cluster and config before allowing supervised services to start.
# A crash at any earlier point leaves the marker and blocks the next start.
sync -f "${PG_DATA}"
rmdir "${INIT_MARKER}"
sync -f /data

bashio::log.info "PostgreSQL init complete"
