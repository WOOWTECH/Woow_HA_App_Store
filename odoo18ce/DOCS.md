# Woow Odoo 18 — Home Assistant Add-on

## Overview

This add-on packages **Odoo 18 Community Edition** with **PostgreSQL 17** into a single
container managed by Home Assistant Supervisor. It is designed for SME (Small and
Medium Enterprise) deployment on Home Assistant OS hosts, including Raspberry Pi 5.

The PG17 changes are unreleased and incomplete. PG16 clusters and restored
PG16 backups are refused, not automatically migrated. Do not deploy this
draft to an existing installation. If startup reports a PG16, unknown or
incomplete cluster, preserve all of `/data` and the independent backups for
investigation; do not initialize a replacement directory or delete migration
artifacts. A PG16 copy becomes stale after a PG17 cluster accepts writes.

## Architecture

```
┌─────────────────────────────────┐
│  Home Assistant Supervisor      │
│  ┌───────────────────────────┐  │
│  │  Woow Odoo 18 Add-on      │  │
│  │  ┌─────────┐ ┌────────┐   │  │
│  │  │ Odoo 18 │ │ PG 17  │   │  │
│  │  │ :8069   │ │ :5432  │   │  │
│  │  └────┬────┘ └────┬───┘   │  │
│  │       └─────┬─────┘       │  │
│  │         /data (persist)   │  │
│  └───────────────────────────┘  │
└─────────────────────────────────┘
```

- **s6-overlay** manages PostgreSQL, Odoo, nginx, the JSON-RPC policy filter,
  the Rewrite scan and the start-time self-check as supervised services; the
  scan is the one that never stops the container when it exits
- PostgreSQL listens on `127.0.0.1:5432`
- Odoo listens only on `127.0.0.1:8070`
- nginx port `5691` provides authenticated Home Assistant Ingress at `/odoo`
- nginx port `8069` is the origin for both the Cloudflare tunnel and the LAN;
  callers are separated by source address, not by hiding the port
- `/websocket` automatically uses 8070 for `workers=0` or gevent 8073 for `workers>0`
- All persistent data is stored under `/data`

## Configuration

Configure via the **Add-on Settings** tab in Home Assistant.

### Required

| Option | Description |
|--------|-------------|
| `admin_passwd` | Login password of the administrator in the database the add-on created, and Odoo master password for database management |
| `db_password` | PostgreSQL password for the `odoo` role |

### System

| Option | Default | Description |
|--------|---------|-------------|
| `TZ` | `Asia/Taipei` | Timezone for Odoo and PostgreSQL |

### Database

| Option | Default | Description |
|--------|---------|-------------|
| `default_db` | _(not set)_ | Database to serve; created when it does not exist. Not set on a new install: `odoo` |
| `admin_login` | `admin` | Login of the first administrator, used only when the database is created |
| `list_db` | _(not set)_ | Database manager and selector. Not set: off for a database the add-on created, on for installs from before 0.5.0 |

**First start.** A new install creates its database before Odoo opens, then
shows the login page. Sign in as `admin` with the Odoo Login Password
(`admin_passwd`). The defaults are those of a new Woow PaaS Odoo: database `odoo`,
Traditional Chinese, Asia/Taipei, Taiwan, TWD and no demo data. Only what
Odoo 18 itself starts with is installed. The WoowTech modules (mail workspace,
documents, notifications, portal and LINE) come with the add-on and are
installed from *Apps* when wanted. It is done once and takes a few minutes,
longer on a Raspberry Pi; the panel answers when it is finished. If the start
is interrupted, the next one begins again.

**Changing the login password.** Change `admin_passwd`, save and restart the
add-on; the administrator then signs in with the new password and is signed
out everywhere else. This also helps when the password is forgotten. A
password changed inside Odoo under *Preferences* works too and stays until
`admin_passwd` is changed the next time. The first start of 0.5.1 on a
database created by 0.5.0 only notes the current option and resets nothing.

**Existing installs.** An add-on that already has a database is not changed:
nothing is created or installed, and the database manager stays as it was.

**Restoring a database instead.** Set `list_db` to `true`, restart, and use
`/web/database/manager`.

### Performance

| Option | Default | Description |
|--------|---------|-------------|
| `workers` | `2` | Worker processes (0 = single-process mode) |
| `max_cron_threads` | `1` | Cron worker threads |
| `limit_memory_hard` | `2684354560` | Hard memory limit per worker (bytes) |
| `limit_memory_soft` | `2147483648` | Soft memory limit per worker (bytes) |
| `limit_time_cpu` | `60` | Max CPU seconds per request |
| `limit_time_real` | `120` | Max wall-clock seconds per request |

