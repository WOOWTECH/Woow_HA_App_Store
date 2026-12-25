"""Finish the first database; piped into `odoo shell -d <database> --no-http`.

Sets the administrator's login and password and the same Taiwan defaults a new
Woow PaaS Odoo gets, then writes the marker that says this package created the
database. One transaction: a database without the marker was never finished.

Input comes from the environment: WOOW_ADMIN_LOGIN, WOOW_INSTALL_LIST, the
password in WOOW_ADMIN_PASSWORD or in the file WOOW_ADMIN_PASSWORD_FILE, and
optionally WOOW_LANG (zh_TW) and WOOW_SHIPPED_LIST (modules offered in Apps).
"""
import os
from pathlib import Path

from odoo.tools import single_email_re

login = os.environ["WOOW_ADMIN_LOGIN"].strip()
password_file = os.environ.get("WOOW_ADMIN_PASSWORD_FILE")
password = (Path(password_file).read_text(encoding="utf-8").strip() if password_file
            else os.environ["WOOW_ADMIN_PASSWORD"])
lang = os.environ.get("WOOW_LANG") or "zh_TW"
if not login or not password:
    raise SystemExit("first database: administrator login and password must not be empty")

env = globals()["env"]
wanted = ["base", "web", *filter(None, os.environ.get("WOOW_INSTALL_LIST", "").split(","))]
installed = env["ir.module.module"].search([("name", "in", wanted), ("state", "=", "installed")])
missing = sorted(set(wanted) - set(installed.mapped("name")))
pending = env["ir.module.module"].search([("state", "in", ["to install", "to upgrade", "to remove"])])
if missing or pending:
    raise SystemExit(f"first database: not installed {missing}, unfinished {pending.mapped('name')}")

values = {"login": login, "password": password, "tz": "Asia/Taipei"}
if single_email_re.match(login):
    values["email"] = login
if env["res.lang"].search_count([("code", "=", lang), ("active", "=", True)]):
    values["lang"] = lang
else:
    raise SystemExit(f"first database: {lang} is not active")
env.ref("base.user_admin").write(values)

# Odoo reads the translations of a module when it is installed, so Apps would
# list the shipped modules in English until then. Their own .po files carry the
# name and summary: load those terms now. Records that do not exist yet are skipped.
shipped = [name for name in os.environ.get("WOOW_SHIPPED_LIST", "").split(",") if name]
offered = env["ir.module.module"].search([("name", "in", shipped), ("state", "=", "uninstalled")])
if offered:
    env["ir.module.module"]._load_module_terms(offered.mapped("name"), [lang])

twd = env.ref("base.TWD")
twd.active = True
env.ref("base.main_company").write({"country_id": env.ref("base.tw").id, "currency_id": twd.id})
env["ir.config_parameter"].set_param("woow.first_database", "1")
env.cr.commit()
print("first database: administrator, language, country and currency are set")
