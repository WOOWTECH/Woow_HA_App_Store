"""Static-tier runs of odoo-first-database with stand-ins for its commands.

The real script decides; `psql`, `odoo` and the s6 user switch are fakes that
keep a list of databases in a file and log what they were asked to do. The
same script on a real cluster is tests/in_image/first_database.sh.
"""
import json
import os
import stat
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "rootfs/usr/local/bin/odoo-first-database"
LIB = ROOT / "rootfs/usr/local/lib"

BASHIO = r'''
bashio::config() { python3 - "$OPTIONS" "$1" <<'PY'
import json, sys
value = json.loads(sys.argv[1]).get(sys.argv[2])
print("null" if value is None else str(value).lower() if isinstance(value, bool) else value)
PY
}
bashio::config.has_value() { local v; v="$(bashio::config "$1")"; [ -n "$v" ] && [ "$v" != null ]; }
bashio::log.info() { echo "INFO $*"; }
bashio::log.warning() { echo "WARN $*"; }
bashio::log.error() { echo "ERROR $*"; }
s6-setuidgid() { shift; "$@"; }
timeout() { shift 3; "$@"; }
export -f s6-setuidgid
source "$1" "$2"
'''

PSQL = r'''#!/usr/bin/env python3
import os, re, sys
state, args = os.environ["STATE"], sys.argv[1:]
sql, database = args[args.index("-c") + 1], args[args.index("-d") + 1]
rows = [line.split() for line in open(state + "/databases")]
open(state + "/log", "a").write(f"SQL {database}: {' '.join(sql.split())}\n")
if "FROM ir_config_parameter" in sql:
    print(next((r[1] for r in rows if r[0] == database and len(r) > 1), ""))
elif sql.strip().startswith("SELECT datname"):
    print("\n".join(sorted(r[0] for r in rows if r[0] != "woow_first_setup")))
elif sql.startswith("DROP"):
    rows = [r for r in rows if r[0] != "woow_first_setup"]
elif sql.startswith("CREATE DATABASE"):
    assert not any(r[0] == "woow_first_setup" for r in rows)
    rows.append(["woow_first_setup"])
elif sql.startswith("ALTER DATABASE"):
    name = re.search(r'RENAME TO "(.+)"', sql)[1]
    rows = [[name, "1"] if r[0] == "woow_first_setup" else r for r in rows]
open(state + "/databases", "w").write("".join(" ".join(r) + "\n" for r in rows))
'''

ODOO = r'''#!/bin/bash
echo "ODOO $*" >> "$STATE/log"
if [ "$1" = shell ] && [ ! -e "$WOOW_FIRST_DATABASE_FLAG" ]; then
    echo "PASSWORD $WOOW_ADMIN_PASSWORD" >> "$STATE/log"
    cat > /dev/null
    [ "$FAIL" != password ]; exit
fi
[ -e "$WOOW_FIRST_DATABASE_FLAG" ] || { echo "no flag" >&2; exit 9; }
if [ "$1" = shell ]; then
    echo "ADMIN $WOOW_ADMIN_LOGIN $WOOW_ADMIN_PASSWORD" >> "$STATE/log"
    cat > /dev/null
else
    mkdir -p "$WOOW_FILESTORE_DIR/woow_first_setup"
fi
[ "$FAIL" != "$( [ "$1" = shell ] && echo shell || echo install )" ]
'''


