"""Focused safety/algorithm tests; no server, bulk fixture or live data used."""
import copy
import hashlib
import importlib.util
import io
import json
import os
import socket
import stat
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

TOOL = Path(__file__).resolve().parents[1] / "tools" / "pg17_data_fingerprint.py"
spec = importlib.util.spec_from_file_location("pg17_data_fingerprint", TOOL)
fp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fp)


def config(root):
    return {"socket_dir": str(root), "port": 5432, "db_user": "private_role",
            "db_password": "private_password", "databases": ["private_database"],
            "filestore_root": str(root), "writers_stopped": True}


def report():
    h = fp.digest("fixture")
    return {"format": fp.FORMAT, "complete": True, "server_major": 16,
            "database_count": 1,
            "roles": {"count": 2, "attributes_sha256": h, "memberships_sha256": h, "settings_sha256": h},
            "databases": [{"identity_sha256": fp.digest("private_database"),
                "properties": {k: h for k in ("owner_sha256", "encoding_sha256", "collation_sha256", "access_sha256")},
                "extensions": {"count": 2, "sha256": h}, "schema_sha256": h,
                "routines": {"count": 1, "sha256": h}, "triggers": {"count": 1, "sha256": h},
                "tables": [{"identity_sha256": h, "schema_sha256": h, "rows": 2, "sha256": h}],
                "sequences": [{"identity_sha256": h, "schema_sha256": h, "last_value": "7", "is_called": False}],
                "odoo_identity": {"rows": 1, "sha256": h},
                "base_module": {"rows": 1, "installed": 1, "null_versions": 1, "sha256": h},
                "filestore": dict.fromkeys(fp.FILE_COUNTS, 0) | {"audit_sha256": h},
                "table_count": 1, "row_count": 2}]}


class TempCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pg17-fingerprint-unit-")
        self.root = Path(self.temp.name)

    def tearDown(self):
        # These byte-sized fixtures belong only to this test. No server or
        # background process is started, and TemporaryDirectory removes them.
        self.temp.cleanup()

    def attachment(self, content=b"attachment bytes", number=1):
        checksum = hashlib.sha1(content).hexdigest()
        name = checksum[:2] + "/" + checksum
        path = self.root / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(content)
        return (number, name, checksum, len(content)), path


class CopyTests(unittest.TestCase):
    def test_chunk_boundaries_unicode_escapes_nulls_and_duplicates(self):
        wire = (b'{"a": null}\n' + '{"a": "雪\\\\n\\t"}\n'.encode() * 2)
        expected = {"rows": 3, "sha256": hashlib.sha256(wire).hexdigest()}
        for width in (1, 2, 7, len(wire)):
            sink = fp.CopyHash()
            for pos in range(0, len(wire), width):
                sink.write(wire[pos:pos + width])
            self.assertEqual(sink.result(), expected)
        single = fp.CopyHash()
        single.write(wire[:-1])
        with self.assertRaisesRegex(fp.FingerprintError, "incomplete_copy_stream"):
            single.result()

    def test_empty_table_is_valid_but_duplicate_multiplicity_matters(self):
        self.assertEqual(fp.CopyHash().result()["rows"], 0)
        a, b = fp.CopyHash(), fp.CopyHash()
        a.write('{"a": "1"}\n')
        b.write('{"a": "1"}\n' * 2)
        self.assertNotEqual(a.result(), b.result())

    def test_wide_tables_and_hostile_identifiers_are_quoted(self):
        names = ['column_' + str(n) for n in range(140)] + ['x"; DELETE FROM secret; --']
        sql = fp.table_copy_sql("public", 'table"name', names)
        self.assertIn('FROM ONLY "public"."table""name"', sql)
        self.assertIn('"x""; DELETE FROM secret; --"::pg_catalog.text', sql)
        self.assertIn('ORDER BY row_json COLLATE pg_catalog."C"', sql)
        self.assertNotIn("jsonb_build_array", sql)
        self.assertEqual(sql.count("::pg_catalog.text AS"), 141)
        self.assertTrue(sql.endswith("TO STDOUT WITH (FORMAT text, ENCODING 'UTF8')"))

    def test_zero_columns_and_nul_identifier_fail(self):
        for action in (lambda: fp.table_copy_sql("public", "zero", []), lambda: fp.identifier("bad\0")):
            with self.assertRaises(fp.FingerprintError):
                action()


