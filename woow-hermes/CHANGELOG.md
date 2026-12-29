## 0.1.24

- Security: the image applies the upstream hermes-agent 1.0.1 security fix (Dashboard) to Hermes 0.23.6. The upstream change is carried unchanged in `patches/upstream-1.0.1-dashboard.diff` (re-based on v0.23.6; only line offsets differ) and applied by `patches/upstream-1.0.1-dashboard.py` in the build. The build fails unless the diff file, both upstream files before the patch (v0.23.6) and both after it have the reviewed SHA-256, and `--check` confirms the result before the patch folder is removed. Updating is recommended.
- CI: new `test/test-upstream-dashboard-patch.py` (unit tests) applies the patch to the v0.23.6 files fetched from GitHub by commit and SHA-256 and refuses made-up, altered, partial and symlinked files; the candidate image job checks the patched files in the built image.
- Agent Connect is unchanged: the add-on recommends plugin `v0.1.5-rc.6` (commit in `vendor/paseo/PROVENANCE.json`) with Paseo runtime `0.11.2-r5-fbfb05455059`; updating an installed plugin needs 1536 MiB free under `/opt/data`, as described for 0.1.22.
- No option, port, permission, architecture or base image change; Hermes stays 0.23.6 with this one upstream fix on top.

## 0.1.23

