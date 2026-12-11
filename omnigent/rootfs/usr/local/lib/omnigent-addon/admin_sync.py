"""init-admin-sync: keep the Omnigent admin account and the add-on Configuration tab in line.

Omnigent reads OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD only while no account has a
password yet. Up to 0.1.27 the add-on relied on that alone, so admin_username and
admin_password changed on the Configuration tab never reached an existing install.

This runs at every start, once init-admin-claim has seen the server answer /health
with needs_setup=false. By then the server has migrated the database and run its
first-boot bootstrap. It uses Omnigent's own account store and password hashing, and
whichever side changed the password last wins:

- the account named by admin_username does not exist -> create it as an admin with
                                                         admin_password
- its password is admin_password                      -> change nothing (a restart
                                                         signs nobody out)
- admin_password changed since the add-on last        -> set it and revoke the account's
  applied it                                             earlier sign-ins, as Omnigent's
                                                         Change password and admin Reset do
- admin_password is the value applied before, but     -> the password was changed in
  the account has another password                       Omnigent after that: keep it, and
                                                         clear admin_password on the
                                                         Configuration tab, which cannot
                                                         show a password set in Omnigent

The account is also made an admin if it is not one. An empty admin_password keeps the
account's password; a password typed there later is applied, even one used before. An
admin_password that refers to a secret in Home Assistant (!secret) is not cleared: the
account keeps a password set in Omnigent until the value of that secret changes.

The value last applied is recorded in /data/admin-sync.json as an Omnigent password
hash, never the password. Without that record (the first start after updating from
0.1.28 or earlier) nothing tells which side changed last: a different password is then
kept and admin_password cleared, so nothing signed in with the account stops working;
typing the password on the Configuration tab again applies it.

Other accounts are left alone, including the earlier admin when admin_username
changes. The default that releases up to 0.1.15 documented publicly is never set. The
password comes from the environment and is never logged or put on a command line.
When the options cannot be applied, this exits 1, which stops the add-on. When
admin_password cannot be cleared or the record cannot be written, it only logs a
warning: the account keeps its password and the next start tries again.

``--check`` only verifies, at image build time, that the bundled Omnigent still
provides the functions used here.
"""
from __future__ import annotations

import hashlib
import hmac
import http.client
import inspect
import json
import os
import socket
import sys
import urllib.request
from collections.abc import Callable
from pathlib import Path

# Omnigent's limits for a new password (_MIN_PASSWORD_LENGTH and the 1024-character
# field limit in omnigent/server/routes/accounts_auth.py). The first-boot bootstrap does
# not check them, so a password that already works is kept as it is; they apply only
# when the password has to change.
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 1024

# sha256 of the default that releases up to 0.1.15 documented publicly, as in
# init-addon-config (which warns about it at every start). The value is not in the tree.
RETIRED_DEFAULT_SHA256 = "e0919cec1e5a7cec9e68fff36ae0fec69070339e8849c0e672d82b4e048f42a9"

# The Configuration tab value the add-on last applied. In /data, so a backup restores it
# together with the database it describes.
STATE_FILE = "/data/admin-sync.json"
# The record after admin_password was empty or cleared: any value typed later is new.
CLEARED = {"username": None, "password_hash": None}
SUPERVISOR_URL = "http://supervisor"
TOKEN_FILE = "/run/s6/container_environment/SUPERVISOR_TOKEN"
# The app's own Supervisor socket. The Supervisor identifies the app by it (no token) and
# reports a call over TCP with a token as deprecated (repair deprecated_tcp_api_request).
SOCKET_FILE = "/run/s6/container_environment/SUPERVISOR_SOCKET"


class _UnixHTTPConnection(http.client.HTTPConnection):
    """HTTP over the Supervisor's Unix socket."""

    def __init__(self, path: str, **kwargs):
        super().__init__("localhost", **kwargs)
        self._socket_path = path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        if self.timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:  # noqa: SLF001 - http.client's sentinel
            sock.settimeout(self.timeout)
        try:
            sock.connect(self._socket_path)
        except OSError:
            sock.close()
            raise
        self.sock = sock


class _UnixHTTPHandler(urllib.request.HTTPHandler):
    """Sends every http:// request of an opener over one Unix socket."""

    def __init__(self, path: str):
        super().__init__()
        self._socket_path = path

    def http_open(self, req):
        return self.do_open(lambda _host, **kwargs: _UnixHTTPConnection(self._socket_path, **kwargs), req)