### Network

| Option | Default | Description |
|--------|---------|-------------|
| `public_url` | _(empty)_ | The Public origin, HTTPS; see "External HTTPS" and "Canonical URL" |
| `lan_networks` | `192.168.0.0/16 10.0.0.0/8 172.16.0.0/12` | Source ranges that get the LAN tier on the origin ports; see "LAN access" |
| `literal_rewrite_auto` | `true` | Apply Generated Rewrites: let the Rewrite scan write the rules it finds; off keeps the scan and its report and freezes the rules; see "Generated rewrites" |

### Modules

| Option | Default | Description |
|--------|---------|-------------|
| `odoo_extra_addons` | _(empty)_ | Extra addons paths (comma-separated) |
| `auto_update_module` | _(empty)_ | Modules to update on each startup |
| `without_demo` | `true` | Skip demo data on database creation |

### SMTP

Configure `smtp_server` to enable email sending. All other SMTP fields are
optional and only used when `smtp_server` is set.

## Persistence

All data is stored under `/data` and persists across restarts and updates:

| Path | Content |
|------|---------|
| `/data/postgres` | PostgreSQL cluster data |
| `/data/odoo` | Odoo filestore, sessions, logs |
| `/data/odoo.conf` | Generated Odoo configuration |
| `/data/addons` | Runtime addon downloads |
| `/data/nginx-generated-rewrites.conf` | The Generated rewrites nginx includes; regenerated by the Rewrite scan |
| `/data/rewrite-scan-state.json` | What the Rewrite scan last saw, per database, so it rescans only on change |

## LAN access

Port `8069` serves two callers and gives them different privileges.

| Caller | How it is recognised | What it gets |
|---|---|---|
| LAN | source address inside `lan_networks` | the full application, database manager included |
| Cloudflare tunnel | arrives from the add-on network, presenting the `public_url` host | restricted: no database lifecycle, RPC behind the policy filter |
| anything else | neither of the above | refused (`444`, or `503` while `public_url` is unset) |

Docker preserves the real client address on a published host port, which is what
makes the split possible. The tunnel is the case to be careful about: it reaches
the add-on from inside the add-on network, and the default LAN range
`172.16.0.0/12` contains that network — so `172.30.32.0/23` and the add-on
network's IPv6 prefix are carved out of the LAN tier explicitly.

Set `lan_networks` to the narrowest ranges that cover your clients. Entries are
validated as IPv4/IPv6 CIDRs and a malformed one fails start-up. IPv6 callers are
denied unless you add their prefix; do not add a broad `fd00::/8`.

Two consequences worth knowing:

- Traffic from the Home Assistant host arrives through the add-on network bridge
  address and is **off-LAN**. Host-networked add-ons — the Cloudflare tunnel
  commonly among them — share that address, so treating it as LAN would publish
  the database manager. Use the ingress panel from the host instead.
- `8072` is behind the same gate. Odoo binds its workers to loopback, so nginx
  owns that port and the gevent worker sits on an internal `8073`; the port
  answers whether `workers` is 0 or more.

## Ports

| Port | Protocol | Description |
|------|----------|-------------|
| 5691 | TCP | HA Supervisor Ingress (container-internal) |
| 8069 | TCP | Odoo origin — LAN gets full access, the tunnel stays restricted |
| 8070 | TCP | Odoo HTTP backend bound to localhost |
| 8072 | TCP | WebSocket origin, same LAN gate as 8069 (worker itself on 8073) |

## External HTTPS

The add-on has two simultaneous entrances:

