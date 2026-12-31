# Woow Omnigent

Omnigent 0.23.0 with the WOOW native MCP build `mcp.1`, packaged as a HAOS add-on. Bundles a
private Postgres 16 so the add-on is self-contained — no MariaDB add-on
dependency, no external database wiring.

## Installation

1. Supervisor → **Add-on Store** → three-dot menu → **Repositories**
2. Add `https://github.com/WOOWTECH/Woow_ha_omnigent_addon`
3. Install **Woow Omnigent**
4. Optional: on the **Configuration** tab, set `admin_password`, and adjust
   the other options if you don't want their defaults. If you leave
   `admin_password` empty, the first start generates one (see below).
5. **Start**

The first boot takes ~30–60 s while Postgres inits + omnigent creates the
admin. The Ingress panel appears in the HA sidebar once ready.

If `admin_password` was empty, the first start generates a random
32-character password, saves it into the add-on options, and creates the
admin with it. Every install gets its own. To read it, open the
**Configuration** tab (reload the page if it was already open) and use the
eye icon of `admin_password`. The password is never written to the log. If
the add-on cannot save it, it stops before creating anything and says so in
the log; start it again, or set a password yourself first.

## Configuration

| Option           | Default              | Purpose                                                                                        |
|------------------|----------------------|------------------------------------------------------------------------------------------------|
| `admin_username` | `woow`               | The admin account. Created before the server accepts requests on first boot; since 0.1.28 also created (and made an admin) at a later start if it does not exist |
| `admin_password` | *(empty)*            | Password of that account, used for the web UI. Since 0.1.28 a changed value becomes the account's password at the next start; since 0.1.29 a password changed inside Omnigent later is kept and this option is emptied. Empty on a new install: a random one is generated on the first start and saved here. Empty on an existing install: nothing is generated, the account keeps its current password |
| `base_url`       | *(empty)*            | Public URL runners dial in on. Empty = `http://<host name>.local:8000` (since 0.1.34 the host name the Supervisor reports, read at every start; `homeassistant` unless the host was renamed) |
| `mcp_public_base_url` | *(empty)* | Complete external MCP base URL, including any deployment prefix. Passed as `OMNIGENT_MCP_PUBLIC_BASE_URL` |
| `features`       | `usage_page,harness_install` | Comma-separated feature flags forwarded as `OMNIGENT_FEATURES=…`                       |
| `env_vars`       | `[]`                 | Arbitrary passthrough — each item `{key, value}` becomes an env var (key must match `^[A-Z]…`) |

### Changing the admin username or password

You can change the admin password in either place, and since 0.1.29 the later
change wins: on the Configuration tab (press **Save**, then **Restart** the
add-on), or inside Omnigent (Account menu → Change password). At every start,
after the server is up, the add-on compares the options with the account:

- **Password changed**: the account gets the new password. As after a password
  change inside Omnigent, everything signed in with the old one stops working:
  browser sessions, runner login grants (`omnigent host` / `omnigent login`
  sign in again) and the MCP connection URLs linked to that account (create new
  ones under **Settings → Admin → MCP Server**).
- **Username changed**: an admin account with the new name is created with
  `admin_password`. The earlier admin account and its sessions stay as they
  are; sign in with the new name and keep or remove it under **Settings →
  Members**. The new account starts empty: sessions belong to the account that
  created them.
- **An existing member named in `admin_username`** becomes an admin and gets
  `admin_password`.
- **Nothing changed**: nothing is written, and nobody is signed out.
- **Password changed inside Omnigent** after the add-on last applied
  `admin_password`: the account keeps it, and nothing signed in with it stops
  working. The add-on empties `admin_password` on the Configuration tab, which
  cannot show a password set inside Omnigent (Omnigent stores only a hash of
  it). While the option is empty the account keeps its password. To set the
  password from the Configuration tab again, type one there (even the earlier
  one), **Save** and **Restart**. An `admin_password` that refers to a secret
  (`!secret name`) is left as it is: the account keeps its password until the
  value of that secret in `secrets.yaml` changes, and the new value is applied
  at the next start.

A new password needs 8 to 1024 characters, as in Omnigent. If the options
cannot be applied (for example a shorter password), the add-on stops and the
log says why; nothing is changed until you fix the option and start it again.
The log shows what was done in lines that start with `[init-admin-sync]`. The
server's own notice `admin already exists — ignoring the supplied password`
appears just before them at every start; it is expected, because the add-on
applies the password itself.

The add-on decides when it starts. **Save** on the Configuration tab and
**Restart** right away: a password changed inside Omnigent between the two is
replaced by the saved value. To know what it applied last, the add-on keeps a
record in `/data/admin-sync.json` (an Omnigent password hash, never the
password; it is part of backups). The first start after updating from 0.1.28
or earlier has no such record: if `admin_password` is not the account's
password, the add-on cannot tell which was changed last, so the account keeps
its password, nothing is signed out, and `admin_password` is emptied. To use
the Configuration tab value instead, type it there again and restart.

The default that releases up to 0.1.15 documented publicly (see *Security*) is
never set: when it would have to be applied, an account with another password
keeps it and no account is created with it; the log shows a warning and the
add-on keeps running.

