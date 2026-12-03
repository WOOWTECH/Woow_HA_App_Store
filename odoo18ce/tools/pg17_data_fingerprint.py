#!/usr/bin/env python3
"""Fingerprint a REAL, quiescent Odoo cold restore before/after PG16 -> PG17.

Run with the same private JSON configuration on each isolated restore::

    python3 pg17_data_fingerprint.py capture --output /private/source.json < /private/config.json
    python3 pg17_data_fingerprint.py capture --output /private/target.json < /private/config.json
    python3 pg17_data_fingerprint.py compare --baseline /private/source.json \
        --target /private/target.json --output /private/comparison.json

Configuration keys: socket_dir (absolute Unix socket directory), port, db_user,
databases (explicit list, normally all six), filestore_root (parent of the
per-database filestores), writers_stopped (must be true), optional db_password
and statement_timeout_seconds (default 300, per statement). --config can read
an owner-only regular JSON file instead of stdin. Outputs are new mode-0600
files; no identifiers, records, paths or exception details are logged.

Every ordinary table is streamed through COPY, sorted by COLLATE "C" on a
JSONB object of text-valued columns. Fixed output settings preserve NULLs,
duplicate rows, numeric scale, JSON text and array bounds without collation or
physical-row-order dependencies. Only built-in scalar/array types are allowed.
Catalog signatures omit OIDs, physical storage, statistics and dropped-column
number gaps. Ordinary inheritance records ordered parent links and column/
constraint locality and inheritance counts. COPY uses ONLY on every ordinary
table, so descendant rows are not counted again through their ancestors.
SQL definitions use PostgreSQL's non-pretty deparser. PG16/17
locale catalog names are normalized. Extension versions remain significant.
Format v3 also canonicalizes one deparser change in column defaults,
constraints, indexes and views: a constant character-varying ARRAY cast to
text[] versus the same constants individually cast to text. Literal spelling,
element order and every other cast/expression remain significant. This does
not normalize table data, routine/trigger bodies, ownership or permissions.

Supported scope: ordinary public tables (including inheritance), sequences, views, indexes, default
constraints, SQL/PLpgSQL functions/procedures and triggers, and plpgsql/pg_trgm.
Other schemas, partitions, foreign/materialized tables, other routine languages
or kinds, user types/collations, RLS, large objects and replication fail explicitly.
Views, routines and triggers are fingerprinted as definitions, never invoked.
Role attributes/memberships/settings are checked, but password verifiers are
not read. Extra migration bootstrap roles are reported as real differences.

Connections are REPEATABLE READ READ ONLY from startup, with PG environment
overrides removed and no TCP fallback. No ORM, nextval, DDL or DML is executed.
Sorting can use PostgreSQL temporary disk: budget for the largest table's
expanded JSON sort. This tool does not fence writers; the operator must keep
Odoo, cron, integrations and filesystem writers stopped for the entire scan.
Other database clients are rejected at both ends of each scan; sequences and
files are not MVCC snapshots. SHA-256 identifiers are not anonymization: keep
metrics private. Successful capture may contain preexisting missing/corrupt
files or a null base-module version; comparison checks those observations
exactly instead of repairing or silently excusing them.
"""
from __future__ import annotations

import argparse
import errno
import hashlib
import json
import os
import re
import stat
import sys
from contextlib import contextmanager
from pathlib import Path

FORMAT = "odoo-pg16-pg17-fingerprint-v3"
MAX_CONFIG = 128 * 1024
USER_NAMESPACE = "n.nspname <> 'information_schema' AND n.nspname !~ '^pg_'"
BUILTIN_TYPES = frozenset({
    "bool", "int2", "int4", "int8", "numeric", "float4", "float8", "text",
    "varchar", "bpchar", "bytea", "date", "timestamp", "timestamptz", "time",
    "timetz", "interval", "uuid", "json", "jsonb", "inet", "cidr", "macaddr",
    "macaddr8", "bit", "varbit",
})
FILE_COUNTS = ("references", "ok", "missing", "corrupt", "unsafe",
               "checksum_mismatch", "size_mismatch")


class FingerprintError(Exception):
    """Only fixed, non-sensitive categories may cross the CLI boundary."""