- **Home Assistant Ingress** — the sidebar panel (and the add-on page's OPEN WEB UI button) opens `/odoo`; HA authentication is followed by normal Odoo authentication. Home Assistant may be opened over HTTPS or over plain http on the LAN: the Odoo session cookie is marked `Secure` only when the browser reached Home Assistant over HTTPS. Over plain http the browser withholds a few capabilities from the page; see "What only the Public origin can do" below.
- **Cloudflare Tunnel** — publish the complete root-path Odoo UI/API/WebSocket by routing the hostname to `http://<repo-hash>-odoo18ce:8069` on the internal add-on network.

The Cloudflare gateway blocks `/web/database/*`; database lifecycle management
stays available through HA Ingress and from the trusted LAN. Odoo itself remains HTTP on localhost while TLS terminates at HA or Cloudflare.

Set the HTTPS `public_url` to the Public origin so that Odoo-generated website metadata, email links and callbacks carry that address. How the add-on locks it in is described under "Canonical URL" below. `default_db` is required only for `auto_update_module` and the one-shot maintenance account file.

## Canonical URL

Odoo builds every server-side link (email links, share links, portal
access links, report QR codes) from `web.base.url`. Unless that value is
frozen, Odoo overwrites it with whatever address an administrator last
logged in from. Through Ingress that address is the Supervisor path
`/api/hassio_ingress/<token>/...`, so one admin login would put the Ingress
token into every outgoing email.

Odoo no longer makes that guess here. The image ships a small server-wide
module, `woow_base_url_guard`, that Odoo loads into every process and
installs in no database; it removes the guess on every surface — Ingress,
the Public origin and the LAN tier — including the administrator login the
database manager performs after `create`, `duplicate` and `restore`. The
add-on is the only component that sets the Canonical URL. A database
created between two starts therefore keeps Odoo's install default until the
next start, instead of the address the first administrator logged in from.
Setting the value explicitly, in Settings or over RPC, is unaffected.

The module does not stop Odoo when it cannot apply itself. Should an Odoo
build move the login code it patches, Odoo logs `Failed to load server-wide
module` and serves without the guard. That is caught before release instead:
every pull request, including the weekly Odoo nightly bump, starts Odoo in
the image it builds and fails when the guard is not applied.

Website visitor tracking is corrected the same way. Odoo stores each tracked
page view under the address the request arrived on, which through Ingress is
the Home Assistant host, so Website → Visitors listed addresses that could
not open the page. A second server-wide module, `woow_visitor_url`, rebuilds
that address on the Canonical URL and keeps the page's own path, and the
same pull request check starts Odoo in the built image and fails when it is
not applied. Page views stored by an earlier version keep the address they
were stored with; nothing rewrites them.

On every start, before Odoo serves requests, the add-on therefore visits
each Odoo database in its PostgreSQL and writes a Canonical URL:

| Shape | Canonical URL |
|---|---|
| `public_url` set | `public_url`, without a trailing slash |
| `public_url` empty | `http://<Home Assistant host LAN address>:<published 8069 port>` |
| neither available | none this start |

The middle row asks the Supervisor for the host's LAN address, and there are
ordinary networks where it has none to give: the host's uplink is a bridge,
bond, WWAN or tun device rather than a plain ethernet, wireless or VLAN one;
the interface is not managed by NetworkManager; or the network is IPv6-only.
A DHCP lease that has not arrived by the time the add-on starts looks the same
and does not recover until the next restart. Each of these leaves the start
with no Canonical URL, and the add-on log says so as a warning. **Set
`public_url` if any of that describes your host** — it is the only shape that
does not depend on the Supervisor being able to answer.

With a Canonical URL, `web.base.url` is set to it, `web.base.url.freeze`
is set to `True`, and the default website's domain (when the `website`
module is installed) is set to the same value. A `website` module installed
after the add-on started gets the domain within five minutes, from the
Rewrite scan service's next round, with no restart: the add-on log then
shows `maintenance db=<name>: … website.domain=<Canonical URL>` the way the
start does. Without one, an existing
clean `web.base.url` is frozen as it is; an absent value and Odoo's install
default `http://localhost:8070` are left alone and not frozen, and a
token-carrying value is removed, each with a warning in the add-on log that
the database is unprotected. A stored value that contains
`/api/hassio_ingress/` is never kept. The log shows one line per database.

The LAN fallback reads the host address and the published port from the
Supervisor, which is why the add-on declares `hassio_api` in its manifest.
It uses only the default role's `/info` endpoints. The fallback address is
plain HTTP, reachable from the LAN tier; set `public_url` when links must
work from outside the LAN.

The `website` module is not installed on a database created by
`default_db` (only `base` is); the domain is set on the first start after
the module is installed.

### Links the browser builds

A few links are not built by the server at all. Odoo assembles them in the
page, from the address in the address bar, and through Ingress that address
is Home Assistant's — so the link points at the wrong host, and
`web.base.url` has no say in the matter. The add-on carries the Canonical
URL into the Ingress page and moves these links onto it:

| Where | What it is |
|---|---|
| Discuss → a channel → *Invite People* | The invitation link |
| Website → *Pages* → a page | The address shown before the page's path |
| A page's *Share* block (Facebook, X, WhatsApp, …) | The address handed to the social network |

