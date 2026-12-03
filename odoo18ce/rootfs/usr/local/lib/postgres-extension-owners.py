#!/usr/bin/env python3
"""Preserve trusted pg_trgm ownership on the private pg_upgrade staging copy.

PostgreSQL 17 pg_upgrade changes extension ownership to its restoring user.
Use supported transactional DDL, never system-catalog writes: remove only
validated dependent indexes, recreate pg_trgm as its original owner, and
recreate the indexes. Unknown dependencies or changed member permissions fail
closed before cutover. The original PG16 directory is never connected here.
"""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import stat
import sys

MAX_BYTES = 8 * 1024 * 1024
MEMBERS = """WITH declared AS (
 SELECT d.classid,d.objid,d.objsubid FROM pg_depend d
 WHERE d.refclassid='pg_extension'::regclass AND d.refobjid=%s AND d.deptype='e'
 ) SELECT * FROM declared UNION
 SELECT d.classid,d.objid,d.objsubid FROM pg_depend d JOIN declared m
 ON d.refclassid=m.classid AND d.refobjid=m.objid
 WHERE d.deptype IN ('a','i') AND
   (d.classid IN ('pg_amop'::regclass,'pg_amproc'::regclass)
    OR (d.classid='pg_type'::regclass AND EXISTS (
      SELECT 1 FROM pg_type a JOIN pg_type b ON b.oid=a.typelem
      WHERE a.oid=d.objid AND b.typarray=a.oid AND b.oid=m.objid
      AND m.classid='pg_type'::regclass)))"""


class Refused(Exception):
    pass


def require(condition, message):
    if not condition:
        raise Refused(message)


def connect(args, database):
    import psycopg2
    connection = psycopg2.connect(host=args.socket, port=args.port, user='postgres',
        dbname=database, passfile='/dev/null', connect_timeout=10,
        options='-c search_path=pg_catalog -c statement_timeout=300000 '
                '-c lock_timeout=5000 -c quote_all_identifiers=on -c client_min_messages=error')
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_user,inet_server_addr(),current_setting('server_version_num')::int/10000")
            user, address, major = cursor.fetchone()
            require(user == 'postgres' and address is None and major == args.major, 'server identity')
        connection.rollback()
    except BaseException:
        connection.close()
        raise
    return connection


