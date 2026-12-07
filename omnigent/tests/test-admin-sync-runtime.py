#!/usr/bin/env python3
"""Run init-admin-sync against an actual Omnigent server and SQLite database.

Supply a Python environment with the bundled omnigent installed. The server and
admin_sync.py run as separate processes on the same database, as in the add-on,
where init-admin-sync runs while the server is up. This does not test the HA
Supervisor, PostgreSQL, Alpine or aarch64; the HAOS acceptance job does.

Each step stands for "change the Configuration tab, restart the add-on": the
server restarts with the new values in OMNIGENT_ACCOUNTS_INIT_ADMIN_* (which it
ignores once an admin exists), then admin_sync.py runs with them.
"""
import argparse
import contextlib
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
import urllib.request

ADDON = Path(__file__).resolve().parents[1]
SYNC = ADDON / "rootfs/usr/local/lib/omnigent-addon/admin_sync.py"
sys.path.insert(0, str(ADDON / "upgrade-check"))
import omnigent_upgrade as hooks

PROFILES = hooks.PROFILE_API
# The default releases up to 0.1.15 documented publicly, assembled (as in
# test-admin-password.sh) so that this file is not a plain-text copy of it.
RETIRED = "woowtech" + "2026"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--python", type=Path, required=True, help="Python with the bundled omnigent installed")
    ap.add_argument("--state", type=Path, required=True, help="new private directory for test evidence")
    args = ap.parse_args()
    python = str(args.python.absolute())
    root = args.state.resolve()
    root.mkdir(parents=True, mode=0o700, exist_ok=False)
    for folder in ("data", "runtime"):
        (root / folder).mkdir(mode=0o700)
    public_base = "https://mcp.example.test"
    (root / "data/options.json").write_text(json.dumps({"mcp_public_base_url": public_base}))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    database = "sqlite:///" + str(root / "runtime/test.db")
    clean = {k: v for k, v in os.environ.items()
             if not k.startswith(("OMNIGENT_", "OPENAI_", "ANTHROPIC_", "PYTHON", "DATABASE_URL"))}
    server_env = {**clean, "UPGRADE_RUNTIME_DIR": str(root / "runtime"), "UPGRADE_RUNTIME_PORT": str(port),
                  "PYTHONDONTWRITEBYTECODE": "1", "OMNIGENT_AUTH_PROVIDER": "accounts",
                  "OMNIGENT_AUTH_ENABLED": "1", "OMNIGENT_ACCOUNTS_COOKIE_SECRET": secrets.token_hex(32),
                  "OMNIGENT_ACCOUNTS_BASE_URL": base, "OMNIGENT_MCP_PUBLIC_BASE_URL": public_base,
                  "OMNIGENT_ADMIN_CREDENTIALS_PATH": str(root / "runtime/admin-credentials"),
                  "ARTIFACT_DIR": str(root / "runtime/artifacts"), "OMNIGENT_PUBLIC_SHARING": "0",
                  "OMNIGENT_ACCOUNTS_AUTO_OPEN": "0"}
    os.environ.update({"ADDON_URL": base, "DATA_DIR_DATA": str(root / "data")})
    passed = []

    def ok(label, condition):
        if not condition:
            raise AssertionError("FAIL " + label)
        passed.append(label)
        print("PASS " + label, flush=True)

    @contextlib.contextmanager
    def server(phase, username, password):
        env = {**server_env, "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME": username,
               "OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD": password}
        with (root / f"server-{phase}.log").open("w") as log:
            proc = subprocess.Popen([python, str(ADDON / "tests/runtime_server.py")],
                                    cwd=root / "runtime", env=env, stdout=log, stderr=log)
            try:
                for _ in range(600):
                    if proc.poll() is not None:
                        raise RuntimeError(f"server {phase} exited {proc.returncode}; inspect private log")
                    try:
                        with urllib.request.urlopen(base + "/health", timeout=1) as response:
                            if response.status == 200:
                                break
                    except OSError:
                        pass
                    time.sleep(0.2)
                else:
                    raise RuntimeError(f"server {phase} did not become ready")
                hooks.Client(base).wait_ready()
                yield
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)

    def sync(username, password, *, rc=0, database_url=database):
        env = {**clean, "HOME": str(root / "runtime"), "OMNIGENT_ADMIN_USERNAME": username,
               "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME": username, "OMNIGENT_ADMIN_PASSWORD": password}
        if database_url:
            env["DATABASE_URL"] = database_url
        result = subprocess.run([python, "-I", str(SYNC)], env=env, capture_output=True, text=True, timeout=180)
        output = result.stdout + result.stderr
        with (root / "sync.log").open("a") as log:
            log.write(output)
        if result.returncode != rc:
            raise AssertionError(f"admin_sync exited {result.returncode}, want {rc}; inspect private sync.log")
        ok(f"admin_sync output never contains the password ({username})", not password or password not in output)
        return output

    def login_status(username, password):
        status, _ = hooks.Client(base).request("POST", "/auth/login", {"username": username, "password": password})
        return status

    def signed_in(username, password):
        client = hooks.Client(base)
        client.login(username, password)
        return client

    def me(client):
        status, body = client.request("GET", "/auth/me")
        return status, body if isinstance(body, dict) else {}

    def rpc_status(profile):
        status, _ = hooks.rpc(profile, "tools/list")
        return status

    pw_a, pw_b, pw_c, pw_d, pw_e = (secrets.token_urlsafe(18) for _ in range(5))
    member_pw = secrets.token_urlsafe(18)

    with server("fresh", "sync-admin", pw_a):
        out = sync("sync-admin", pw_a)
        ok("first start: the bootstrap account already matches, nothing changes", "nothing was changed" in out)
        admin_a = signed_in("sync-admin", pw_a)
        invite = admin_a.ok("POST", "/auth/invite", {"is_admin": False})
        # A separate client: registering signs the new member in on the client that calls it.
        hooks.Client(base).ok("POST", "/auth/register", {"invite": invite["token"], "username": "sync-member",
                                                         "password": member_pw})
        profile_admin = admin_a.ok("POST", PROFILES, {"name": "admin link", "username": "sync-admin",
                                                      "password": pw_a})
        profile_member = admin_a.ok("POST", PROFILES, {"name": "member link", "username": "sync-member",
                                                       "password": member_pw})
        ok("MCP links of the admin and of the member work", rpc_status(profile_admin) == 200
           and rpc_status(profile_member) == 200)
        ok("a sync that changes nothing keeps the browser session", me(admin_a)[0] == 200)

    with server("password-changed", "sync-admin", pw_b):
        out = sync("sync-admin", pw_b)
        ok("changed admin_password: the password is set", "set the password of 'sync-admin'" in out)
        ok("the old password is refused", login_status("sync-admin", pw_a) == 401)
        admin_b = signed_in("sync-admin", pw_b)
        ok("the new password signs in as an admin", me(admin_b)[1].get("is_admin") is True)
        ok("the browser session from before the change is signed out", me(admin_a)[0] == 401)
        ok("the admin's MCP link from before the change stops working", rpc_status(profile_admin) == 401)
        ok("the member's MCP link keeps working", rpc_status(profile_member) == 200)
        ok("the member still signs in", login_status("sync-member", member_pw) == 200)

    with server("restart", "sync-admin", pw_b):
        out = sync("sync-admin", pw_b)
        ok("a plain restart changes nothing", "nothing was changed" in out)
        ok("a plain restart keeps the browser session", me(admin_b)[0] == 200)
        ok("upper case and spaces in admin_username name the same account",
           "nothing was changed" in sync("  Sync-Admin ", pw_b) and "WARNING" not in sync("Sync-Admin", pw_b))

    with server("username-changed", "sync-admin2", pw_c):
        out = sync("sync-admin2", pw_c)
        ok("changed admin_username: a new admin account is created", "created the admin account 'sync-admin2'" in out)
        ok("the log names the earlier admin, which is left alone", "sync-admin" in out.split("not changed:")[-1])
        ok("the new account is an admin", me(signed_in("sync-admin2", pw_c))[1].get("is_admin") is True)
        ok("the earlier admin keeps its password", login_status("sync-admin", pw_b) == 200)

        out = sync("sync-member", pw_d)
        ok("an existing member named in admin_username becomes an admin",
           "made it an admin" in out and "set the password of 'sync-member'" in out)
        ok("the member signs in with admin_password, as an admin",
           me(signed_in("sync-member", pw_d))[1].get("is_admin") is True)
        ok("the member's old password is refused", login_status("sync-member", member_pw) == 401)

        out = sync("sync-admin", "Zq7x3", rc=1)
        ok("a new password under 8 characters stops the add-on with a reason",
           "FATAL: admin_password has fewer than 8 characters" in out)
        ok("the refused password changed nothing", login_status("sync-admin", pw_b) == 200
           and login_status("sync-admin", "Zq7x3") == 401)

        out = sync("sync-admin", RETIRED) + sync("sync-retired", RETIRED)
        ok("the retired public default is never set: the add-on keeps running with a warning, the "
           "account keeps its password and no account is created with it",
           out.count("WARNING: admin_password is the default") == 2
           and login_status("sync-admin", pw_b) == 200 and login_status("sync-admin", RETIRED) == 401
           and login_status("sync-retired", RETIRED) == 401)

        out = sync("Not a name!", pw_e)
        ok("an invalid admin_username falls back to 'admin', like the server bootstrap, with a warning",
           "is not a valid Omnigent username" in out and "created the admin account 'admin'" in out)
        ok("'admin' signs in with admin_password", login_status("admin", pw_e) == 200)

        out = sync("sync-admin", "")
        ok("an empty admin_password changes nothing", "keeps its current password" in out
           and login_status("sync-admin", pw_b) == 200)
        out = sync("sync-admin", pw_b, rc=1, database_url="")
        ok("a missing DATABASE_URL stops the add-on", "FATAL: DATABASE_URL is not set" in out)

    print(f"PASS all {len(passed)} admin sync checks against an actual server (SQLite)")


if __name__ == "__main__":
    main()