def supervisor_socket() -> str:
    """Return the path of the app's Supervisor socket, or "" when there is none."""
    path = os.environ.get("SUPERVISOR_SOCKET", "")
    if not path:
        try:
            path = Path(SOCKET_FILE).read_text(encoding="utf-8").strip()
        except OSError:
            return ""
    return path if path and Path(path).is_socket() else ""


class SyncError(Exception):
    """A refusal the owner can fix on the Configuration tab. The message is safe to log."""


class Result:
    """What sync() did, and what main() still has to do."""

    def __init__(self, lines: list[str], *, record: dict | None = None, clear_option: bool = False):
        self.lines = lines
        # The new record of the applied value; None leaves the record as it is.
        self.record = record
        # Clear admin_password on the Configuration tab: the account keeps a password set in Omnigent.
        self.clear_option = clear_option


def log(message: str) -> None:
    print("[init-admin-sync] " + message, file=sys.stderr, flush=True)


def is_retired_default(password: str) -> bool:
    return hashlib.sha256(password.encode("utf-8", "surrogateescape")).hexdigest() == RETIRED_DEFAULT_SHA256


def check_new_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise SyncError(
            f"admin_password has fewer than {MIN_PASSWORD_LENGTH} characters, which Omnigent "
            "does not accept as a new password. Nothing was changed. Set a longer password on "
            "the add-on Configuration tab, then start the add-on again.")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise SyncError(
            f"admin_password has more than {MAX_PASSWORD_LENGTH} characters, which Omnigent "
            "does not accept. Nothing was changed. Set a shorter password on the add-on "
            "Configuration tab, then start the add-on again.")


def applied_before(state: dict | None, username: str, password: str,
                   password_matches: Callable[[str, str], bool]) -> bool | None:
    """Whether the options are the ones the add-on last applied; None when there is no record."""
    if state is None:
        return None
    recorded = state.get("password_hash")
    if state.get("username") != username or not recorded:
        return False
    return password_matches(password, recorded)


def sync(store, username: str, password: str, *, state: dict | None,
         hash_password: Callable[[str], str], password_matches: Callable[[str, str], bool]) -> Result:
    """Bring *username* in line with the options, letting the later change win.

    *store* is Omnigent's SqlAlchemyAccountStore (or a test double with the same
    methods). *state* is the record of the value last applied, None when there is none.
    Raises SyncError before writing anything when the options cannot be applied.
    """
    account = store.get_user(username)
    current = None if account is None else store.get_password_hash(username)
    lines = []

    def promote():
        if not account.is_admin:
            store.set_admin(username, True)
            lines.append(f"'{username}' was not an admin: made it an admin, because admin_username names it")

    if current is not None and password_matches(password, current):
        promote()
        return Result(lines or [f"'{username}' already matches the add-on options; nothing was changed"],
                      record={"username": username, "password_hash": current})

    if current is not None:
        before = applied_before(state, username, password, password_matches)
        if before is not False:
            # admin_password is the value applied before (or nothing records what was applied):
            # the account's password was set in Omnigent since. That is the later change.
            promote()
            if before:
                lines.append(
                    f"the password of '{username}' was changed in Omnigent after admin_password was last "
                    "applied. That is the later change, so the account keeps it, and nothing signed in "
                    "with it stops working.")
            else:
                lines.append(
                    f"admin_password is not the password of '{username}', and no record tells which was "
                    "changed last (the first start since the update). The account keeps its password, "
                    "which may have been changed in Omnigent, so nothing signed in with it stops "
                    "working. To use admin_password instead, type it on the Configuration tab again and "
                    "start the add-on again.")
            return Result(lines, clear_option=True)

    # admin_password changed since it was last applied, or the account does not exist or has
    # no password: apply it.
    if is_retired_default(password):
        # Applying it would weaken the account, or create an admin anyone can sign in to.
        if account is None:
            return Result([f"WARNING: admin_password is the default that releases up to 0.1.15 documented "
                           f"publicly, so the add-on does not create the account '{username}' with it. "
                           "Nothing was changed. Type a new password in this option and start the add-on "
                           "again."])
        return Result([f"WARNING: admin_password is the default that releases up to 0.1.15 documented "
                       f"publicly, so the add-on does not set it on '{username}': the account keeps its "
                       "current password and nothing was changed. Type a new password in this option and "
                       "start the add-on again."])
    check_new_password(password)
    password_hash = hash_password(password)
    record = {"username": username, "password_hash": password_hash}
    if account is None:
        store.create_user_with_password(username, password_hash, is_admin=True)
        lines.append(f"created the admin account '{username}' with admin_password from the add-on options")
        others = sorted(a.id for a in store.list_users() if a.is_admin and a.id != username)
        if others:
            lines.append("these admin accounts were not changed: " + ", ".join(others)
                         + " (keep or remove them in Omnigent under Settings, Members)")
        return Result(lines, record=record)

    promote()
    if store.update_password(username, password_hash, revoke_sessions=True) is None:
        raise SyncError(f"the account '{username}' disappeared while its password was being "
                        "set. Start the add-on again.")
    lines.append(
        f"set the password of '{username}' to admin_password from the add-on options. As after "
        "a password change in Omnigent, its earlier browser sign-ins, runner login grants and "
        "the MCP connection URLs linked to it stop working: sign in again, and create new MCP "
        "connection URLs if you used any.")
    return Result(lines, record=record)