def member_state(cursor, extension):
    cursor.execute("""WITH m AS (""" + MEMBERS + """)
        SELECT i.type,i.schema,i.name,i.identity,
          CASE m.classid
            WHEN 'pg_proc'::regclass THEN pg_get_userbyid(p.proowner)
            WHEN 'pg_type'::regclass THEN pg_get_userbyid(t.typowner)
            WHEN 'pg_operator'::regclass THEN pg_get_userbyid(o.oprowner)
            WHEN 'pg_opclass'::regclass THEN pg_get_userbyid(c.opcowner)
            WHEN 'pg_opfamily'::regclass THEN pg_get_userbyid(f.opfowner)
            WHEN 'pg_amop'::regclass THEN ''
            WHEN 'pg_amproc'::regclass THEN ''
          END,
          CASE WHEN p.proacl IS NULL THEN NULL ELSE
            ARRAY(SELECT x::text FROM unnest(p.proacl) x ORDER BY x::text COLLATE "C") END,
          CASE WHEN t.typacl IS NULL THEN NULL ELSE
            ARRAY(SELECT x::text FROM unnest(t.typacl) x ORDER BY x::text COLLATE "C") END,
          obj_description(m.objid,(SELECT relname FROM pg_class WHERE oid=m.classid)),
          (SELECT relname FROM pg_class WHERE oid=m.classid),
          CASE WHEN m.classid='pg_amop'::regclass THEN
            (SELECT jsonb_build_array(amopstrategy,amoppurpose,amopopr::regoperator::text,
                (SELECT amname FROM pg_am WHERE oid=amopmethod)) FROM pg_amop WHERE oid=m.objid)
          WHEN m.classid='pg_amproc'::regclass THEN
            (SELECT jsonb_build_array(amprocnum,amproc::regprocedure::text) FROM pg_amproc WHERE oid=m.objid)
          END,
          CASE m.classid
            WHEN 'pg_proc'::regclass THEN jsonb_build_array(pg_get_functiondef(p.oid),
              p.provolatile,p.proparallel,p.proisstrict,p.prosecdef,p.proleakproof,
              p.procost::text,p.prorows::text,p.proconfig)
            WHEN 'pg_type'::regclass THEN jsonb_build_array(t.typlen,t.typbyval,t.typtype,
              t.typcategory,t.typispreferred,t.typisdefined,t.typdelim,t.typalign,t.typstorage,
              t.typinput::regprocedure::text,t.typoutput::regprocedure::text,
              t.typreceive::regprocedure::text,t.typsend::regprocedure::text,
              t.typmodin::regprocedure::text,t.typmodout::regprocedure::text,
              t.typanalyze::regprocedure::text,t.typndims,t.typnotnull,t.typdefault)
            WHEN 'pg_operator'::regclass THEN jsonb_build_array(o.oprkind,o.oprcanmerge,o.oprcanhash,
              o.oprleft::regtype::text,o.oprright::regtype::text,o.oprresult::regtype::text,
              o.oprcode::regprocedure::text,o.oprrest::regprocedure::text,o.oprjoin::regprocedure::text,
              o.oprcom::regoperator::text,o.oprnegate::regoperator::text)
            WHEN 'pg_opclass'::regclass THEN jsonb_build_array(c.opcdefault,
              (SELECT amname FROM pg_am WHERE oid=c.opcmethod),c.opcintype::regtype::text,
              c.opckeytype::regtype::text,(SELECT n.nspname||'.'||fam.opfname FROM pg_opfamily fam
                JOIN pg_namespace n ON n.oid=fam.opfnamespace WHERE fam.oid=c.opcfamily))
            WHEN 'pg_opfamily'::regclass THEN jsonb_build_array((SELECT amname FROM pg_am WHERE oid=f.opfmethod))
          END
        FROM m CROSS JOIN LATERAL pg_identify_object(m.classid,m.objid,m.objsubid) i
        LEFT JOIN pg_proc p ON m.classid='pg_proc'::regclass AND p.oid=m.objid
        LEFT JOIN pg_type t ON m.classid='pg_type'::regclass AND t.oid=m.objid
        LEFT JOIN pg_operator o ON m.classid='pg_operator'::regclass AND o.oid=m.objid
        LEFT JOIN pg_opclass c ON m.classid='pg_opclass'::regclass AND c.oid=m.objid
        LEFT JOIN pg_opfamily f ON m.classid='pg_opfamily'::regclass AND f.oid=m.objid
        ORDER BY i.type COLLATE "C",i.identity COLLATE "C"
        """, (extension,))
    members = cursor.fetchall()
    require(0 < len(members) < 1000, 'extension member bounds')
    allowed = {'pg_proc', 'pg_type', 'pg_operator', 'pg_opclass', 'pg_opfamily', 'pg_amop', 'pg_amproc'}
    require(all(row[4] is not None and row[8] in allowed for row in members), 'unsupported extension member')
    return json.loads(json.dumps(members))


