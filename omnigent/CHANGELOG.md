# Changelog

## 0.1.34

- An empty `base_url` (the default) now means `http://<host name>.local:8000`,
  with the host name the Supervisor reports, read at every start. It used to
  be `http://homeassistant.local:8000` whatever the host was called, so a
  renamed host (brand boxes are named, for example, `simon`) got invite,
  sign-in and device-login links to a name that no longer answers. A host
  still named `homeassistant` gets the same URL as before. When the host name
  cannot be read the add-on uses `http://homeassistant.local:8000` and logs a
  warning; it keeps starting.
- Omnigent stores nothing keyed by this URL and runners keep the `--server`
  URL they were given, so registered runners are not affected. A `base_url`
  set on the Configuration tab is used as before.
- Option keys, types and defaults are unchanged. Ingress asset URLs move to
  `assets-v0-1-34`; the HAOS acceptance updates from the latest Release,
  0.1.33, to 0.1.34.

## 0.1.33

- A `features` value made only of commas or blanks (for example ` , ，`)
  now gets the default `usage_page,harness_install`, the same as an empty
  value. In 0.1.32 such a value left `OMNIGENT_FEATURES` unset, so Omnigent
  started with `usage_page` and `harness_install` turned off. The WOOW PaaS
  and the Podman package also treat such a value like an empty one.
- The HAOS acceptance now updates from the latest Release, 0.1.32, to 0.1.33.

## 0.1.32

- The `features` option is checked and normalized like the PaaS
  `feature_list` field: names are separated by commas (full-width commas
  too), lower-cased, trimmed and de-duplicated; each name is at most 64
  characters and there are at most 32 names. A value that does not pass
  stops the start with a message naming the item (such values also kept
  Omnigent itself from starting before). `session_orchestration` can still
  be set on HA, which has no separate switch for it.
- Option keys, types and defaults are unchanged.
- Ingress asset URLs move to `assets-v0-1-32`; the HAOS acceptance baseline
  is now 0.1.31.

## 0.1.31

- The Configuration tab shows a name and a description for every option
  instead of the raw key, in English and Traditional Chinese
  (`translations/en.yaml` and `translations/zh-Hant.yaml`): admin username,
  admin password, public URL, MCP public URL, feature flags and extra
  environment variables (with the name and value of each item), and port 8000.
  Each description says what a change does and when it takes effect. The
  names are the ones the Omnigent settings pages on Cockpit and the WOOW PaaS
  use.
- Option keys, types and defaults are unchanged, so existing settings keep
  working. The server (Omnigent 0.23.0) and its database stay the same; no
  migration runs. Ingress asset URLs are refreshed for 0.1.31.

## 0.1.30

- Fix the Supervisor logging `App local_woow-omnigent called the Supervisor
  API over TCP` at start and raising a `deprecated_tcp_api_request` repair.
  The Supervisor now counts a token request to `http://supervisor` as TCP; the
  supported path is the app's own Unix socket (`SUPERVISOR_SOCKET`, no token).
  The image installs bashio v0.20.0 (sha256 pinned), which uses the socket,
  and the start banner calls `bashio::app.*`. The first-start password write
  (`init-addon-config`) and the option clearing in `admin_sync.py` use the
  socket first and fall back to TCP with the token only when there is no
  socket.
- Tested on HAOS 18.1 with Supervisor 2026.12.0: no `over TCP` and no repair
  after a fresh install and after a stop and start; the generated admin
  password is still saved to the options.

## 0.1.29

- The admin password now works from either side, and the later change wins.
  A password changed on the Configuration tab is still applied at the next
  start, as in 0.1.28. A password changed inside Omnigent (Account menu →
  Change password) is no longer set back at the next start: the account keeps
  it, and the add-on empties `admin_password` on the Configuration tab, which
  cannot show a password set inside Omnigent. To set the password from the
  Configuration tab again, type one there and restart.
- An `admin_password` that refers to a secret (`!secret name`) is left as it
  is: a password changed inside Omnigent is kept until the value of that
  secret in `secrets.yaml` changes, and the new value is applied at the next
  start.