@pytest.fixture
def start(tmp_path):
    """Run one add-on start; returns (exit code, output, databases, conf options, log)."""
    binaries = tmp_path / "bin"
    binaries.mkdir()
    (tmp_path / "filestore").mkdir()
    for name, text in (("psql", PSQL), ("odoo", ODOO)):
        (binaries / name).write_text(text)
        (binaries / name).chmod(stat.S_IRWXU)
    script = tmp_path / "script"
    script.write_text(SCRIPT.read_text().replace("/usr/bin/odoo", str(binaries / "odoo")))
    conf = tmp_path / "odoo.conf"
    (tmp_path / "databases").write_text("")

    def run(options=None, databases=None, fail="", lock=ROOT / "woow-addons.lock.json"):
        if databases is not None:
            (tmp_path / "databases").write_text("".join(f"{row}\n" for row in databases))
        (tmp_path / "log").write_text("")
        conf.write_text("[options]\ndb_user = odoo\n")
        env = {**os.environ, "PATH": f"{binaries}:{os.environ['PATH']}", "STATE": str(tmp_path), "FAIL": fail,
               "OPTIONS": json.dumps({"admin_passwd": "master secret", "admin_login": "admin", **(options or {})}),
               "WOOW_FILESTORE_DIR": str(tmp_path / "filestore"), "WOOW_LIB_DIR": str(LIB),
               "WOOW_ADDONS_LOCK": str(lock),
               "WOOW_FIRST_DATABASE_FLAG": str(tmp_path / "flag"),
               "WOOW_PASSWORD_RECORD": str(tmp_path / "record.json")}
        done = subprocess.run(["bash", "-c", BASHIO, "start", str(script), str(conf)],
                              env=env, text=True, capture_output=True, timeout=30)
        assert not (tmp_path / "flag").exists()
        lines = [line.split(" = ", 1) for line in conf.read_text().splitlines() if " = " in line]
        assert len(lines) == len(dict(lines)), "odoo refuses a repeated option"
        return (done.returncode, done.stdout + done.stderr,
                [line.split()[0] for line in (tmp_path / "databases").read_text().splitlines()],
                {k: v for k, v in dict(lines).items() if k != "db_user"}, (tmp_path / "log").read_text())
    run.path = tmp_path
    return run


CLOSED = {"list_db": "False", "db_name": "odoo", "dbfilter": "^odoo$"}


def install_list(lock) -> subprocess.CompletedProcess:
    return subprocess.run(["python3", str(LIB / "fetch_woow_addons.py"), "--install-list", str(lock)],
                          text=True, capture_output=True, timeout=30)


def test_the_shipped_lock_installs_only_what_odoo_itself_does() -> None:
    lock = json.loads((ROOT / "woow-addons.lock.json").read_text())
    assert lock["install"] == []
    assert sum(len(source["modules"]) for source in lock["sources"]) == 10
    done = install_list(ROOT / "woow-addons.lock.json")
    assert (done.returncode, done.stdout) == (0, "\n"), done.stderr


def test_the_shipped_list_names_every_pinned_module() -> None:
    lock = json.loads((ROOT / "woow-addons.lock.json").read_text())
    done = subprocess.run(["python3", str(LIB / "fetch_woow_addons.py"), "--shipped-list",
                           str(ROOT / "woow-addons.lock.json")], text=True, capture_output=True, timeout=30)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().split(",") == [name for source in lock["sources"] for name in source["modules"]]


def test_an_install_list_reaches_odoo(start, tmp_path) -> None:
    lock = json.loads((ROOT / "woow-addons.lock.json").read_text())
    lock["install"] = ["mail", "woow_line_base"]
    (tmp_path / "lock.json").write_text(json.dumps(lock))
    code, output, _, _, log = start(lock=tmp_path / "lock.json")
    assert code == 0, output
    assert "-i base,mail,woow_line_base --load-language=zh_TW" in log


@pytest.mark.parametrize("install", [["mail", "mail"], ["Mail"], ["a,b"], [""]])
def test_an_unsafe_install_list_is_refused(tmp_path, install) -> None:
    lock = json.loads((ROOT / "woow-addons.lock.json").read_text())
    lock["install"] = install
    (tmp_path / "lock.json").write_text(json.dumps(lock))
    done = install_list(tmp_path / "lock.json")
    assert done.returncode != 0 and not done.stdout


def test_a_new_install_gets_a_finished_database(start) -> None:
    code, output, databases, conf, log = start()
    assert code == 0, output
    assert databases == ["odoo"]
    assert conf == CLOSED
    assert "-i base --load-language=zh_TW" in log
    assert "--without-demo=all" in log
    assert "ADMIN admin master secret" in log
    assert "master secret" not in output
    assert "master secret" not in "".join(x for x in log.splitlines(True) if not x.startswith("ADMIN"))
    assert [p.name for p in (start.path / "filestore").iterdir()] == ["odoo"]


def test_the_next_start_leaves_it_alone(start) -> None:
    start()
    code, output, databases, conf, log = start()
    assert (code, databases, conf) == (0, ["odoo"], CLOSED), output
    assert "ODOO" not in log