class DefinitionNormalizationTests(unittest.TestCase):
    old = '(ARRAY[\'first\'::character varying, \'second\'::character varying])::"text"[]'
    new = 'ARRAY[(\'first\'::character varying)::"text", (\'second\'::character varying)::"text"]'

    def test_pg16_pg17_check_index_view_and_default_shapes(self):
        templates = (
            '{}',
            'CHECK ((("state")::"text" = ANY ({})))',
            'CHECK ((("state")::"text" <> ALL ({})))',
            'CREATE INDEX "idx" ON "public"."sample" USING btree ("state") WHERE (("state")::"text" = ANY ({}))',
            'SELECT "id" FROM "public"."sample" WHERE (("state")::"text" = ANY ({}));',
        )
        for template in templates:
            with self.subTest(shape=template):
                self.assertEqual(fp.normalize_sql_definition(template.format(self.old)),
                                 fp.normalize_sql_definition(template.format(self.new)))
        self.assertEqual(fp.normalize_sql_definition(self.old), self.new)
        self.assertEqual(fp.normalize_sql_definition(self.new), self.new)
        self.assertIsNone(fp.normalize_sql_definition(None))

    def test_multiple_arrays_and_idempotence(self):
        old = 'SELECT ' + self.old + ', ' + self.old.replace('first', 'third')
        new = 'SELECT ' + self.new + ', ' + self.new.replace('first', 'third')
        self.assertEqual(fp.normalize_sql_definition(old), new)
        self.assertEqual(fp.normalize_sql_definition(fp.normalize_sql_definition(old)), new)

    def test_changed_element_order_duplicate_or_type_never_matches(self):
        swapped = self.new.replace('first', 'temporary').replace('second', 'first').replace('temporary', 'second')
        for changed in (
            self.new.replace('first', 'different'), swapped,
            self.new.replace('second', 'first'),
            self.new.replace('varying', 'varying(3)'),
            self.new.replace('character varying', 'character'),
            self.new.replace('::"text"', '::"varchar"'),
            self.new.replace('::"text"', '::"TEXT"'),
            self.new.replace('::"text"', '::public."text"'),
            self.new.replace('::"text"', '::"text" COLLATE "C"'),
        ):
            with self.subTest(mutation=changed):
                self.assertNotEqual(fp.normalize_sql_definition(self.old), fp.normalize_sql_definition(changed))

    def test_only_unbounded_constant_varchar_elements_are_recognized(self):
        for expression in (
            '(ARRAY["state"::character varying])::"text"[]',
            '(ARRAY[make_value()::character varying])::"text"[]',
            '(ARRAY[NULL::character varying])::"text"[]',
            '(ARRAY[\'x\'::character varying(2)])::"text"[]',
            '(ARRAY[\'x\'::character varying || \'suffix\'])::"text"[]',
            '(ARRAY[ARRAY[\'x\'::character varying]])::"text"[]',
            '(ARRAY[])::"text"[]',
            self.old.replace('"text"[]', '"text"[][]'),
            self.old.replace('"text"[]', '"varchar"[]'),
            self.old.replace("'first'", "E'first'"),
        ):
            with self.subTest(expression=expression):
                self.assertEqual(fp.normalize_sql_definition(expression), expression)

    def test_literal_contents_quote_styles_and_comments_are_opaque(self):
        single = "'" + self.old.replace("'", "''") + "'"
        escaped = "E'quoted \\' prefix " + self.old.replace("'", "\\'") + "'"
        quoted_identifier = '"' + self.old.replace('"', '""') + '"'
        protected = [single, escaped, quoted_identifier, 'U&' + single, 'N' + single,
                     '$$' + self.old + '$$', '$tag$' + self.old + '$tag$',
                     '$雪$' + self.old + '$雪$', '$🔒$' + self.old + '$🔒$',
                     '-- ' + self.old + '\n',
                     '/* outer /* ' + self.old + ' */ still ' + self.old + ' */']
        for expression in protected:
            with self.subTest(quoted=expression):
                self.assertEqual(fp.normalize_sql_definition(expression), expression)
                # The real expression after the opaque token still normalizes.
                self.assertEqual(fp.normalize_sql_definition(expression + '\n; ' + self.old),
                                 expression + '\n; ' + self.new)
        barrier = self.old.replace(', ', ', /* do not rewrite */ ')
        self.assertEqual(fp.normalize_sql_definition(barrier), barrier)

    def test_literal_bytes_and_surrounding_parentheses_are_preserved(self):
        old = self.old.replace('first', "a''b").replace('second', r'a\path')
        new = self.new.replace('first', "a''b").replace('second', r'a\path')
        self.assertEqual(fp.normalize_sql_definition(old), new)
        self.assertEqual(fp.normalize_sql_definition('((' + old + '))'), '((' + new + '))')
        self.assertNotEqual(fp.normalize_sql_definition('(' + old + ')'), fp.normalize_sql_definition(new))
        self.assertNotEqual(fp.normalize_sql_definition(old), fp.normalize_sql_definition(new.replace(r'a\path', 'apath')))

    def test_unterminated_quotes_and_comments_preserve_whole_definition(self):
        for suffix in (" '", ' E\'unfinished\\', ' "', ' /* nested /* */', ' $tag$body'):
            sql = self.old + suffix
            self.assertEqual(fp.normalize_sql_definition(sql), sql)

    def test_whitespace_and_builtin_text_spelling_inside_matched_grammar(self):
        variant = self.old.replace('ARRAY[', 'array [ ').replace('::', ' :: ').replace('"text"', 'text')
        self.assertEqual(fp.normalize_sql_definition(variant), self.new)
        self.assertEqual(fp.normalize_sql_definition(self.new.replace('"text"', 'text')), self.new)

    def inventory(self, expression, owner='owner', acl=None):
        cursor = mock.Mock()

        def answer():
            sql, params = cursor.execute.call_args.args
            if 'SELECT c.oid' in sql:
                return [(10, 'public', 'sample', 'r', owner, acl or [], [], 'd'),
                        (20, 'public', 'sample_view', 'v', owner, [], [], 'd'),
                        (30, 'public', 'sample_idx', 'i', owner, [], [], 'd')]
            if 'SELECT n.nspname,pg_get_userbyid(n.nspowner)' in sql:
                return [('public', owner, [])]
            if 'FROM pg_inherits' in sql or 'FROM pg_default_acl' in sql:
                return []
            if 'FROM pg_attribute' in sql:
                return [('choices', 'text[]', False, expression if params[0] == 10 else None,
                         '', '', None, None, [], 'pg_catalog', '_text', 'pg_catalog', 'text', 'A', True, 0)]
            if 'FROM pg_constraint' in sql:
                return [('choices_check', 'c', False, False, True,
                         'CHECK (cardinality(' + expression + ') > 0)', True, 0, False)]
            if 'pg_get_viewdef' in sql:
                return [('SELECT ' + expression + ' AS choices',)]
            if 'pg_get_indexdef' in sql:
                return [('CREATE INDEX sample_idx ON public.sample (choices) WHERE choices = ' + expression,
                         True, True, False, False, False, False, False)]
            self.fail('unexpected catalog query')

        cursor.fetchall.side_effect = answer
        return fp.schema_inventory(cursor)

    def test_catalog_wiring_normalizes_only_sql_fields(self):
        before, after = self.inventory(self.old), self.inventory(self.new)
        self.assertEqual(before, after)
        self.assertNotEqual(before, self.inventory(self.new.replace('second', 'different')))
        self.assertNotEqual(before, self.inventory(self.new, owner='changed_owner'))
        self.assertNotEqual(before, self.inventory(self.new, acl=['other=r/owner']))

    def test_actual_table_values_are_not_sql_normalized(self):
        before, after = fp.CopyHash(), fp.CopyHash()
        before.write(json.dumps({'value': self.old}) + '\n')
        after.write(json.dumps({'value': self.new}) + '\n')
        self.assertNotEqual(before.result(), after.result())

    def test_v2_reports_cannot_silently_compare_under_new_rules(self):
        self.assertEqual(fp.FORMAT, 'odoo-pg16-pg17-fingerprint-v3')
        previous = report()
        previous['format'] = 'odoo-pg16-pg17-fingerprint-v2'
        with self.assertRaises(fp.FingerprintError):
            fp.compare(previous, report())


