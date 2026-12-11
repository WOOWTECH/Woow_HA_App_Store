"""Offline tests of init-admin-sync (admin_sync.py and its s6 wiring). No omnigent, no network.

The account store, password hashing, username rules and the Supervisor API are test
doubles with the same interface as the real ones. test-admin-sync-runtime.py runs the
same module against an actual server; the HAOS acceptance job runs it in the add-on.

Red proofs: the scenario checks are also run against broken copies of admin_sync.py
(no session revocation, the Configuration tab always winning as in 0.1.28, a changed
value never applied, no admin promotion, no sync at all as in 0.1.27, no password
rules, no retired-default guard, no clearing of the option, no record of a matching
value); each copy must fail at least one check. The !secret checks likewise catch a
reference cleared like a typed value and a secret's value that is not recorded.
"""
import contextlib
import http.server
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import socketserver
import sys
import tempfile
import threading
import types
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

ADDON = Path(__file__).resolve().parents[1]
SYNC = ADDON / "rootfs/usr/local/lib/omnigent-addon/admin_sync.py"
S6 = ADDON / "rootfs/etc/s6-overlay/s6-rc.d"
SECRET = "Correct-Horse-Battery-9"
# The default releases up to 0.1.15 documented publicly, assembled (as in
# test-admin-password.sh) so that this file is not a plain-text copy of it.
RETIRED = "woowtech" + "2026"


def load(source=None, name="admin_sync_under_test"):
    spec = importlib.util.spec_from_loader(name, loader=None)
    module = importlib.util.module_from_spec(spec)
    exec(compile(source if source is not None else SYNC.read_text(), str(SYNC), "exec"), module.__dict__)
    return module


class Account:
    def __init__(self, user_id, is_admin):
        self.id, self.is_admin = user_id, is_admin


class FakeStore:
    """Omnigent's SqlAlchemyAccountStore methods used by admin_sync, in memory."""

    def __init__(self, users=None):
        # user_id -> {"is_admin", "hash", "generation"}
        self.users = {k: dict(v, generation=v.get("generation", 1)) for k, v in (users or {}).items()}
        self.writes = []
        self.calls = 0

    def _tick(self):
        self.calls += 1
        if self.calls > 50:  # a runaway loop in the code under test fails instead of hanging
            raise RuntimeError("too many store calls")

    def get_user(self, user_id):
        self._tick()
        row = self.users.get(user_id)
        return Account(user_id, row["is_admin"]) if row else None

    def list_users(self):
        self._tick()
        return [Account(k, v["is_admin"]) for k, v in sorted(self.users.items())]

    def get_password_hash(self, user_id):
        self._tick()
        row = self.users.get(user_id)
        return row["hash"] if row else None

    def set_admin(self, user_id, is_admin):
        self._tick()
        self.writes.append(("set_admin", user_id, is_admin))
        self.users[user_id]["is_admin"] = is_admin

    def create_user_with_password(self, user_id, password_hash, *, is_admin=False):
        self._tick()
        if user_id in self.users:
            raise ValueError(f"user {user_id!r} already exists")
        self.writes.append(("create", user_id, password_hash, is_admin))
        self.users[user_id] = {"is_admin": is_admin, "hash": password_hash, "generation": 1}
        return Account(user_id, is_admin)

    def update_password(self, user_id, password_hash, *, revoke_sessions=False):
        self._tick()
        self.writes.append(("update_password", user_id, password_hash, revoke_sessions))
        row = self.users.get(user_id)
        if row is None:
            return None
        row["hash"] = password_hash
        if revoke_sessions:
            row["generation"] += 1
        return row["generation"]


def fake_hash(password):
    # Starts like Omnigent's argon2 hashes, so admin_sync accepts it in its record.
    return "$argon2-fake$" + password[::-1]


def fake_matches(password, password_hash):
    return password_hash == fake_hash(password)


def applied(username, password):
    """The record admin_sync keeps after applying (or finding) *password* for *username*."""
    return {"username": username, "password_hash": fake_hash(password)}


CLEARED = {"username": None, "password_hash": None}


def run_sync(module, store, username, password, state=None):
    return module.sync(store, username, password, state=state, hash_password=fake_hash,
                       password_matches=fake_matches)