def read_state(path: Path) -> dict | None:
    """The record of the value last applied, or None when there is none (or it is unusable)."""
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        log(f"WARNING: could not read {path}; deciding as if it were missing")
        return None
    usable = (isinstance(state, dict) and set(state) == {"username", "password_hash"}
              and (state == CLEARED or (isinstance(state["username"], str) and isinstance(state["password_hash"], str)
                                        and state["password_hash"].startswith("$argon2"))))
    if not usable:
        log(f"WARNING: {path} is not a record this add-on wrote; deciding as if it were missing")
        return None
    return state


def write_state(path: Path, state: dict) -> None:
    temporary = path.with_name(path.name + ".tmp")
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(state, handle)
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except OSError:
        log(f"WARNING: could not write {path}; the next start decides without it")


def clear_password_option(expected: str) -> str:
    """Set admin_password to "" through the Supervisor API, if it still holds *expected*.

    Returns "cleared", "changed" (the option was changed after this start: it is applied at
    the next start), "secret" (the option refers to a secret in Home Assistant, which is left
    as it is) or "failed". Neither the options nor any error text are logged.
    """
    # No proxy: env_vars may set one, and the Supervisor is only reachable directly.
    handlers: list[urllib.request.BaseHandler] = [urllib.request.ProxyHandler({})]
    headers = {"Content-Type": "application/json"}
    if sock := supervisor_socket():
        # The socket identifies the app: no token. TCP is only the fallback for a
        # Supervisor that gives the app no socket.
        base = "http://localhost"
        handlers.append(_UnixHTTPHandler(sock))
    else:
        token = os.environ.get("SUPERVISOR_TOKEN", "")
        if not token:
            try:
                token = Path(TOKEN_FILE).read_text(encoding="utf-8").strip()
            except OSError:
                return "failed"
        base = os.environ.get("OMNIGENT_ADDON_SUPERVISOR_URL", SUPERVISOR_URL)
        headers["Authorization"] = "Bearer " + token
    opener = urllib.request.build_opener(*handlers)

    def call(method: str, path: str, body: object | None = None) -> dict:
        request = urllib.request.Request(
            base + path, method=method, data=None if body is None else json.dumps(body).encode(),
            headers=headers)
        with opener.open(request, timeout=15) as response:
            return json.loads(response.read() or b"{}")

    try:
        options = call("GET", "/addons/self/info")["data"]["options"]
        if not isinstance(options, dict):
            return "failed"
        current = str(options.get("admin_password") or "")
        if current.startswith("!secret "):
            # The Supervisor API returns the reference; the add-on got the value from secrets.yaml,
            # which only the owner changes.
            return "secret"
        if not hmac.compare_digest(current.encode("utf-8", "surrogateescape"),
                                   expected.encode("utf-8", "surrogateescape")):
            return "changed"
        call("POST", "/addons/self/options", {"options": {**options, "admin_password": ""}})
        return "cleared"
    except Exception:  # noqa: BLE001 - any failure leaves the option as it is
        return "failed"


def _omnigent():
    from omnigent.errors import OmnigentError
    from omnigent.server.accounts_bootstrap import resolve_admin_username
    from omnigent.server.accounts_store import SqlAlchemyAccountStore
    from omnigent.server.passwords import InvalidPasswordError, hash_password, verify_password
    return OmnigentError, resolve_admin_username, SqlAlchemyAccountStore, InvalidPasswordError, hash_password, verify_password