- The add-on decides at start: save on the Configuration tab and restart right
  away. It records the value it last applied as a password hash in
  `/data/admin-sync.json` (part of backups; never the password).
- The first start after this update has no such record. If `admin_password`
  is not the account's password, the account keeps its password (nothing is
  signed out) and `admin_password` is emptied; type the password there again
  and restart to use it instead.
- Other accounts, the server (Omnigent 0.23.0) and its database stay the same;
  no migration runs. Ingress asset URLs are refreshed for 0.1.29.

## 0.1.28

- Fix: a username or password changed on the Configuration tab now takes
  effect. Until 0.1.27 the add-on used `admin_username` and `admin_password`
  only on the very first start, so the Configuration tab could show one
  password while the account used another (often the one generated at
  install). Now, at every start, the add-on makes the account match the
  options: it creates the account if it does not exist, makes it an admin, and
  sets its password when it differs. A start where nothing changed writes
  nothing and signs nobody out.
- When the password changes, everything signed in with the old one stops
  working, as after a password change inside Omnigent: browser sessions,
  runner login grants and the MCP connection URLs linked to that account.
  Sign in again and create new MCP URLs.
- A new `admin_username` creates a new admin account; the earlier one is not
  changed or removed. A new password needs at least 8 characters; if the
  options cannot be applied, the add-on stops and the log says why.
- If you changed the admin password inside Omnigent and not on the
  Configuration tab, this update sets it back to the Configuration tab value.
  Read it there (eye icon) before updating, or put your current password into
  `admin_password` first. The exception is the default that releases up to
  0.1.15 documented publicly: the add-on never sets it, so an account with
  another password keeps it, and the log shows a warning.
- The bundled Omnigent server (0.23.0), its database and the other settings
  stay the same; no migration runs. Ingress asset URLs are refreshed for
  0.1.28.

## 0.1.27

- The add-on image no longer installs compiler tools while it is built, so
  updates and new releases build faster (most noticeably on aarch64). Nothing
  changes for you: the bundled Omnigent server (0.23.0), its database and your
  settings stay the same, and no migration runs.

## 0.1.26

- Fix: the add-on image could stop building when Alpine published a newer
  build of a system package that the base image had locked to an exact
  version. The image now lifts those locks before installing anything, instead
  of working around one package (musl) at a time. The bundled Omnigent server
  (0.23.0), its database and your settings do not change, and no migration
  runs.
- Fix: the "CEL Expression Policy" built-in policy was missing from the
  policy list (and adding it through the API was refused), because a library
  it needs was removed at the end of the image build. It is now kept, and the
  build checks it is still there.

## 0.1.25

**Back up this add-on before updating.** This release runs the Omnigent 0.22
and 0.23 database migrations, then the merge revision `zb4c5d6e7f80`, which
joins them with the MCP profile revision `za3b4c5d6e7f` from 0.1.24. The Store
does not allow version downgrades. To roll back, restore the complete backup
taken before the update.

- Upgrade the bundled Omnigent server from 0.21.0 to 0.23.0, as the
  0.23.0-based WOOW native MCP build `mcp.1` from the shared, verified wheel.
  The WOOW changes in 0.1.24 carry over. Existing MCP profile URLs and
  revocations are kept.
- Upstream highlights: automations can start from a schedule or from Jira,
  Slack, GitHub, Linear or PagerDuty, and can be shared read-only; type `@` in
  the composer to tag sessions and files; session grids and workspace content
  search are on by default; `/rewind` in Claude chats; better pull request
  review. See the upstream 0.22.0 and 0.23.0 release notes for the full list.
- Omnigent 0.23.0 turns on more features by default, including automations,
  the user inbox, session grids, sidebar grouping and workspace content search.
  DOCS lists them all; write `-<name>` in `features` to turn one off. The custom
  agents settings are now always on: `custom_agents_settings_ui` in `features`
  is ignored with a warning in the log.
- Runners: a runner on omnigent 0.20.0 or 0.21.0 still connects, including the
  one the Hermes Omnigent plugin installs. DOCS now installs 0.23.0 on new
  runners. On a 0.23.0 runner, agents on native harnesses use the harness's own
  shell and file tools instead of Omnigent's `sys_os_*` tools.
