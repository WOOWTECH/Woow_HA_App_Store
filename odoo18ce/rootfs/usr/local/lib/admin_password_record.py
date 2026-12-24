"""Remember, as a salted hash, which admin_passwd each database last got.

    admin_password_record.py state|save <record file> <database>

The password comes from WOOW_ADMIN_PASSWORD. `state` prints `same`, `changed`
or `unknown`. Only a changed setting may reset the login, so a password the
administrator chose inside Odoo stays.
"""
import hashlib
import hmac
import json
import os
import sys
from pathlib import Path


def digest(password: str, salt: str) -> str:
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()


def read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {name: (row["salt"], row["hash"]) for name, row in data.items()}
    except (FileNotFoundError, ValueError, AttributeError, KeyError, TypeError):
        return {}


def main() -> None:
    action, path, database = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
    password = os.environ["WOOW_ADMIN_PASSWORD"]
    rows = read(path)
    if action == "state":
        if database not in rows:
            print("unknown")
        else:
            salt, known = rows[database]
            print("same" if hmac.compare_digest(digest(password, salt), known) else "changed")
    elif action == "save":
        salt = os.urandom(16).hex()
        rows[database] = (salt, digest(password, salt))
        temporary = path.with_name(path.name + ".new")
        temporary.unlink(missing_ok=True)
        with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as handle:
            json.dump({name: {"salt": s, "hash": h} for name, (s, h) in rows.items()}, handle)
        temporary.replace(path)
    else:
        raise SystemExit(f"unknown action: {action}")


if __name__ == "__main__":
    main()