class FileTests(TempCase):
    def test_valid_missing_corrupt_size_and_reference_digest(self):
        row, path = self.attachment()
        good = fp.fingerprint_files(self.root, [row, row])
        self.assertEqual((good["references"], good["ok"]), (2, 2))
        bad_size = fp.fingerprint_files(self.root, [row[:3] + (999,)])
        self.assertEqual((bad_size["corrupt"], bad_size["size_mismatch"], bad_size["checksum_mismatch"]), (1, 1, 0))
        path.write_bytes(b"corrupted")
        corrupt = fp.fingerprint_files(self.root, [row])
        self.assertEqual((corrupt["corrupt"], corrupt["checksum_mismatch"]), (1, 1))
        path.unlink()
        missing = fp.fingerprint_files(self.root, [row])
        other_missing = fp.fingerprint_files(self.root, [(999,) + row[1:]])
        self.assertEqual(missing["missing"], 1)
        self.assertNotEqual(missing["audit_sha256"], other_missing["audit_sha256"])
        self.assertNotIn(row[1], json.dumps(good))

    def test_missing_root_is_counted_without_creating_it(self):
        row, _ = self.attachment()
        path = self.root / "does-not-exist"
        metrics = fp.fingerprint_files(path, [row])
        self.assertEqual(metrics["missing"], 1)
        self.assertFalse(path.exists())

    def test_traversal_absolute_paths_bad_layout_and_symlinks_are_never_read(self):
        row, path = self.attachment()
        for filename in ("../secret", "/etc/passwd", "aa/../../secret", "", "aa/" + "b" * 40):
            with self.subTest(filename=filename), mock.patch.object(fp.os, "read", side_effect=AssertionError("read unsafe file")):
                metrics = fp.fingerprint_files(self.root, [(1, filename, row[2], row[3])])
                self.assertEqual(metrics["unsafe"], 1)
        outside = self.root / "outside"
        outside.write_bytes(b"must not read")
        path.unlink()
        path.symlink_to(outside)
        with mock.patch.object(fp.os, "read", side_effect=AssertionError("followed symlink")):
            self.assertEqual(fp.fingerprint_files(self.root, [row])["unsafe"], 1)
        path.unlink()
        path.parent.rmdir()
        path.parent.symlink_to(self.root, target_is_directory=True)
        self.assertEqual(fp.fingerprint_files(self.root, [row])["unsafe"], 1)
        alias = self.root / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        self.assertEqual(fp.fingerprint_files(alias, [row])["unsafe"], 1)

    def test_fifo_does_not_block_or_count_as_regular_file(self):
        row, path = self.attachment()
        path.unlink()
        os.mkfifo(path)
        self.assertEqual(fp.fingerprint_files(self.root, [row])["unsafe"], 1)

    def test_missing_checksum_and_null_size_are_corrupt(self):
        row, _ = self.attachment()
        metrics = fp.fingerprint_files(self.root, [(row[0], row[1], None, None)])
        self.assertEqual((metrics["corrupt"], metrics["checksum_mismatch"], metrics["size_mismatch"]), (1, 1, 1))

    def test_mutation_during_read_fails_instead_of_publishing_partial_evidence(self):
        row, path = self.attachment()
        original_read = os.read
        changed = False

        def mutate(fd, size):
            nonlocal changed
            value = original_read(fd, size)
            if not changed:
                changed = True
                path.write_bytes(b"different bytes and size")
            return value

        with mock.patch.object(fp.os, "read", side_effect=mutate), self.assertRaisesRegex(fp.FingerprintError, "filestore_changed_during_read"):
            fp.fingerprint_files(self.root, [row])


