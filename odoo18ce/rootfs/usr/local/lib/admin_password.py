"""Set the first administrator's password; piped into `odoo shell`.

The password comes from WOOW_ADMIN_PASSWORD. Odoo signs the user out
everywhere when it changes; other users, the login and 2FA stay as they are.
"""
import os

env = globals()["env"]
admin = env.ref("base.user_admin", raise_if_not_found=False)
if not admin:
    raise SystemExit("administrator password: the first administrator no longer exists")
admin.write({"password": os.environ["WOOW_ADMIN_PASSWORD"]})
env.cr.commit()