`admin_username` is lowercased, as at sign-in. A value Omnigent does not
accept as a username (allowed: lowercase letters, digits, `.`, `_` and `-`,
at most 64 characters, optionally followed by `@domain`) names the account
`admin`, as on first boot, with a warning in the log.

## Security

Port 8000 is open on your LAN, and a Cloudflared route makes the login page
reachable from the internet. The admin password is the only thing protecting
the server, so choose a long, unique one.

Releases up to 0.1.15 pre-filled `admin_password` with a default that was
readable in this repository. If you installed one of them and never changed the
password, change it now: type a new password in `admin_password`, save, and
restart the add-on (0.1.28 or later; see *Changing the admin username or
password*). Up to 0.1.27 the option was read only on first boot, so editing it
did not change an existing account; there you had to change the password in the
Omnigent web UI as well.

While the retired default is still the configured value, the add-on logs a
warning at every start. Since 0.1.28 it never sets that value as a password:
an account that uses another password keeps it, and no account is created
with it.

A runner or `omnigent login` keeps its session through a login grant. Since
0.1.22 the grant stops refreshing 365 days after it was approved, as on the
WOOW PaaS server, and the runner has to sign in again. To use a different
number of days, set `OMNIGENT_GRANT_MAX_LIFETIME_DAYS` in `env_vars`.

Public access lets anyone who can sign in to this Omnigent open a session from
its link and read it, without being invited to it: the whole conversation,
including tool output and sub-agent sessions. People without an account still
cannot read it. Since 0.1.22 it is off by default, as on the WOOW PaaS server.
While it is off, owners cannot make a session public; sessions that are already
public stay that way until their owners turn it off. An admin can turn it on in
**Settings → Sharing**; the add-on keeps that choice across restarts and
updates.

If you updated from 0.1.15 or earlier without ever saving the Configuration
tab, `admin_password` is empty. 0.1.16 refused to start in that state; since
0.1.17 the add-on starts, logs a warning, and the account keeps its current
password. That password may still be the retired default, so type a new
password in the option and restart the add-on.

### Suggested `features`

- `usage_page` — enable the Usage report tab
- `harness_install` — allow one-click harness install from the web

Omnigent 0.23.0 also turns these on by default: `session_orchestration`,
`sibling_sessions`, `peer_session_messaging`, `codex_plan_at_launch`,
`automations`, `automations_v2`, `user_inbox`, `claude_osc_status`,
`grid_sessions_display_ui`, `sidebar_grouping_ui`, `workspace_content_search`
and `project_repository_creation`. You do not need to list them; write
`-<name>` to turn one off. The retired name `custom_agents_settings_ui` is
ignored with a warning in the log. Any other unknown name stops the server from
starting.

### Example `env_vars` for OpenRouter or OpenAI keys

```yaml
env_vars:
  - key: OPENAI_API_KEY
    value: sk-proj-…
  - key: OPENROUTER_API_KEY
    value: sk-or-v1-…
```

These are visible to the server process only; runners bring their own
credentials.

## Native MCP connections

In **Settings → Admin → MCP Server**, create a profile by verifying the linked
account's username and password. Copy the connection URL returned by the server
into your MCP client. The profile URL is a bearer credential: keep it private.
The server stores a token hash and account binding, not the supplied password.
Revoking a profile immediately blocks its URL; restarting or upgrading preserves
both active profiles and revocation state.

The HA sidebar remains an Ingress UI. External MCP clients need a separate HTTPS
route to port 8000, for example:

```yaml
base_url: https://omnigent.example.com
mcp_public_base_url: https://mcp.example.com/assistant
```

`mcp_public_base_url` is the **complete external deployment base**. Its prefix
is used exactly once; `OMNIGENT_WEB_BASE_PATH` is never appended to an explicit
value. Configure your external reverse proxy to strip `/assistant` when forwarding
to this add-on's root API. The copied URL ends in `/assistant/mcp/private_…`.
No HA cookie is required for the valid profile URL. This option advertises the
URL; it does not create DNS, a TLS certificate, a tunnel, or a proxy route.

Use HTTPS. HTTP is accepted only for `localhost`, `127.0.0.1`, or `::1` during
local development. Credentials, query strings, fragments and
`/api/hassio_ingress/…` paths are rejected. If the option is empty, the server
uses the trusted `base_url` (accounts base); it appends the web base path only
when that accounts base has no path. The default LAN HTTP URL is unsuitable
for an external MCP profile: configure a valid public HTTPS base first.
The UI copies the API's canonical `connection_url`, independent of its HA origin.

The native endpoint supports Streamable HTTP and session history pagination.
Clients should discover tools with `tools/list`; this build includes
`omnigent_session_history`. Profile permissions follow the linked account,
including private sessions, sharing changes and paused automations.

The bundled Ingress nginx forwards MCP POST/GET/DELETE, media types and streaming
responses without changing the token path. MCP access logs replace that path
with `/mcp/[redacted]`; MCP location error logging is disabled because nginx error
messages include the raw URL. Apply equivalent path redaction to the **external**
HTTPS proxy and tunnel logs too. The external port 8000 route does not traverse
the bundled Ingress nginx.