The share block matters beyond a broken link: without this, the address it
posts is the full Ingress URL, Supervisor token included.

Everything else keeps working the way it did. Links that Odoo's shared URL
helper builds are **not** moved — that helper also builds the addresses for
images, attachments and RPC calls, and moving it would send those out of
Ingress and break the page. Where such a link needs to reach somebody
outside, produce it from the Public origin. With no Canonical URL
configured or discoverable (Ingress-only, and the Supervisor reports no LAN
address) none of these links change at all; set `public_url` to give them an
address that resolves from outside your network.

A correct address is not the same thing as an openable one. Whether the
person you send it to can open the page is decided by what you are sharing,
not by the address: Odoo 18 gives every Discuss channel an **Authorized
Group** — Internal User, unless you clear it — and the invitation link
answers "not found" to anyone outside that group, a logged-out visitor
included. That is Odoo's access control doing its job, and no setting here
changes it. To share a channel with someone who has no account, clear that
channel's Authorized Group first; the built-in `general` and
`Administrators` channels cannot be shared this way at all.

## Generated rewrites

Under Ingress every page lives under the Supervisor's prefix
`/api/hassio_ingress/<token>/`. The Runtime shim that nginx injects into each
Ingress page adds that prefix to requests as the browser makes them, but an
application's asset bundle can also contain a root-relative address used for
a whole-page navigation — `window.location = "/shop/cart"` — and nothing in
the page runs before that lands on the Home Assistant root. Such a **Prefix
escape** is fixed by a **Literal rewrite**: nginx rewrites that string inside
the bundle before sending it over Ingress. A few rules ship in the image; the
rest the add-on generates itself, so a newly installed application works
under Ingress the day you install it and not after the next Release.

**The Rewrite scan.** A service in the container reads the asset bundles
every Odoo database serves — straight from the database and its filestore,
with no login and no network — once at start, as soon as PostgreSQL is
ready, and every five minutes after that. It rescans a database when the
bundles' checksums change, which is what an install, an upgrade or a module
update does. Only a prefix used in a whole-page navigation becomes a
Generated rewrite; a prefix that a bundle merely compares paths against never
does, because rewriting those has broken pages before. An exception list
shipped in the image still applies.

**Where the rules live.** The Generated rewrites are an nginx `include`
file, `/data/nginx-generated-rewrites.conf`. A new version is validated with
`nginx -t` against the add-on's rendered configuration before it is moved
into place and nginx is reloaded; a candidate nginx refuses leaves the last
good file where it was, with Odoo untouched. The file is part of `/data`,
so it survives a restart and is included in a backup; it is regenerated from
the databases whenever they change, so there is nothing in it to edit by
hand. Rules written before nginx is up on a start take effect when nginx
starts.

**What the log says.** Every round is written to the add-on log: the status
of each database by name (`ok`, `failed`, `no bundles`), whether the scan was
complete, and — when bundles were read — what each one contains at each
level, the exception hits and the prefixes now in the include file, with
every Ingress token masked. A round that fails is a warning: the rules
already in place stay live, Odoo is untouched, and the next round runs five
minutes later. The scan never stops the container.

**Apply Generated Rewrites** (`literal_rewrite_auto`, default on) is the
switch. Turn it off to freeze the rules where they are: the scan and its
report keep running, so the log still says what would have been rewritten,
and the rules already in the include file stay live. Nothing new is written
and no notification is sent while it is off.

**Two notifications** appear in Home Assistant, and only for these two
events:

| Notification | When | What to do |
|---|---|---|
| *Woow Odoo: Generated rewrites added* | A round added rules, listed by prefix | Nothing — this is your notice that Ingress behaviour changed and which prefixes are now rewritten. The bundles they were found in are in the log. |
| *Woow Odoo: Generated rewrite &lt;step&gt; failed* | A step of a round failed: the state file, the scan, generation, validation, the apply (the write, the move into place, the state write) or the reload | Read the detail it carries. The rules already in place stay as they are, or — after a failure past the move — the new file is on disk and the body says whether nginx has loaded it. The next round runs in five minutes; a failed reload is not retried and is fixed by restarting the add-on. |

A round that adds nothing sends nothing. That includes a rule dropping out
— an application uninstalled, a bundle that no longer navigates to a
prefix — which is logged but not notified. A repeated failure replaces its
own notification rather than stacking, and Ingress tokens are masked in
both. Sending needs the Home Assistant API, which is why the add-on declares
`homeassistant_api`; a notification that cannot be sent is logged and does
not change the round.