def encoded(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("ascii")


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def identifier(value):
    if not isinstance(value, str) or not value or "\x00" in value:
        raise FingerprintError("invalid_identifier")
    return '"' + value.replace('"', '""') + '"'


def qualified(schema, name):
    return identifier(schema) + "." + identifier(name)


_SQL_WORD = re.compile(r"[A-Za-z_\x80-\U0010ffff][A-Za-z_0-9$\x80-\U0010ffff]*")
_SQL_DOLLAR = re.compile(r"\$(?:[A-Za-z_\x80-\U0010ffff][A-Za-z_0-9\x80-\U0010ffff]*)?\$")


def _definition_tokens(sql):
    """Spans, not a SQL reformatter. Comments/quoted bodies are opaque barriers.

    The connection fixes standard_conforming_strings=on. E/U& quotes still
    need escape-aware scanning so apparent SQL inside them is never visited.
    Incomplete quotes/comments return None, preserving the whole definition.
    """
    result, pos, size = [], 0, len(sql)
    while pos < size:
        start = pos
        if sql[pos] in " \t\r\n\f\v":
            pos += 1
            continue
        kind = "symbol"
        if sql.startswith("--", pos):
            kind = "opaque"
            while pos < size and sql[pos] not in "\r\n":
                pos += 1
        elif sql.startswith("/*", pos):
            kind, depth, pos = "opaque", 1, pos + 2
            while pos < size and depth:
                if sql.startswith("/*", pos):
                    depth, pos = depth + 1, pos + 2
                elif sql.startswith("*/", pos):
                    depth, pos = depth - 1, pos + 2
                else:
                    pos += 1
            if depth:
                return None
        else:
            dollar = _SQL_DOLLAR.match(sql, pos)
            quote = re.match(r"(?:[eEbBxXnN]|[uU]&)?'|(?:[uU]&)?\"", sql[pos:pos + 3])
            if dollar:
                kind = "opaque"
                end = sql.find(dollar[0], dollar.end())
                if end < 0:
                    return None
                pos = end + len(dollar[0])
            elif quote:
                prefix = quote[0][:-1]
                delimiter = quote[0][-1]
                kind = "string" if not prefix and delimiter == "'" else "quoted"
                pos += len(quote[0])
                while pos < size:
                    if sql[pos] == delimiter:
                        if pos + 1 < size and sql[pos + 1] == delimiter:
                            pos += 2
                            continue
                        pos += 1
                        break
                    if prefix.lower() in ("e", "u&") and sql[pos] == "\\":
                        pos += 2
                    else:
                        pos += 1
                else:
                    return None
                if pos > size:
                    return None
            elif word := _SQL_WORD.match(sql, pos):
                kind, pos = "word", word.end()
            else:
                pos += 2 if sql.startswith("::", pos) else 1
        result.append((kind, sql[start:pos], start, pos))
    return result


def normalize_sql_definition(sql):
    """Only the proven PG16/17 constant varchar ARRAY -> text deparser change.

    Recognize (ARRAY['x'::character varying, ...])::text[] or
    ARRAY[('x'::character varying)::text, ...]. No typmods, NULLs, expressions,
    nested arrays, qualified/custom types, comments or prefixed strings are
    accepted inside that grammar. Other parentheses and bytes stay intact.
    """
    if sql is None:
        return None
    tokens = _definition_tokens(sql)
    if tokens is None:
        return sql

    def token(index, spelling):
        return (index < len(tokens) and tokens[index][0] in ("word", "symbol")
                and tokens[index][1].lower() == spelling)

    def text_type(index):
        return token(index, "text") or (index < len(tokens) and tokens[index][:2] == ("quoted", '"text"'))

    def match(index, whole):
        if whole:
            if not token(index, "("):
                return None
            index += 1
        if not token(index, "array") or not token(index + 1, "["):
            return None
        index += 2
        literals = []
        while True:
            if not whole:
                if not token(index, "("):
                    return None
                index += 1
            if (index >= len(tokens) or tokens[index][0] != "string"
                    or not token(index + 1, "::") or not token(index + 2, "character")
                    or not token(index + 3, "varying")):
                return None
            literals.append(tokens[index][1])
            index += 4
            if not whole:
                if not token(index, ")") or not token(index + 1, "::") or not text_type(index + 2):
                    return None
                index += 3
            if token(index, ","):
                index += 1
                continue
            if not token(index, "]"):
                return None
            index += 1
            break
        if whole:
            if (not token(index, ")") or not token(index + 1, "::") or not text_type(index + 2)
                    or not token(index + 3, "[") or not token(index + 4, "]")):
                return None
            index += 5
            # Never consume only the prefix of a differently dimensioned cast.
            if token(index, "["):
                return None
        canonical = "ARRAY[" + ", ".join("(" + value + '::character varying)::"text"'
                                        for value in literals) + "]"
        return index, canonical

    parts, copied, index = [], 0, 0
    while index < len(tokens):
        found = match(index, whole=True) or match(index, whole=False)
        if found is None:
            index += 1
            continue
        end, canonical = found
        parts.extend((sql[copied:tokens[index][2]], canonical))
        copied, index = tokens[end - 1][3], end
    parts.append(sql[copied:])
    return "".join(parts)


def absolute_parts(value):
    if (not isinstance(value, str) or not value.startswith("/") or
            any(c in value for c in ("\x00", "\n", "\r", ",")) or
            any(p in ("", ".", "..") for p in value.split("/")[1:])):
        raise FingerprintError("invalid_path")
    return value.split("/")[1:]


def validate_config(config):
    allowed = {"socket_dir", "port", "db_user", "db_password", "databases",
               "filestore_root", "writers_stopped", "statement_timeout_seconds"}
    if not isinstance(config, dict) or set(config) - allowed:
        raise FingerprintError("invalid_config")
    for key in ("socket_dir", "filestore_root"):
        absolute_parts(config.get(key))
    if config.get("writers_stopped") is not True:
        raise FingerprintError("writers_not_confirmed_stopped")
    if type(config.get("port")) is not int or not 1 <= config["port"] <= 65535:
        raise FingerprintError("invalid_config")
    names = config.get("databases")
    if (not isinstance(names, list) or not 1 <= len(names) <= 100 or
            any(not isinstance(n, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_. $-]{0,62}", n)
                for n in names) or len(set(names)) != len(names)):
        raise FingerprintError("invalid_database_list")
    for key in ("db_user", "db_password"):
        value = config.get(key, "")
        if not isinstance(value, str) or "\x00" in value or len(value) > 4096:
            raise FingerprintError("invalid_config")
    if not config.get("db_user"):
        raise FingerprintError("invalid_config")
    timeout = config.get("statement_timeout_seconds", 300)
    if type(timeout) is not int or not 1 <= timeout <= 86400:
        raise FingerprintError("invalid_config")
    return dict(config, statement_timeout_seconds=timeout)


@contextmanager
def clean_pg_environment():
    saved = {k: v for k, v in os.environ.items() if k.startswith("PG")}
    try:
        for k in saved:
            del os.environ[k]
        yield
    finally:
        os.environ.update(saved)


def connect(config, database, driver):
    # Validate directory ancestors too: an explicit Unix path must not resolve
    # through an unexpected symlink. The socket is checked without following it.
    directory = open_directory(config["socket_dir"])
    os.close(directory)
    socket = Path(config["socket_dir"]) / (".s.PGSQL." + str(config["port"]))
    if not stat.S_ISSOCK(socket.lstat().st_mode):
        raise FingerprintError("unix_socket_required")
    options = ("-c default_transaction_read_only=on -c search_path=pg_catalog "
               "-c timezone=UTC -c datestyle=ISO,YMD -c intervalstyle=postgres "
               "-c extra_float_digits=3 -c bytea_output=hex -c row_security=off "
               "-c client_min_messages=error -c work_mem=32MB -c lock_timeout=5000 "
               "-c quote_all_identifiers=on -c standard_conforming_strings=on "
               "-c stats_fetch_consistency=none -c statement_timeout=" +
               str(config["statement_timeout_seconds"] * 1000))
    with clean_pg_environment():
        connection = driver.connect(
            host=config["socket_dir"], port=config["port"], dbname=database,
            user=config["db_user"], password=config.get("db_password", ""),
            passfile="/dev/null", sslmode="disable", connect_timeout=10,
            application_name="pg17_data_fingerprint", client_encoding="UTF8",
            options=options)
    try:
        connection.set_session(isolation_level="REPEATABLE READ", readonly=True,
                               autocommit=False)
    except BaseException:
        connection.close()
        raise
    return connection


def rows(cursor, sql, params=None):
    cursor.execute(sql, params)
    return cursor.fetchall()


def one(cursor, sql, params=None):
    result = rows(cursor, sql, params)
    if len(result) != 1:
        raise FingerprintError("unexpected_catalog_result")
    return result[0]


class CopyHash:
    """Bounded memory COPY sink; COPY text escapes embedded row newlines."""

    def __init__(self):
        self.hash = hashlib.sha256()
        self.rows = 0
        self.bytes = 0
        self.last = b""

    def write(self, value):
        block = value.encode("utf-8") if isinstance(value, str) else value
        self.hash.update(block)
        self.rows += block.count(b"\n")
        self.bytes += len(block)
        if block:
            self.last = block[-1:]
        return len(value)

    def result(self):
        if self.bytes and self.last != b"\n":
            raise FingerprintError("incomplete_copy_stream")
        return {"rows": self.rows, "sha256": self.hash.hexdigest()}


def table_copy_sql(schema, table, columns):
    # A projected record avoids jsonb_build_array's 100-argument limit on wide
    # Odoo tables. Text values preserve JSON duplicates and array lower bounds.
    if not columns:
        raise FingerprintError("unsupported_zero_column_table")
    projection = ", ".join(identifier(c) + "::pg_catalog.text AS " + identifier(c)
                           for c in columns)
    return ("COPY (SELECT row_json FROM (SELECT pg_catalog.to_jsonb(r)::text AS row_json "
            "FROM (SELECT " + projection + " FROM ONLY " + qualified(schema, table) +
            ") AS r) AS canonical ORDER BY row_json COLLATE pg_catalog.\"C\") "
            "TO STDOUT WITH (FORMAT text, ENCODING 'UTF8')")


def require_supported(cursor):
    checks = {
        "unsupported_schema": "SELECT count(*) FROM pg_namespace n WHERE " + USER_NAMESPACE +
            " AND n.nspname <> 'public'",
        "unsupported_extension": "SELECT count(*) FROM pg_extension WHERE extname NOT IN ('plpgsql','pg_trgm')",
        "unsupported_relation": "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE " +
            USER_NAMESPACE + " AND (c.relkind NOT IN ('r','i','S','v') OR c.relispartition OR "
            "c.relrowsecurity OR c.relforcerowsecurity OR c.relpersistence <> 'p')",
        # Ordinary Odoo action tables use inheritance. Reject only edges
        # outside the supported ordinary/public table topology, including
        # partition/index inheritance and a pending partition detach.
        "unsupported_inheritance": """SELECT count(*) FROM pg_inherits i
            JOIN pg_class child ON child.oid=i.inhrelid
            JOIN pg_namespace cn ON cn.oid=child.relnamespace
            JOIN pg_class parent ON parent.oid=i.inhparent
            JOIN pg_namespace pn ON pn.oid=parent.relnamespace
            WHERE child.relkind <> 'r' OR parent.relkind <> 'r'
              OR child.relispartition OR parent.relispartition OR i.inhdetachpending
              OR cn.nspname <> 'public' OR pn.nspname <> 'public'""",
        "unsupported_large_objects": "SELECT count(*) FROM pg_largeobject_metadata",
        "unsupported_replication": "SELECT (SELECT count(*) FROM pg_subscription) + "
            "(SELECT count(*) FROM pg_publication) + (SELECT count(*) FROM pg_replication_slots) + "
            "(SELECT count(*) FROM pg_prepared_xacts)",
        "unsupported_routine": "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace "
            "JOIN pg_language l ON l.oid=p.prolang WHERE " +
            USER_NAMESPACE + " AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE "
            "d.classid='pg_proc'::regclass AND d.objid=p.oid AND d.deptype='e') "
            "AND (l.lanname NOT IN ('sql','plpgsql') OR p.prokind NOT IN ('f','p'))",
        "unsupported_type": "SELECT count(*) FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace WHERE " +
            USER_NAMESPACE + " AND t.typtype <> 'c' AND t.typelem=0 AND NOT EXISTS "
            "(SELECT 1 FROM pg_depend d WHERE d.classid='pg_type'::regclass AND d.objid=t.oid AND d.deptype='e')",
        "unsupported_collation": "SELECT count(*) FROM pg_collation c JOIN pg_namespace n ON n.oid=c.collnamespace WHERE " + USER_NAMESPACE,
        "unsupported_tablespace": "SELECT count(*) FROM pg_tablespace WHERE spcname NOT IN ('pg_default','pg_global')",
        "unsupported_rule": "SELECT count(*) FROM pg_rewrite r JOIN pg_class c ON c.oid=r.ev_class "
            "JOIN pg_namespace n ON n.oid=c.relnamespace WHERE " + USER_NAMESPACE + " AND r.rulename <> '_RETURN'",
        "unsupported_event_trigger": "SELECT count(*) FROM pg_event_trigger",
        "unsupported_policy": "SELECT count(*) FROM pg_policy",
        "unsupported_foreign_server": "SELECT count(*) FROM pg_foreign_server",
        # Prevent text projections from invoking a user-supplied cast routine.
        # 16384 is PostgreSQL's FirstNormalObjectId on both supported majors.
        "unsupported_cast": "SELECT count(*) FROM pg_cast WHERE oid >= 16384",
        "unsupported_language": "SELECT count(*) FROM pg_language WHERE lanname NOT IN ('internal','c','sql','plpgsql')",
    }
    # These independently definable schema objects have no place in the
    # supported Odoo schema. Extension-owned pg_trgm operators/classes are OK.
    for catalog, namespace in (("pg_operator", "oprnamespace"), ("pg_opclass", "opcnamespace"),
                               ("pg_opfamily", "opfnamespace"), ("pg_conversion", "connamespace"),
                               ("pg_ts_config", "cfgnamespace"), ("pg_ts_dict", "dictnamespace"),
                               ("pg_ts_parser", "prsnamespace"), ("pg_ts_template", "tmplnamespace")):
        checks["unsupported_schema_object_" + catalog] = (
            "SELECT count(*) FROM " + catalog + " o JOIN pg_namespace n ON n.oid=o." + namespace +
            " WHERE " + USER_NAMESPACE + " AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE "
            "d.classid='" + catalog + "'::regclass AND d.objid=o.oid AND d.deptype='e')")
    for category, query in checks.items():
        if one(cursor, query)[0]:
            raise FingerprintError(category)


def quiet(cursor):
    if one(cursor, "SELECT count(*) FROM pg_stat_activity WHERE pid <> pg_backend_pid() "
           "AND backend_type='client backend'")[0]:
        raise FingerprintError("other_database_clients")


def roles_fingerprint(cursor):
    roles = rows(cursor, """SELECT rolname,rolsuper,rolinherit,rolcreaterole,rolcreatedb,
        rolcanlogin,rolreplication,rolbypassrls,rolconnlimit,rolvaliduntil::text
        FROM pg_roles WHERE rolname !~ '^pg_' ORDER BY rolname COLLATE "C"
        """)
    memberships = rows(cursor, """SELECT r.rolname,m.rolname,g.rolname,
        a.admin_option,a.inherit_option,a.set_option FROM pg_auth_members a
        JOIN pg_roles r ON r.oid=a.roleid JOIN pg_roles m ON m.oid=a.member
        JOIN pg_roles g ON g.oid=a.grantor WHERE r.rolname !~ '^pg_' OR m.rolname !~ '^pg_'
        ORDER BY r.rolname COLLATE "C",m.rolname COLLATE "C",g.rolname COLLATE "C"
        """)
    settings = rows(cursor, """SELECT coalesce(r.rolname,''),coalesce(d.datname,''),
        ARRAY(SELECT x FROM unnest(s.setconfig) x ORDER BY x COLLATE "C")
        FROM pg_db_role_setting s LEFT JOIN pg_roles r ON r.oid=s.setrole
        LEFT JOIN pg_database d ON d.oid=s.setdatabase
        ORDER BY coalesce(r.rolname,'') COLLATE "C",coalesce(d.datname,'') COLLATE "C"
        """)
    return {"count": len(roles), "attributes_sha256": digest(roles),
            "memberships_sha256": digest(memberships), "settings_sha256": digest(settings)}


def database_properties(cursor):
    owner, encoding, locale, acl, limit, allow = one(cursor, """SELECT
        pg_get_userbyid(d.datdba),pg_encoding_to_char(d.encoding),
        jsonb_build_array(d.datcollate,d.datctype,d.datlocprovider,
          coalesce(to_jsonb(d)->>'datlocale',to_jsonb(d)->>'daticulocale'),
          to_jsonb(d)->>'daticurules',d.datcollversion,pg_database_collation_actual_version(d.oid))::text,
        ARRAY(SELECT x::text FROM unnest(d.datacl) x ORDER BY x::text COLLATE "C"),
        d.datconnlimit,d.datallowconn FROM pg_database d WHERE datname=current_database()""")
    return {"owner_sha256": digest(owner), "encoding_sha256": digest(encoding),
            "collation_sha256": digest(locale), "access_sha256": digest([acl, limit, allow])}


def columns_for(cursor, oid):
    columns = rows(cursor, """SELECT a.attname,format_type(a.atttypid,a.atttypmod),
        a.attnotnull,pg_get_expr(ad.adbin,ad.adrelid,false),a.attidentity,a.attgenerated,
        cn.nspname,co.collname,
        ARRAY(SELECT x::text FROM unnest(a.attacl) x ORDER BY x::text COLLATE "C"),
        tn.nspname,t.typname,en.nspname,e.typname,t.typcategory,
        a.attislocal,a.attinhcount
        FROM pg_attribute a JOIN pg_type t ON t.oid=a.atttypid
        JOIN pg_namespace tn ON tn.oid=t.typnamespace
        LEFT JOIN pg_type e ON e.oid=t.typelem LEFT JOIN pg_namespace en ON en.oid=e.typnamespace
        LEFT JOIN pg_attrdef ad ON ad.adrelid=a.attrelid AND ad.adnum=a.attnum
        LEFT JOIN pg_collation co ON co.oid=a.attcollation LEFT JOIN pg_namespace cn ON cn.oid=co.collnamespace
        WHERE a.attrelid=%s AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum""", (oid,))
    for c in columns:
        scalar = c[9] == "pg_catalog" and c[10] in BUILTIN_TYPES
        array = c[9] == "pg_catalog" and c[13] == "A" and c[11] == "pg_catalog" and c[12] in BUILTIN_TYPES
        if not (scalar or array):
            raise FingerprintError("unsupported_column_type")
    return [c[0] for c in columns], [c[:3] + (normalize_sql_definition(c[3]),) + c[4:9] + c[14:16]
                                   for c in columns]


def inheritance_topology(cursor):
    """Stable ordered edges, using qualified names rather than restore-unstable OIDs."""
    return rows(cursor, """SELECT cn.nspname,child.relname,pn.nspname,parent.relname,i.inhseqno
        FROM pg_inherits i JOIN pg_class child ON child.oid=i.inhrelid
        JOIN pg_namespace cn ON cn.oid=child.relnamespace
        JOIN pg_class parent ON parent.oid=i.inhparent
        JOIN pg_namespace pn ON pn.oid=parent.relnamespace
        ORDER BY cn.nspname COLLATE "C",child.relname COLLATE "C",i.inhseqno,
          pn.nspname COLLATE "C",parent.relname COLLATE "C"
        """)


def executable_definitions(cursor):
    """Read catalog/deparser output only. Never SELECT/CALL a user routine."""
    routines = rows(cursor, """SELECT n.nspname,p.proname,pg_get_function_identity_arguments(p.oid),
        pg_get_userbyid(p.proowner),l.lanname,p.prokind,p.prosecdef,p.provolatile,p.proparallel,
        p.proisstrict,p.proleakproof,p.proretset,p.procost::text,p.prorows::text,
        ARRAY(SELECT x::text FROM unnest(p.proacl) x ORDER BY x::text COLLATE "C"),
        ARRAY(SELECT x FROM unnest(p.proconfig) x ORDER BY x COLLATE "C"),
        pg_get_functiondef(p.oid)
        FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
        JOIN pg_language l ON l.oid=p.prolang WHERE """ + USER_NAMESPACE + """
        AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid='pg_proc'::regclass
          AND d.objid=p.oid AND d.deptype='e')
        ORDER BY n.nspname COLLATE "C",p.proname COLLATE "C",
          pg_get_function_identity_arguments(p.oid) COLLATE "C"
        """)
    # Triggers have no separate ACL: relation owner/ACL is in schema_inventory;
    # function owner/ACL above and tgenabled here cover their execution policy.
    triggers = rows(cursor, """SELECT n.nspname,c.relname,t.tgname,t.tgenabled,
        pg_get_triggerdef(t.oid,false)
        FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace WHERE """ + USER_NAMESPACE + """
        AND NOT t.tgisinternal ORDER BY n.nspname COLLATE "C",c.relname COLLATE "C",
        t.tgname COLLATE "C"
        """)
    return {"routines": {"count": len(routines), "sha256": digest(routines)},
            "triggers": {"count": len(triggers), "sha256": digest(triggers)}}


def schema_inventory(cursor):
    relations = rows(cursor, """SELECT c.oid,n.nspname,c.relname,c.relkind,
        pg_get_userbyid(c.relowner),
        ARRAY(SELECT x::text FROM unnest(c.relacl) x ORDER BY x::text COLLATE "C"),
        ARRAY(SELECT x FROM unnest(c.reloptions) x ORDER BY x COLLATE "C"),c.relreplident
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE """ + USER_NAMESPACE +
        " ORDER BY n.nspname COLLATE \"C\",c.relname COLLATE \"C\"")
    namespaces = rows(cursor, """SELECT n.nspname,pg_get_userbyid(n.nspowner),
        ARRAY(SELECT x::text FROM unnest(n.nspacl) x ORDER BY x::text COLLATE "C")
        FROM pg_namespace n WHERE """ + USER_NAMESPACE + " ORDER BY n.nspname COLLATE \"C\"")
    topology = inheritance_topology(cursor)
    parents = {}
    for child_schema, child_name, parent_schema, parent_name, position in topology:
        parents.setdefault((child_schema, child_name), []).append((parent_schema, parent_name, position))
    signatures = []
    tables, sequences, column_map = [], [], {}
    for oid, schema, name, kind, owner, acl, options, replica in relations:
        details = [schema, name, kind, owner, acl, options, replica]
        identity = digest([schema, name])
        if kind in ("r", "v"):
            if kind == "v" and name in ("ir_attachment", "ir_module_module", "ir_config_parameter"):
                raise FingerprintError("unsupported_odoo_view")
            columns, signature = columns_for(cursor, oid)
            details.append(signature)
            column_map[(schema, name)] = columns
            if kind == "r":
                details.append(parents.get((schema, name), []))
                constraints = rows(cursor, """SELECT conname,contype,condeferrable,condeferred,
                    convalidated,pg_get_constraintdef(oid,false),conislocal,coninhcount,connoinherit
                    FROM pg_constraint
                    WHERE conrelid=%s ORDER BY conname COLLATE "C"
                    """, (oid,))
                details.append([c[:5] + (normalize_sql_definition(c[5]),) + c[6:] for c in constraints])
                tables.append((schema, name, columns, {"identity_sha256": identity,
                                                       "schema_sha256": digest(details)}))
            else:
                details.append(normalize_sql_definition(one(cursor, "SELECT pg_get_viewdef(%s,false)", (oid,))[0]))
        elif kind == "i":
            index = one(cursor, """SELECT pg_get_indexdef(indexrelid),indisvalid,indisready,
                indisunique,indisprimary,indisexclusion,indisreplident,indnullsnotdistinct
                FROM pg_index WHERE indexrelid=%s""", (oid,))
            details.append((normalize_sql_definition(index[0]),) + index[1:])
        elif kind == "S":
            details.append(one(cursor, """SELECT format_type(seqtypid,NULL),seqstart::text,
                seqincrement::text,seqmax::text,seqmin::text,seqcache::text,seqcycle
                FROM pg_sequence WHERE seqrelid=%s""", (oid,)))
            details.append(rows(cursor, """SELECT n.nspname,c.relname,a.attname,d.deptype
                FROM pg_depend d JOIN pg_class c ON c.oid=d.refobjid
                JOIN pg_namespace n ON n.oid=c.relnamespace
                JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=d.refobjsubid
                WHERE d.classid='pg_class'::regclass AND d.refclassid='pg_class'::regclass
                AND d.objid=%s AND d.deptype IN ('a','i') ORDER BY n.nspname,c.relname,a.attname""", (oid,)))
            last, called = one(cursor, "SELECT last_value::text,is_called FROM " + qualified(schema, name))
            sequences.append({"identity_sha256": identity, "schema_sha256": digest(details),
                              "last_value": last, "is_called": called})
        else:
            raise FingerprintError("unsupported_relation")
        signatures.append(details)
    defaults = rows(cursor, """SELECT pg_get_userbyid(d.defaclrole),coalesce(n.nspname,''),d.defaclobjtype,
        ARRAY(SELECT x::text FROM unnest(d.defaclacl) x ORDER BY x::text COLLATE "C")
        FROM pg_default_acl d LEFT JOIN pg_namespace n ON n.oid=d.defaclnamespace
        ORDER BY pg_get_userbyid(d.defaclrole) COLLATE "C",coalesce(n.nspname,'') COLLATE "C",d.defaclobjtype""")
    return tables, sequences, column_map, digest([namespaces, signatures, defaults, topology])


def open_directory(path):
    """Open every component without following symlinks, including ancestors."""
    parts = absolute_parts(str(path))
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for component in parts:
            child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def file_observation(root_fd, root_status, filename, checksum, size):
    if (not isinstance(filename, str) or not re.fullmatch(r"[0-9a-f]{2}/[0-9a-f]{40}", filename)
            or filename[:2] != filename[3:5]):
        return {"status": "unsafe"}
    if root_status != "ok":
        return {"status": root_status}
    directory = fd = None
    try:
        directory = os.open(filename[:2], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
        fd = os.open(filename[3:], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            return {"status": "unsafe"}
        sha1, sha256, actual_size = hashlib.sha1(), hashlib.sha256(), 0
        while True:
            block = os.read(fd, 1024 * 1024)
            if not block:
                break
            sha1.update(block)
            sha256.update(block)
            actual_size += len(block)
        after = os.fstat(fd)
        if ((before.st_size, before.st_mtime_ns, before.st_ctime_ns) !=
                (after.st_size, after.st_mtime_ns, after.st_ctime_ns) or actual_size != after.st_size):
            raise FingerprintError("filestore_changed_during_read")
        bad_checksum = not isinstance(checksum, str) or sha1.hexdigest() != checksum
        bad_size = type(size) is not int or size < 0 or actual_size != size
        return {"status": "corrupt" if bad_checksum or bad_size else "ok",
                "checksum_mismatch": bad_checksum, "size_mismatch": bad_size,
                "actual_sha256": sha256.hexdigest(), "actual_bytes": actual_size}
    except OSError as exc:
        if exc.errno == errno.ENOENT:
            return {"status": "missing"}
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            return {"status": "unsafe"}
        raise FingerprintError("filestore_io_failed") from None
    finally:
        if fd is not None:
            os.close(fd)
        if directory is not None:
            os.close(directory)


def fingerprint_files(root, attachments):
    metrics = dict.fromkeys(FILE_COUNTS, 0)
    audit = hashlib.sha256()
    fd, root_status = None, "ok"
    try:
        try:
            fd = open_directory(root)
        except OSError as exc:
            if exc.errno == errno.ENOENT:
                root_status = "missing"
            elif exc.errno in (errno.ELOOP, errno.ENOTDIR):
                root_status = "unsafe"
            else:
                raise FingerprintError("filestore_root_io_failed") from None
        for attachment_id, filename, checksum, size in attachments:
            observation = file_observation(fd, root_status, filename, checksum, size)
            metrics["references"] += 1
            metrics[observation["status"]] += 1
            for key in ("checksum_mismatch", "size_mismatch"):
                metrics[key] += int(observation.get(key, False))
            # Include per-reference outcomes, so equal missing/corrupt counts
            # for different attachments cannot produce a false match.
            audit.update(encoded([attachment_id, filename, checksum, size, observation]) + b"\n")
    finally:
        if fd is not None:
            os.close(fd)
    return dict(metrics, audit_sha256=audit.hexdigest())


def odoo_observations(connection, cursor, column_map, filestore):
    result = {}
    cols = column_map.get(("public", "ir_config_parameter"))
    if cols is not None:
        if not {"key", "value"} <= set(cols):
            raise FingerprintError("unsupported_odoo_identity_schema")
        identity = rows(cursor, """SELECT value FROM public.ir_config_parameter
            WHERE key='database.uuid' ORDER BY value COLLATE "C"
        """)
        result["odoo_identity"] = {"rows": len(identity), "sha256": digest(identity)}
    else:
        result["odoo_identity"] = None
    cols = column_map.get(("public", "ir_module_module"))
    if cols is not None:
        if not {"name", "state", "latest_version"} <= set(cols):
            raise FingerprintError("unsupported_odoo_module_schema")
        base = rows(cursor, """SELECT state,latest_version FROM public.ir_module_module
            WHERE name='base' ORDER BY state COLLATE "C",latest_version COLLATE "C"
        """)
        result["base_module"] = {"rows": len(base), "installed": sum(r[0] == "installed" for r in base),
                                 "null_versions": sum(r[1] is None for r in base), "sha256": digest(base)}
    else:
        result["base_module"] = None
    cols = column_map.get(("public", "ir_attachment"))
    if cols is None:
        result["filestore"] = None
    else:
        if not {"id", "store_fname", "checksum", "file_size"} <= set(cols):
            raise FingerprintError("unsupported_attachment_schema")
        with connection.cursor(name="fingerprint_attachments") as files:
            files.itersize = 512
            # References include any ordinary descendants as well. Each row's
            # data fingerprint is still captured once via per-table COPY ONLY.
            files.execute("SELECT id,store_fname,checksum,file_size FROM public.ir_attachment "
                          "WHERE store_fname IS NOT NULL ORDER BY id,store_fname COLLATE \"C\","
                          "checksum COLLATE \"C\",file_size")
            result["filestore"] = fingerprint_files(filestore, files)
    return result


def capture(config, driver=None):
    config = validate_config(config)
    if driver is None:
        import psycopg2 as driver
    report = {"format": FORMAT, "complete": True, "database_count": len(config["databases"]),
              "databases": [], "roles": None, "server_major": None}
    for database in config["databases"]:
        connection = connect(config, database, driver)
        try:
            with connection.cursor() as cursor:
                major, readonly, isolation, actual_database, address = one(cursor, """SELECT
                    current_setting('server_version_num')::int / 10000,
                    current_setting('transaction_read_only'),current_setting('transaction_isolation'),
                    current_database(),inet_server_addr()""")
                if (major not in (16, 17) or readonly != "on" or isolation != "repeatable read"
                        or actual_database != database or address is not None):
                    raise FingerprintError("connection_precondition_failed")
                quiet(cursor)
                inventory = rows(cursor, "SELECT datname FROM pg_database WHERE NOT datistemplate "
                                 "AND datname <> 'postgres'")
                if {r[0] for r in inventory} != set(config["databases"]):
                    raise FingerprintError("database_inventory_mismatch")
                require_supported(cursor)
                cluster_roles = roles_fingerprint(cursor)
                if report["roles"] is None:
                    report["roles"], report["server_major"] = cluster_roles, major
                elif report["roles"] != cluster_roles or report["server_major"] != major:
                    raise FingerprintError("cluster_changed_during_scan")
                extensions = rows(cursor, """SELECT e.extname,e.extversion,pg_get_userbyid(e.extowner),
                    n.nspname,e.extrelocatable FROM pg_extension e
                    JOIN pg_namespace n ON n.oid=e.extnamespace ORDER BY e.extname COLLATE "C"
        """)
                tables, sequences, columns, schema_hash = schema_inventory(cursor)
                item = {"identity_sha256": digest(database), "properties": database_properties(cursor),
                        "extensions": {"count": len(extensions), "sha256": digest(extensions)},
                        "schema_sha256": schema_hash, "tables": [], "sequences": sequences}
                item.update(executable_definitions(cursor))
                for schema, table, names, summary in tables:
                    sink = CopyHash()
                    cursor.copy_expert(table_copy_sql(schema, table, names), sink)
                    item["tables"].append(dict(summary, **sink.result()))
                item.update(odoo_observations(connection, cursor, columns,
                                             Path(config["filestore_root"]) / database))
                quiet(cursor)
                item["table_count"] = len(item["tables"])
                item["row_count"] = sum(t["rows"] for t in item["tables"])
                report["databases"].append(item)
        finally:
            try:
                connection.rollback()
            finally:
                connection.close()
    return report


def validate_report(value):
    """Never let two incomplete/empty JSON documents count as a match."""
    def require(condition):
        if not condition:
            raise FingerprintError("invalid_fingerprint_report")

    try:
        require(set(value) == {"format", "complete", "server_major", "database_count", "databases", "roles"})
        require(value["format"] == FORMAT and value["complete"] is True)
        require(type(value["server_major"]) is int and value["server_major"] in (16, 17))
        dbs = value["databases"]
        require(isinstance(dbs, list) and 1 <= len(dbs) == value["database_count"] <= 100)
        require(len({d["identity_sha256"] for d in dbs}) == len(dbs))
        require(set(value["roles"]) == {"count", "attributes_sha256", "memberships_sha256", "settings_sha256"})
        for d in dbs:
            require(set(d) == {"identity_sha256", "properties", "extensions", "schema_sha256",
                              "tables", "sequences", "odoo_identity", "base_module", "filestore",
                              "table_count", "row_count", "routines", "triggers"})
            require(set(d["properties"]) == {"owner_sha256", "encoding_sha256", "collation_sha256", "access_sha256"})
            require(set(d["extensions"]) == {"count", "sha256"})
            require(set(d["routines"]) == {"count", "sha256"})
            require(set(d["triggers"]) == {"count", "sha256"})
            require(d["table_count"] == len(d["tables"]))
            require(d["row_count"] == sum(t["rows"] for t in d["tables"]))
            for collection, keys in [(d["tables"], {"identity_sha256", "schema_sha256", "rows", "sha256"}),
                                     (d["sequences"], {"identity_sha256", "schema_sha256", "last_value", "is_called"})]:
                require(isinstance(collection, list))
                require(len({x["identity_sha256"] for x in collection}) == len(collection))
                require(all(set(x) == keys for x in collection))
            for sequence in d["sequences"]:
                require(re.fullmatch(r"-?[0-9]+", sequence["last_value"]))
                require(type(sequence["is_called"]) is bool)
            if d["filestore"] is not None:
                f = d["filestore"]
                require(set(f) == set(FILE_COUNTS) | {"audit_sha256"})
                require(f["references"] == sum(f[k] for k in ("ok", "missing", "corrupt", "unsafe")))
                require(f["checksum_mismatch"] <= f["corrupt"] and f["size_mismatch"] <= f["corrupt"])
            if d["odoo_identity"] is not None:
                require(set(d["odoo_identity"]) == {"rows", "sha256"})
            if d["base_module"] is not None:
                require(set(d["base_module"]) == {"rows", "installed", "null_versions", "sha256"})
                require(d["base_module"]["installed"] <= d["base_module"]["rows"])
                require(d["base_module"]["null_versions"] <= d["base_module"]["rows"])

        def check(obj, key=""):
            if key.endswith("sha256"):
                require(isinstance(obj, str) and re.fullmatch(r"[0-9a-f]{64}", obj))
            elif isinstance(obj, dict):
                for k, v in obj.items():
                    check(v, k)
            elif isinstance(obj, list):
                for v in obj:
                    check(v)
            elif key not in ("format", "complete", "last_value", "is_called") and obj is not None:
                require(type(obj) is int and obj >= 0)
        check(value)
    except (KeyError, TypeError, ValueError):
        raise FingerprintError("invalid_fingerprint_report") from None
    return value


def compare(baseline, target):
    validate_report(baseline)
    validate_report(target)
    differences, files = [], []
    if baseline["roles"] != target["roles"]:
        differences.append({"category": "roles"})
    left = {d["identity_sha256"]: d for d in baseline["databases"]}
    right = {d["identity_sha256"]: d for d in target["databases"]}
    for identity in sorted(left.keys() | right.keys()):
        a, b = left.get(identity), right.get(identity)
        if a is None or b is None:
            differences.append({"database_sha256": identity, "category": "database_inventory"})
            continue
        for key in ("properties", "extensions", "schema_sha256", "tables", "sequences",
                    "odoo_identity", "base_module", "filestore", "routines", "triggers"):
            av, bv = a[key], b[key]
            if key in ("tables", "sequences"):
                av = {x["identity_sha256"]: x for x in av}
                bv = {x["identity_sha256"]: x for x in bv}
            if av != bv:
                differences.append({"database_sha256": identity, "category": key})
        files.append({"database_sha256": identity,
                      "baseline": None if a["filestore"] is None else {k: a["filestore"][k] for k in FILE_COUNTS},
                      "target": None if b["filestore"] is None else {k: b["filestore"][k] for k in FILE_COUNTS}})
    return {"format": FORMAT + "-comparison", "matched": not differences,
            "baseline_major": baseline["server_major"], "target_major": target["server_major"],
            "baseline_databases": len(left), "target_databases": len(right),
            "differences": differences, "filestore": files}


def private_json(path, limit=None):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "r", encoding="utf-8") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise FingerprintError("private_input_required")
        if limit is not None and info.st_size > limit:
            raise FingerprintError("input_too_large")
        return json.load(stream)


def write_private(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded(value) + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
    except (OSError, ValueError):
        # A partial file is not a successful report; never overwrite/reuse it.
        raise FingerprintError("report_write_failed") from None


class PrivateParser(argparse.ArgumentParser):
    def error(self, message):
        raise FingerprintError("invalid_arguments")


def main(argv=None):
    try:
        parser = PrivateParser(description=__doc__)
        sub = parser.add_subparsers(dest="command", required=True, parser_class=PrivateParser)
        scan = sub.add_parser("capture")
        scan.add_argument("--config")
        scan.add_argument("--output", required=True)
        diff = sub.add_parser("compare")
        diff.add_argument("--baseline", required=True)
        diff.add_argument("--target", required=True)
        diff.add_argument("--output", required=True)
        args = parser.parse_args(argv)
        if args.command == "capture":
            if args.config:
                config = private_json(args.config, MAX_CONFIG)
            else:
                content = sys.stdin.read(MAX_CONFIG + 1)
                if len(content) > MAX_CONFIG:
                    raise FingerprintError("input_too_large")
                config = json.loads(content)
            report = validate_report(capture(config))
            status = 0
        else:
            report = compare(private_json(args.baseline), private_json(args.target))
            status = 0 if report["matched"] else 1
        write_private(args.output, report)
        print("fingerprint: complete" if status == 0 else "fingerprint: mismatch", file=sys.stderr)
        return status
    except FingerprintError as exc:
        print("fingerprint: " + str(exc), file=sys.stderr)
    except (Exception, KeyboardInterrupt):  # noqa: BLE001 - privacy boundary; never print driver details
        # Driver errors can include SQL, credentials, identifiers and records.
        print("fingerprint: operation_failed", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