## Connecting a runner

Server exposes port 8000 on the LAN (`ports:` in `config.yaml`). From any
machine on the same network:

```bash
# Install pi + omnigent runner
npm install -g @earendil-works/pi-coding-agent@0.85.1
pip install omnigent==0.23.0

# Register as a host — this opens a tunnel back to the addon
omnigent host --server http://homeassistant.local:8000
```

Use your host's name in place of `homeassistant` if it was renamed (Settings →
System → Network), or its IP address.

Keep runners on the server's version when you can. A runner on omnigent
0.20.0 or 0.21.0 still connects to this 0.23.0 server (the host protocol major
version is unchanged). On a 0.23.0 runner, agents on native harnesses (for
example Claude Code or Codex) use the harness's own shell and file tools instead
of Omnigent's `sys_os_*` tools.
Since 0.21.0, `omnigent opencode` on a runner needs OpenCode 2.0 (2.0.18 or a
later 2.0.x); OpenCode 1.x (`opencode-ai`) is no longer supported.

For remote runners over the internet, pair with the **Cloudflared** HA
add-on: create a tunnel route
`omnigent-haos.example.com → http://<addon-slug>:8000`, then set
`base_url: https://omnigent-haos.example.com` in this addon's config so
the invite links match the public hostname.

## Backups

Add-on backups are cold and include `/data` — the full Postgres cluster
**including `pg_wal`**, artifacts, admin credentials, and Omnigent state.
Only logs are excluded. The WAL is needed to restore the database safely.

Take a cold backup before updating to 0.1.25. It runs the Omnigent 0.22 and
0.23 database migrations, then the merge revision `zb4c5d6e7f80`, which joins
them with the MCP profile revision `za3b4c5d6e7f` from 0.1.24. MCP profiles and
revocation state live in the database. The Store does not permit a version
downgrade. To roll back, restore the complete backup taken before the update,
including PostgreSQL and artifacts. Changing only the image or
migration-version string is not a rollback.

Restoring a backup restores the DB and admin claim; runners re-register
themselves on next handshake.

## Ports

| Port | Where            | Purpose                                                              |
|------|------------------|----------------------------------------------------------------------|
| 8000 | LAN + optional CF| `omnigent server` — API, tunnel dial-in, `omnigent host`             |
| 8080 | Ingress only     | nginx → HA Ingress path-rewritten SPA (blocked from LAN)             |

The Ingress port is locked to `172.30.32.2` (Supervisor). Only the
Supervisor can proxy to it, matching the n8n add-on's threat model.

## Troubleshooting

**Web UI opens but immediately shows a login form** — sign in with
`admin_username` / `admin_password` from the add-on Configuration tab (eye
icon to show the password).

**The Configuration tab password does not sign in** — the options take effect
when the add-on starts: press **Save**, then **Restart**. Check the log for the
`[init-admin-sync]` lines of that start. Up to 0.1.27 the options were read only
on first boot; update the add-on. If `admin_password` is empty, the password was
changed inside Omnigent (or the first start after an update kept the account's
password): sign in with that one, or type a new password on the Configuration
tab and restart. If the browser offers to fill in the Configuration tab, make
sure it did not replace the values with a saved Home Assistant login: a saved
value is applied at the next start.

**Web UI shows an empty host list** — expected. Add-on doesn't bundle a
runner. Register at least one from the LAN or over a Cloudflared route
(see *Connecting a runner*).

**The server still needs setup** — check the add-on logs for an admin
bootstrap error. A new install uses `admin_password`, or the password the
first start generated and saved there; the server creates the account before
it accepts requests. An older install with an empty
option is checked against its existing database before the server starts.

**Runner registers but chat hangs** — pi extension conflict. Wipe the
runner's `~/.pi-agent/plugins/` and remove `openai-codex` from
`~/.pi-agent/auth.json`, then reconnect.

## Uninstall

Stopping the add-on preserves `/data`. To wipe:

```
ha addons uninstall woow-omnigent
rm -rf /addon_configs/*_woow_omnigent
```

(Backups keep working — install again to restore.)

## Hermes skills across Omnigent conversations

This add-on runs the Omnigent **server**. To create and reuse Hermes skills,
install the Hermes Omnigent plugin (`hermes-omnigent-plugin`, v0.1.0-rc.20 or
later) in the Hermes runtime on the same host as each Omnigent Hermes runner.
The plugin installs its own private Omnigent 0.20.0 for the runner, and that
runner connects to this 0.23.0 server. The runner must keep
its Hermes profile skills directory persistent and writable. This server image
alone does not install Hermes or the plugin.

Acceptance after the plugin is released: in one Omnigent Hermes conversation,
explicitly create a skill with `skill_manage(create)`; in a second conversation,
call `skill_view` for that skill and use it; then confirm native Hermes can see
and use the same skill. The plugin's skill ledger remains scoped to the
conversation, so ledger entries are not the cross-conversation proof. HAOS
runtime verification is pending.