class ComparisonTests(unittest.TestCase):
    def test_pg16_pg17_equal_with_preexisting_defects_and_null_base(self):
        baseline = report()
        files = baseline["databases"][0]["filestore"]
        files.update(references=3, missing=2, corrupt=1, checksum_mismatch=1)
        target = copy.deepcopy(baseline)
        target["server_major"] = 17
        result = fp.compare(baseline, target)
        self.assertTrue(result["matched"])
        self.assertEqual(result["filestore"][0]["baseline"]["missing"], 2)
        self.assertEqual(target["databases"][0]["base_module"]["null_versions"], 1)

    def test_every_comparison_facet_detects_change(self):
        baseline = report()
        changes = {
            "roles": lambda x: x["roles"].update(count=3),
            "properties": lambda x: x["databases"][0]["properties"].update(owner_sha256=fp.digest("other")),
            "extensions": lambda x: x["databases"][0]["extensions"].update(sha256=fp.digest("other")),
            "schema_sha256": lambda x: x["databases"][0].update(schema_sha256=fp.digest("other")),
            "tables": lambda x: x["databases"][0]["tables"][0].update(sha256=fp.digest("changed row")),
            "sequences": lambda x: x["databases"][0]["sequences"][0].update(is_called=True),
            "odoo_identity": lambda x: x["databases"][0]["odoo_identity"].update(sha256=fp.digest("other")),
            "base_module": lambda x: x["databases"][0]["base_module"].update(null_versions=0),
            "filestore": lambda x: x["databases"][0]["filestore"].update(audit_sha256=fp.digest("other missing file")),
            "routines": lambda x: x["databases"][0]["routines"].update(sha256=fp.digest("changed body/ACL")),
            "triggers": lambda x: x["databases"][0]["triggers"].update(sha256=fp.digest("disabled trigger")),
        }
        for category, change in changes.items():
            with self.subTest(category=category):
                target = copy.deepcopy(baseline)
                change(target)
                result = fp.compare(baseline, target)
                self.assertFalse(result["matched"])
                self.assertIn(category, [d["category"] for d in result["differences"]])

    def test_missing_database_and_reordered_inventory(self):
        a = report()
        b = copy.deepcopy(a)
        b["databases"][0]["identity_sha256"] = fp.digest("other_database")
        self.assertFalse(fp.compare(a, b)["matched"])
        a["databases"].extend(b["databases"])
        a["database_count"] = 2
        b = copy.deepcopy(a)
        b["databases"].reverse()
        self.assertTrue(fp.compare(a, b)["matched"])

    def test_partial_forged_duplicate_and_bad_counts_refused(self):
        bad_values = [{}, {"format": fp.FORMAT}]
        for key, value in (("complete", False), ("server_major", 18), ("database_count", 0),
                           ("format", "odoo-pg16-pg17-fingerprint-v1")):
            item = report()
            item[key] = value
            bad_values.append(item)
        for value in (True, -1, "2"):
            item = report()
            item["roles"]["count"] = value
            bad_values.append(item)
        item = report()
        item["databases"][0]["tables"].append(item["databases"][0]["tables"][0])
        bad_values.append(item)
        item = report()
        item["databases"][0]["row_count"] = 0
        bad_values.append(item)
        for value in bad_values:
            with self.assertRaises(fp.FingerprintError):
                fp.compare(value, value)