@pytest.mark.parametrize("options, databases, expected", [
    ({}, ["shop"], {"list_db": "True"}),
    ({}, ["odoo"], {"list_db": "True"}),
    ({}, ["odoo", "shop"], {"list_db": "True"}),
    ({"default_db": "", "list_db": True}, ["shop"], {"list_db": "True"}),
    ({"list_db": False}, ["shop"], {"list_db": "False"}),
    ({"default_db": "shop"}, ["shop"], {"list_db": "True", "db_name": "shop"}),
    ({"default_db": "shop", "list_db": False}, ["odoo", "shop"], {"list_db": "False", "db_name": "shop"}),
])
def test_an_install_with_a_database_is_as_before(start, options, databases, expected) -> None:
    code, output, after, conf, log = start(options, databases)
    assert (code, after, conf) == (0, databases, expected), output
    assert "ODOO" not in log and "CREATE" not in log and "DROP" not in log


def test_opening_the_manager_shows_every_database(start) -> None:
    start()
    assert start({"list_db": True}, ["odoo 1", "restored"])[3] == {"list_db": "True"}


def test_a_changed_setting_changes_the_login_password_once(start) -> None:
    start()
    record = start.path / "record.json"
    assert stat.S_IMODE(record.stat().st_mode) == 0o600
    code, output, databases, conf, log = start({"admin_passwd": "new secret"})
    assert (code, databases, conf) == (0, ["odoo"], CLOSED), output
    assert log.count("PASSWORD new secret") == 1 and "-d odoo --no-http" in log
    assert "new secret" not in output + record.read_text()
    assert "PASSWORD" not in start({"admin_passwd": "new secret"})[4]
    assert "PASSWORD master secret" in start()[4]


def test_a_failed_password_change_does_not_stop_odoo_and_is_tried_again(start) -> None:
    start()
    code, output, _, conf, _ = start({"admin_passwd": "new secret"}, fail="password")
    assert (code, conf) == (0, CLOSED) and "WARN" in output
    assert "PASSWORD new secret" in start({"admin_passwd": "new secret"})[4]


@pytest.mark.parametrize("record", [None, "", "[]", '{"odoo": {}}', '{"odoo": 1}'])
def test_without_a_usable_record_nothing_is_reset(start, record) -> None:
    if record is not None:
        (start.path / "record.json").write_text(record)
    assert "PASSWORD" not in start({}, ["odoo 1"])[4]
    assert "PASSWORD new secret" in start({"admin_passwd": "new secret"})[4]


@pytest.mark.parametrize("options", [{}, {"default_db": "shop"}])
def test_the_password_of_another_database_is_never_changed(start, options) -> None:
    for password in ("one", "two"):
        assert "PASSWORD" not in start({**options, "admin_passwd": password}, ["shop"])[4]
    assert not (start.path / "record.json").exists()


def test_a_chosen_name_and_login_are_used(start) -> None:
    code, output, databases, conf, log = start({"default_db": "my.shop", "admin_login": "me@example.com"}, ["other"])
    assert code == 0, output
    assert sorted(databases) == ["my.shop", "other"]
    assert conf == {"list_db": "False", "db_name": "my.shop", "dbfilter": "^my\\.shop$"}
    assert "ADMIN me@example.com" in log


@pytest.mark.parametrize("step", ["install", "shell"])
def test_an_interrupted_creation_starts_over(start, step) -> None:
    code, _, databases, conf, _ = start(fail=step)
    assert code != 0 and databases == ["woow_first_setup"] and conf == {}
    code, output, databases, conf, _ = start()
    assert (code, databases, conf) == (0, ["odoo"], CLOSED), output


def test_files_without_a_database_are_kept(start) -> None:
    (start.path / "filestore/odoo").mkdir()
    (start.path / "filestore/odoo/photo").write_text("keep")
    assert start()[0] == 0
    kept = list((start.path / "filestore").glob("odoo.before-first-database-*/photo"))
    assert [p.read_text() for p in kept] == ["keep"]


def test_an_unsafe_name_creates_nothing(start) -> None:
    code, output, databases, _, log = start({"default_db": 'x"; DROP DATABASE odoo'})
    assert code != 0 and databases == [] and "ODOO" not in log, output


def test_options_that_would_reach_old_installs_have_no_default() -> None:
    config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    assert {"default_db", "list_db"} <= set(config["schema"])
    assert not {"default_db", "list_db"} & set(config["options"])


def test_other_steps_never_see_the_unfinished_database() -> None:
    for path in ("rootfs/usr/local/bin/odoo-maintenance-bootstrap", "rootfs/usr/local/lib/rewrite_scan.py"):
        assert "NOT IN ('postgres', 'woow_first_setup')" in (ROOT / path).read_text(encoding="utf-8")
