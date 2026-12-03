#!/usr/bin/env python3
"""Copy an isolated PG16 cluster to an empty PG17 cluster using pg_dumpall.

This is an operator-run migration primitive, not an addon startup hook. Both
servers must be private loopback listeners, and all application writers must
be stopped for the whole run. It never switches or deletes either cluster.
The dump contains password hashes and must stay on a private encrypted volume.
Only trusted source clusters are permitted: a restore executes source SQL as
superuser. The target must be a dedicated throwaway or new cluster, never a
shared PaaS PostgreSQL server. This helper does not copy the Odoo filestore.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


class MigrationError(Exception):
    pass


def run(argv, *, capture=False, env=None):
    # PostgreSQL can emit arbitrarily many notices (including SQL or secret
    # fragments). No caller consumes stderr, so discard it instead of buffering
    # unbounded output in memory or retaining it in an exception.
    result = subprocess.run(argv, stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, text=True, env=env, check=False)
    if result.returncode:
        # SQL dumps may contain secret-bearing SQL. Never print command output.
        raise MigrationError(f'{Path(argv[0]).name} failed (exit {result.returncode}); no cutover was performed')
    return result.stdout if capture else None


def postgres_env(bindir):
    # Do not let PGHOST, PGSERVICE, PGOPTIONS or a user's .pgpass redirect the
    # two deliberately local connections. The isolated servers use trust.
    env = {k: v for k, v in os.environ.items() if not k.startswith('PG')}
    env['PGPASSFILE'] = '/dev/null'
    env['PATH'] = str(bindir) + os.pathsep + os.environ.get('PATH', '')
    return env


def inspect(psql, port, user, database='postgres'):
    sql = """SELECT json_build_object(
      'version', current_setting('server_version_num')::int,
      'superuser', (SELECT rolsuper FROM pg_roles WHERE rolname=current_user),
      'roles', (SELECT coalesce(json_agg(rolname ORDER BY rolname),'[]'::json)
                FROM pg_roles WHERE rolname !~ '^pg_'),
      'databases', (SELECT coalesce(json_agg(datname ORDER BY datname),'[]'::json)
                    FROM pg_database WHERE datallowconn),
      'database_owners', (SELECT json_object_agg(datname, pg_get_userbyid(datdba)) FROM pg_database),
      'clients', (SELECT count(*) FROM pg_stat_activity
                  WHERE backend_type='client backend' AND pid <> pg_backend_pid()),
      'tablespaces', (SELECT count(*) FROM pg_tablespace WHERE spcname NOT IN ('pg_default','pg_global')),
      'prepared_transactions', (SELECT count(*) FROM pg_prepared_xacts),
      'replication_slots', (SELECT count(*) FROM pg_replication_slots),
      'subscriptions', (SELECT count(*) FROM pg_subscription),
      'blocked_databases', (SELECT count(*) FROM pg_database WHERE NOT datallowconn AND datname <> 'template0'),
      'user_objects', (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                       WHERE n.nspname NOT IN ('pg_catalog','information_schema')
                       AND n.nspname NOT LIKE 'pg_toast%'),
      'user_functions', (SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
                         WHERE n.nspname NOT IN ('pg_catalog','information_schema')
                         AND n.nspname NOT LIKE 'pg_toast%'),
      'extensions', (SELECT count(*) FROM pg_extension WHERE extname <> 'plpgsql'),
      'encoding', (SELECT pg_encoding_to_char(encoding) FROM pg_database WHERE datname='template0'),
      'collate', (SELECT datcollate FROM pg_database WHERE datname='template0'),
      'ctype', (SELECT datctype FROM pg_database WHERE datname='template0'),
      'provider', (SELECT datlocprovider FROM pg_database WHERE datname='template0')
    )::text"""
    output = run([str(psql), '-X', '-A', '-t', '-w', '-v', 'ON_ERROR_STOP=1',
                  '-h', '127.0.0.1', '-p', str(port), '-U', user, '-d', database, '-c', sql],
                 capture=True, env=postgres_env(psql.parent))
    try:
        return json.loads(output)
    except (ValueError, TypeError) as exc:
        raise MigrationError('could not inspect PostgreSQL cluster') from exc


def check_source(value, bootstrap):
    if not 160000 <= value['version'] < 170000 or not value['superuser']:
        raise MigrationError('source must be PostgreSQL 16 with a superuser connection')
    if value['clients'] != 0:
        raise MigrationError('source still has other client connections')
    if bootstrap in value['roles']:
        raise MigrationError('bootstrap role already exists in source')
    if 'postgres' not in value['roles']:
        raise MigrationError('source must contain a postgres role')
    if any(value[k] != 0 for k in ('tablespaces', 'prepared_transactions', 'replication_slots', 'subscriptions', 'blocked_databases')):
        raise MigrationError('source has unsupported tablespaces, prepared transactions, replication or unavailable databases')


def quote_identifier(value):
    # Both names came from PostgreSQL catalogs, but they are still untrusted SQL.
    if not isinstance(value, str) or '\x00' in value:
        raise MigrationError('invalid PostgreSQL identifier')
    return '"' + value.replace('"', '""') + '"'


def check_target(value, bootstrap, source):
    if not 170000 <= value['version'] < 180000 or not value['superuser']:
        raise MigrationError('target must be PostgreSQL 17 with a superuser connection')
    if (value['clients'] != 0 or value['roles'] != [bootstrap]
            or value['databases'] != ['postgres', 'template1']
            or any(value[k] != 0 for k in (
                'user_objects', 'user_functions', 'extensions', 'tablespaces',
                'prepared_transactions', 'replication_slots', 'subscriptions', 'blocked_databases'))):
        raise MigrationError('target is not a fresh, unused cluster')
    if any(value[k] != source[k] for k in ('encoding', 'collate', 'ctype', 'provider')):
        raise MigrationError('source and target template0 locale/encoding differ')


def migrate(args):
    if not args.confirm_writers_stopped:
        raise MigrationError('stop all source writers and explicitly confirm before running')
    if args.source_port == args.target_port:
        raise MigrationError('source and target ports must differ')
    if not args.bootstrap_user.startswith('ha_migration_') or not args.bootstrap_user.replace('_', '').isalnum() or not args.bootstrap_user.isascii():
        raise MigrationError('target bootstrap user must be an ASCII ha_migration_ identifier')
    bindir = Path(args.pg17_bin)
    psql, dumpall = bindir / 'psql', bindir / 'pg_dumpall'
    for tool in (psql, dumpall, bindir / 'pg_dump'):
        if not tool.is_file() or not os.access(tool, os.X_OK):
            raise MigrationError(f'missing PostgreSQL 17 executable: {tool.name}')
    source = inspect(psql, args.source_port, args.source_user)
    check_source(source, args.bootstrap_user)
    target = inspect(psql, args.target_port, args.bootstrap_user)
    check_target(target, args.bootstrap_user, source)
    check_target(inspect(psql, args.target_port, args.bootstrap_user, 'template1'), args.bootstrap_user, source)
    directory = Path(args.private_dir)
    st = directory.stat()
    if not directory.is_dir() or directory.is_symlink() or st.st_uid != os.geteuid() or st.st_mode & 0o077:
        raise MigrationError('private directory must be owned by current user and mode 0700 or stricter')
    dump = directory / 'cluster.sql'
    fd = os.open(dump, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    # pg_dumpall invokes sibling pg_dump; clear PG connection overrides and use explicit arguments.
    env = postgres_env(bindir)
    try:
        run([str(dumpall), '-w', '-h', '127.0.0.1', '-p', str(args.source_port), '-U', args.source_user,
             '--file', str(dump)], env=env)
        # pg_dumpall is a multi-database script; ON_ERROR_STOP makes an incomplete restore fail closed.
        run([str(psql), '-X', '-w', '-v', 'ON_ERROR_STOP=1', '-h', '127.0.0.1', '-p', str(args.target_port),
             '-U', args.bootstrap_user, '-d', 'postgres', '-f', str(dump)], env=env)
        # initdb gives template0, template1 and postgres to the temporary
        # bootstrap role. pg_dumpall does not consistently reset those owners.
        for database, owner in source['database_owners'].items():
            sql = 'ALTER DATABASE ' + quote_identifier(database) + ' OWNER TO ' + quote_identifier(owner)
            run([str(psql), '-X', '-w', '-v', 'ON_ERROR_STOP=1', '-h', '127.0.0.1', '-p', str(args.target_port),
                 '-U', args.bootstrap_user, '-d', 'postgres', '-c', sql], env=env)
        restored = inspect(psql, args.target_port, args.bootstrap_user)
        if (sorted(restored['roles']) != sorted(source['roles'] + [args.bootstrap_user])
                or restored['databases'] != source['databases']
                or restored['database_owners'] != source['database_owners']):
            raise MigrationError('restored roles, databases or database owners differ from source')
    except BaseException:
        # A failed destination is intentionally not cleaned or restarted automatically.
        raise
    return {'source_major': 16, 'target_major': 17, 'roles': len(source['roles']),
            'databases': len(source['databases']), 'dump': str(dump),
            'cutover_performed': False, 'bootstrap_role_retained': True}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--pg17-bin', default='/usr/lib/postgresql/17/bin')
    p.add_argument('--source-port', type=int, required=True)
    p.add_argument('--target-port', type=int, required=True)
    p.add_argument('--source-user', default='postgres')
    p.add_argument('--bootstrap-user', required=True)
    p.add_argument('--private-dir', required=True)
    p.add_argument('--confirm-writers-stopped', action='store_true')
    try:
        print(json.dumps(migrate(p.parse_args())))
    except (MigrationError, OSError) as exc:
        print(f'migration refused or failed: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