class InheritanceTests(unittest.TestCase):
    names = ("ir_actions", "ir_act_report_xml", "ir_act_client", "ir_act_server", "ir_act_url", "ir_act_window")

    def inventory(self, *, oid_offset=0, edges=None, column_state=None, constraint_state=None):
        by_oid = {oid_offset + i + 100: name for i, name in enumerate(self.names)}
        edges = edges if edges is not None else [("public", n, "public", "ir_actions", 1) for n in self.names[1:]]
        cursor = mock.Mock()

        def answer():
            sql, params = cursor.execute.call_args.args
            if "SELECT c.oid" in sql:
                return [(oid, "public", name, "r", "owner", [], [], "d") for oid, name in by_oid.items()]
            if "SELECT n.nspname,pg_get_userbyid(n.nspowner)" in sql:
                return [("public", "owner", [])]
            if "FROM pg_inherits" in sql:
                return sorted(edges, key=lambda row: (row[0], row[1], row[4], row[2], row[3]))
            if "FROM pg_attribute" in sql:
                name = by_oid[params[0]]
                state = (True, 0) if name == "ir_actions" else (False, 1)
                if column_state is not None and name == "ir_act_client":
                    state = column_state
                return [("id", "integer", True, None, "", "", None, None, [],
                         "pg_catalog", "int4", None, None, "N", *state)]
            if "FROM pg_constraint" in sql:
                name = by_oid[params[0]]
                state = (True, 0, False) if name == "ir_actions" else (False, 1, False)
                if constraint_state is not None and name == "ir_act_client":
                    state = constraint_state
                return [("positive_id", "c", False, False, True, "CHECK ((id > 0))", *state)]
            if "FROM pg_default_acl" in sql:
                return []
            self.fail("unexpected catalog query")

        cursor.fetchall.side_effect = answer
        return fp.schema_inventory(cursor), cursor

    def test_normal_odoo_hierarchy_all_tables_once_and_oid_independent(self):
        (tables, sequences, _columns, schema), cursor = self.inventory()
        self.assertEqual(len(tables), 6)
        self.assertEqual(sequences, [])
        self.assertEqual({t[1] for t in tables}, set(self.names))
        for namespace, name, columns, _summary in tables:
            sql = fp.table_copy_sql(namespace, name, columns)
            self.assertEqual(sql.count('FROM ONLY "public".'), 1)
            self.assertIn('FROM ONLY "public"."' + name + '"', sql)
        moved, _ = self.inventory(oid_offset=5000)
        self.assertEqual(moved[3], schema)
        self.assertEqual([t[3] for t in moved[0]], [t[3] for t in tables])
        topology_sql = next(c.args[0] for c in cursor.execute.call_args_list if "FROM pg_inherits" in c.args[0])
        self.assertIn("i.inhseqno", topology_sql)
        self.assertNotIn("SELECT i.inhrelid", topology_sql)

    def test_constraint_collation_identifier_is_closed_in_evaluated_sql(self):
        # A Python triple-quote delimiter can silently consume the closing SQL
        # identifier quote. Inspect the executed string, not its source spelling.
        _inventory, cursor = self.inventory()
        queries = [call.args[0] for call in cursor.execute.call_args_list
                   if "FROM pg_constraint" in call.args[0]]
        self.assertEqual(len(queries), len(self.names))
        for query in queries:
            self.assertRegex(query, r'ORDER BY conname COLLATE "C"\s*$')

    def test_topology_column_locality_and_constraint_locality_change_signatures(self):
        baseline, _ = self.inventory()
        variants = [
            {"edges": [("public", n, "public", "ir_actions", 1) for n in self.names[1:] if n != "ir_act_client"]},
            {"column_state": (True, 1)},
            {"column_state": (False, 2)},
            {"constraint_state": (True, 1, False)},
            {"constraint_state": (False, 2, False)},
            {"constraint_state": (False, 1, True)},
        ]
        for variant in variants:
            with self.subTest(variant=variant):
                changed, _ = self.inventory(**variant)
                self.assertNotEqual(baseline[3], changed[3])
                before = next(t[3] for t in baseline[0] if t[1] == "ir_act_client")
                after = next(t[3] for t in changed[0] if t[1] == "ir_act_client")
                self.assertNotEqual(before["schema_sha256"], after["schema_sha256"])

    def test_multiple_parent_order_is_significant(self):
        edges = [("public", n, "public", "ir_actions", 1) for n in self.names[1:]]
        edges.append(("public", "ir_act_report_xml", "public", "ir_act_client", 2))
        first, _ = self.inventory(edges=edges)
        reordered = [(cs, child, ps, parent, 3 - seq if child == "ir_act_report_xml" else seq)
                     for cs, child, ps, parent, seq in edges]
        second, _ = self.inventory(edges=reordered)
        self.assertNotEqual(first[3], second[3])

    def test_preflight_accepts_ordinary_edges_and_still_rejects_partitions(self):
        cursor = mock.Mock()

        def answer():
            sql = cursor.execute.call_args.args[0]
            if sql.strip() == "SELECT count(*) FROM pg_inherits":
                return [(5,)]  # The previous blanket rejection regresses here.
            return [(0,)]

        cursor.fetchall.side_effect = answer
        fp.require_supported(cursor)
        query = next(c.args[0] for c in cursor.execute.call_args_list if "FROM pg_inherits" in c.args[0])
        for predicate in ("child.relkind <> 'r'", "parent.relkind <> 'r'", "child.relispartition",
                          "parent.relispartition", "i.inhdetachpending", "cn.nspname <> 'public'", "pn.nspname <> 'public'"):
            self.assertIn(predicate, query)
        cursor.fetchall.side_effect = lambda: [(1 if "FROM pg_inherits" in cursor.execute.call_args.args[0] else 0,)]
        with self.assertRaisesRegex(fp.FingerprintError, "unsupported_inheritance"):
            fp.require_supported(cursor)
        cursor.fetchall.side_effect = lambda: [(1 if "c.relispartition" in cursor.execute.call_args.args[0] else 0,)]
        with self.assertRaisesRegex(fp.FingerprintError, "unsupported_relation"):
            fp.require_supported(cursor)