- Web search runs on fixed packages. ddgs (`web.search_backend: ddgs`, the default the add-on writes since 0.1.22) was pinned at 9.16.0, but its HTTP client `primp` was picked at build time: the published 0.1.21 image has primp 2.0.2, a CI rebuild of the 0.1.22 source on 2026-12-27 got 2.0.3, and a later release build could take anything newer. `deps/ddgs.txt` now pins ddgs 9.16.0 and primp 2.0.2 with the SHA-256 of their wheels, read from the published 0.1.21 image (its primp files equal the wheel's `RECORD`), and the Dockerfile installs exactly that list, hash-checked and without resolving dependencies. What they need besides each other comes from the digest-pinned base image and is listed in `deps/ddgs-base.txt` (click 8.5.0, lxml 6.1.3, the same as in 0.1.21). `deps/check-deps.py` fails the build, and the candidate CI job, when one of these versions differs, a package is installed twice, or one of them needs a package the two files do not pin (for example after a ddgs or base image bump). Search therefore uses the same packages as in 0.1.21.
- The image no longer carries uv's download cache from that install (`/root/.cache/uv`: 85 entries, about 1.7 MB unpacked in 0.1.21; the installed files themselves were shared with it). Nothing read it. This is not the add-on's own `cache/uv` under `/opt/data`, which backups leave out since 0.1.16.
- Backups (behaviour since 0.1.22, not written then): the add-on is backed up cold, so the Supervisor stops it and starts it again. Since the image has a health check, the Supervisor waits at the end of the backup until the add-on is healthy again (the dashboard answers on 9119; it waits at most 120 s) before it leaves the backup state. Each backup therefore ends about 30-90 s later, the time the dashboard takes to start. Before 0.1.22 it counted the add-on as started as soon as the container ran.
- CI: new `test/test-deps-pin.py` (unit tests) checks the Dockerfile install line, the two pin files and `check-deps.py` against made-up package folders, one per kind of drift. New `test/test-deps-image.py` (candidate image) runs `check-deps.py` with the image's Python, starts the `ddgs` command, and runs Hermes' own ddgs search worker as the `hermes` account without a network: it must fail with a DNS/network error as ddgs reports it; an import error, a program error, any exception type name other than ddgs' wrappers and primp's DNS/connect/timeout errors, "No results found.", results or another exit code fail the job (`test/test-deps-image-verdict.py` checks that rule against 46 made-up answers). A second step makes one real search through that worker and only reports the result, since search engines may refuse runner addresses; it writes `LIVE: ok` or `LIVE: fail` into the job summary, which is read before a release. The step writes a `LIVE: fail` line there before the search starts and the check replaces it, so a crash, kill or timeout still leaves `LIVE: fail`.
- Agent Connect is unchanged: the add-on recommends plugin `v0.1.5-rc.6` (commit in `vendor/paseo/PROVENANCE.json`) with Paseo runtime `0.11.2-r5-fbfb05455059`; updating an installed plugin needs 1536 MiB free under `/opt/data`, as described for 0.1.22.
- No option, port, permission, architecture, Hermes core or base image change.

## 0.1.22

- Recommend Agent Connect `v0.1.5-rc.6` with its Paseo runtime `0.11.2-r5-fbfb05455059`. Paseo stays 0.11.2; the runtime only moves `hono` to 4.13.28 and `@hono/node-server` to 2.1.13, which fix [GHSA-fchq-xxfc-3c5m](https://github.com/advisories/GHSA-fchq-xxfc-3c5m) (allowed by rc.5) and later upstream advisories, and the plugin's runtime audit no longer has any exception. The full plugin commit is written once, in `vendor/paseo/PROVENANCE.json`; DOCS and README point there.
- The four bundled host files are byte-identical in rc.5 and rc.6 (same SHA-256 as 0.1.19 to 0.1.21), so the host adapter in the image does not change; only its provenance moves to rc.6.
- Updating an installed plugin to rc.6 prepares r5 next to the running r4 and always keeps r3/r2. The plugin needs at least 1536 MiB free under `/opt/data` while it prepares; with less it reports `INSUFFICIENT_DISK`, the running daemon is not stopped and the plugin stays on rc.5. DOCS gives the check and the order. The runtime stays out of backups.
- CI: new `test/test-paseo-pin.py` reads the pin from GitHub. While `v0.1.5-rc.6` is not tagged only the reviewed candidate is accepted and it must be marked `pre_tag_candidate`; once the tag exists the pin must be the tag's commit and the mark gone. At the pin it compares the host files and plugin version with the bundled ones, and the runtime revision and space figure with what DOCS, README and this entry say. No other file may repeat the commit.
- A plugin installed or enabled in the dashboard in the first minute of a brand-new add-on is no longer turned off again (until now it then had to be enabled once more by hand). The one-time `hermes tools enable` / `hermes plugins enable` step ran after the dashboard was already up, and `tools enable` writes the whole `config.yaml` back without checking for a change made meanwhile, so a dashboard install in that window answered "enabled" and the plugin then stayed disabled (`PLUGIN_DISABLED`, plugin page 404). It now runs in the new start hook `cont-init.d/035-woow-first-config`, before any service starts, once the default plugin install that the start may leave running in the background has finished (the hook waits up to 180 s for it, otherwise leaves the step to the `woow-provision` service as before). Together with the defaults below, the first start of a new add-on takes about a minute longer before the dashboard opens (test Pod: about 90 s instead of about 35 s); later starts skip the hook. If the early step fails, it is logged and the service does it after the start, as before.
- The defaults the add-on sets (`platforms.webhook.enabled: true`, `platforms.webhook.extra.port: 8644` or `WEBHOOK_PORT`, `web.search_backend: ddgs`, `web.extract_backend: parallel`) were not written on Hermes 0.23.6 (add-on 0.1.17 to 0.1.21, same base image; seen on 0.1.20): `hermes config get` prints an "install out of sync (pnpm …)" notice on stderr, and the check read that notice as a value. Both the new start hook and the service now read stdout only. **Members who already have the add-on: the first start of 0.1.22 writes these four values once, for every key that has no value** (a value you set yourself is kept). In practice the webhook receiver also shows as on in the dashboard's Webhooks page and `hermes webhook` (the gateway already ran it from `WEBHOOK_ENABLED`), and web search uses DuckDuckGo and extraction Parallel unless you chose others. This happens before the dashboard starts (stamp `.woow-defaults-v1`, about 25 s once); later starts skip it. The fifth old default, `browser.backend: off`, is dropped: Hermes removed that key with its config v52 (browser_exec is the only browser, nothing reads it), so there is no browser change.
- Slow start and the HA watchdog: the image now has a Docker health check, the same TCP check of port 9119 that `watchdog` in `config.yaml` uses. Until now the Supervisor counted the add-on as started as soon as the container ran and checked 9119 every 120 s, restarting it at the second miss in a row; a start that took 2-4 minutes (2026-12-27 on a machine short of memory: about 140 s) could be restarted in the middle. Now the add-on stays in "startup" until 9119 answers, and the watchdog checks it only after that. A start that never opens 9119 is reported unhealthy after 10 minutes plus 3 minutes of failed checks and the Supervisor still restarts it (watchdog on). Once started nothing changes. While an add-on is in "startup" the Supervisor waits for it at most 120 s at HA boot before it starts add-ons of a later stage (`once`); it logs "Timeout while waiting for app … to start" when it gives up waiting, which is harmless.
- The stop hook (`cont-finish.d/99-woow-state-checkpoint`) also appends one line per stop to `/opt/data/logs/woow-state-checkpoint.log` (time, image version, exit code and its result: written back, skipped and why, or nothing to write back), so it can be checked afterwards that it ran. The file is moved to `.1` past 256 KiB; `logs` is not in backups.
- No option, port, permission, architecture, Hermes core or base image change.

## 0.1.21

- Cold backups no longer carry a `state.db-wal` with content after a stop that a Hermes process did not end cleanly (`os._exit`, SIGKILL). SQLite reads every committed frame of such a WAL, but the PaaS import refuses a backup with one (`hermes-cold-database-required`, 1 of 3 stg backups on 2026-12-26; that backup lost nothing). New stop hook `/etc/cont-finish.d/99-woow-state-checkpoint`: after every service is down, it runs `PRAGMA wal_checkpoint(TRUNCATE)` on the default profile's `state.db` and SQLite removes `-wal`/`-shm` on its final close. It never deletes `-wal`/`-shm` itself and never runs VACUUM or repair.
- It skips, and says why in the log, when any process still holds `state.db`, `-wal` or `-shm` (also a deleted copy of them, including a `-shm` that is no longer on disk), or holds files neither root nor the `hermes` account can inspect; when Hermes logged a quarantine during this run (a replaced database, a deleted WAL generation, structural corruption: Hermes then keeps the files for `hermes sessions recover`); when the database read together with its WAL fails `PRAGMA quick_check`; when Hermes' quarantine lock is held; when the WAL is over 128 MiB or the database with its WAL is over 128 MiB; or when it runs out of time.
- Before every checkpoint it copies `state.db`, `-wal` and `-shm` to `/opt/data/.woow-wal-rescue/routine/latest` (only the last copy is kept; read-only files in a `0700` folder). When it skips because of a quarantine warning or a failed `quick_check`, the copy goes to `.woow-wal-rescue/held` instead; that copy is never replaced, and later stops do not checkpoint until it is removed (see DOCS). The routine copy is left out of backups; a held copy stays in.
- The hook scans `/proc` as root and as `hermes`, and does every file and SQLite step as `hermes`. It stops itself after 3.5 s and starts no checkpoint after 2 s; `S6_KILL_FINISH_MAXTIME=5000` is now set explicitly (unset, s6-overlay 3.2.3.0 puts no limit on `cont-finish.d`). The 60 s stop timeout is unchanged. A new start hook (`cont-init.d/04-woow-state-checkpoint-mark`) only records where `logs/errors.log` ends.
- Backups also leave out Hermes' temporary folder `cache/scratch`, the plugin catalogue cache `cache/plugin-catalog.json` (fetched again when needed), the Agent Connect daemon's `daemon.log` and its rotated logs (`<date>-<time>-<n>-daemon.log`, up to 3 x 10 MB), and the Omnigent plugin's uv download cache `omnigent-plugin/uv/cache` (about 0.6 GB; `**/cache/uv` never matched it). Media under `cache/` (images, audio, documents, videos, screenshots), `models_dev_cache.json`, the daemon's keys, config, server id and log history file, and the installed Omnigent (`omnigent-plugin/uv/tools`) with the plugin's state and login stay.
- Members already on 0.1.16 to 0.1.20 keep backups that may carry a WAL until they update; a reader that replays the WAL on a private copy covers those too.
- No option, port, permission, architecture, Hermes core, base image or bundled Agent Connect host file change (still `v0.1.5-rc.5`, commit `862c154e49e3f43efbfc339aca8b348eb0c3d09e`).

## 0.1.20

- Clearing **MiniMax API key**, **OpenRouter API key** or **GitHub token** now removes it. Up to 0.1.19 an empty option was skipped, so the key written earlier stayed in `/opt/data/.env` and Hermes kept using it after a restart (stg 2026-12-24). Now `03-woow-dotenv` removes the key when the field is empty and `.env` still holds the value the add-on wrote (compared by SHA-256); the log says `removed <KEY>`. A key changed in the dashboard after the add-on wrote it is kept, the log says `kept <KEY>`, and it is deleted in the dashboard. Keys only ever set in the dashboard are not touched.
- On the first start of 0.1.20, a field that was already cleared under 0.1.19 or earlier also removes the key still in `.env`, under the same rule. Revoke the key at the provider as well.
- No option, port, permission, architecture, Hermes core or base image change.

## 0.1.19

- Fix "installs, but cannot be stopped or removed" from the Home Assistant sidebar: with `paseo_ingress_url` empty, the Agent Connect daemon started after install, but native **Disable** and **Delete** of `hermes-paseo` answered `403 ORIGIN_DENIED`, because the browser origin (HA's own) is never the Dashboard public URL. nginx's Ingress server, which only the Supervisor can reach, now sends `X-Forwarded-Woow-Ingress-Proof` with a new 256-bit secret on every proxied request (REST, WebSocket relay, openapi.json, wsclose, pages), replacing any client-sent header of that name. The secret is generated on every start, kept in a `0600` file readable only by the `hermes` account (`HERMES_PASEO_INGRESS_PROOF_FILE`, reserved), and never logged. The `X-Forwarded-` prefix keeps it on this host: Hermes core drops every `x-forwarded-*` request header when it relays a sidebar request to a saved remote gateway or to an agent's API server, so the secret is not forwarded there. The LAN port 9119 is Hermes itself with no proxy in front; its clients cannot know the secret, a wrong proof earns nothing and a repeated proof header is refused (`400`).
- The bundled Paseo host adapter accepts native Disable/Delete when the proof matches (constant-time), the `Origin` equals HA Core's `X-Forwarded-Proto://X-Forwarded-Host`, and Fetch Metadata is absent (plain-HTTP HA) or `same-origin`. A signed-in Hermes session is still required first. Without a valid proof the adapter's own rules below apply. Pairing, start, configuration and reload keep exact origins; `paseo_ingress_url` is still needed to pair from the sidebar.
- Vendor the four host files of the published Agent Connect `v0.1.5-rc.5` (commit `862c154e49e3f43efbfc339aca8b348eb0c3d09e`, released 2026-12-23) byte for byte, with no local patch. Native Disable/Delete also accept a browser-attested same-origin request (`Sec-Fetch-Site: same-origin`, `Sec-Fetch-Mode: cors|same-origin`) whose Origin is not configured, and a plain-HTTP entry without Fetch Metadata whose Origin matches exactly; an empty allow-list without Fetch Metadata is denied. The Ingress proof check is part of rc.5's `dashboard_control.py` and only applies where `HERMES_PASEO_INGRESS_PROOF_FILE` is set, so Podman, k3s and PaaS hosts keep the rule above unchanged. The other three host files are byte-identical to rc.4.
- Agent Connect's own **Stop service** button (`/api/plugins/hermes-paseo/stop`) is plugin code that members install themselves. Plugin `v0.1.5-rc.5` covers HTTPS/localhost sidebars and reads the same Ingress proof for a plain-HTTP sidebar; until a member updates the plugin to rc.5, any sidebar (HTTPS or plain HTTP) without `paseo_ingress_url` gets `403` there. Use native Disable, which stops the daemon first, or set `paseo_ingress_url`.
- Backups leave out the Paseo runtime of Agent Connect (`plugin-data/hermes-paseo/runtime`, about 540 MB of `node_modules`). Its `node_modules/.bin` links made the PaaS import refuse the whole backup (`unsafe-entry`) for every member who had installed the plugin, whether it was still installed or already deleted (Hermes keeps `plugin-data` when a plugin is deleted). The plugin installs the runtime again on its next start, which needs network access; its state, pairing keys, daemon identity and settings next to the runtime stay in the backup, and so does the plugin itself (`plugins/hermes-paseo`, including its `runtime/` lockfile). Backups made before this version still carry the runtime: make a new backup after updating. `test/test-backup-exclude-contract.py` replays Supervisor 2026.12.4's matching on the names in a real backup (a test HA machine, 21 links): the runtime and every link below it are left out, nothing else under `plugin-data` or `plugins/hermes-paseo` is. On 2026-12-23 the candidate image was tried on a Home Assistant OS test machine (2026.12.2, Supervisor 2026.12.4): two partial backups, one after the plugin was deleted and one with the rc.5 candidate installed, held 0 runtime entries and 0 links (6.1 MB and 7.4 MB).
- Candidate CI checks the proof files and modes in the booted image, that nginx loads the proof, that every proxied location sends exactly the real proof and drops a forged one, and, with the image's own Hermes core, that a relayed request to another gateway carries no proof. No option, port, permission, architecture, Hermes core or base image change.

## 0.1.18

- Adopt the exact four canonical Agent Connect host files from published `v0.1.5-rc.4`, commit `1636226611225372090017deb583e4c3c9607bc8`. The launcher now preserves native `--run-module` forwarding and activates `hermes_bootstrap` before importing Dashboard dependencies. The other three host files are byte-identical to the previous adapter. Hermes core remains 0.23.6 at the existing pinned image digest.
- Exercise the actual installed launcher aliases in the immutable published 0.1.17 image as a negative control and the candidate as a positive control, with real Python module execution and Dashboard import-order traces. Keep normal s6/UID/token, approval, ownership and storage gates; add the same positive launcher check to native image publication.
- Verify 0.1.17 to 0.1.18 retains the existing Dashboard cookie and account without re-login, along with history, options, secrets and persistent files. The earlier 0.1.16 to 0.1.17 cookie invalidation was specific to that core upgrade.
- Recommend Agent Connect rc.4 at its full commit SHA and runtime `0.11.2-r4-6ed7631fdc1b`. For existing plugins, prepare the reviewed candidate runtime successfully before stopping the old daemon, then update the original checkout in place without force. Keep r3/r2 rollback data. The add-on does not install or update optional plugins, grant pairing access or add a listener.

## 0.1.17

- Upgrade Hermes core from 0.22.5 to stable **0.23.6**, commit `a6d60eda2aa6d0bf59189a79647ca8e35600a141`, pinned to upstream index digest `sha256:0baca7f8fc79c3cac0b06d3537e8d2e98b5ee1283f2d7d73a763d42cabfa579b`. The amd64 image manifest is `sha256:1baa7699ef3578af3292b740558f413459adb486b546192367da782877e7d547`. Build-time checks verify the image's install stamp and runtime version against that commit.
- Port session-scoped prompt cleanup to the new SQLite storage implementation. Keep retirement fences, transaction rollback, delegate and conversation lineage behavior, shared prompts and tool-name references. Unknown or partially patched sources fail the build.
- Seed the gateway as running on a fresh volume through upstream's first-boot-only `HERMES_GATEWAY_BOOTSTRAP_STATE` contract. Existing saved stop/run intent remains authoritative. Check the actual nested s6 gateway service without weakening process/UID/token checks.
- Follow upstream's native `browser_exec` tool and bundled, hash-checked Chromium. The removed `agent-browser` package/CLI is not installed; update custom skills/scripts that invoked it to the native browser tool. Verify the baked browser works as the non-root service account and stays outside the HA data mount.
- Follow upstream's canonical MCP OAuth and approval module paths; retain issuer/state validation, unattended denial, Supervisor-token isolation, restored-volume ownership repair, Ingress handling and the reviewed Paseo host adapter.
- Allow the unprivileged gateway supervisor to read addon-managed s6 environment entries using group-only read permission. Supervisor tokens are removed before services start.
- Add Store upgrade hooks that import synthetic history on the latest Stable image and verify it on the candidate, together with the same Dashboard account identity, bootstrap secrets, Supervisor options and persistent skill/memory/plugin-data fixtures. Upstream intentionally invalidates old Dashboard cookies when introducing credential-bound, revocable sessions: sign in again with the existing credentials. Candidate CI also exercises the real 0.23.6 storage schema and transactions.
- Document official Hermes Mobile connector/default-catalog behavior, authenticated Dashboard/Ingress plugin routes, the separate Webapp/Ingress port-9120 conflict, `deliver: push` and phone/preview acceptance. No new listener, identity, grant or pairing is configured.
- Take a Home Assistant cold backup before upgrading; rollback requires restoring that backup with the prior add-on image after storage migrations. Keep existing plugin checkouts and their data; plugin updates, actual pairing continuity, model replies and mobile notification delivery require separate acceptance on the rollout owner's selected HA instance. See DOCS. This release does not install or replace optional plugins.

## 0.1.16

- Backups no longer carry what the add-on can get back by itself: uv's download cache (`cache/uv`), the dependency environments of an install generation (`installs/*/environments`) and the state file that points at them (`installs/*/facts.json`). A backup of a long-used add-on dropped from 1,118 MB to 34.5 MB in a test on 2026-12-19; the PaaS restore reader refuses add-on backups that inflate past 1 GiB, so the old size could not be imported there.
- After a restore, the first start seeds the uv cache again from the image (about 770 MB) and uses the dependency environment built into the image (`[stage2] dependency environment: base`). The state file is left out with the environments on purpose: with only the environments removed, the first start logged `dependency refresh failed ... uv.lock: No such file`, and later starts reported `current` although the image's environment was in use.
- With the environment from the image, every start prints `install out of sync (venv: out of sync with uv.lock)` a few times. It is a notice from Hermes' own check and does not stop the start. Python packages added after the installation (optional provider extras, plugin dependencies) are not in the backup; they are installed again when they are needed, which needs network access.
- Tested on 2026-12-19 on a fresh Home Assistant OS machine with the 0.1.14 image and a real backup filtered by these rules. Without the state file (what this version ships): restore of the add-on 35 s with the image already present, no `dependency refresh failed`, dashboard ready in about 30 s, sign-in works. With the state file still in (the earlier variant): restore 243 s including about 170 s of image pull, dashboard ready after about 2.5 minutes, and chat, web search and the plugin list (64 plugins, none in error) worked. Not tested: chat and plugins without the state file, plugins that install their own Python dependencies, and a backup made by a running 0.1.16 itself.
- A restored add-on starts with the options stored in the backup, including the dashboard password, the Gateway API key and the webhook secret. Change them after restoring a backup on another machine. DOCS says so.
- No add-on option, port, architecture, image content or data migration changes. Backups made by earlier versions restore as before.

## 0.1.15

- Refresh the reviewed Paseo host-adapter provenance to `v0.1.5-rc.3` at exact commit `7b9c88d032672f688c88df222e384ce3bc1af2f2`. The four packaged host files are byte-identical to 0.1.14; the add-on still does not bundle, install, enable, update, pair or configure the separately managed plugin.
- Document reproducible optional installs for Paseo `v0.1.5-rc.3` and Omnigent `v0.1.0-rc.21` at their released full commit SHAs. Hermes 0.22.5 returns `already_installed` instead of updating an existing plugin with the same non-force install command, so exact updates now use a clean in-place `git fetch` plus `git merge --ff-only`, followed by Dashboard reload. Omnigent is never updated by replacing its checkout.
- Keep Paseo on the plugin's Hermes-compatible runtime `0.11.2-r3-523d451cc096`; do not upgrade it to incompatible runtime `0.17.4`. No add-on option, port, architecture, credential, login, history or data migration changes.

## 0.1.14

- Refresh the bundled Paseo host adapter to plugin `v0.1.4-rc.9`. Only `dashboard_control.py` changes: an unset or malformed Dashboard public URL used to be swallowed into an empty accepted-origin set, so a browser request got `ORIGIN_DENIED` — blaming the caller for the host's own configuration — while a request carrying no `Origin` header at all was never compared against anything. Both now answer `503 INVALID_DASHBOARD_ORIGIN`.
- Fix a state the add-on could not leave: the adapter installs the middleware that stops the Paseo daemon before a native disable or removal, and it used that same empty set to check the request origin. With the public URL unset or malformed, Hermes could no longer disable or remove the plugin at all — the recovery action was gated on the thing that was broken. Turning the plugin off no longer requires a usable origin configuration; a verified native session and same-origin fetch metadata still gate it. A malformed `paseo_ingress_url` stays closed on every route.
- DOCS and README now recommend plugin `v0.1.4-rc.9`.
- No add-on option, port, architecture or data migration changes. `profile_lifecycle.py`, `resource_limits.py` and the `hermes` shim are byte-identical to 0.1.13.

## 0.1.13

- Documentation and provenance only. The Paseo section of DOCS and the README now recommend plugin `v0.1.4-rc.6`, and the bundled host adapter provenance identifies the rc.6 source commit. The four packaged host files are byte-identical to 0.1.12; the add-on does not install or update the separately managed plugin.
- Explain when the Dashboard reload is needed: Hermes 0.22.5 loads a newly installed plugin's backend on first use, so the reload is normally unnecessary. Reload only if the Paseo page keeps showing that the plugin API is not loaded. DOCS also records what the rc.6 HAOS verification covered.
- No code, add-on option, port or data migration changes.

## 0.1.12

- Refresh the bundled Paseo host adapter provenance to plugin v0.1.4-rc.5. The four packaged host files are byte-identical to 0.1.11; the add-on does not install or update the separately managed plugin.
- Document the current plugin release, its Hermes model selection guard, and the remaining direct Paseo Web model-verification limit. No add-on configuration or data migration is needed.

## 0.1.11

- Include the reviewed Paseo Dashboard adapter: an enabled Paseo plugin can reload the Dashboard from Hermes, recover after restart, and stop its owned daemon before native Web disable/removal.
- Add optional `paseo_ingress_url` for the exact Home Assistant browser origin. The existing public Dashboard URL, LAN/OAuth behavior and login remain in place; foreign origins are still rejected.
- Preserve native plugin installation and explicit enablement; the add-on does not install the Paseo plugin or grant extra agent file tools automatically.
- Existing ports, architecture, user configuration and persistent data remain compatible. Use the updated Hermes Paseo plugin for HA Ingress support; see DOCS.

## 0.1.10

- Upgrade Hermes Agent to stable **v0.22.5**, commit `bf0203a794a07aac3ff764972ab9087baa4e4f4e`, using the immutable upstream image digest `sha256:9c5561579f3ffdf333401797094ac3a743738d6c25d40f4331c7bf77b694238d`.
- Adapt HA ingress to upstream's native prefix-aware login and OAuth flow; keep chunk loading, configuration links, isolated ingress cookies and WebSocket relay support.
- Preserve Supervisor-token isolation across exec boundaries, restored-volume ownership repair and session-scoped prompt cleanup, including the new local conversation lineage.
- Use upstream's unattended approval fixes and verify them against the built image. Keep application code root-owned and install the browser CLI through upstream's pinned package manager outside the HA data mount. Validate the CLI as the non-root runtime user.
- Fresh installs no longer try to enable the removed `moa` and `homeassistant` core toolsets. MoA remains available through its model-provider presets. Existing Home Assistant integrations are migrated to the official `homeassistant` plugin at gateway startup when lazy installs and network access permit; `HASS_TOKEN`, `HASS_URL` and platform settings remain unchanged. If migration cannot run, install/enable the plugin in Settings > Plugins or run `hermes plugins install homeassistant`; reconnect only if the saved credentials are invalid. See DOCS for recovery.
- Remove the legacy permissive OAuth issuer override. A server returning a different issuer must correct its OAuth metadata or callback; Hermes now keeps upstream validation. Reconnect affected integrations after correcting the server.
- Ports, architecture, add-on options, persistent data mount and HA login credentials remain unchanged. Take a Home Assistant backup before upgrading; restoring it is the rollback path after upstream database migrations.

# Changelog

## 0.1.9

- Fix: Hermes now starts after a Home Assistant cold backup restore. Supervisor
  restores private application directories (such as `platforms` and `plugins`)
  as root; startup now repairs ownership on the add-on's own `/opt/data` volume
  before dropping privileges. Modes are preserved, symlinks and nested mounts are
  skipped, and hardlinked files are refused.
- Add a real-image regression for the restore repair to candidate CI.
- Keep the pinned Hermes base and existing add-on configuration contract.

## Unreleased

- Repair ownership of the dedicated Home Assistant application volume after a
  Supervisor restore, before starting Hermes. This prevents restored private
  `platforms`, `plugins`, and `backups` directories from blocking startup.
- Preserve ordinary file permissions and exclude symlinks and nested mounts;
  refuse ownership changes to hardlinked files.

## 0.1.8

- Fix: deleting a session or an exact batch now reclaims only prompt records
  referenced by those deleted sessions and their existing delegate cascade.
  Shared prompts and unrelated unreferenced prompts remain intact.
- Keep existing deletion counts, branch handling and transaction rollback
  behavior. Add regressions for shared references, absent sessions and failures.
- Keep the pinned Hermes base and existing add-on configuration contract.

## 0.1.7

- Security: clear Supervisor token variables at the Hermes exec shim and main-wrapper
  handoff, including after s6 environment rehydration. Normal add-on initialization
  still uses the Supervisor API before removing its token environment files.
- CI: gate releases on synthetic real-image/s6 boot and exec UID/token smoke tests.
  This is environment hardening, not isolation from arbitrary root execution or a
  change to provider routing, model access, or tool policy.

## 0.1.6

- Security: dangerous commands from scheduled jobs, the OpenAI-compatible API and webhooks are
  refused, as `approvals.cron_mode` / `approvals.unattended_mode` (deny) say. Upstream Hermes
  auto-approved them through smart approval, because its gateway runs in ask mode.
- The agent's web page extraction works: search stays on DuckDuckGo, extraction uses Parallel
  (both keyless). It used to fail with "ddgs is a search-only backend".
- The browser tool works: it drives the image's Chromium through agent-browser, now preinstalled
  instead of downloaded into `/opt/data/.npm` on first use.
- Swagger (`/docs`) in the sidebar shows request URLs and curl commands with the ingress prefix.
- DOCS: where MCP OAuth sign-in and webhook senders need the public URLs.
- The image's `io.woowtech.hermes.base` label names the Hermes base image.

## 0.1.5

- Prebuilt image on GHCR (`ghcr.io/woowtech/woow-ha-hermes-amd64`): installs and updates pull it
  instead of building on the Home Assistant host, which took about 23 minutes.
- The official Hermes app icon as the add-on icon and logo.
- Listed in the WOOWTECH add-on store (Woow_HA_App_Store).

## 0.1.4

- Reloading the Home Assistant page (F5) keeps the sidebar on the page you were on, as a reload
  does on the LAN port. It used to return to Sessions.
- DOCS: keep a long random dashboard password (Hermes' login attempt limit can be sidestepped on
  the LAN port).

## 0.1.3

- The sidebar chat now ends the same way as on the LAN port. HA ingress turns every WebSocket
  close into a clean 1000, so a chat taken over by another tab, or whose agent exited, showed
  "[session ended (code 1000)]", and the chat and live feeds did not reconnect after an add-on
  restart. A small relay in the add-on records how Hermes closed each ingress WebSocket, and the
  sidebar page restores that code.
- The agent keeps Hermes' default approval settings. The podman stack's approval policy (no
  approvals, cron yolo) never actually took effect on this Hermes version; the dead code that
  looked like it applied it is removed, and the docs now describe the real behaviour.

## 0.1.2

- Fix: `platforms.webhook` was never written to config.yaml in 0.1.1, so the Webhooks page still
  showed the receiver as disabled.

## 0.1.1

- Sidebar and LAN port keep separate Hermes sessions: a login on `http://<ha-ip>:9119` no longer
  logs the sidebar in, and logging out of one no longer affects the other.
- Session export and Swagger "Try it out" now work in the sidebar.
- The Webhooks page shows the receiver as enabled (`platforms.webhook` is written to config.yaml
  on first start).
- Login page favicon loads inside the sidebar.

## 0.1.0

- First release: Hermes Agent v2026.8.31 (dashboard 0.21.0) with the Woow_podman_hermes `slim`
  additions, dashboard in the HA sidebar through Ingress, LAN ports 8642/9119/8644.