**After installing an application**, check it under Ingress before your
users do. The Rewrite scan covers only whole-page navigations; the rest is a
short checklist:

1. Wait up to five minutes for a Rewrite scan round and read it in the add-on
   log. If it added rules, the *Generated rewrites added* notification names
   them; if a step failed, the failure notification says which.
2. Open the application's main screens through Ingress and through the Public
   origin, and compare them: nothing missing, nothing landing on the Home
   Assistant page, no error dialog.
3. Run the items the parity plan
   (`docs/testing/INGRESS_VS_PUBLIC_PARITY.md`, sections 9 and 10) lists for
   that application — above all any link it sends to people outside, and any
   copy, download, camera or full-screen control.
4. Anything that cannot work under Ingress in principle belongs in the list
   below, served by the Public origin, not in a bug report.

## What only the Public origin can do

Some things cannot work through Ingress, whatever the add-on does. Each is a
**Structural gap**: a limit of the sidebar entrance itself, not a bug, and the
Public origin is where it works. Set `public_url` if you need any of them.

| Capability | Why Ingress cannot provide it | Where it works |
|---|---|---|
| Anything a person or service outside Home Assistant opens: the website and shop for anonymous visitors, public survey answers, job applications, embedded live chat | Ingress answers only callers logged in to Home Assistant | Public origin |
| Payment provider callbacks and returns (ECPay and others), webhooks, email tracking | The provider's server has no Home Assistant session | Public origin; the provider must be given the `public_url` address |
| Installing Odoo as an app (PWA), and the web client's offline page | The Runtime shim disables service workers under Ingress (ADR 0011) | Public origin |
| Camera and barcode scanning, and copying through Odoo's own clipboard call | The browser offers them only on a secure page; Home Assistant over plain http is not one | Ingress over HTTPS, or the Public origin. Copy buttons still work over plain http through the add-on's fallback. |
| A link Odoo builds in the page from the address bar and that is not listed under "Links the browser builds" | Through Ingress that address is Home Assistant's | Produce the link from the Public origin |
| A sidebar address sent to someone else, or a link to one screen | An Ingress address carries your session token and opens only for you; and the browser's address bar shows only the add-on panel, not the Odoo screen inside it, so a copied address opens the panel's start screen | Send the Public origin address of that screen |
| The address of a tab Odoo opens in the browser for you — a survey's Test button, a link that opens a new tab, "open in new tab" — sent to someone else | The tab itself works, but it is a top-level page, and through Ingress every top-level page lives under the add-on's own address: the tab's address carries your session token and opens only for you | Open the same screen on the Public origin and send that address |
| A tab Odoo opens from the Home Assistant Companion app on Android | The app hands the tab to the phone's browser, which is not logged in to Home Assistant, so the tab answers 401 | Open the same screen on the Public origin |

Point of Sale is not on this list. It works through Ingress and keeps selling
through a network outage there too: a till that is already open validates
sales offline and sends them to Odoo when the network is back. On either
entrance, `/pos/ui` cannot be reloaded while the network is down.

## Start-time self-check

Nothing outside your host watches the Public origin. In its place the add-on
checks itself on every start: once nginx answers, it requests its own
database-manager route, `/web/database/manager`, the way the Cloudflare
tunnel does — from its own add-on-network address (learned from the
Supervisor, never loopback, which is LAN tier), on port 8069, with the host
of `public_url` as `Host`. The answer decides whether Odoo is served:

| `public_url` | Expected answer | Meaning |
|---|---|---|
| set | `404` | the restricted tier: the database manager is closed to the tunnel |
| empty | `503` | off-LAN callers are refused until a Public origin exists |

On the expected answer the add-on logs one line and starts normally. On any
other answer — `200`, a 5xx, or none at all — it logs an error naming the
status and the route, sends the notification *Woow Odoo: start-time
self-check failed*, and **stops the container**, so that a database manager
reachable from the tunnel is never served. The error line says which:

- A `200` means the request was treated as LAN. The add-on network
  `172.30.32.0/23` is always carved out of the LAN tier, and that fixed
  carve-out beats any broader `lan_networks` entry; only an entry *inside*
  it (`172.30.32.0/24`, a single add-on address) can produce this. Remove
  that entry.
- No answer with `public_url` set means nginx did not recognise the
  request as the tunnel's: check that `public_url` names the host the
  tunnel actually presents.