def dependent_indexes(cursor, extension):
    cursor.execute("""WITH members AS (""" + MEMBERS + """),
        referenced AS (SELECT * FROM members UNION ALL
          SELECT 'pg_extension'::regclass,%s::oid,0),
        dependencies AS (
          SELECT DISTINCT d.classid,d.objid,d.objsubid FROM pg_depend d
          JOIN referenced r ON d.refclassid=r.classid AND d.refobjid=r.objid
          WHERE NOT EXISTS (SELECT 1 FROM members m WHERE m.classid=d.classid AND m.objid=d.objid)
        ) SELECT (SELECT relname FROM pg_class WHERE oid=d.classid),d.objid,d.objsubid,c.relkind
          FROM dependencies d LEFT JOIN pg_class c ON d.classid='pg_class'::regclass AND c.oid=d.objid
        """, (extension, extension))
    dependencies = cursor.fetchall()
    # Automatically dependent array types belong to pg_trgm's base type and
    # are recreated by CREATE EXTENSION. Everything else must be an index.
    indexes = []
    for kind, oid, subid, relation_kind in dependencies:
        if kind == 'pg_type':
            cursor.execute("""SELECT count(*) FROM pg_type a JOIN pg_type base ON base.oid=a.typelem
              WHERE a.oid=%s AND base.typarray=a.oid AND EXISTS (
                SELECT 1 FROM pg_depend m WHERE m.classid='pg_type'::regclass AND m.objid=base.oid
                AND m.refclassid='pg_extension'::regclass AND m.refobjid=%s AND m.deptype='e')""", (oid, extension))
            require(cursor.fetchone()[0] == 1 and subid == 0, 'unsupported dependent type')
            continue
        require(kind == 'pg_class' and relation_kind == 'i' and subid == 0, 'unsupported extension dependency')
        cursor.execute("""SELECT n.nspname,c.relname,pg_get_userbyid(c.relowner),
          pg_get_indexdef(c.oid),obj_description(c.oid,'pg_class'),
          c.reloptions,c.reltablespace,c.relpersistence,am.amname,
          i.indisvalid,i.indisready,i.indisunique,i.indisprimary,i.indisexclusion,
          i.indisreplident,i.indisclustered,t.relkind,tn.nspname,
          EXISTS(SELECT 1 FROM pg_constraint WHERE conindid=c.oid)
          FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
          JOIN pg_index i ON i.indexrelid=c.oid JOIN pg_class t ON t.oid=i.indrelid
          JOIN pg_namespace tn ON tn.oid=t.relnamespace JOIN pg_am am ON am.oid=c.relam
          WHERE c.oid=%s""", (oid,))
        row = cursor.fetchone()
        require(row is not None and row[0] == row[17] == 'public'
                and row[6] == 0 and row[7] == 'p' and row[8] in ('gin', 'gist')
                and row[9] and row[10] and not any(row[11:16])
                and row[16] == 'r' and not row[18], 'unsupported dependent index')
        indexes.append({'schema': row[0], 'name': row[1], 'owner': row[2],
                        'definition': row[3], 'comment': row[4], 'options': row[5]})
    require(len(indexes) <= 10000, 'index bounds')
    return sorted(indexes, key=lambda x: (x['schema'], x['name']))


def extension_state(cursor):
    # Recreating extensions/indexes must not execute unrelated user DDL hooks.
    cursor.execute("SELECT count(*) FROM pg_event_trigger WHERE evtenabled <> 'D'")
    require(cursor.fetchone() == (0,), 'enabled event triggers are unsupported')
    cursor.execute("""SELECT e.oid,e.extname,e.extversion,pg_get_userbyid(e.extowner),
      n.nspname,e.extrelocatable,obj_description(e.oid,'pg_extension')
      FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace
      ORDER BY e.extname COLLATE "C"
      """
    )
    rows = cursor.fetchall()
    require(all(row[1] in ('plpgsql', 'pg_trgm') for row in rows), 'unsupported extension')
    result = []
    for oid, name, version, owner, namespace, relocatable, comment in rows:
        item = {'name': name, 'version': version, 'owner': owner, 'schema': namespace,
                'relocatable': relocatable, 'comment': comment}
        if name == 'pg_trgm':
            require(namespace == 'public' and version == '1.6' and relocatable, 'unsupported pg_trgm version or schema')
            item['members'] = member_state(cursor, oid)
            item['indexes'] = dependent_indexes(cursor, oid)
        result.append(item)
    return result


def databases(args):
    with closing(connect(args, 'postgres')) as connection, connection.cursor() as cursor:
        cursor.execute('SELECT datname FROM pg_database WHERE datallowconn ORDER BY datname COLLATE "C"')
        names = [row[0] for row in cursor.fetchall()]
    require(1 <= len(names) <= 100, 'database bounds')
    return names