- Refresh Ingress asset URLs for 0.1.25. The HAOS acceptance test now upgrades
  from 0.1.24, so it also checks that MCP profile URLs and revocations created
  before the update keep working, and that restoring the backup brings back the
  0.1.24 database.

## 0.1.24

**Back up this add-on before updating.** This release adds the MCP profile
migration `za3b4c5d6e7f` after `d0a1f879a01d`. The Store does not allow version
downgrades. To roll back, restore the complete backup taken before the update.

- Bundle the 0.21.0-based WOOW native MCP build `mcp.1` from the shared,
  verified wheel. Upstream package and runner versions stay at 0.21.0.
- Create and revoke account-bound MCP profiles in Settings → Admin → MCP
  Server. Session history can be read with cursor pagination; permissions
  follow the linked account.
- Add `mcp_public_base_url` for the complete external HTTPS base, including
  an optional prefix. The UI copies the server's canonical connection URL
  even when opened through Home Assistant Ingress.
- Forward Streamable HTTP MCP without path rewriting or buffering. Redact
  MCP access-log paths and suppress raw MCP URLs in nginx error logs.
- Refresh Ingress asset URLs for 0.1.24. Upgrade checks now cover passwords,
  private/shared sessions, paused automation, agents, file content, and MCP
  profile creation, revocation and persistence.

## 0.1.23

- Starting the add-on no longer logs `ERROR: Unable to access the API,
  forbidden` four times, followed by `ERROR: Failed to get addons info from
  Supervisor API`. The start banner showed an empty app name and version at
  the same time. The cause is the bashio library in the base image (0.18.0):
  to read the add-on's own name and version it asked the Supervisor for the
  whole store list, which an add-on without extra rights may not read. The
  image now ships bashio 0.18.1, which reads only the add-on's own info. The
  add-on worked the same way before; only the log and the banner change.
- No change to options or data.

## 0.1.22

- Login grants now last 365 days, the value the WOOW PaaS server uses.
  Omnigent's default is 30. A runner or `omnigent login` has to sign in again
  a year after its grant was approved instead of a month. The limit is
  checked against each grant's approval time, so it also covers grants issued
  before this update.
- To use a different number of days, add `OMNIGENT_GRANT_MAX_LIFETIME_DAYS`
  to `env_vars` (for example `30` for the previous behavior).
- Public access is now off by default, as on the WOOW PaaS server. Omnigent's
  default is on. A public session can be opened from its link by anyone who can
  sign in to this add-on, without being invited to it; people without an
  account cannot read it either way. While public access is off, owners cannot
  make a session public. Sessions that are already public stay that way, and
  owners can still turn it off.
- An admin can turn public access on again in **Settings → Sharing**. The
  add-on keeps that choice across restarts and updates. If an admin already
  chose there before this update, that choice is kept.
- No database migration.

## 0.1.21

- A new install no longer needs `admin_password` before the first start. If
  it is empty, the first start generates a random 32-character password, so
  every install gets its own, saves it into the add-on options, and creates
  the admin with it. Read it on the **Configuration** tab. It is never written
  to the log. If the add-on cannot save it through the Supervisor API, it stops
  before creating anything, as 0.1.20 did with an empty password.
- A password you set is used as before.
- An existing install (its database already exists) is unchanged: with an
  empty `admin_password` it still starts with a warning, nothing is generated,
  and the admin keeps its current password.

## 0.1.20

**Take a backup of this add-on before you update.** This update runs a
database migration that cannot be undone, and the store does not offer older
versions. To go back, restore the backup you took before the update.

- Upgrade the bundled Omnigent server from 0.20.0 to 0.21.0. Upstream
  highlights: a compact Pull Requests list with checks and merge actions,
  clearer tool calls in chats, model controls for side chats, and sessions
  that recover on their own after a host restarts. See the upstream release
  notes for the full list.
- Database migration: scheduled tasks gain a session mode. Existing tasks keep
  starting a new session on every run.
