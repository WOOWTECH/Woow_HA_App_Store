"""Offline tests of init-admin-sync (admin_sync.py and its s6 wiring). No omnigent, no network.

The account store, password hashing and username rules are test doubles with the same
interface as Omnigent's. test-admin-sync-runtime.py runs the same module against an
actual server; the HAOS acceptance job runs it in the add-on.

Red proofs: the scenario checks are also run against broken copies of admin_sync.py
(no session revocation, always rewriting the password, no admin promotion, no sync at
all as in 0.1.27, no password rules, no retired-default guard); each copy must fail at
least one check.
"""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import re
import sys
import types
import unittest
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
    return "argon2$" + password[::-1]


def fake_matches(password, password_hash):
    return password_hash == fake_hash(password)


def run_sync(module, store, username, password):
    return module.sync(store, username, password, hash_password=fake_hash, password_matches=fake_matches)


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
        lines = run_sync(module, store, "new-admin", SECRET)
        return (store.users["new-admin"] == {"is_admin": True, "hash": fake_hash(SECRET), "generation": 1}
                and store.users["woow"]["hash"] == fake_hash("old-password-1")
                and any("woow" in line for line in lines))
    case("a missing account is created as an admin; others are untouched", missing)

    def changed():
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash("generated-32-characters")}})
        run_sync(module, store, "woow", SECRET)
        return store.users["woow"]["hash"] == fake_hash(SECRET)
    case("a changed password is set", changed)

    def revoked():
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash("generated-32-characters")}})
        run_sync(module, store, "woow", SECRET)
        return store.users["woow"]["generation"] == 2
    case("a changed password revokes earlier sign-ins", revoked)

    def unchanged():
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash(SECRET)}})
        lines = run_sync(module, store, "woow", SECRET)
        return store.writes == [] and any("nothing was changed" in line for line in lines)
    case("a matching password writes nothing and signs nobody out", unchanged)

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
            run_sync(module, store, "woow", "Zq7x3pQ")  # 7 characters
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
            run_sync(module, store, "woow", "x" * 1025)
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
            run_sync(module, store, "woow", SECRET)
        except module.SyncError:
            return True
        return False
    case("an account that disappears during the update stops the add-on", vanished)

    def retired_not_set():
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash(SECRET)}})
        lines = run_sync(module, store, "woow", RETIRED)
        return store.writes == [] and any(line.startswith("WARNING:") and "keeps its current password" in line
                                          for line in lines)
    case("the retired public default never replaces another password", retired_not_set)

    def retired_not_created():
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash(SECRET)}})
        lines = run_sync(module, store, "new-admin", RETIRED)
        return (store.writes == [] and "new-admin" not in store.users
                and any(line.startswith("WARNING:") for line in lines))
    case("the retired public default never creates an account", retired_not_created)

    def retired_already():
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash(RETIRED)}})
        lines = run_sync(module, store, "woow", RETIRED)
        return store.writes == [] and any("nothing was changed" in line for line in lines)
    case("an account that already uses the retired default is left as it is (init-addon-config warns)",
         retired_already)

    def retired_look_alike():
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash(SECRET)}})
        run_sync(module, store, "woow", RETIRED + "x")
        return store.users["woow"]["hash"] == fake_hash(RETIRED + "x")
    case("a look-alike of the retired default is applied like any password", retired_look_alike)

    def no_secret_in_lines():
        lines = []
        for users in ({}, {"woow": {"is_admin": False, "hash": fake_hash("previous-password")}},
                      {"woow": {"is_admin": True, "hash": fake_hash(SECRET)}}):
            lines += run_sync(module, FakeStore(users), "woow", SECRET)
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
            "always rewrites the password": ("change_password = current is None or not password_matches(password, current)",
                                             "change_password = True"),
            "no admin promotion": ("    if not account.is_admin:\n", "    if False:\n"),
            "no sync at all (0.1.27)": ('    account = store.get_user(username)\n',
                                        '    return ["nothing was changed"]\n    account = store.get_user(username)\n'),
            "no password rules": ("    if len(password) < MIN_PASSWORD_LENGTH:", "    if False:"),
            "no retired-default guard": ("    if change_password and is_retired_default(password):\n",
                                         "    if False:\n"),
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


class MainTests(unittest.TestCase):
    def main(self, env, store=None, modules=None):
        fake = FakeOmnigent(store if store is not None else FakeStore())
        err = io.StringIO()
        with patch.dict(os.environ, env, clear=True), patch.dict(sys.modules, modules or fake.modules), \
                contextlib.redirect_stderr(err):
            code = load().main()
        return code, err.getvalue(), fake

    def test_empty_password_changes_nothing_and_needs_no_omnigent(self):
        broken = {"omnigent": None}  # importing omnigent would fail
        code, out, _ = self.main({"OMNIGENT_ADMIN_PASSWORD": "", "DATABASE_URL": "postgresql://x"}, modules=broken)
        self.assertEqual(code, 0)
        self.assertIn("keeps its current password", out)

    def test_missing_database_url_stops(self):
        code, out, _ = self.main({"OMNIGENT_ADMIN_PASSWORD": SECRET})
        self.assertEqual(code, 1)
        self.assertIn("FATAL: DATABASE_URL is not set", out)

    def test_missing_omnigent_stops(self):
        code, out, _ = self.main({"OMNIGENT_ADMIN_PASSWORD": SECRET, "DATABASE_URL": "postgresql://x"},
                                 modules={"omnigent": None})
        self.assertEqual(code, 1)
        self.assertIn("FATAL: the bundled Omnigent does not provide", out)

    def test_sets_password_on_the_configured_database(self):
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash("generated-32-characters")}})
        env = {"OMNIGENT_ADMIN_PASSWORD": SECRET, "DATABASE_URL": "postgresql+psycopg://omnigent@127.0.0.1/omnigent",
               "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME": "Woow"}
        code, out, fake = self.main(env, store)
        self.assertEqual(code, 0)
        self.assertEqual(fake.uri, env["DATABASE_URL"])
        self.assertEqual(store.users["woow"]["hash"], fake_hash(SECRET))
        self.assertIn("set the password of 'woow'", out)
        self.assertNotIn("WARNING", out, "upper case is the same account, not an invalid name")
        self.assertNotIn(SECRET, out)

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
                                  "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME": "woow"}, store)
        self.assertEqual(code, 1)
        self.assertIn("FATAL: admin_password has fewer than 8 characters", out)

    def test_retired_default_is_not_set_and_the_add_on_keeps_running(self):
        store = FakeStore({"woow": {"is_admin": True, "hash": fake_hash(SECRET)}})
        code, out, _ = self.main({"OMNIGENT_ADMIN_PASSWORD": RETIRED, "DATABASE_URL": "sqlite://",
                                  "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME": "woow"}, store)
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


if __name__ == "__main__":
    unittest.main()
