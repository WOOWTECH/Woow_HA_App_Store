"""init-admin-sync: make the Omnigent admin account match the add-on Configuration tab.

Omnigent reads OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD only while no account has a
password yet. Up to 0.1.27 the add-on relied on that alone, so admin_username and
admin_password changed on the Configuration tab never reached an existing install:
the Configuration tab could show one password while the account used another.

This runs at every start, once init-admin-claim has seen the server answer /health
with needs_setup=false. By then the server has migrated the database and run its
first-boot bootstrap. It uses Omnigent's own account store and password hashing:

- the configured account does not exist -> create it as an admin with admin_password
- it exists but is not an admin         -> make it an admin
- its password is not admin_password    -> set it and revoke its earlier sign-ins, as
                                           Omnigent's Change password and admin Reset do
- otherwise                             -> change nothing (a restart signs nobody out)

Other accounts are left alone, including the earlier admin when admin_username
changes. An empty admin_password (an existing install that never saved the option)
keeps the account's password; init-omnigent-config has already checked that the
account exists. The default that releases up to 0.1.15 documented publicly is never
set: when admin_password is still that value and the account uses another password
(for example one changed in Omnigent), or does not exist, nothing is changed and a
warning is logged. The password comes from the environment and is never logged or
put on a command line. Every failure exits 1, which stops the add-on, so it never
keeps running with credentials other than the ones on the Configuration tab.

``--check`` only verifies, at image build time, that the bundled Omnigent still
provides the functions used here.
"""
from __future__ import annotations

import hashlib
import inspect
import os
import sys
from collections.abc import Callable

# Omnigent's limits for a new password (_MIN_PASSWORD_LENGTH and the 1024-character
# field limit in omnigent/server/routes/accounts_auth.py). The first-boot bootstrap does
# not check them, so a password that already works is kept as it is; they apply only
# when the password has to change.
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 1024

# sha256 of the default that releases up to 0.1.15 documented publicly, as in
# init-addon-config (which warns about it at every start). The value is not in the tree.
RETIRED_DEFAULT_SHA256 = "e0919cec1e5a7cec9e68fff36ae0fec69070339e8849c0e672d82b4e048f42a9"


def is_retired_default(password: str) -> bool:
    return hashlib.sha256(password.encode("utf-8", "surrogateescape")).hexdigest() == RETIRED_DEFAULT_SHA256


class SyncError(Exception):
    """A refusal the owner can fix on the Configuration tab. The message is safe to log."""


def log(message: str) -> None:
    print("[init-admin-sync] " + message, file=sys.stderr, flush=True)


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


def sync(store, username: str, password: str, *, hash_password: Callable[[str], str],
         password_matches: Callable[[str, str], bool]) -> list[str]:
    """Bring *username* in line with the options; return log lines saying what changed.

    *store* is Omnigent's SqlAlchemyAccountStore (or a test double with the same
    methods). Raises SyncError before writing anything when the options cannot be applied.
    """
    account = store.get_user(username)
    current = None if account is None else store.get_password_hash(username)
    change_password = current is None or not password_matches(password, current)
    if change_password and is_retired_default(password):
        # Applying it would weaken the account, or create an admin anyone can sign in to.
        if account is None:
            return [f"WARNING: admin_password is the default that releases up to 0.1.15 documented "
                    f"publicly, so the add-on does not create the account '{username}' with it. "
                    "Nothing was changed. Type a new password in this option and start the add-on again."]
        return [f"WARNING: admin_password is the default that releases up to 0.1.15 documented "
                f"publicly, so the add-on does not set it on '{username}': the account keeps its "
                "current password and nothing was changed. Type a new password in this option and "
                "start the add-on again."]
    if change_password:
        check_new_password(password)
    if account is None:
        store.create_user_with_password(username, hash_password(password), is_admin=True)
        lines = [f"created the admin account '{username}' with admin_password from the add-on options"]
        others = sorted(a.id for a in store.list_users() if a.is_admin and a.id != username)
        if others:
            lines.append("these admin accounts were not changed: " + ", ".join(others)
                         + " (keep or remove them in Omnigent under Settings, Members)")
        return lines

    lines = []
    if not account.is_admin:
        store.set_admin(username, True)
        lines.append(f"'{username}' was not an admin: made it an admin, because admin_username names it")
    if change_password:
        if store.update_password(username, hash_password(password), revoke_sessions=True) is None:
            raise SyncError(f"the account '{username}' disappeared while its password was being "
                            "set. Start the add-on again.")
        lines.append(
            f"set the password of '{username}' to admin_password from the add-on options. As after "
            "a password change in Omnigent, its earlier browser sign-ins, runner login grants and "
            "the MCP connection URLs linked to it stop working: sign in again, and create new MCP "
            "connection URLs if you used any.")
    if not lines:
        lines.append(f"'{username}' already matches the add-on options; nothing was changed")
    return lines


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
    password = os.environ.get("OMNIGENT_ADMIN_PASSWORD", "")
    if not password:
        log("admin_password is empty, so the admin account keeps its current password. To change "
            "it, type a new password on the add-on Configuration tab and start the add-on again.")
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
        lines = sync(store, username, password, hash_password=hash_password,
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
    for line in lines:
        log(line)
    return 0


if __name__ == "__main__":
    sys.exit(check() if sys.argv[1:] == ["--check"] else main())