- Runners: a runner on omnigent 0.20.0 still connects, including the one the
  Hermes Omnigent plugin (v0.1.0-rc.20) installs. `omnigent opencode` on a
  runner now needs OpenCode 2.0; OpenCode 1.x is no longer supported.
- The documentation lists the real default of the `features` option
  (`usage_page,harness_install`) and the features Omnigent 0.21.0 turns on by
  default.
- The store's upgrade test now checks data: a scheduled task and an invited
  member created on the previous release must still be there, unchanged.

## 0.1.19 — 2026-11-08

- Upgrade the bundled Omnigent server from 0.12.0 to 0.20.0 for the
  Hermes–Omnigent plugin 0.20 contract.
- Use Omnigent's native `__OMNIGENT_BASE_PATH__` for HA Ingress navigation
  and remove the old JavaScript auth-guard patches.
- An isolated 0.12.0 → 0.20.0 PostgreSQL upgrade preserved admin login;
  HAOS ingress and runner integration still require staged verification.

## 0.1.18 — 2026-11-08

- Pre-seed the admin before the server accepts requests. The post-start
  `/auth/setup` claim is replaced by a verification step. An older install
  with an empty password option must already have its admin in the database;
  it is checked before the server binds.
- Include PostgreSQL `pg_wal` in cold Supervisor backups so the cluster can
  recover when restored. Logs remain excluded.
- Remove the unsupported `web_harness_setup` feature from the documentation.
- Quote values written to the shell-sourced environment file, so special
  characters in passwords stay data and cannot execute shell commands.

## 0.1.17 — 2026-11-07

Fix: an existing install no longer stops after the update to 0.1.16.

- 0.1.16 stopped the add-on whenever `admin_password` was empty. An install
  that had never saved the option relied on the default of 0.1.15 and earlier,
  which is gone from `config.yaml`, so the option became empty and the add-on
  failed to start after the update ("FATAL: admin_password is empty"), although
  its admin account already existed. The option is only read when that account
  is created.
- A new install still has to set `admin_password`: with no database yet, an
  empty value stops the add-on before Postgres is created, as in 0.1.16.
- An existing install with an empty value now starts and logs a warning. The
  admin account keeps the password it has. If the install was created by
  0.1.15 or earlier, that may still be the retired default: change it (see
  DOCS.md, section "Security").
- If an existing database has no admin account (the boot that created it never
  got that far) and the value is empty, the add-on stops with a clear message
  instead of leaving the server open to a first-come setup call.
- No change to options, schema, ports or data. Omnigent stays 0.12.0.

## 0.1.16 — 2026-10-29

Security: no more publicly readable default admin password.

- `admin_password` has no default any more. A new install must set it on the
  Configuration tab; the add-on stops with a clear message while it is empty
  (Postgres and the server are not started). Releases up to 0.1.15 pre-filled
  a default that was readable in this repository.
- An existing install keeps the password it already has. If that is still the
  retired default, the add-on keeps running but logs a warning at every start.
  The admin account is created only on first boot, so changing the option does
  not change an existing account: change the password in the Omnigent web UI
  (see DOCS.md, section "Security").
- No other behaviour changes; the Omnigent version stays 0.12.0.

## 0.1.15 — 2026-09-06

Fix black-screen crash on Settings > Members / Policies / Sharing (and
any other lazily-loaded route that pulls its own JS/CSS chunk). The
Vite modulepreload helper Fe() constructs URLs as `` `/` + chunkName``
— under Ingress that resolves to origin `/assets/foo.js` and 404s,
throwing `Unable to preload CSS` which crashes React.

Two coordinated fixes:

1. **Dockerfile sed patch on Vite Fe() helper** — prefix with
   `window.__INGRESS_PATH__` so modulepreload URLs land inside the
   ingress iframe.
2. **Broader nginx sub_filter** — catch every quoting style
   (`` "assets/`, `'assets/`, `"/assets/`, `'/assets/`, `` `/assets/``,
   and their leading-slash-less variants used by Vite's chunk
   manifest strings) and rewrite to `/assets-v0-1-13/…` in both the
   parent `location /` and the versioned `location /assets-v0-1-13/`
   proxy.