def scenarios(module):
    """name -> True when admin_sync behaves as the Configuration tab promises."""
    results = {}

    def case(name, check):
        try:
            results[name] = bool(check())
        except Exception:  # noqa: BLE001 - a crash is a failed check here
            results[name] = False

    def missing():
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash("old-password-1")}})
        result = run_sync(module, store, "new-admin", SECRET, applied("woow", "old-password-1"))
        return (store.users["new-admin"] == {"is_admin": True, "hash": fake_hash(SECRET), "generation": 1}
                and store.users["woow"]["hash"] == fake_hash("old-password-1")
                and any("woow" in line for line in result.lines)
                and result.record == applied("new-admin", SECRET))
    case("a missing account is created as an admin; others are untouched", missing)

    def changed():
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash("generated-32-characters")}})
        result = run_sync(module, store, "woow", SECRET, applied("woow", "generated-32-characters"))
        return (store.users["woow"]["hash"] == fake_hash(SECRET) and result.record == applied("woow", SECRET)
                and not result.clear_option)
    case("a changed admin_password is set and recorded", changed)

    def revoked():
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash("generated-32-characters")}})
        run_sync(module, store, "woow", SECRET, applied("woow", "generated-32-characters"))
        return store.users["woow"]["generation"] == 2
    case("a changed admin_password revokes earlier sign-ins", revoked)

    def changed_after_omnigent():
        # Changed in Omnigent, then a new value typed on the Configuration tab: the tab is later.
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash("set-in-omnigent-1")}})
        run_sync(module, store, "woow", SECRET, applied("woow", "applied-earlier-1"))
        return store.users["woow"]["hash"] == fake_hash(SECRET)
    case("a value typed after a change in Omnigent wins over it", changed_after_omnigent)

    def kept():
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash("set-in-omnigent-1")}})
        result = run_sync(module, store, "woow", SECRET, applied("woow", SECRET))
        return (store.writes == [] and result.clear_option and result.record is None
                and any("changed in Omnigent" in line for line in result.lines))
    case("a password changed in Omnigent after admin_password was applied is kept", kept)

    def kept_promoted():
        store = FakeStore({"woow": {"is_admin": False, "hash": fake_hash("set-in-omnigent-1")}})
        result = run_sync(module, store, "woow", SECRET, applied("woow", SECRET))
        return (store.writes == [("set_admin", "woow", True)] and result.clear_option
                and store.users["woow"]["hash"] == fake_hash("set-in-omnigent-1"))
    case("a kept password still leaves admin_username an admin", kept_promoted)

    def kept_without_record():
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash("set-in-omnigent-1")}})
        result = run_sync(module, store, "woow", SECRET, None)
        return (store.writes == [] and result.clear_option
                and any("no record" in line for line in result.lines))
    case("without a record (first start after the update) nothing in use is overwritten", kept_without_record)

    def typed_after_clear():
        # After the option was cleared, typing even the value applied before applies it.
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash("set-in-omnigent-1")}})
        result = run_sync(module, store, "woow", SECRET, CLEARED)
        return store.users["woow"]["hash"] == fake_hash(SECRET) and result.record == applied("woow", SECRET)
    case("after the option was cleared, a password typed there is applied", typed_after_clear)

    def renamed():
        # admin_username now names an existing member: the options changed, so they are applied.
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash(SECRET)},
                           "alice": {"is_admin": False, "hash": fake_hash("alice-own-password")}})
        result = run_sync(module, store, "alice", SECRET, applied("woow", SECRET))
        return (store.users["alice"] == {"is_admin": True, "hash": fake_hash(SECRET), "generation": 2}
                and store.users["woow"]["hash"] == fake_hash(SECRET) and not result.clear_option)
    case("an existing member named in a new admin_username becomes an admin with admin_password", renamed)

    def unchanged():
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash(SECRET)}})
        result = run_sync(module, store, "woow", SECRET, applied("woow", SECRET))
        return (store.writes == [] and not result.clear_option
                and any("nothing was changed" in line for line in result.lines))
    case("a matching password writes nothing and signs nobody out", unchanged)

    def match_recorded():
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash(SECRET)}})
        result = run_sync(module, store, "woow", SECRET, None)
        return store.writes == [] and result.record == applied("woow", SECRET)
    case("a matching password is recorded, so a later change in Omnigent is recognised", match_recorded)

    def promoted():
        store = FakeStore({"alice": {"is_admin": False, "hash": fake_hash(SECRET)}})
        run_sync(module, store, "alice", SECRET)
        return store.users["alice"]["is_admin"] is True and store.users["alice"]["generation"] == 1
    case("an existing member named in admin_username becomes an admin", promoted)

    def passwordless():
        store = FakeStore({"woow": {"is_admin": True, "hash": None}})
        run_sync(module, store, "woow", SECRET)
        return store.users["woow"]["hash"] == fake_hash(SECRET)
    case("an account without a password gets admin_password", passwordless)

    def short_refused():
        store = FakeStore({"woow": {"is_admin": False, "hash": fake_hash("previous-password")}})
        try:
            run_sync(module, store, "woow", "Zq7x3pQ", applied("woow", "previous-password"))  # 7 characters
        except module.SyncError:
            return store.writes == []
        return False
    case("a new password under 8 characters is refused before any write", short_refused)

    def short_missing():
        store = FakeStore()
        try:
            run_sync(module, store, "woow", "abc")
        except module.SyncError:
            return store.users == {}
        return False
    case("a missing account is not created with a password under 8 characters", short_missing)

    def long_refused():
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash("previous-password")}})
        try:
            run_sync(module, store, "woow", "x" * 1025, applied("woow", "previous-password"))
        except module.SyncError:
            return store.writes == []
        return False
    case("a new password over 1024 characters is refused", long_refused)

    def short_kept():
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash("1234567")}})
        run_sync(module, store, "woow", "1234567")
        return store.writes == []
    case("a short password that already works is kept (no new failure on update)", short_kept)

    def boundaries():
        store = FakeStore({"a": {"is_admin": True, "hash": None}, "b": {"is_admin": True, "hash": None}})
        run_sync(module, store, "a", "x" * 8)
        run_sync(module, store, "b", "y" * 1024)
        return store.users["a"]["hash"] == fake_hash("x" * 8) and store.users["b"]["hash"] == fake_hash("y" * 1024)
    case("8 and 1024 characters are accepted", boundaries)

    def vanished():
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash("previous-password")}})
        store.update_password = lambda *a, **k: None
        try:
            run_sync(module, store, "woow", SECRET, applied("woow", "previous-password"))
        except module.SyncError:
            return True
        return False
    case("an account that disappears during the update stops the add-on", vanished)

    def retired_not_set():
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash(SECRET)}})
        result = run_sync(module, store, "woow", RETIRED, applied("woow", SECRET))
        return (store.writes == [] and result.record is None
                and any(line.startswith("WARNING:") and "keeps its current password" in line
                        for line in result.lines))
    case("the retired public default never replaces another password", retired_not_set)

    def retired_not_created():
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash(SECRET)}})
        result = run_sync(module, store, "new-admin", RETIRED, applied("woow", SECRET))
        return (store.writes == [] and "new-admin" not in store.users
                and any(line.startswith("WARNING:") for line in result.lines))
    case("the retired public default never creates an account", retired_not_created)

    def retired_already():
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash(RETIRED)}})
        result = run_sync(module, store, "woow", RETIRED)
        return store.writes == [] and any("nothing was changed" in line for line in result.lines)
    case("an account that already uses the retired default is left as it is (init-addon-config warns)",
         retired_already)

    def retired_look_alike():
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash(SECRET)}})
        run_sync(module, store, "woow", RETIRED + "x", applied("woow", SECRET))
        return store.users["woow"]["hash"] == fake_hash(RETIRED + "x")
    case("a look-alike of the retired default is applied like any password", retired_look_alike)

    def no_secret_in_lines():
        lines = []
        for users, state in (({}, None),
                             ({"woow": {"is_admin": False, "hash": fake_hash("previous-password")}},
                              applied("woow", "previous-password")),
                             ({"woow": {"is_admin": True, "hash": fake_hash(SECRET)}}, None),
                             ({"woow": {"is_admin": True, "hash": fake_hash("in-omnigent-9")}}, applied("woow", SECRET)),
                             ({"woow": {"is_admin": True, "hash": fake_hash("in-omnigent-9")}}, None)):
            lines += run_sync(module, FakeStore(users), "woow", SECRET, state).lines
        return lines and not any(SECRET in line or fake_hash(SECRET) in line for line in lines)
    case("log lines never contain the password or its hash", no_secret_in_lines)
    return results


