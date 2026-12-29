# Woow Hermes Agent

[Hermes Agent](https://github.com/NousResearch/hermes-agent) by NousResearch, packaged from
[Woow_podman_hermes](https://github.com/WOOWTECH/Woow_podman_hermes) (the `slim` image).

## Entrances

| What | Where | Auth |
|---|---|---|
| Dashboard + chat terminal | Home Assistant sidebar (**Hermes**) | Home Assistant login, then the Hermes login |
| Dashboard + chat terminal | `http://<Home Assistant IP>:9119` | Hermes login |
| OpenAI-compatible API | `http://<Home Assistant IP>:8642/v1` | `Authorization: Bearer <Gateway API key>` |
| Webhook receiver | `http://<Home Assistant IP>:8644/webhooks/<route>` | HMAC with the webhook secret |

The sidebar and the LAN port run the same dashboard process with the same accounts, sessions,
chats, skills and settings. The sidebar goes through an adapter on port 9120 that only rewrites
URLs for the Home Assistant ingress path.

Browser-local preferences (theme, language) are stored per address, so the sidebar and the LAN
port keep their own. The LAN port is plain HTTP, so the browser disables clipboard access there.

## First start

Leave the password, API key and webhook secret empty. They are generated on the first start and
saved into the Configuration tab, where you can reveal them. Sign in with `admin` (or your
`dashboard_username`) and the dashboard password.

Provider keys (MiniMax, OpenRouter, GitHub) set here are written to Hermes only when you change
them, so keys you edit in the dashboard's Keys page are kept across restarts. Clearing a field and
restarting removes the key written from here (since 0.1.20). A key you changed in the dashboard after
that is the dashboard's: it stays, the log says so, and you delete it in the dashboard.

## Cloudflare Tunnel

With the Cloudflared add-on on the same Home Assistant, point public hostnames at the host ports:

```yaml
additional_hosts:
  - hostname: hermes-api.example.com
    service: http://homeassistant:8642
  - hostname: hermes-hook.example.com
    service: http://homeassistant:8644
```

Changing or disabling a host port in the Network tab breaks the matching tunnel rule.

The dashboard is not meant to be published. When you sign in to an MCP server with OAuth, the
provider sends your browser back to **Dashboard public URL**. Left empty, that is
`http://<Home Assistant IP>:9119`, which only works from the LAN. To sign in from anywhere, publish
only the callback path of the dashboard on the API hostname
(`^/api/mcp/oauth/callback/` → `http://homeassistant:9119`) and set **Dashboard public URL** to
`https://<api hostname>`.

Cloudflare limits apply to anything that goes through it, including the sidebar when Home
Assistant itself is reached through a tunnel: 100 MB request bodies and 125 s until the first
response byte (use `stream: true` for long completions).

## Web and browser tools

Web search uses DuckDuckGo (`ddgs`) and page extraction uses Parallel, both without an API key.
The browser tool drives the Chromium bundled in the image. The add-on sets these on start only
while they are empty, so a backend you pick in the dashboard stays.

## After installing

Turn on **Start on boot** and **Watchdog** on the add-on's Info tab. Home Assistant does not
switch them on for you.

## Known differences between the sidebar and the LAN port

- The sidebar and `http://<Home Assistant IP>:9119` keep separate logins. Signing in or out on one
  does not affect the other.
- The Webhooks page shows `http://localhost:8644/...`. Senders outside the add-on must use
  `http://<Home Assistant IP>:8644/webhooks/<route>` or the Cloudflare hostname.
- Through Cloudflare, a single upload is limited to 100 MB. Upload larger files on the LAN.

## Security

The agent runs shell commands with Hermes' default approval settings: low-risk commands run
directly, risky ones (deleting files, installing packages, `sudo`, piping downloads into a shell)
wait for you to approve them in the chat. Runs with nobody there to approve (scheduled jobs, the
OpenAI-compatible API and webhooks) refuse them. You can change this under Config in the
dashboard (`approvals.cron_mode`, `approvals.unattended_mode`). Anyone who can use the dashboard,
the API key, or a webhook route that triggers the agent can still run the commands that need no
approval.

Hermes 0.23.6 applies its native unattended approval settings even when the gateway runs in
ask mode. The candidate and release-image checks verify denial for cron, API and webhook runs;
the former add-on approval override is no longer applied. The add-on removes the Supervisor token
from the agent's environment. Home Assistant backups contain its secrets and conversation history.

Keep the generated dashboard password, or use an equally long random one. Hermes limits wrong
login attempts per client address, but it takes that address from a header the client can set, so
on the LAN port the limit can be sidestepped. A long random password cannot be guessed either way.

## Data

Hermes' home (`/opt/data`) is the add-on's config folder, `/addon_configs/<slug>/`. It is in the
add-on backup, except what the add-on gets back by itself: `logs`, `lazy-packages`, `.cache`, `.npm`,
uv's download cache (`cache/uv`), and the dependency environments of an install generation with the
state file that points at them (`installs/*/environments`, `installs/*/facts.json`), and the Paseo
runtime that the Agent Connect plugin installs (`plugin-data/hermes-paseo/runtime`, about 540 MB with
links the PaaS import refuses). Since 0.1.21 also Hermes' temporary folder (`cache/scratch`), the
plugin catalogue cache (`cache/plugin-catalog.json`), the Agent Connect daemon's log and its
rotated logs (`plugin-data/hermes-paseo/daemon/daemon.log` and `…/daemon/*-daemon.log`), the Omnigent
plugin's uv download cache (`omnigent-plugin/uv/cache`, about 0.6 GB; only a reinstall of Omnigent
reads it) and the stop hook's routine database copy (`.woow-wal-rescue/routine`). Media under
`cache/`, `models_dev_cache.json` and the installed Omnigent (`omnigent-plugin/uv/tools`) stay.
Backups are cold: Hermes stops while the backup runs.

<a id="state-db-stop-hook"></a>
**Database write-back at stop (0.1.21).** When the add-on stops (also before every cold backup),
a hook writes the conversation database's write-ahead log (`state.db-wal`) back into `state.db`,
so the backup holds a single-file database. It only does so when no process still has the database
open, when Hermes did not report a database problem during this run, and when the database with
its log passes SQLite's `quick_check`; otherwise it leaves the files exactly as they are and says
why in the add-on log (lines starting with `[woow-state-checkpoint]`). It never deletes the log file
itself; SQLite does that after a successful write-back. Since 0.1.22 every stop also adds one line
to `logs/woow-state-checkpoint.log` in the add-on config folder (time, image version, exit code and
the result), so you can check afterwards that it ran; the file is moved to `.1` past 256 KiB.

Before each write-back the hook copies `state.db`, `state.db-wal` and `state.db-shm` to
`/addon_configs/<slug>/.woow-wal-rescue/routine/latest` (`/opt/data/...` in the container). Only the
last copy is kept and it is not in backups. When the hook refuses because Hermes reported a
quarantine or `quick_check` failed, the copy goes to `.woow-wal-rescue/held` instead, stays in
backups, and the hook does not write back again until that folder is gone. To deal with it: copy
the `held` folder somewhere else, run `hermes sessions recover --source <copy>/state.db
--inspect-only` there (as the Hermes account in the add-on container), decide with the result, then
delete `.woow-wal-rescue/held`. Do not delete `state.db-wal` or `state.db-shm` by hand. Databases
over 128 MiB (with the log) are not written back by the hook.

After a restore, the first start seeds the uv cache again from the image and uses the dependency
environment built into the image. The log then shows `install out of sync (venv: out of sync with
uv.lock)` at every start; it is a notice and does not stop Hermes. The files of your sessions,
skills, plugins, settings and keys come back from the backup. Python packages that were added after
the installation (optional provider extras, plugin dependencies) are not in the backup: they are
installed again when they are needed, which needs network access. The same goes for Agent
Connect: its next start installs its runtime again (a few minutes, network access needed) and keeps
its pairing and settings. Without network it retries with growing delays (30 seconds up to 15
minutes) and, after nine failed attempts in a row, waits until you start it again from its page.
The retries only last while the add-on keeps running: if Home Assistant or the add-on restarts
after a failed attempt, Agent Connect shows an error and does not try again by itself; start it
from its page once the network is back.

A restored add-on starts with the options stored in the backup, including the dashboard password,
the Gateway API key and the webhook secret. After restoring a backup on another machine, change
them in the Configuration tab.

## Memory

Home Assistant cannot limit an add-on's memory. Hermes with a browser session can use 3-6 GiB;
the log warns when less than 4 GiB is available at start.


## Upgrading to add-on 0.1.24

Options, ports, base image and Agent Connect (plugin `v0.1.5-rc.6`, Paseo runtime
`0.11.2-r5-fbfb05455059`, commit in
[`vendor/paseo/PROVENANCE.json`](https://github.com/WOOWTECH/Woow_ha_hermes_add_on/blob/v0.1.24/hermes/vendor/paseo/PROVENANCE.json))
stay as in 0.1.23. What changes:

- **Upstream security fix (Dashboard).** The image applies the upstream hermes-agent 1.0.1
  security fix for the Dashboard to Hermes 0.23.6 (`patches/upstream-1.0.1-dashboard.diff`, the
  upstream change unchanged). Hermes itself stays 0.23.6. Updating is recommended; nothing needs
  to be set or migrated.

## Upgrading to add-on 0.1.23

Hermes core, base image, options, ports and Agent Connect (plugin `v0.1.5-rc.6`, Paseo runtime
`0.11.2-r5-fbfb05455059`, commit in
[`vendor/paseo/PROVENANCE.json`](https://github.com/WOOWTECH/Woow_ha_hermes_add_on/blob/v0.1.23/hermes/vendor/paseo/PROVENANCE.json))
stay as in 0.1.22. What changes:

- **Web search packages are fixed.** ddgs 9.16.0 and its HTTP client primp 2.0.2 are the
  versions of the published 0.1.21 image, installed by hash from `deps/ddgs.txt`; up to 0.1.22 primp
  was picked at build time. What they need besides each other comes from the base image and is
  checked against `deps/ddgs-base.txt`. A different version fails the build.
- **No uv download cache in the image** (`/root/.cache/uv`, about 1.7 MB in 0.1.21).
- **Backups end about 30-90 s later (since 0.1.22).** A cold backup stops the add-on and starts it
  again; with the 0.1.22 health check the Supervisor waits until the dashboard answers (at most
  120 s) before it finishes the backup.

## Upgrading to add-on 0.1.22

Hermes core, base image, options, ports and the four Agent Connect host files stay
as in 0.1.21 (the host files of `v0.1.5-rc.5` and `v0.1.5-rc.6` are
byte-identical). What changes:

- **The first start of 0.1.22 writes four defaults once** for every key that has
  no value: the webhook receiver on (port 8644 or `WEBHOOK_PORT`), web search
  `ddgs`, extraction `parallel`. They were meant to be set but were not on Hermes
  0.23.6 (a notice on stderr was read as a value). A value you set yourself is
  kept. This runs before the dashboard starts, about 25 s once. The old
  `browser.backend: off` default is dropped: Hermes no longer has that setting.
- **A plugin installed in the first minute of a new add-on stays enabled.** Before,
  the add-on's own one-time setup could turn it off again right after the dashboard
  said "enabled", and it had to be enabled once more. That setup now runs before the
  dashboard starts (a new add-on's first start takes about a minute longer).
- **Slow starts are not restarted by the watchdog.** The image has a health check
  (the watchdog's own TCP check of port 9119): the add-on stays in "startup" until
  the dashboard answers, and the watchdog only checks it after that. A start that
  never answers is still restarted, after about 13 minutes.
- **The stop hook leaves a line in `logs/woow-state-checkpoint.log`** (in the
  add-on config folder) at every stop, see [Data](#state-db-stop-hook).

The add-on now
recommends Agent Connect `v0.1.5-rc.6` with Paseo runtime
`0.11.2-r5-fbfb05455059`: Paseo stays 0.11.2, only `hono` and
`@hono/node-server` move to fixed versions. The full plugin commit is written in
one place only, the `commit` field of
[`vendor/paseo/PROVENANCE.json`](https://github.com/WOOWTECH/Woow_ha_hermes_add_on/blob/v0.1.22/hermes/vendor/paseo/PROVENANCE.json);
the steps below call it `<rc6>`. The add-on does not update the plugin itself.

Updating an installed plugin prepares r5 next to the running r4 and keeps r3/r2.
Check first that `/opt/data` has at least 1536 MiB free (`df -m /opt/data` in the
add-on container, or Settings → System → Storage). With less, preparation
reports `INSUFFICIENT_DISK` with `requiredMiB`/`availableMiB`, the old daemon keeps
running and the plugin stays on rc.5; free space and prepare again. The order
(prepare, then stop, then fast-forward) is step 4 of the Agent Connect section.

## Upgrading to add-on 0.1.19

Hermes core 0.23.6 and the base image pin stay the same. From the HA sidebar,
native Disable/Delete of the Agent Connect plugin now works without
`paseo_ingress_url`, through a per-boot Ingress proof that only nginx's
Supervisor-only server sends (`X-Forwarded-Woow-Ingress-Proof`; Hermes core does
not forward `x-forwarded-*` headers to other gateways). Pairing still needs
`paseo_ingress_url`. No option, port or data change.

The bundled host files are the published Agent Connect `v0.1.5-rc.5`
(commit `862c154e49e3f43efbfc339aca8b348eb0c3d09e`). The plugin's own **Stop service**
button from a sidebar without `paseo_ingress_url` (HTTPS or plain HTTP) needs
the plugin itself updated to rc.5, which carries the same proof check; until
then use native Disable, or set `paseo_ingress_url`.

## Upgrading to add-on 0.1.18 / Hermes 0.23.6

This follow-up ships the four exact Agent Connect rc.4 host files from
`1636226611225372090017deb583e4c3c9607bc8`. It restores native `--run-module`
forwarding and selects the native PM environment before importing Dashboard
dependencies. Core 0.23.6 and its base image pin stay the same. The 0.1.17 to
0.1.18 upgrade checks reuse the saved Dashboard cookie without another login,
and verify account identity, history, persisted files, secrets and options.

Optional Agent Connect plugin updates are separate. Use the published rc.4
commit above and runtime `0.11.2-r4-6ed7631fdc1b`; prepare the reviewed candidate
under the service UID/profile before stopping the old daemon. Preparation must
exit 0 and return boolean `installed: true`. Keep the existing checkout and
r3/r2 rollback data. Never force reinstall to update this plugin. The detailed
in-place procedure is in the Agent Connect section below. Take a cold add-on
backup before updating; live Supervisor/device/model acceptance remains separate.

## Upgrading to add-on 0.1.17 / Hermes 0.23.6

Use Home Assistant's normal add-on **Update** action after the Stable Release
reaches the Store. Take a cold add-on backup first and keep the previous image
version with it. Hermes upgrades its storage schema on startup; to roll back,
restore the pre-upgrade backup together with add-on 0.1.16. Do not start the old
image against data already opened by the new version.

Hermes 0.23.6 intentionally invalidates older Dashboard login cookies while
adding credential-bound sessions and persistent logout revocation. Sign in
again with the existing username/password in both HA Ingress and the LAN
Dashboard; this does not reset the account, data or plugin pairing.

After startup, check Dashboard sign-in through both HA Ingress and the LAN
port, then inspect `/api/health`: it must report `ok: true`, `version: 0.23.6`
and commit `a6d60eda2aa6d0bf59189a79647ca8e35600a141`. Verify saved model/MCP
settings and an existing conversation before creating a new conversation.
Hermes 0.23.6 moves session storage behind its persistence interface; the
add-on's scoped prompt-cleanup patch follows that implementation and is
checked against the actual candidate image.

Upstream replaced the `agent-browser` CLI and former `browser_*` tools with
`browser_exec`. Update custom skills or scripts that called those old commands
to use the native browser tool. The pinned upstream image already bundles
Chromium; the add-on verifies that it runs as the service account and that its
path stays outside the mounted data directory.

Keep existing Paseo/Omnigent checkouts, credentials and pairing data under
`/opt/data`. Follow the in-place plugin update instructions below if a plugin
update is needed; do not force reinstall to address a core upgrade. The
reviewed host adapter stays at `7b9c88d032672f688c88df222e384ce3bc1af2f2`.
On the rollout owner's selected HA instance, verify Agent Connect recovers its
existing identity, advertises the expected notification capability, accepts
device registration, and can send a notification. Record server acceptance
separately from a notification actually received on an authorized phone.
Mobile permission or phone testing still pending is not completed acceptance.

The native PR checks build an unpublished candidate and compare it to the
latest Stable Release using the Store mock Supervisor. Upgrade hooks verify
synthetic history, old-cookie rejection and same-account reauthentication,
bootstrap secrets, options and
persistent file fixtures. These checks do not establish live HA Ingress,
external account pairing or mobile delivery. The rollout owner selects the HA
test instance and handles live acceptance, merge, publication and Store sync.
Generated Store files must come from the normal release/sync flow.

## Upgrading to add-on 0.1.10 / Hermes 0.22.5

The data mount, add-on options, ports and dashboard credentials are preserved.
Take a Home Assistant backup before upgrading; restore that backup to roll back
upstream database migrations.

Home Assistant's former core integration is now the official `homeassistant`
plugin. Upstream gateway startup detects an existing `HASS_TOKEN`, enabled
`platforms.homeassistant`, or selected Home Assistant toolset and attempts the
catalog migration. It retains `HASS_TOKEN`, `HASS_URL`, platform configuration
and `ha_*` tool names. Automatic installation requires network access and
`security.allow_lazy_installs`; an intentionally removed plugin is not silently
reinstalled after a successful migration.

If the integration is missing after upgrade, open Settings > Plugins and
install/enable **Home Assistant**, or use `hermes plugins install homeassistant`
for the affected profile. Check the plugin's dependency-install result and
connection status. Existing valid credentials can be reused; reconnect or issue
a new Home Assistant token only if the existing credentials no longer work.
Fresh installs should configure this integration explicitly. The HA Supervisor
bootstrap token remains isolated from Hermes and is not an integration token.

MoA is still available as a model provider with named presets (`hermes moa` and
`/moa`); it is no longer a core toolset to enable with `hermes tools enable moa`.
The add-on does not start `hermes mcp serve`; the separately packaged WOOW MCP
bridge continues to use the HTTP gateway API.

OAuth issuer validation now follows upstream. A server that advertises one
issuer but returns another must correct its OAuth metadata or callback, then
be reconnected. The old permissive issuer override is not reapplied.


## Official Hermes Mobile notifications (0.23.6 acceptance)

The [official Mobile guide](https://hermesagent.com/docs/user-guide/mobile)
and [current official catalog](https://github.com/NousResearch/hermes-agent/blob/main/plugin-catalog/hermes-mobile-app-connector.yaml)
describe `hermes-mobile-app-connector` as a default plugin for Hermes 0.23.6+.
The audited catalog entry selects official plugin `2.0.4` at
`104633dfa7e0f3a8e9fe20462ddc7dd3f16c0060`. Default installation depends on
the fetched catalog, lazy-install policy, network access and prior disable or
removal. The frozen core 0.23.6 source catalog itself lacks this entry; do not
infer installation from the core version alone. Check installed/enabled state.
The add-on adds no install override, account, device grant or automatic pairing.

This is separate from Paseo/Agent Connect and Smart's `woowtechPush` protocol.
The connector provides authenticated pairing routes under
`/api/plugins/hermes-mobile-app-connector/` and a send-only `push` platform for
routine/cron and webhook `deliver: push`. Its previews remain encrypted end to
end, with a content-free fallback if preview encryption is unavailable.
See the [pinned connector contract](https://github.com/NousResearch/hermes-official-plugins/blob/104633dfa7e0f3a8e9fe20462ddc7dd3f16c0060/hermes-mobile-app-connector/openapi.yaml).

| Existing add-on entrance | Connector route assessment |
| --- | --- |
| Dashboard `9119` | Native authenticated plugin routes can mount here when installed/enabled. |
| HA Ingress `9120` | nginx forwards `/api/` to that Dashboard; HA's own session/ACL is also required. A phone cannot use an Ingress URL as an unauthenticated tunnel. |
| Gateway API `8642` / webhook `8644` | These are separate APIs, not replacements for the Mobile connector's Dashboard connection. |

Upstream's separate **Webapp** defaults to port `9120`, but is off unless
configured. That port already belongs to HA Ingress in this add-on. Do not
apply the generic Mobile guide's `webapp --port 9120` command inside this
container. Full Mobile/Webapp sign-in and native connection acceptance remains
pending the rollout owner's selected HA instance and app confirmation. This
upgrade does not enable Webapp, add a listener, expose an unauthenticated route,
register a public URL or establish a Nous identity. Any approved remote access
must retain authentication and HTTPS.

For live acceptance, record the installed connector commit, check authenticated
`GET .../setup` and `GET .../pair` through the intended Dashboard/Ingress path,
and retain existing per-profile `plugin-data` in the cold backup. Keep pairing,
preview keys and device tokens private. The phone owner must explicitly perform
notification pairing and grant OS notification permission. Then separately
record a task-owned routine/webhook `deliver: push`, server/relay acceptance,
and the notification actually displayed on the authorized phone. Verify
existing identity after restart/upgrade without re-pairing. A server capability
flag, accepted relay request or generic alert does not prove preview decryption
or phone receipt. Device Access scopes stay ungranted unless separately chosen.

<a id="paseo-remote-plugin-ha-ingress"></a>

## Agent Connect（Paseo 協定）與 Dashboard 重載（0.1.11 起）

附加元件包含 Paseo 的主機介面。插件仍由使用者在 Hermes 的 **Plugins** 頁安裝及啟用，不會因升級附加元件而自動新增插件、開放工具或要求更換模型帳號。

**第 0 步：安裝插件之前先做。** 從 HA 側欄使用 Agent Connect 時，建議下面第 1 步在安裝插件**之前**完成：從側欄**配對**只接受設定好的入口，沒設好會回 403 `ORIGIN_DENIED`。0.1.19 起，即使沒設，也能從 HA 側欄用原生 Plugins 頁的 **Disable**／**Delete** 停止並移除插件（nginx 的 Ingress 證明，見本節最後），不會再「裝了拆不掉」；Agent Connect 頁的 **停止服務** 按鈕要插件 rc.5 以上。0.1.18 以前沒設就安裝會裝得上、拆不掉（處理方法見本節最後）。

- 目前只能填**一個**入口。配對只能從這個入口操作；0.1.19 起從 HA 側欄停用、移除插件不受這個限制。同一台 HA 有區網和遠端（例如 Nabu Casa）兩種開法時，請從填好的那個入口操作。
- 用 port-forward 或通道開 HA 時，填瀏覽器實際使用的來源（轉發後網址列上的協定、主機、埠），不是 HA 本身的位址。
- **仍在 0.1.18 以前、又要用純 http 入口時，一定要先做備份。** 會用純 http 網址操作的話（例如 `http://homeassistant.local:8123`、`http://<HA IP>:8123`，或區網 Dashboard `http://<HA IP>:9119`），安裝插件之前**一定要**先用 HA 的備份功能，做一份只包含此附加元件的部分備份。在 0.1.18 上，從純 http 入口按原生 Disable／Delete，即使來源已設好也會回 403（瀏覽器在純 http 網址上不送 Fetch Metadata 安全標頭，0.1.18 內附的主機介面要求一定要有），目前移除插件只能靠這份備份還原。能用 https 入口（例如 Nabu Casa 或自己的 HTTPS 網域）時，建議改用 https 入口。
- 0.1.19 起仍建議安裝插件前先做一份此附加元件的部分備份。2026-12-23 在 HAOS 測試機以純 http、非 localhost 的 HA 側欄、`paseo_ingress_url` 留空，實測原生 Disable／Delete 與插件 rc.5 的停止服務都成功；https 側欄走同一個證明，沒有另外做實機測試。2026-12-27 在 HAOS 測試機從純 http 的 HA 側欄、`paseo_ingress_url` 留空，以插件 rc.6 候選實按瀏覽器按鈕：0.1.21 的 Agent Connect 停止服務與原生 Disable 都成功、啟動照設計回 403；0.1.20 停止服務成功、啟動 403（原生 Disable 與兩版的 Delete 只用頁面內請求驗到成功，沒按到按鈕）。

1. 更新附加元件並確認啟動正常。若從 HA 側欄使用 Paseo，在此附加元件的「設定」填入 **Paseo 的 Home Assistant 網址**（`paseo_ingress_url`），值是瀏覽器網址列上的協定＋主機＋埠，例如 `https://ha.example.com` 或 `http://homeassistant.local:8123`。這必須是瀏覽器實際開啟 HA 的來源，不含 `/lovelace`、`/api/hassio_ingress/…`、帳密、query 或 fragment。保存後重啟此附加元件一次，再重新整理 HA 頁面。
2. 保留 **儀表板公開網址**（`public_url`）供 LAN 及 MCP OAuth 使用。兩個入口不同時，不要用 HA 網址取代它。僅使用 LAN Dashboard 時可以留空 `paseo_ingress_url`；區網 Dashboard 的來源由儀表板公開網址決定，留空時就是 `http://<HA IP>:9119`。注意區網 Dashboard 是純 http，沒有 nginx 的 Ingress 證明：0.1.19 內附的主機介面接受沒有 Fetch Metadata、但來源與儀表板公開網址完全相同的原生 Disable／Delete（這條路徑沒有實機驗證）；在 0.1.18 上會回 403，移除插件要靠安裝前做的部分備份還原，所以 0.1.18 只用區網 Dashboard 也要先做第 0 步的備份。
3. 進入 Hermes → **Plugins**，在 Git URL or owner/repo 填入 `WOOWTECH/hermes-paseo-plugin`，核對來源及權限提示後安裝並啟用。此版建議插件 `v0.1.5-rc.6`；它的完整 commit 只寫在 [`vendor/paseo/PROVENANCE.json`](https://github.com/WOOWTECH/Woow_ha_hermes_add_on/blob/v0.1.22/hermes/vendor/paseo/PROVENANCE.json) 的 `commit`，以下寫成 `<rc6>`（40 碼完整 SHA，不用 tag）。要可重現地**新安裝**，可在附加元件容器內以 Hermes 服務帳號執行 `hermes plugins install WOOWTECH/hermes-paseo-plugin --ref <rc6> --enable`。0.1.21 以前，在全新 add-on 第一次啟動的頭一分鐘內安裝，插件可能回報已啟用、卡片卻顯示停用，要再按一次 **Enable**（原因：add-on 自己的一次性設定在 Dashboard 起來之後才整份寫回設定檔）；0.1.22 起這個設定改在 Dashboard 啟動之前做完，已修好，不用再補按。既有插件請依下一步保留原 checkout 更新，不要重複安裝或強制替換。來源為公開 GitHub，不需要 GitHub token。此版本固定使用 Paseo runtime `0.11.2-r5-fbfb05455059`（Paseo 仍是 0.11.2）；不要升到與 Hermes 不相容的 `0.17.4`。第一次啟用時 `/opt/data` 要有至少 1536 MiB 可用空間。
4. 更新既有插件時，先由具有附加元件容器 shell 權限的管理者，以同一 Hermes 服務 UID／profile 在原 `/opt/data/plugins/hermes-paseo` 確認 `git status --porcelain --untracked-files=no` 為空，並 `git fetch origin <rc6>`。先確認空間：rc.6 在執行中的 r4 旁邊另裝 r5，r3／r2 一律保留，`df -m /opt/data` 至少要有 **1536 MiB** 可用；不足時準備會回報 `INSUFFICIENT_DISK`（`requiredMiB`／`availableMiB`），舊 daemon 不受影響、插件留在 rc.5，騰出空間後再準備。再將該 SHA 展開到獨立候選來源目錄（例如 `git worktree add --detach <候選路徑> <rc6>`）。保持原 `HERMES_HOME`／profile，以 `{}` 作 stdin 執行候選目錄的 `node bin/control.mjs prepare`，預算 480 秒。**退出碼必須為 0，且 JSON 的 `installed` 必須是布林值 `true`，才可執行原插件的 `/paseo stop`（rc.4／rc.5 啟動的 daemon 由原插件自己的 r4 模組停止）。**準備失敗就保留舊 daemon 繼續服務，不修改其身分、設定或回滾資料。成功停止後，在原 checkout 執行 `git merge --ff-only <rc6>` 並核對完整 SHA，再從 Agent Connect 執行 **重載 Dashboard → 確認重載**及啟動。保留原 `.git/config`、安裝標記與 plugin-data；不要用 `plugins install --force` 替換 checkout。準備成功不等於新 daemon 健康，仍須另驗啟動、原身分及實際對話。
5. 點 **Agent Connect**。啟用後主機會自動啟動 Paseo，首次需下載 runtime，通常約一分鐘，網路慢時更久；請等頁面顯示已啟動再繼續。Hermes 0.23.6 會在第一次使用時自動載入插件後端，通常**不需要重載 Dashboard**。只有頁面持續顯示「外掛 API 尚未載入」時，才在此頁點 **重載 Dashboard → 確認重載**；等頁面恢復，不需進入 PaaS 或重新啟動整台 HA。
6. 待 runtime 下載及啟動完成，產生配對連結，再點 **開啟 Agent Connect**。Paseo 官方介面在新分頁開啟；配對連結具有存取能力，請勿公開貼出。
7. 在官方 Paseo 按 **Connect** 完成配對。全新裝置若顯示 **No projects yet**，先按 **Add project → New directory**，父目錄填 `/opt/data`，按 **Use this parent**，再填自己的專案目錄名稱並按 Enter；也可用 **Search for directory** 選已有目錄。目錄位於 Hermes 主機，不是目前瀏覽器的電腦。
8. 按 **New workspace** 並選定 project，接著選擇 Hermes、已登入且有額度的模型和 Default 模式，輸入訊息再按 **Create**。配對 Online、模型清單可見、實際收到模型回覆是不同檢查；模型帳號仍由 Hermes 管理。

停用或移除插件時，從 Hermes 原生 Plugins 頁操作，主機先停止插件擁有的 Paseo daemon。從 CLI 移除時請先執行 `/paseo stop`。手動停止狀態、配對、模型登入與對話保存在 `/opt/data`，附加元件重啟會保留。原生 `file` 工具集需管理者另行開啟，安裝插件不會自動擴大模型權限。

0.1.19 起，從 HA 側欄（Ingress）開啟時，即使 `paseo_ingress_url` 留空，原生 Plugins 頁的 **Disable** 與 **Delete** 也能停止並移除插件：nginx 的 Ingress 入口（只有 Supervisor 連得到）會在每個請求附上每次啟動重新產生的證明，主機介面核對證明、瀏覽器來源等於 HA 轉送的 `X-Forwarded-Proto://X-Forwarded-Host`，且沒有跨站的 Fetch Metadata，才放行。仍須先登入 Hermes。配對、啟動、設定與重載不受影響，從側欄配對仍要填 `paseo_ingress_url`。證明的標頭名稱是 `X-Forwarded-Woow-Ingress-Proof`：Hermes 核心把側欄請求轉給會員存的遠端 gateway 時，會丟掉所有 `x-forwarded-*` 標頭，所以證明不會離開這台機器。內附的主機介面是插件 `v0.1.5-rc.6` 的 `host/` 原檔（commit 見 `vendor/paseo/PROVENANCE.json`；與 0.1.19–0.1.21 內附的 rc.5 位元組相同），沒有本地修補。Agent Connect 頁的「停止服務」按鈕屬於插件，由會員自己安裝：插件 rc.5 以上涵蓋 https 或 localhost 入口，也認得同一個證明；在插件更新到 rc.5 之前，沒填 `paseo_ingress_url` 的側欄（https 或純 http）按這個按鈕都會回 403，請改用原生 Disable（會先停掉 daemon），或填好 `paseo_ingress_url`。

若配對／重載回報拒絕，先確認 `paseo_ingress_url` 的 scheme、主機與 port 全部符合目前瀏覽器網址，並重新啟動附加元件使設定生效。不要關閉來源驗證或把 ingress token 填進設定。錯誤或缺少模型憑證、額度不足，不會因重載 Dashboard 而修復。

<a id="agent-connect-cannot-remove"></a>

**裝了拆不掉（停止服務、Disable、Delete 都回 `ORIGIN_DENIED`）。** 先把此附加元件更新到 **0.1.19**，從 HA 側欄重新進 Hermes，到 **Plugins** 頁按 **Disable** 再按 **Delete** 即可（不必填 `paseo_ingress_url`；主機會先停掉 Paseo 服務）。要用 Agent Connect 頁的 **停止服務**，把插件更新到 rc.5 以上（此版建議 rc.6）。

仍在 0.1.18 時，原因是 `paseo_ingress_url` 沒填，或填的不是目前瀏覽器使用的入口。0.1.18 只接受設定好的入口，安裝卻不檢查入口。依序處理：

1. 設好來源：照上面第 0 步與第 1 步，把 `paseo_ingress_url` 填成網址列上的協定＋主機＋埠，存檔，重啟此附加元件。區網 Dashboard `http://<HA IP>:9119` 用的是儀表板公開網址（留空時就是這個位址），不必填 `paseo_ingress_url`。
2. 從同一個入口（HA 側欄，或區網 Dashboard）重新進 Hermes，在 Agent Connect 頁按 **停止服務**。手動停止的狀態會保存，附加元件重啟後服務也不會自己再啟動。
3. 移除插件：
   - **https 入口**：到 Hermes 的 **Plugins** 頁，先按 **Disable**，再按 **Delete**。
   - **純 http 入口**（例如 `http://homeassistant.local:8123`，或區網 Dashboard `http://<HA IP>:9119`）：在 0.1.18 上，即使來源已設好，Disable 和 Delete 都會回 403（瀏覽器在純 http 網址上不送 Fetch Metadata 安全標頭，0.1.18 內附的主機介面要求一定要有），所以不要反覆按。改用安裝插件之前做的此附加元件部分備份還原：只還原這個附加元件；備份之後此附加元件新增的資料，例如對話和設定，也會一起回到備份當時。

沒有安裝前備份時，停止服務之後插件會留在 Plugins 頁，但 Paseo 服務已經停止。目前沒有已驗證的介面移除方法；改從 https 入口（把 `paseo_ingress_url` 改成那個 https 來源、重啟後）再按 Disable／Delete 的做法還沒實測。附加元件 0.1.19 已修正經 HA 側欄進來時的這個問題。不要關閉來源驗證，也不要把 ingress token 填進設定。

HA 0.1.11 的實機完整對話驗收使用 rc.4；rc.5 的新增模型檢查已在 PaaS 的插件發起對話中驗證。rc.6 於 2026-10-28 在 HAOS 實機以 Supervisor 及 Plugins 頁相同的 API 驗證安裝、確認重載、移除，以及附加元件重啟後自動恢復；未涵蓋瀏覽器操作、與官方 Paseo 的配對和模型對話，這部分仍以 rc.4 的實機結果為準。rc.9 於 2026-10-30 在同一台 HAOS 實機以相同的 API 驗證：add-on 自 0.1.13 升到 0.1.14（42 秒、state started、選項鍵全部保留、其他 add-on 未受影響），容器換版後**插件自行恢復**（phase 由 installing 回到 running、daemon reachable）；以 commit 安裝 rc.9（Plugins API 的 ref 只接受完整 40 碼 commit SHA，不接受 tag）；確認重載（12–13 秒、generation 更新）；**在 daemon 執行中**從 Plugins API 移除，`paseo.pid` 與 local credential 隨之消失，證實轉接檔在來源被刪除前已停掉 daemon；再安裝並重載後 `/api/plugins/hermes-paseo/status` 的 `originAdoption` 回報 `ORIGIN_CURRENT`。rc.9 未涵蓋的部分與 rc.6 相同。從 Paseo Web 直接建立的對話仍須核對實際模型；若模型不可用，上游可能改用供應商預設模型。

完整插件教學與目前驗收範圍：[Hermes Paseo plugin](https://github.com/WOOWTECH/hermes-paseo-plugin)。


<a id="omnigent-plugin"></a>

## Omnigent 插件（選用）

插件 [`WOOWTECH/hermes-omnigent-plugin`](https://github.com/WOOWTECH/hermes-omnigent-plugin) 讓 Hermes 連到 Omnigent server，並在這台主機上開啟 Omnigent 對話。它**不隨附加元件安裝或升級**，也不會自動啟用，需要時才在 Hermes 的 **Plugins** 頁安裝。

先備妥：可從這台 Home Assistant 連到的 Omnigent server（HTTPS 網址）與帳號、密碼；Hermes 已設好可用的模型與額度；`/opt/data` 有約 1 GB 可用空間。插件目前的 server 契約測試涵蓋 Omnigent 0.16.0、0.19.1、0.20.0；另一個 Woow Omnigent add-on 0.1.18 仍內建 Omnigent 0.12.0，不能把兩個 add-on 配對視為已驗證的組合。

1. 進入 Hermes → **Plugins**，在 Git URL or owner/repo 填入 `WOOWTECH/hermes-omnigent-plugin`，安裝並啟用。要可重現地**新安裝**目前公開的 `0.1.0-rc.21`，可在附加元件容器內以 Hermes 服務帳號執行 `hermes plugins install WOOWTECH/hermes-omnigent-plugin --ref 84e0c41ce91594908a53c91fcff09123ca92f626 --enable`。Hermes 0.22.5 再執行此安裝命令不會更新，而會回報 `already_installed`。來源為公開 GitHub，不需要 token。Hermes 會警告這是未經審核的自訂來源（`Custom (unreviewed) source`），這是非官方目錄來源的一般提示；若另外顯示執行程序的 caution，處理方式同 Agent Connect 一節。
2. 更新既有 Omnigent 時，不可替換 checkout。由具有附加元件容器 shell 權限的管理者以 Hermes 服務帳號進入 `/opt/data/plugins/hermes-omnigent`，確認 `git status --porcelain --untracked-files=no` 沒有輸出，再執行 `git fetch origin 84e0c41ce91594908a53c91fcff09123ca92f626`、`git merge --ff-only FETCH_HEAD`，最後核對 `git rev-parse HEAD` 是同一完整 SHA；接著從 Dashboard 重載並重新整理瀏覽器。這條路徑保留 Omnigent 用 `.git/config` mtime 辨識的安裝身分；`plugins install --force` 會建立新身分，必須重新登入並重新同意直接執行。
3. 此附加元件的 Hermes 0.22.5 會在第一次使用時自動載入插件後端，**不需要重載 Dashboard**。重新整理瀏覽器後開啟插件的配對面板。
4. 在 HAOS 上，配對面板一開始會停在 `SANDBOX_NAMESPACE_UNAVAILABLE`：附加元件的容器不允許插件用來隔離對話的 Bubblewrap 命名空間（其他安裝方式若允許，不會出現這個狀態，也不需勾選）。要繼續，在配對面板勾選 **允許 Hermes 直接執行**。這只讓此插件的 Hermes 原生對話以 `sandbox=none` 執行，沿用這個容器原本的檔案與網路權限；其他引擎的隔離不變。這是明確的授權決定，不是預設值，每次新登入或重新啟用都要重新勾選。
5. 輸入 Server、帳號與密碼。插件接著在 `/opt/data/omnigent-plugin` 建立私有執行環境（uv、Python 與固定的 Omnigent 0.20.0，約 0.5 GB；首次下載在慢速 HAOS 上可能需要數分鐘），連上 server，並要求每個現有引擎都實際回覆才標記為就緒。此容器內通常只有 Hermes 一個引擎，插件不會補裝 Claude Code、Codex 或 Pi。密碼提交後即清除，不寫入對話或插件狀態。

技能驗收：在 Omnigent 中要求 Hermes 明確建立一個只含測試標記的 skill，確認該檔案出現在此附加元件 `/opt/data/skills/`；再開新 Omnigent 對話及 Hermes 原生對話，分別要求調用該 skill，核對回覆中的測試標記。插件必須包含 `skills.create_dir` 指向 profile 的修正才可用此流程驗收；僅有 rc.18 的 `skills.external_dirs` 只能讀取既有技能。測後從 Hermes Skills 頁刪除測試 skill。對話技能異動帳本與主 profile 帳本目前仍分開。

私有執行環境、新對話的轉送進度與 Omnigent 登入 token 都在 `/opt/data/omnigent-plugin`。依上面「Data」一節的規則它會進附加元件備份（含登入 token），備份檔請當成機密保管。0.1.21 起其中 uv 的下載快取 `omnigent-plugin/uv/cache`（約 0.6 GB）不進備份；已安裝的 Omnigent（`omnigent-plugin/uv/tools`）仍在備份裡，還原後不必重新下載，之後若插件要重裝 Omnigent 才會重新下載（需要網路）。

移除：已配對時，先在插件的設定頁按 **取消連結**，再從 Hermes 的 Plugins 頁移除插件。移除**不會**刪除 `/opt/data/omnigent-plugin`，而且移除後附加元件仍在運行時，刪掉該目錄會立刻有幾個小狀態檔被重新建出來（測試時重載 Dashboard 沒有改善，重新啟動附加元件後才停止）。要完全清除：移除插件 → 重新啟動此附加元件 → 刪除 `/opt/data/omnigent-plugin`。

驗證範圍：2026-10-30 在 HAOS 實機（附加元件 0.1.13、Hermes 0.22.5），以 Plugins 頁相同的 API 安裝並啟用插件 v0.1.0-rc.13（commit `bc8c5250`）；當時僅驗證安裝、直接執行授權、私有執行環境建置及移除。後續在 HAOS 18.1／Hermes add-on 0.1.14 上，rc.18 已通過真實對話驗證，測後移除並恢復原狀。**新技能建立後跨對話調用尚未在 HAOS 實機驗證。**完整紀錄見 [Hermes Omnigent plugin](https://github.com/WOOWTECH/hermes-omnigent-plugin/blob/main/docs/commercial-readiness.md)。