def capture(args):
    snapshot = {'format': 1, 'databases': []}
    for name in databases(args):
        with closing(connect(args, name)) as connection, connection.cursor() as cursor:
            cursor.execute('SET TRANSACTION READ ONLY')
            snapshot['databases'].append({'name': name, 'extensions': extension_state(cursor)})
    data = json.dumps(snapshot).encode()
    require(len(data) <= MAX_BYTES, 'snapshot bound')
    fd = os.open(args.snapshot, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(data); stream.flush(); os.fsync(stream.fileno())


def restore_database(connection, expected):
    from psycopg2 import sql
    with connection.cursor() as cursor:
        current = extension_state(cursor)
        require([e['name'] for e in current] == [e['name'] for e in expected], 'extension inventory changed')
        for before, now in zip(expected, current):
            # Index definitions are deparsed by different majors. Use the
            # staging server's current definitions for recreate; independent
            # full schema validation still compares PG16 and PG17 separately.
            for field in ('name', 'version', 'schema', 'relocatable', 'comment'):
                require(before[field] == now[field], 'extension identity changed')
            if now['name'] == 'pg_trgm':
                require(before['members'] == now['members'], 'extension member permissions changed')
                def metadata(items):
                    return [{k: v for k, v in item.items() if k != 'definition'} for item in items]
                require(metadata(before['indexes']) == metadata(now['indexes']), 'extension index metadata changed')
            if before['owner'] == now['owner']:
                continue
            require(now['name'] == 'pg_trgm' and now['owner'] == 'postgres', 'unexpected extension ownership change')
            cursor.execute("SELECT trusted FROM pg_available_extension_versions WHERE name='pg_trgm' AND version=%s", (now['version'],))
            require(cursor.fetchone() == (True,), 'extension not trusted')
            for index in now['indexes']:
                cursor.execute(sql.SQL('DROP INDEX {}.{} RESTRICT').format(sql.Identifier(index['schema']), sql.Identifier(index['name'])))
            cursor.execute('DROP EXTENSION pg_trgm RESTRICT')
            cursor.execute(sql.SQL('SET LOCAL ROLE {}').format(sql.Identifier(before['owner'])))
            cursor.execute(sql.SQL('CREATE EXTENSION pg_trgm WITH SCHEMA public VERSION {}').format(sql.Literal(before['version'])))
            cursor.execute('RESET ROLE')
            cursor.execute(sql.SQL('COMMENT ON EXTENSION pg_trgm IS {}').format(sql.Literal(before['comment'])))
            for index in now['indexes']:
                cursor.execute(sql.SQL('SET LOCAL ROLE {}').format(sql.Identifier(index['owner'])))
                cursor.execute(index['definition'])
                cursor.execute(sql.SQL('COMMENT ON INDEX {}.{} IS {}').format(sql.Identifier(index['schema']), sql.Identifier(index['name']), sql.Literal(index['comment'])))
                cursor.execute('RESET ROLE')
            actual = next(e for e in extension_state(cursor) if e['name'] == 'pg_trgm')
            require(actual == dict(now, owner=before['owner']), 'extension recreate verification failed')


def restore(args):
    fd = os.open(args.snapshot, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                and not info.st_mode & 0o077 and info.st_size <= MAX_BYTES, 'private snapshot required')
        snapshot = json.load(stream)
    require(snapshot['format'] == 1 and [d['name'] for d in snapshot['databases']] == databases(args), 'database inventory changed')
    for database in snapshot['databases']:
        connection = connect(args, database['name'])
        try:
            restore_database(connection, database['extensions'])
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('capture', 'restore'))
    parser.add_argument('--socket', required=True)
    parser.add_argument('--port', required=True, type=int)
    parser.add_argument('--snapshot', required=True)
    args = parser.parse_args()
    args.major = 16 if args.operation == 'capture' else 17
    require(Path(args.socket).is_absolute() and os.geteuid() != 0, 'private postgres invocation required')
    (capture if args.operation == 'capture' else restore)(args)
    print('extension ownership: verified', flush=True)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        print('extension ownership verification failed; staging retained', file=sys.stderr)
        sys.exit(1)