class SyncTests(unittest.TestCase):
    def test_scenarios(self):
        for name, passed in scenarios(load()).items():
            with self.subTest(name):
                self.assertTrue(passed)

    def test_red_proofs(self):
        source = SYNC.read_text()
        mutants = {
            "no session revocation": ("revoke_sessions=True)", "revoke_sessions=False)"),
            "the Configuration tab always wins (0.1.28)": ("        if before is not False:\n", "        if False:\n"),
            "a changed value is never applied": ("        if before is not False:\n", "        if True:\n"),
            "the record is ignored": ("    if state is None:\n        return None\n", "    return None\n"),
            "no admin promotion": ("        if not account.is_admin:\n", "        if False:\n"),
            "no sync at all (0.1.27)": ('    account = store.get_user(username)\n',
                                        '    return Result(["nothing was changed"])\n'
                                        '    account = store.get_user(username)\n'),
            "no password rules": ("    if len(password) < MIN_PASSWORD_LENGTH:", "    if False:"),
            "no retired-default guard": ("    if is_retired_default(password):\n", "    if False:\n"),
            "no clearing of the option": ("            return Result(lines, clear_option=True)\n",
                                          "            return Result(lines)\n"),
            "a matching value is not recorded": ('record={"username": username, "password_hash": current})',
                                                 "record=None)"),
        }
        for label, (old, new) in mutants.items():
            with self.subTest(label):
                self.assertEqual(source.count(old), 1, "harness: admin_sync.py changed; update this mutant")
                results = scenarios(load(source.replace(old, new), name="mutant"))
                self.assertIn(False, results.values(), f"the checks did not catch: {label}")