class ConnectionAndCatalogTests(TempCase):
    def test_explicit_unix_readonly_connection_and_env_restoration(self):
        sock = socket.socket(socket.AF_UNIX)
        self.addCleanup(sock.close)
        sock.bind(str(self.root / ".s.PGSQL.5432"))
        driver = mock.Mock()

        def connected(**kwargs):
            self.assertFalse(any(k.startswith("PG") for k in os.environ))
            self.assertEqual(kwargs["host"], str(self.root))
            self.assertEqual(kwargs["dbname"], "private_database")
            self.assertEqual(kwargs["passfile"], "/dev/null")
            self.assertIn("default_transaction_read_only=on", kwargs["options"])
            self.assertIn("row_security=off", kwargs["options"])
            self.assertIn("search_path=pg_catalog", kwargs["options"])
            return driver.connection

        driver.connect.side_effect = connected
        with mock.patch.dict(os.environ, {"PGHOSTADDR": "192.0.2.1", "PGSERVICE": "untrusted", "PGOPTIONS": "secret"}):
            result = fp.connect(fp.validate_config(config(self.root)), "private_database", driver)
            self.assertEqual(os.environ["PGHOSTADDR"], "192.0.2.1")
        result.set_session.assert_called_once_with(isolation_level="REPEATABLE READ", readonly=True, autocommit=False)
        result.commit.assert_not_called()

    def test_tcp_multihost_and_unconfirmed_writers_rejected(self):
        for patch in ({"socket_dir": "localhost"}, {"socket_dir": "/tmp,host"},
                      {"socket_dir": "/tmp/../socket"}, {"writers_stopped": False},
                      {"databases": ["dbname=x host=remote"]}, {"databases": ["a", "a"]},
                      {"port": True}, {"dsn": "secret"}):
            with self.subTest(patch=patch), self.assertRaises(fp.FingerprintError):
                fp.validate_config(config(self.root) | patch)

    def test_unsupported_objects_fail_clearly(self):
        cursor = mock.Mock()
        cursor.fetchall.return_value = [(0,)]
        fp.require_supported(cursor)
        queries = [call.args[0] for call in cursor.execute.call_args_list]
        for needle in ("pg_inherits", "pg_largeobject_metadata", "pg_rewrite", "pg_subscription", "pg_cast"):
            self.assertTrue(any(needle in q for q in queries))
        cursor.fetchall.return_value = [(1,)]
        with self.assertRaisesRegex(fp.FingerprintError, "unsupported_schema"):
            fp.require_supported(cursor)

    def test_sql_plpgsql_routines_and_triggers_hashed_without_invocation(self):
        cursor = mock.Mock()
        body = "CREATE FUNCTION secret_routine() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RETURN NEW; END $$"
        routine = ("public", "secret_routine", "", "private_owner", "plpgsql", "f", False,
                   "v", "u", False, False, False, "100", "0", [], [], body)
        trigger = ("public", "private_table", "private_trigger", "O",
                   "CREATE TRIGGER private_trigger AFTER UPDATE ON private_table EXECUTE FUNCTION secret_routine()")
        cursor.fetchall.side_effect = [[routine], [trigger]]
        value = fp.executable_definitions(cursor)
        self.assertEqual(value["routines"]["count"], 1)
        self.assertEqual(value["triggers"]["count"], 1)
        self.assertNotIn("secret_routine", json.dumps(value))
        queries = [c.args[0] for c in cursor.execute.call_args_list]
        self.assertTrue(all(q.lstrip().startswith("SELECT") for q in queries))
        self.assertIn("pg_get_functiondef", queries[0])
        self.assertIn("p.proacl", queries[0])
        self.assertIn("p.prosecdef", queries[0])
        self.assertIn("t.tgenabled", queries[1])
        self.assertNotIn("secret_routine", " ".join(queries))
        cursor.fetchall.side_effect = [[routine[:-1] + (body + " -- changed",)], [trigger[:3] + ("D",) + trigger[4:]]]
        changed = fp.executable_definitions(cursor)
        self.assertNotEqual(value["routines"]["sha256"], changed["routines"]["sha256"])
        self.assertNotEqual(value["triggers"]["sha256"], changed["triggers"]["sha256"])
        cursor.fetchall.return_value = [(0,)]
        cursor.fetchall.side_effect = None
        cursor.execute.reset_mock()
        fp.require_supported(cursor)
        routine_check = next(c.args[0] for c in cursor.execute.call_args_list if "p.prokind" in c.args[0])
        self.assertIn("l.lanname NOT IN ('sql','plpgsql')", routine_check)
        self.assertIn("p.prokind NOT IN ('f','p')", routine_check)

    def test_column_types_and_dropped_attribute_positions(self):
        cursor = mock.Mock()
        scalar = ("value", "numeric(20,4)", False, None, "", "", None, None, [], "pg_catalog", "numeric", None, None, "N", True, 0)
        array = ("items", "text[]", False, None, "", "", None, None, [], "pg_catalog", "_text", "pg_catalog", "text", "A", False, 1)
        cursor.fetchall.return_value = [scalar, array]
        names, signature = fp.columns_for(cursor, 999)
        self.assertEqual(names, ["value", "items"])
        self.assertEqual(signature, [scalar[:9] + (True, 0), array[:9] + (False, 1)])
        self.assertIn("NOT a.attisdropped", cursor.execute.call_args.args[0])
        cursor.fetchall.return_value = [scalar[:9] + ("public", "custom", None, None, "U", True, 0)]
        with self.assertRaisesRegex(fp.FingerprintError, "unsupported_column_type"):
            fp.columns_for(cursor, 999)

    def test_sequence_reads_state_without_advancing_and_oid_is_not_hashed(self):
        cursor = mock.Mock()
        relation = (123, "public", "sequence", "S", "owner", [], [], "n")
        cursor.fetchall.side_effect = [[relation], [("public", "owner", [])], [],
                                      [("bigint", "1", "1", "999", "1", "1", False)],
                                      [], [("42", False)], []]
        _tables, sequences, _columns, signature = fp.schema_inventory(cursor)
        self.assertEqual(sequences[0]["last_value"], "42")
        self.assertFalse(sequences[0]["is_called"])
        sql = " ".join(c.args[0] for c in cursor.execute.call_args_list)
        self.assertIn('SELECT last_value::text,is_called FROM "public"."sequence"', sql)
        self.assertNotIn("nextval", sql)
        cursor.fetchall.side_effect = [[(456,) + relation[1:]], [("public", "owner", [])], [],
                                      [("bigint", "1", "1", "999", "1", "1", False)],
                                      [], [("42", False)], []]
        self.assertEqual(fp.schema_inventory(cursor)[3], signature)

    def test_existing_null_base_version_is_observed_not_repaired(self):
        cursor = mock.Mock()
        cursor.fetchall.return_value = [("installed", None)]
        columns = {("public", "ir_module_module"): ["name", "state", "latest_version"]}
        result = fp.odoo_observations(mock.Mock(), cursor, columns, self.root)
        self.assertEqual(result["base_module"]["null_versions"], 1)
        self.assertIsNone(result["filestore"])
        self.assertTrue(cursor.execute.call_args.args[0].lstrip().startswith("SELECT"))

    def test_capture_rolls_back_and_closes_after_failure(self):
        connection = mock.MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchall.side_effect = [(())]  # malformed catalog response
        with mock.patch.object(fp, "connect", return_value=connection), self.assertRaises(fp.FingerprintError):
            fp.capture(config(self.root), driver=mock.Mock())
        connection.rollback.assert_called_once()
        connection.close.assert_called_once()
        connection.commit.assert_not_called()

    def test_capture_all_six_connections_streams_every_table_and_keeps_null_base(self):
        names = ["private_database_" + str(i) for i in range(6)]
        connections, cursors = [], []

        def connection_for(_config, name, _driver):
            connection = mock.MagicMock()
            cursor = connection.cursor.return_value.__enter__.return_value

            def answer():
                sql = cursor.execute.call_args.args[0]
                if "server_version_num" in sql:
                    return [(16, "on", "repeatable read", name, None)]
                if "pg_stat_activity" in sql:
                    return [(0,)]
                if "SELECT datname FROM pg_database" in sql:
                    return [(n,) for n in names]
                if "pg_extension" in sql:
                    return [("plpgsql", "1.0", "private_owner", "pg_catalog", False)]
                if "latest_version" in sql:
                    return [("installed", None)]
                self.fail("unexpected catalog query")

            cursor.fetchall.side_effect = answer
            cursor.copy_expert.side_effect = lambda _query, sink: sink.write(b'{"id": "1"}\n{"id": "2"}\n')
            connections.append(connection)
            cursors.append(cursor)
            return connection

        inventory = [
            ("public", name, ["id"], {"identity_sha256": fp.digest(name), "schema_sha256": fp.digest("schema")})
            for name in ("first_table", "second_table")]
        sample = report()
        with mock.patch.object(fp, "connect", side_effect=connection_for), \
                mock.patch.object(fp, "require_supported"), \
                mock.patch.object(fp, "roles_fingerprint", return_value=sample["roles"]), \
                mock.patch.object(fp, "database_properties", return_value=sample["databases"][0]["properties"]), \
                mock.patch.object(fp, "executable_definitions", return_value={"routines": {"count": 1, "sha256": fp.digest("body")}, "triggers": {"count": 1, "sha256": fp.digest("trigger")}}), \
                mock.patch.object(fp, "schema_inventory", return_value=(inventory, [], {("public", "ir_module_module"): ["name", "state", "latest_version"]}, fp.digest("schema"))):
            value = fp.validate_report(fp.capture(config(self.root) | {"databases": names}, driver=mock.Mock()))
        self.assertEqual(value["database_count"], 6)
        self.assertEqual(len(value["databases"]), 6)
        for item, connection, cursor in zip(value["databases"], connections, cursors):
            self.assertEqual((item["table_count"], item["row_count"]), (2, 4))
            self.assertEqual(item["base_module"]["null_versions"], 1)
            self.assertEqual(cursor.copy_expert.call_count, 2)
            self.assertTrue(all(call.args[0].startswith("COPY (SELECT") for call in cursor.copy_expert.call_args_list))
            connection.rollback.assert_called_once()
            connection.close.assert_called_once()
            connection.commit.assert_not_called()
        self.assertNotIn("private_", json.dumps(value))

    def test_omitted_database_is_refused_before_fingerprinting(self):
        connection = mock.MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchall.side_effect = [[(16, "on", "repeatable read", "private_database", None)],
                                      [(0,)], [("private_database",), ("omitted",)]]
        with mock.patch.object(fp, "connect", return_value=connection), \
                self.assertRaisesRegex(fp.FingerprintError, "database_inventory_mismatch"):
            fp.capture(config(self.root), driver=mock.Mock())
        cursor.copy_expert.assert_not_called()
        connection.rollback.assert_called_once()