## 0.1.14 — 2026-09-06

🎉 **HA Ingress panel now 100% functional.** Full feature parity with
a standalone Omnigent deployment, achieved through
the HA sidebar `Woow Omnigent` panel — no LAN / CF tunnel needed for
end users.

The winning combination (five layers, all required):

1. **`history.replaceState()` early in `ingress-shim.js`** — strips
   `/api/hassio_ingress/<slug>` from the iframe's URL bar the instant
   the shim runs (before any React/module code). Omnigent's router
   then reads `location.pathname === "/login"` (not
   `/api/hassio_ingress/<slug>/login`) and matches routes normally.
   Bypasses the need for `basename` hookup in the bundled router
   library, which we couldn't monkey-patch cleanly.

2. **Versioned `/assets-v0-1-13/` alias in nginx** — the *only* way to
   invalidate the `immutable, max-age=31536000` browser cache that
   omnigent's server sets on every asset. We rewrite `/assets/` →
   `/assets-v0-1-13/` in both HTML and JS (chunk imports), then a
   dedicated `location ~ ^/assets-v0-1-13/…` proxy strips the version
   before forwarding upstream. Bump the number when bundle patches
   change and every user's browser refetches automatically.

3. **Three sed patches to the built React bundle** (Dockerfile
   post-install step, byte-for-byte matches on omnigent 0.12.0's
   Rolldown output):
     - `Y()` auth-guard equality → broadened `endsWith` (safety net
       for lazy chunks that load before the shim's replaceState)
     - `t = encodeURIComponent(pathname + search)` → prefixed with
       `window.__INGRESS_PATH__` so post-login `?return_to=…` lands
       back inside the ingress
     - `q(e)` redirect target → prefixed with `window.__INGRESS_PATH__`
       so unauthenticated redirects to `/login` stay inside the frame

4. **`proxy_hide_header Cache-Control` + `text/javascript` MIME match
   in the cache-control map** — omnigent serves JS as `text/javascript`
   (older spelling), so `application/javascript` alone missed it, and
   `add_header` stacked with upstream's `immutable` rather than
   replacing. Both fixed here.

5. **`sub_filter_types text/html application/javascript` +
   `Accept-Encoding ""` to upstream** — sub_filter can't rewrite
   gzip'd bodies, so we ask FastAPI for identity.

**Verified end-to-end via HA UI Ingress panel** (browser through
Cloudflare → HA → Supervisor → nginx → omnigent): login, sidebar with
sessions from persistent Postgres, Settings navigation, host picker
showing `Online 1b7b4ce7-woow-ha-pi-agent` (the sibling `woow_ha_pi_agent`
addon auto-registered as an external runner).

## 0.1.13 — 2026-09-06

Deep-dive on HA Ingress support, modelled on the sibling Woow_ha_n8n
add-on. Result: **Ingress panel is 70% working** (SPA loads, sidebar
renders, assets fetch through prefix, auth-redirect stays inside the
ingress iframe) but the main route still renders "Page not found"
because omnigent's bundled router library uses `rebasePath: e => e`
(identity) and has no `basename` hookup, so it can't strip
`/api/hassio_ingress/<slug>` from `location.pathname` before matching
routes. Upstream needs a `--root-path` CLI flag that:

  1. Sets router `basename` in the client bundle
  2. Includes ingress prefix in the `login_url` field of `/v1/me` 401 responses
  3. Passes to Vite build's `base` option so asset URLs get emitted
     relative to the ingress path

Until then, **use LAN direct `http://<HA-IP>:8000`** (fully working) or
wire a CF tunnel route mapping a subdomain straight to port 8000 (no
prefix, no rewriting).

Concrete changes shipped in this release:

- `ingress_entry: login` in config.yaml so HA opens the iframe at the
  login route directly (same trick n8n uses).
- Fix cache-control: match `text/javascript` too (omnigent serves JS
  with that content-type, not `application/javascript`), and
  `proxy_hide_header Cache-Control` in the location block so our
  `no-store` actually replaces upstream's `public, max-age=31536000,
  immutable` instead of stacking. Without this, browsers cached the
  pre-fix bundle for a year and hid every iteration for hours.
- Sub_filter extended to `application/javascript` responses (was
  html-only). `sub_filter_once off` + rewrites for `src="/assets/"`,
  `href="/assets/"`, `from"/assets/"`, `from "/assets/"`.
- Dockerfile sed patches into `identity-B-MWCDgo.js`,
  `index-CFYKOrOo.js`, `routing-B815e3wm.js`:
    * Y() equality check broadened to `endsWith(\`/login\`)` etc. so
      the ingress-prefixed pathname counts as being on /login.
    * q(e) redirect target prefixed with `window.__INGRESS_PATH__`.
    * xwt() app-router basename defaults to `window.__INGRESS_PATH__`.
    * Ge() base-router basename defaults to `window.__INGRESS_PATH__`.
- Static-file shim `ingress-shim.js` extended with `Location.prototype.
  assign / .replace` monkey-patch (best-effort — Chrome forbids
  overriding `Location.href` setter because it's `configurable: false`,
  which is the last missing piece for full Ingress support).

## 0.1.12 — 2026-09-06

- Remove `location = / { return 302 $safe_ingress_path/; }` — it
  created an ERR_TOO_MANY_REDIRECTS loop for the Ingress iframe.
  Supervisor strips `/api/hassio_ingress/<slug>` before proxying, so
  the browser landing on `.../<slug>/` reaches us as `GET /`, and
  redirecting back to the ingress path just re-hits the same URL.
- Include `/etc/nginx/mime.types` so CSS is served as `text/css`
  (browsers with strict MIME checking refuse `text/plain` stylesheets).
- Set `proxy_set_header Accept-Encoding "";` — sub_filter can't rewrite
  gzip'd upstream responses, so we ask FastAPI/uvicorn for identity.
- `sub_filter_once off` + rewrite `src="/assets/` and `href="/assets/`
  to `$safe_ingress_path/assets/`. Vite emits root-absolute bundle
  URLs and `<base>` doesn't help absolute paths, so we patch them
  in-flight before the browser fetches.
- Add `proxy_redirect ~^/(.*) $safe_ingress_path/$1;` so any
  server-side 302 Location gets ingress-prefixed too.
- **Known limitation:** the HA Ingress panel is still partially broken
  because omnigent's React SPA uses `window.location.href = "/login"`
  for client-side redirects. Chrome's `Location.href` setter has
  `configurable: false` and can't be monkey-patched from user JS, so
  our shim (which does hook `.assign()` / `.replace()` / fetch / XHR /
  WebSocket / pushState) can't intercept it. Workaround: use LAN
  direct `http://<HA-IP>:8000` or wire a CF tunnel route that maps
  a subdomain straight to port 8000 (no path prefix).



## 0.1.11 — 2026-09-06

- Add `py3-psycopg` — omnigent 0.12.0's SQLAlchemy engine imports it
  via `postgresql+psycopg://…` but doesn't declare it as a hard PyPI
  dep, so the container ended up with sqlalchemy but no driver:
  `ModuleNotFoundError: No module named 'psycopg'`.

## 0.1.10 — 2026-09-06

- Minimise `.build-deps` to `build-base + abseil-cpp-dev + re2-dev`.
  On base 20.2.0, `openssl-dev` demands libcrypto3-3.5.8 while world
  pins 3.5.6, which fails apk resolution. Everything else in
  omnigent's dep tree ships musllinux wheels so the extra -dev
  packages weren't needed anyway.

## 0.1.9 — 2026-09-06

- Pin base image to `hassio-addons/base:20.2.0` (Alpine 3.22 + Python
  3.12) instead of `21.0.4` (Alpine 3.23 + Python 3.14). Upstream
  `anyio` fails to import on 3.14:
  `ImportError: cannot import name 'sentinel' from 'typing_extensions'`
  — the module renamed it to `Sentinel` in newer versions and anyio's
  release used with omnigent 0.12.0 wasn't updated yet.

## 0.1.8 — 2026-09-06

- `svc-omnigent-server` now sources `/var/run/omnigent.env` and passes
  `--host 0.0.0.0 --port 8000 --database-uri postgresql+psycopg://...
  --no-open` explicitly. `with-contenv` snapshots
  `/run/s6/container_environment/` at boot before `init-addon-config`
  writes to it, so omnigent was falling back to defaults and binding
  `127.0.0.1:6767` on sqlite instead.

## 0.1.7 — 2026-09-06

- Add `abseil-cpp-dev` + `re2-dev` to the build-deps group so
  `google-re2`'s source build can find `absl/strings/string_view.h`.
  Base image also bumped to Python 3.14 which forces a fresh build
  even where wheels exist for older cpython.

## 0.1.6 — 2026-09-06

- Actually install `omnigent`. Prior builds shipped an image without
  the Python package because `google-re2` (transitive dep via
  `cel-python`) has no musllinux wheel and needs `c++` to build from
  source — and the Dockerfile swallowed the failure with `|| true`,
  producing an "successful" image with no server binary.
- Add throwaway `.build-deps` (build-base + python3-dev + libffi-dev +
  openssl-dev + postgres-dev) around the pip install, then `apk del`.
- Split the `rm ~/.omnigent` cleanup into its own RUN so a real
  install failure now aborts the build instead of vanishing.

## 0.1.5 — 2026-09-06

- Serve ingress path-rewriting shim from a static `_ingress-shim.js`
  file instead of inlining the JS in `sub_filter`. nginx tried to
  parse `$/` inside the JS WebSocket regex as a variable reference
  and refused to load the config (`invalid variable name`).
- `svc-omnigent-server` now exports an explicit PATH before exec — the
  s6-oneshot env doesn't inherit it, so `omnigent: not found` was
  crashing the longrun in a restart loop.

## 0.1.4 — 2026-09-06

- Pre-create `/run/postgresql` (Alpine's default unix socket dir) so the
  postmaster can bind on first boot. Fresh addon containers don't ship
  this dir, causing `pg_ctl start` to silently fail.
- Dump `/tmp/pg-bootstrap.log` on postgres start failure so future
  boot errors surface in `ha apps logs` instead of vanishing.

## 0.1.3 — 2026-09-06

- Drop `bashio::config` in favour of `jq` on `/data/options.json`. On
  this base image the Supervisor API token isn't reliably wired into
  the s6-oneshot env, so every `bashio::config` call returned "Unable
  to access the API, forbidden" and the container refused to boot. The
  on-disk options.json is authoritative anyway.
- Switch all `run` scripts to `#!/command/with-contenv sh` for uniform
  env inheritance from `/run/s6/container_environment/`.
- Fix env dir path: was `/var/run/s6-rc/container_environment` (wrong),
  now `/run/s6/container_environment` (what s6-overlay v3 actually reads).

## 0.1.2 — 2026-09-06

- Re-enable `hassio_api: true`. `bashio::config` fetches
  `/data/options.json` via the Supervisor API, so disabling it breaks
  `init-addon-config` at boot (`Unable to access the API, forbidden`).

## 0.1.1 — 2026-09-06

- `base_url` schema relaxed from `url?` to `str?` so an empty string
  (the default when the operator hasn't set up a CF tunnel yet) doesn't
  fail Supervisor validation.

## 0.1.0 — 2026-09-06

- Initial release.
- Bundles omnigent 0.12.0 + PostgreSQL 16 + nginx via s6-overlay.
- HA Ingress panel with React SPA path rewriting shim (same trick as
  the sibling n8n add-on).
- LAN port 8000 exposed for external runner dial-in (`omnigent host
  --server http://homeassistant.local:8000`).
- Auto admin claim via `POST /auth/setup` on first boot (409 tolerant).
- `env_vars` schema field for arbitrary passthrough (e.g. API keys).
- **Not bundled:** pi / claude / codex CLI, omnigent runner — external
  hosts register themselves. Rationale: keeps the addon image <400 MB
  and matches how other Omnigent deployments already work.