class FakeOmnigent:
    """sys.modules entries for the four omnigent modules admin_sync imports."""

    def __init__(self, store, *, invalid_names=("not a name!",)):
        self.store = store
        errors = types.ModuleType("omnigent.errors")

        class OmnigentError(Exception):
            pass
        errors.OmnigentError = OmnigentError
        bootstrap = types.ModuleType("omnigent.server.accounts_bootstrap")

        def resolve_admin_username():
            name = os.environ.get("OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME", "").strip().lower()
            return "admin" if not name or name in invalid_names else name
        bootstrap.resolve_admin_username = resolve_admin_username
        accounts = types.ModuleType("omnigent.server.accounts_store")
        fake = self

        class SqlAlchemyAccountStore:
            """Constructing it returns the shared FakeStore; the methods give check() Omnigent's signatures."""

            def __new__(cls, uri):
                fake.uri = uri
                return fake.store

            def get_user(self, user_id): ...
            def list_users(self): ...
            def get_password_hash(self, user_id): ...
            def set_admin(self, user_id, is_admin): ...
            def create_user_with_password(self, user_id, password_hash, *, is_admin=False): ...
            def update_password(self, user_id, password_hash, *, revoke_sessions=False): ...
        accounts.SqlAlchemyAccountStore = SqlAlchemyAccountStore
        passwords = types.ModuleType("omnigent.server.passwords")

        class InvalidPasswordError(Exception):
            pass

        def verify_password(plaintext, password_hash):
            if not fake_matches(plaintext, password_hash):
                raise InvalidPasswordError()
        passwords.InvalidPasswordError = InvalidPasswordError
        passwords.hash_password = fake_hash
        passwords.verify_password = verify_password
        self.modules = {"omnigent": types.ModuleType("omnigent"), "omnigent.server": types.ModuleType("omnigent.server"),
                        "omnigent.errors": errors, "omnigent.server.accounts_bootstrap": bootstrap,
                        "omnigent.server.accounts_store": accounts, "omnigent.server.passwords": passwords}
        self.OmnigentError = OmnigentError


class FakeSupervisor:
    """urllib opener standing in for the Supervisor API: GET /addons/self/info, POST options."""

    def __init__(self, options, fail=False):
        self.options, self.fail = dict(options), fail
        self.requests, self.handlers = [], None

    def build_opener(self, *handlers):
        self.handlers = handlers
        return self

    def open(self, request, timeout=None):
        if self.fail:
            raise urllib.error.URLError("supervisor unreachable")
        body = json.loads(request.data) if request.data else None
        self.requests.append((request.get_method(), request.full_url, request.get_header("Authorization"), body))
        if request.get_method() == "POST":
            self.options = body["options"]
            payload = {"result": "ok", "data": {}}
        else:
            payload = {"result": "ok", "data": {"options": dict(self.options)}}
        return contextlib.closing(io.BytesIO(json.dumps(payload).encode()))


class MainTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.state_file = Path(self.dir.name) / "admin-sync.json"

    def main(self, env, store=None, modules=None, state=None, supervisor=None, source=None):
        fake = FakeOmnigent(store if store is not None else FakeStore())
        if state is not None:
            self.state_file.write_text(state if isinstance(state, str) else json.dumps(state))
        supervisor = supervisor or FakeSupervisor({}, fail=True)
        env = {"OMNIGENT_ADMIN_SYNC_STATE": str(self.state_file), **env}
        err = io.StringIO()
        with patch.dict(os.environ, env, clear=True), patch.dict(sys.modules, modules or fake.modules), \
                patch("urllib.request.build_opener", supervisor.build_opener), contextlib.redirect_stderr(err):
            code = load(source).main()
        return code, err.getvalue(), fake

    def recorded(self):
        return json.loads(self.state_file.read_text()) if self.state_file.exists() else None

    def test_empty_password_changes_nothing_and_needs_no_omnigent(self):
        broken = {"omnigent": None}  # importing omnigent would fail
        code, out, _ = self.main({"OMNIGENT_ADMIN_PASSWORD": "", "DATABASE_URL": "postgresql://x"}, modules=broken,
                                 state=applied("woow", SECRET))
        self.assertEqual(code, 0)
        self.assertIn("keeps its current password", out)
        self.assertEqual(self.recorded(), CLEARED, "a value typed later must count as new")

    def test_missing_database_url_stops(self):
        code, out, _ = self.main({"OMNIGENT_ADMIN_PASSWORD": SECRET})
        self.assertEqual(code, 1)
        self.assertIn("FATAL: DATABASE_URL is not set", out)

    def test_missing_omnigent_stops(self):
        code, out, _ = self.main({"OMNIGENT_ADMIN_PASSWORD": SECRET, "DATABASE_URL": "postgresql://x"},
                                 modules={"omnigent": None})
        self.assertEqual(code, 1)
        self.assertIn("FATAL: the bundled Omnigent does not provide", out)

    def test_sets_a_changed_password_on_the_configured_database_and_records_it(self):
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash("generated-32-characters")}})
        env = {"OMNIGENT_ADMIN_PASSWORD": SECRET, "DATABASE_URL": "postgresql+psycopg://omnigent@127.0.0.1/omnigent",
               "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME": "Woow"}
        code, out, fake = self.main(env, store, state=applied("woow", "generated-32-characters"))
        self.assertEqual(code, 0)
        self.assertEqual(fake.uri, env["DATABASE_URL"])
        self.assertEqual(store.users["woow"]["hash"], fake_hash(SECRET))
        self.assertIn("set the password of 'woow'", out)
        self.assertNotIn("WARNING", out, "upper case is the same account, not an invalid name")
        self.assertNotIn(SECRET, out)
        self.assertEqual(self.recorded(), applied("woow", SECRET))
        self.assertEqual(self.state_file.stat().st_mode & 0o777, 0o600)

    def test_password_changed_in_omnigent_is_kept_and_the_option_cleared(self):
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash("set-in-omnigent-1")}})
        supervisor = FakeSupervisor({"admin_username": "woow", "admin_password": SECRET, "features": "usage_page"})
        code, out, _ = self.main({"OMNIGENT_ADMIN_PASSWORD": SECRET, "DATABASE_URL": "sqlite://",
                                  "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME": "woow", "SUPERVISOR_TOKEN": "tok",
                                  "HTTP_PROXY": "http://proxy.invalid:3128"},
                                 store, state=applied("woow", SECRET), supervisor=supervisor)
        self.assertEqual(code, 0)
        self.assertEqual(store.writes, [], "the password set in Omnigent was overwritten")
        self.assertEqual([r[:3] for r in supervisor.requests],
                         [("GET", "http://supervisor/addons/self/info", "Bearer tok"),
                          ("POST", "http://supervisor/addons/self/options", "Bearer tok")])
        self.assertEqual(supervisor.options, {"admin_username": "woow", "admin_password": "", "features": "usage_page"})
        self.assertTrue(any(isinstance(h, urllib.request.ProxyHandler) and h.proxies == {}
                            for h in supervisor.handlers), "the Supervisor call must not use a proxy")
        self.assertIn("changed in Omnigent", out)
        self.assertIn("cleared admin_password on the Configuration tab", out)
        self.assertEqual(self.recorded(), CLEARED)
        self.assertNotIn(SECRET, out)

    def test_an_option_changed_after_this_start_is_not_cleared_and_counts_as_new(self):
        for state in (applied("woow", SECRET), None):
            with self.subTest(record=state is not None):
                self.state_file.unlink(missing_ok=True)
                store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash("set-in-omnigent-1")}})
                supervisor = FakeSupervisor({"admin_username": "woow", "admin_password": "typed-after-start-1"})
                code, out, _ = self.main({"OMNIGENT_ADMIN_PASSWORD": SECRET, "DATABASE_URL": "sqlite://",
                                          "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME": "woow",
                                          "SUPERVISOR_TOKEN": "tok"},
                                         store, state=state, supervisor=supervisor)
                self.assertEqual(code, 0)
                self.assertEqual([r[0] for r in supervisor.requests], ["GET"])
                self.assertEqual(supervisor.options["admin_password"], "typed-after-start-1")
                self.assertIn("applied at the next start", out)
                self.assertEqual(self.recorded(), CLEARED, "the next start must apply the new value")
                # The next start, with the value typed after this one:
                next_store = store
                code, out, _ = self.main({"OMNIGENT_ADMIN_PASSWORD": "typed-after-start-1",
                                          "DATABASE_URL": "sqlite://", "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME": "woow"},
                                         next_store)
                self.assertEqual(next_store.users["woow"]["hash"], fake_hash("typed-after-start-1"))

    def secret_reference_failures(self, source=None):
        """What goes wrong when admin_password refers to a secret in Home Assistant (!secret).

        The Supervisor API returns the reference, while the add-on gets the secret's value from
        /data/options.json, so the option cannot be cleared. With or without a record, the account
        must keep a password set in Omnigent at every start until the value of the secret changes.
        """
        failures = []
        env = {"DATABASE_URL": "sqlite://", "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME": "woow", "SUPERVISOR_TOKEN": "tok"}
        options = {"admin_username": "woow", "admin_password": "!secret omnigent_admin"}
        for state in (applied("woow", SECRET), None):
            label = "with a record" if state else "without a record"
            self.state_file.unlink(missing_ok=True)
            store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash("set-in-omnigent-1")}})
            for start in ("first", "second"):
                supervisor = FakeSupervisor(options)
                code, out, _ = self.main({**env, "OMNIGENT_ADMIN_PASSWORD": SECRET}, store,
                                         state=state if start == "first" else None, supervisor=supervisor,
                                         source=source)
                if code or store.writes or "refers to a secret" not in out:
                    failures.append(f"{label}, {start} start: the password set in Omnigent was not kept")
                if [r[0] for r in supervisor.requests] != ["GET"] or supervisor.options != options:
                    failures.append(f"{label}, {start} start: the reference on the Configuration tab changed")
                if SECRET in out:
                    failures.append(f"{label}, {start} start: the log shows the secret's value")
            # The owner changes the value of the secret in secrets.yaml:
            self.main({**env, "OMNIGENT_ADMIN_PASSWORD": "new-secret-value-1"}, store,
                      supervisor=FakeSupervisor(options), source=source)
            if store.users["woow"]["hash"] != fake_hash("new-secret-value-1"):
                failures.append(f"{label}: a new value of the secret was not applied")
        return failures

    def test_a_secret_reference_is_kept_and_a_new_value_of_the_secret_applied(self):
        self.assertEqual(self.secret_reference_failures(), [])

    def test_red_proofs_of_the_secret_reference(self):
        source = SYNC.read_text()
        mutants = {
            "a secret reference is cleared like a typed value": ('        if current.startswith("!secret "):\n',
                                                                 "        if False:\n"),
            "the value of the secret is not recorded": ("                    write_state(state_file, seen)\n",
                                                        "                    pass\n"),
        }
        for label, (old, new) in mutants.items():
            with self.subTest(label):
                self.assertEqual(source.count(old), 1, "harness: admin_sync.py changed; update this mutant")
                self.assertNotEqual(self.secret_reference_failures(source.replace(old, new)), [],
                                    f"the checks did not catch: {label}")

    def test_a_failed_clear_only_warns_and_keeps_the_record(self):
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash("set-in-omnigent-1")}})
        code, out, _ = self.main({"OMNIGENT_ADMIN_PASSWORD": SECRET, "DATABASE_URL": "sqlite://",
                                  "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME": "woow", "SUPERVISOR_TOKEN": "tok"},
                                 store, state=applied("woow", SECRET), supervisor=FakeSupervisor({}, fail=True))
        self.assertEqual(code, 0)
        self.assertEqual(store.writes, [])
        self.assertIn("WARNING: could not clear admin_password", out)
        self.assertEqual(self.recorded(), applied("woow", SECRET), "the next start must decide the same way")
        self.assertNotIn("supervisor unreachable", out)

    def test_clear_without_a_token_fails(self):
        module = load()
        module.TOKEN_FILE = str(Path(self.dir.name) / "no-token")
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(module.clear_password_option(SECRET), "failed")

    def test_clear_goes_over_the_supervisor_socket_without_a_token(self):
        # #328: the Supervisor reports a token over TCP as deprecated; its socket identifies the app.
        requests, options = [], {"admin_username": "woow", "admin_password": SECRET, "features": "usage_page"}

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def answer(self, data):
                body = json.dumps({"result": "ok", "data": data}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                requests.append(("GET", self.path, self.headers.get("Authorization"), self.headers.get("Host")))
                self.answer({"options": dict(options)})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append(("POST", self.path, self.headers.get("Authorization"), self.headers.get("Host")))
                options.update(body["options"])
                self.answer({})

        path = str(Path(self.dir.name) / "supervisor.sock")
        server = socketserver.UnixStreamServer(path, Handler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        module = load()
        module.TOKEN_FILE = str(Path(self.dir.name) / "no-token")
        for env in ({"SUPERVISOR_SOCKET": path, "SUPERVISOR_TOKEN": "tok", "HTTP_PROXY": "http://proxy.invalid:3128"},
                    {"SUPERVISOR_SOCKET": path}):
            with self.subTest(token="SUPERVISOR_TOKEN" in env):
                requests.clear()
                options["admin_password"] = SECRET
                with patch.dict(os.environ, env, clear=True):
                    self.assertEqual(module.clear_password_option(SECRET), "cleared")
                self.assertEqual(requests, [("GET", "/addons/self/info", None, "localhost"),
                                            ("POST", "/addons/self/options", None, "localhost")])
                self.assertEqual(options["admin_password"], "")
        # A socket path that is not there falls back to TCP with the token.
        supervisor = FakeSupervisor({"admin_password": SECRET})
        with patch.dict(os.environ, {"SUPERVISOR_SOCKET": path + ".missing", "SUPERVISOR_TOKEN": "tok"}, clear=True), \
                patch("urllib.request.build_opener", supervisor.build_opener):
            self.assertEqual(module.clear_password_option(SECRET), "cleared")
        self.assertEqual([r[:3] for r in supervisor.requests],
                         [("GET", "http://supervisor/addons/self/info", "Bearer tok"),
                          ("POST", "http://supervisor/addons/self/options", "Bearer tok")])

    def test_an_unusable_record_is_treated_as_missing(self):
        for state in ("{not json", json.dumps({"username": "woow", "password_hash": "plain-text"}),
                      json.dumps(["woow"])):
            with self.subTest(state=state):
                store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash("set-in-omnigent-1")}})
                code, out, _ = self.main({"OMNIGENT_ADMIN_PASSWORD": SECRET, "DATABASE_URL": "sqlite://",
                                          "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME": "woow"}, store, state=state)
                self.assertEqual(code, 0)
                self.assertEqual(store.writes, [], "an unusable record must not overwrite the password")
                self.assertIn("WARNING:", out)
                self.assertIn("no record", out)

    def test_invalid_username_warns_and_uses_the_bootstrap_name(self):
        store = FakeStore()
        code, out, _ = self.main({"OMNIGENT_ADMIN_PASSWORD": SECRET, "DATABASE_URL": "sqlite://",
                                  "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME": "Not a name!"}, store)
        self.assertEqual(code, 0)
        self.assertIn("WARNING: admin_username 'Not a name!' is not a valid Omnigent username", out)
        self.assertIn("admin", store.users)

    def test_refusal_stops_with_reason(self):
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash("previous-password")}})
        code, out, _ = self.main({"OMNIGENT_ADMIN_PASSWORD": "short", "DATABASE_URL": "sqlite://",
                                  "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME": "woow"}, store,
                                 state=applied("woow", "previous-password"))
        self.assertEqual(code, 1)
        self.assertIn("FATAL: admin_password has fewer than 8 characters", out)
        self.assertEqual(self.recorded(), applied("woow", "previous-password"))

    def test_retired_default_is_not_set_and_the_add_on_keeps_running(self):
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash(SECRET)}})
        code, out, _ = self.main({"OMNIGENT_ADMIN_PASSWORD": RETIRED, "DATABASE_URL": "sqlite://",
                                  "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME": "woow"}, store,
                                 state=applied("woow", SECRET))
        self.assertEqual(code, 0)
        self.assertIn("[init-admin-sync] WARNING: admin_password is the default", out)
        self.assertEqual(store.users["woow"]["hash"], fake_hash(SECRET))
        self.assertNotIn(RETIRED, out)

    def test_omnigent_refusal_stops(self):
        store = FakeStore()
        fake = FakeOmnigent(store)

        def refuse(*args, **kwargs):
            raise fake.OmnigentError("A deleted account's workflows are still being removed. Try again.")
        store.create_user_with_password = refuse
        code, out, _ = self.main({"OMNIGENT_ADMIN_PASSWORD": SECRET, "DATABASE_URL": "sqlite://",
                                  "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME": "woow"}, modules=fake.modules)
        self.assertEqual(code, 1)
        self.assertIn("FATAL: Omnigent refused", out)

    def test_unexpected_error_reports_only_its_type(self):
        store = FakeStore()

        def explode(user_id):
            raise RuntimeError("connection to postgresql://omnigent:" + SECRET + "@127.0.0.1 failed")
        store.get_user = explode
        code, out, _ = self.main({"OMNIGENT_ADMIN_PASSWORD": SECRET, "DATABASE_URL": "sqlite://",
                                  "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME": "woow"}, store)
        self.assertEqual(code, 1)
        self.assertIn("FATAL: could not apply admin_username and admin_password (RuntimeError)", out)
        self.assertNotIn(SECRET, out)

    def test_build_check_rejects_a_store_without_revocation(self):
        fake = FakeOmnigent(FakeStore())
        good = load()
        err = io.StringIO()
        with patch.dict(sys.modules, fake.modules), contextlib.redirect_stderr(err):
            self.assertEqual(good.check(), 0)

            def update_password(self, user_id, password_hash):  # an Omnigent without revoke_sessions
                return None
            fake.modules["omnigent.server.accounts_store"].SqlAlchemyAccountStore.update_password = update_password
            self.assertEqual(good.check(), 1)
        self.assertIn("update_password has no parameter revoke_sessions", err.getvalue())