def check() -> int:
    """Build-time check: the functions used here exist with the expected parameters."""
    _, _, store, _, _, _ = _omnigent()
    for name, params in (("get_user", ["user_id"]), ("list_users", []),
                         ("get_password_hash", ["user_id"]), ("set_admin", ["user_id", "is_admin"]),
                         ("create_user_with_password", ["user_id", "password_hash", "is_admin"]),
                         ("update_password", ["user_id", "password_hash", "revoke_sessions"])):
        signature = inspect.signature(getattr(store, name))
        missing = [p for p in params if p not in signature.parameters]
        if missing:
            log(f"FATAL: SqlAlchemyAccountStore.{name} has no parameter {', '.join(missing)}")
            return 1
    log("the bundled Omnigent provides the account functions init-admin-sync uses")
    return 0


def main() -> int:
    state_file = Path(os.environ.get("OMNIGENT_ADMIN_SYNC_STATE", STATE_FILE))
    state = read_state(state_file)
    password = os.environ.get("OMNIGENT_ADMIN_PASSWORD", "")
    if not password:
        log("admin_password is empty, so the admin account keeps its current password (for example one "
            "changed in Omnigent). To set a password from here, type it on the add-on Configuration tab "
            "and start the add-on again.")
        if state != CLEARED:
            write_state(state_file, CLEARED)
        return 0
    database = os.environ.get("DATABASE_URL", "")
    if not database:
        log("FATAL: DATABASE_URL is not set (init-addon-config did not run), so admin_username and "
            "admin_password cannot be applied.")
        return 1
    try:
        (OmnigentError, resolve_admin_username, SqlAlchemyAccountStore, InvalidPasswordError,
         hash_password, verify_password) = _omnigent()
    except ImportError as error:
        log(f"FATAL: the bundled Omnigent does not provide {error.name or 'its account store'}, so "
            "admin_username and admin_password cannot be applied.")
        return 1

    # The first-boot bootstrap creates the account under this name: the option lowercased, or
    # "admin" when the option is not a valid Omnigent username. Use the same name here.
    configured = os.environ.get("OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME", "")
    username = resolve_admin_username()
    if username != configured.strip().lower():
        log(f"WARNING: admin_username '{configured}' is not a valid Omnigent username (lowercase "
            "letters, digits, '.', '_' and '-', at most 64 characters, optionally followed by "
            f"@domain), so the add-on uses the account '{username}', as Omnigent does.")

    def password_matches(plaintext: str, password_hash: str) -> bool:
        try:
            verify_password(plaintext, password_hash)
        except InvalidPasswordError:
            return False
        return True

    try:
        store = SqlAlchemyAccountStore(database)
        result = sync(store, username, password, state=state, hash_password=hash_password,
                      password_matches=password_matches)
    except SyncError as error:
        log(f"FATAL: {error}")
        return 1
    except OmnigentError as error:
        log(f"FATAL: Omnigent refused to apply admin_username and admin_password ({error}). Start "
            "the add-on again.")
        return 1
    except Exception as error:  # noqa: BLE001 - report the type only: messages may carry data
        log(f"FATAL: could not apply admin_username and admin_password ({type(error).__name__}). "
            "Start the add-on again; if this repeats, check the log above.")
        return 1
    for line in result.lines:
        log(line)
    if result.clear_option:
        outcome = clear_password_option(password)
        if outcome == "cleared":
            log("cleared admin_password on the Configuration tab, which cannot show a password set in "
                "Omnigent. While it is empty the account keeps its password; to set one from here, type "
                "it there and start the add-on again.")
            write_state(state_file, CLEARED)
        elif outcome == "changed":
            log("admin_password was changed on the Configuration tab after this start, so it was left "
                "as it is: it is applied at the next start.")
            # That value is the latest change: the next start must treat it as new.
            write_state(state_file, CLEARED)
        elif outcome == "secret":
            log("admin_password refers to a secret in Home Assistant (!secret), which the add-on does not "
                "empty. The account keeps its password until the value of that secret changes; a new value "
                "is applied at the next start.")
            if not applied_before(state, username, password, password_matches):
                # Record the secret's value as applied, so later starts keep the account's password too.
                try:
                    seen = {"username": username, "password_hash": hash_password(password)}
                except Exception as error:  # noqa: BLE001 - report the type only
                    log(f"WARNING: could not record admin_password ({type(error).__name__}); the next start "
                        "tries again.")
                else:
                    write_state(state_file, seen)
        else:
            log("WARNING: could not clear admin_password on the Configuration tab through the Supervisor "
                "API; the account keeps its password, and the next start tries again.")
    elif result.record is not None and result.record != state:
        write_state(state_file, result.record)
    return 0


if __name__ == "__main__":
    sys.exit(check() if sys.argv[1:] == ["--check"] else main())