- "not requested" means the Supervisor reported no add-on-network
  address, so the check could not be made from where the tunnel comes
  from and refused to use loopback instead. The options are not the
  cause; start the add-on again, and if it repeats, look at the Supervisor
  log.

Correct the cause and start the add-on again; the stopped add-on is the
intended state until then.

## Custom Modules

Place custom Odoo modules in `/share/odoo_addons/` (mapped from HA's shared
storage). They will be automatically added to the addons path.

For additional paths, use the `odoo_extra_addons` configuration option.

## Shipped WoowTech modules

The image carries the WoowTech modules pinned in `woow-addons.lock.json`. They
wait in **Apps** and are never installed for you.

An add-on update brings new versions of these modules, but does not upgrade
the ones already installed in your database. Until such a module is upgraded,
Odoo can answer 500, the login page included, so do not wait to upgrade it in
**Apps** afterwards. When the changelog says a module needs it, do this before
the update: back up, set `default_db` to the exact name of the database, and put
the module's technical name in `auto_update_module`. Then update the add-on.
Once the login page opens, empty `auto_update_module`, because it runs on
every start.

A misspelt module name is not an error: the log says `invalid module names,
ignored` and nothing is upgraded. If the update itself fails, the add-on does
not start and tries again on every restart. Emptying `auto_update_module` lets
it start, though pages may not work until the module is upgraded.

Get `default_db` right, capitals included: a name that does not exist creates a
new, empty database (correct the name and restart to return to yours), and a
name with spaces or non-English characters stops the add-on from starting. While `auto_update_module` is set, leaving
`default_db` unset stops the add-on from starting when the installation began before 0.5.0 or
`list_db` is on. While it is set, only that database is served; with several
databases, restore your previous setting once `auto_update_module` is empty.

After a wrong name has created an empty database, do not clear `default_db`: the
add-on may then serve the empty one. Keep the correct name set, or turn on
`list_db` before clearing it to use several databases.

## Updates and images

Since 0.4.0 Supervisor pulls a prebuilt image,
`ghcr.io/woowtech/woow-ha-odoo-<arch>:<version>`, published for amd64 and
aarch64 by the repository's Release workflow. Nothing is built on your
device. A version tag is immutable: the same version always means the same
image.

Health is reported by a container `HEALTHCHECK` that fetches the login page
through nginx on loopback every 60 seconds. The Watchdog toggle on the
add-on page restarts the add-on when the container has been unhealthy for
three checks in a row. The first 10 minutes after a start are exempt so
that database creation and post-upgrade module updates can finish; for a
very large module update, switch Watchdog off for the duration.

### When an update fails on a slow connection

**How to recognize it.** The **Update** fails, and the Supervisor log
contains `Could not pull image` and/or `unexpected EOF`. The log is under
Settings → System → Logs, with **Supervisor** chosen in the selector at the
top right.

**What happened.** The download of the new image did not finish. The image is
pulled before the add-on is stopped, so the add-on keeps running the old
version and your data is not touched.

**Before you retry.** Each attempt made with "backup before update" switched
on creates another full backup, which stops the add-on for the duration and
uses disk space. If you already have a recent backup, switch that option off
before you press **Update** again, and delete the extra backups the failed
attempts left behind.

**Next steps.** Try the **Update** again on a faster or more stable
connection. If it keeps failing, contact WOOWTECH and we can install the
update for you:

- GitHub Issues on `WOOWTECH/Woow_ha_odoo`
- email `woowtech@designsmart.com.tw`

## Backup

The add-on uses `cold` backup strategy. Home Assistant will stop the add-on
before creating a backup to ensure data consistency. Cache, logs, and sessions
are excluded from backups.

Backups include the PostgreSQL cluster, filestore, Odoo master/database passwords and optional SMTP credentials. Use encrypted HA backups, strictly control downloads, and rotate credentials after any suspected backup disclosure.

### Restore

Home Assistant restores the add-on by copying the backup back into `/data`
as root, so the PostgreSQL files arrive owned by root. Since 0.4.13 every
start gives them back to the `postgres` user and sets `/data/postgres` to
`0700` before PostgreSQL starts, and the log says so in one line:
`Repaired /data/postgres (a restore copies it back owned by root): ...`.
A start with nothing to repair logs nothing.

A backup comes back on the add-on version it was taken on. One taken on
0.4.12 or older therefore stops after the restore with
`pg_ctl: could not open PID file "/data/postgres/postmaster.pid": Permission denied`.
Update the add-on to 0.4.13 or later and start it; that first start repairs
the files. Nothing in the database is lost.