class PrivateCliTests(TempCase):
    def test_private_output_exclusive_and_private_input(self):
        path = self.root / "report.json"
        fp.write_private(path, report())
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(fp.private_json(path), report())
        with self.assertRaises(FileExistsError):
            fp.write_private(path, {})
        path.chmod(0o644)
        with self.assertRaisesRegex(fp.FingerprintError, "private_input_required"):
            fp.private_json(path)
        alias = self.root / "alias"
        alias.symlink_to(path)
        with self.assertRaises(OSError):
            fp.private_json(alias)

    def test_cli_compare_exit_codes_and_no_identifiers_on_console(self):
        a, b, out = (self.root / name for name in ("a.json", "b.json", "out.json"))
        fp.write_private(a, report())
        changed = report()
        changed["databases"][0]["sequences"][0]["last_value"] = "8"
        fp.write_private(b, changed)
        stderr, stdout = io.StringIO(), io.StringIO()
        with redirect_stderr(stderr), redirect_stdout(stdout):
            status = fp.main(["compare", "--baseline", str(a), "--target", str(b), "--output", str(out)])
        self.assertEqual(status, 1)
        self.assertEqual(stderr.getvalue(), "fingerprint: mismatch\n")
        self.assertEqual(stdout.getvalue(), "")
        self.assertFalse(fp.private_json(out)["matched"])

    def test_secret_driver_exception_and_argument_values_are_suppressed(self):
        for args in (["capture", "--output", str(self.root / "out")], ["private_database=secret"]):
            stderr, stdout = io.StringIO(), io.StringIO()
            with redirect_stderr(stderr), redirect_stdout(stdout), mock.patch.object(fp.sys, "stdin", io.StringIO(json.dumps(config(self.root)))), mock.patch.object(fp, "capture", side_effect=RuntimeError("private_database private_password record")):
                self.assertEqual(fp.main(args), 2)
            self.assertNotIn("private_", stderr.getvalue())
            self.assertNotIn("record", stderr.getvalue())
            self.assertEqual(stdout.getvalue(), "")
        self.assertFalse((self.root / "out").exists())


if __name__ == "__main__":
    unittest.main()