class WiringTests(unittest.TestCase):
    def test_s6_service_runs_after_the_admin_claim(self):
        service = S6 / "init-admin-sync"
        self.assertEqual((service / "type").read_text().strip(), "oneshot")
        self.assertEqual((service / "up").read_text().strip(), "/etc/s6-overlay/s6-rc.d/init-admin-sync/run")
        self.assertEqual(sorted(p.name for p in (service / "dependencies.d").iterdir()), ["init-admin-claim"])
        self.assertTrue((S6 / "user/contents.d/init-admin-sync").exists(), "not in the user bundle")

    def test_run_script_passes_the_password_only_through_the_environment(self):
        run = (S6 / "init-admin-sync/run").read_text()
        self.assertTrue(run.startswith("#!/command/with-contenv sh\n"))
        self.assertIn(". /var/run/omnigent.env", run)
        command = [line for line in run.splitlines() if line.startswith("exec ")]
        self.assertEqual(command, ["exec python3 -I /usr/local/lib/omnigent-addon/admin_sync.py"])

    def test_dockerfile_makes_it_executable_and_checks_omnigent_at_build_time(self):
        dockerfile = (ADDON / "Dockerfile").read_text()
        self.assertIn("/etc/s6-overlay/s6-rc.d/init-admin-sync/run \\", dockerfile)
        self.assertRegex(dockerfile, r"python3 -I /usr/local/lib/omnigent-addon/admin_sync\.py --check")
        self.assertLess(dockerfile.index("COPY rootfs/ /"), dockerfile.index("admin_sync.py --check"))

    def test_init_addon_config_still_exports_what_admin_sync_reads(self):
        script = (S6 / "init-addon-config/run").read_text()
        for name in ("OMNIGENT_ADMIN_PASSWORD", "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME", "DATABASE_URL"):
            self.assertRegex(script, r"set_env " + re.escape(name) + r" ")

    def test_the_record_is_kept_in_backed_up_data(self):
        module = load()
        self.assertEqual(module.STATE_FILE, "/data/admin-sync.json")
        config = (ADDON / "config.yaml").read_text()
        self.assertNotRegex(config, r"(?m)^\s*-\s*['\"]?admin-sync", "the record must stay in backups")
        self.assertRegex(config, r"(?m)^hassio_api: true$", "clearing the option needs the Supervisor API")


if __name__ == "__main__":
    unittest.main()
