# Architecture

## Process model

This add-on layers on `ghcr.io/hassio-addons/vscode/{amd64,aarch64}:7.2.0` and adds exactly one node to its s6-rc service graph. The services remain upstream; the image changes one assignment in the upstream `code-server/run` script so `CLAUDE_CONFIG_DIR=/data/pi-agent/claude` reaches the IDE and its extension host, and (since 0.1.21) adds one `--log` option after its `--disable-update-check` line so `log_level` also sets code-server's own log level (`woow-code-server-log-level` maps bashio's levels to code-server's). The Dockerfile verifies the exact upstream lines before patching them.

```
                    ┌──────────────┐
                    │  init-woow   │  (new, oneshot)
                    └──────┬───────┘
                           │ dependencies.d edges added by this add-on
              ┌────────────┴───────────────┐
              ▼                            ▼
    ┌──────────────────┐            ┌───────────┐
    │ init-code-server │            │ init-user │ (upstream oneshot:
    └────────┬─────────┘            └─────┬─────┘  packages, init_commands)
             └──────────────┬─────────────┘
                            ▼
                     ┌─────────────┐
                     │ code-server │ (longrun)
                     └─────────────┘
```

`init-woow` is wired as a dependency of `init-code-server` via a marker file at `rootfs/etc/s6-overlay/s6-rc.d/init-code-server/dependencies.d/init-woow` — s6-rc runs it to completion before `init-code-server` starts. This ordering is load-bearing: `init-code-server` calls `bashio::exit.nok` if the configured `config_path` directory does not already exist, and `init-woow` is what creates it.

A second marker, `rootfs/etc/s6-overlay/s6-rc.d/init-user/dependencies.d/init-woow`, holds upstream's `init-user` until `init-woow` has finished. `init-user` (upstream addon-vscode 7.2.0, depends only on `base`) writes under `/data` (`.ssh`, `.zsh_history`, `git`, `claude`) and runs the user's `packages` and `init_commands` as root; without the marker nothing ordered it against `init-woow`, so it could run in parallel with `init-woow`'s reset checks and seeding (inferred from s6-rc's dependency semantics and upstream's `dependencies.d` files, not observed on a running add-on). Consequences: `init-user` now reads the environment `init-woow` publishes, including the `env_vars` entries (step 1) and, in step 8, `PI_*`, `CLAUDE_CONFIG_DIR`, `CODEX_HOME`, `DISABLE_AUTOUPDATER` and `ANTHROPIC_API_KEY` when configured, which is not a new privilege (code-server's terminals get the same values) but is a behaviour change; user commands that relied on running before `init-woow` now run after it; and when `init-woow` fails they do not run at all (`init-user` was not started in the built-image run described in step 9), which also means `init_commands` cannot be used to recover from a stopped start.

`experiments/reset-safety/test_writer_contract.py` checks this graph against a hard-coded table of the upstream services, pinned to addon-vscode `8549c138` (v7.2.0) and debian-base `c25a5862` (v9.5.0). It reads only this repository and does not notice an upstream change behind the same `7.2.0` tag (the image is pinned by tag, not digest). A separate check in the same file fails when `build.yaml` names a different base image; the table must then be re-derived from the new upstream sources.

**s6 bundle membership.** This base image (`hassio-addons/vscode:7.2.0`) does **not** ship a `/etc/s6-overlay/s6-rc.d/user/contents.d/` directory — verified empirically by inspecting the built image. Its s6-overlay version (3.2.3.2) instead uses the `/etc/s6-overlay/user-bundles.d/user/contents.d/` overlay mechanism, which is what actually holds the markers for `code-server`, `init-code-server`, `init-user`, `init-mysql`, `init-mosquitto`. `init-woow` and `nginx-direct` are added there, not under `s6-rc.d/user/contents.d/` (a different base image's convention — do not copy that path blindly onto a different base without checking first, the way this add-on's own recon initially assumed).

## What `init-woow` does, in order

1. Log level, timezone, `env_vars` — same idioms as the sibling `Woow_ha_pi_agent_add_on`'s `pi-web/run` (the `${SUPERVISOR_TOKEN:-}` guard under `set -u`, the `[A-Za-z_][A-Za-z0-9_]*` name validation).
2. Read `ingress_panel` from the Supervisor API (`/addons/self/info`) and POST `{"ingress_panel": true}` only when it is false (`/usr/local/bin/woow-ingress-panel`) — auto-enables the sidebar entry once. A POST while the panel is already on makes HA Core log `Overwriting panel` at ERROR (pipeline #279). If the info call fails, nothing is sent.
3. `reset_pi_state` (`/usr/local/bin/woow-reset-pi-state`): since 0.1.22 no reset is performed. An enabled, invalid or unavailable option, and an existing or inaccessible receipt, make `init-woow` exit non-zero, which stops startup for review (step 9 says what was verified on a built image). The helper does not delete files or call the Supervisor.
4. Create `config_path` (default `/share/projects`) and seed a `pi` task into its `.vscode/tasks.json` if none exists — the F1 webview fallback.
5. Run `pi-seed` (shared byte-for-byte with the podman package and the k3s chart) to materialise `/data/pi-agent` from `/opt/pi-agent-skel`.
6. Bridge `$HOME/.pi/agent/skills` ↔ `$PI_CODING_AGENT_DIR/skills` (the same HOME-relative-vs-env-relative trap `Woow_ha_pi_agent_add_on` documents) and symlink `/root/.pi` at the seeded store.
7. Merge the 6 required `settings.json` keys (see `PARITY_CONTRACT.md` §2.5) into `/data/vscode/User/settings.json` with `jq -S '. * $acp[0]'` — idempotent, preserves unrelated user edits, and works even after upstream's own default-settings copy runs (see below).
8. Write `PI_AGENT_DATA_DIR`, `PI_CODING_AGENT_DIR`, `PI_TELEMETRY`, `PI_SKIP_VERSION_CHECK` into `/run/s6/container_environment/` — the s6-overlay v3 mechanism for publishing env to every later `with-contenv` service. Verified end-to-end: both the `code-server` process and its extension-host child process carry these in their real `/proc/<pid>/environ`.
9. Run the reset check once more as the last step. What it can notice during this start is the receipt: one that appears before it, or a lookup error, makes `init-woow` exit non-zero. The option arm is not a mid-start detector: `bashio::config` serves the options from bashio's `/tmp/.bashio` cache (bashio v0.19.0 = `9762129f`, the version debian-base v9.5.0 installs, `lib/apps.sh:644-674`, no expiry; read from source, the built image was not inspected), which step 1's first `bashio::config` call fills at the latest, before the first check (upstream's `base-app-log-level` may fill it earlier; that order was not verified), and nothing in `init-woow` flushes, so checks 2 and 3 see the value check 1 saw. What follows a failed check was verified on CI-built amd64 images with the same content, in two runs of #42's job `Reset stop path (built amd64 image)`, under the WOOW App Store upgrade test's mock Supervisor. [Run 48812997991](https://github.com/WOOWTECH/Woow_ha_code_server_add_on/actions/runs/48812997991) (S0–S3, fresh data) built its image from the add-on files of commit `911384b` (revision label `6d9f6ab`: `911384b` merged with #42's `788b97c`, which changes only `.github/workflows/build.yml` and `tests/stop-path/`). [Run 48830542060](https://github.com/WOOWTECH/Woow_ha_code_server_add_on/actions/runs/48830542060) (S1b and S2b, pre-seeded data; it also repeated S0–S3 with the same verdicts) is a repeat run on the same image content, not an independent rebuild: its build checked out `0b01de5` (revision label `ce6267e`: `0b01de5` merged with #42's `350f6c8`, which again changes only those CI files), `0b01de5` equals `911384b` in everything the image is built from, and every layer of its image came from the first run's build cache (the first run had built the `COPY rootfs/ /` layer and the two steps after it; both images record the same creation time, and their revision labels differ). In both images `init-woow` and `woow-reset-pi-state` have the same sha256 as in `911384b` and `0b01de5`; from `0aaf1fd` on, `init-woow` differs from them only in step 9's own comment block, directly above the final `check_reset_guard` call; from `858227e` on, the helper differs from them only in the text of two stop messages (the option-on message and the receipt/unknown message each end with one more sentence, a pointer to DOCS.md's "Recovering from a stopped start"), so the images logged the earlier wording; its branches and exit codes are unchanged. On fresh data, with a receipt present, with `reset_pi_state` true, and with a receipt lookup error (ENOTDIR, through the helper's `WOOW_RESET_RECEIPT` path), `init-woow` exited 1 at the first check and s6-rc logged that it was unable to start `init-woow`; the services that depend on it (`init-code-server` and so `code-server`, `init-user`, `woow-connectors`) were not started; `nginx-direct`, `init-mysql` and `init-mosquitto`, which do not depend on it, started and were then stopped; and the container stopped (exit 1, about 3 s after it started; the image sets `S6_BEHAVIOUR_IF_STAGE2_FAILS=2`). None of the paths that startup writes after the first check existed, and the receipt was unchanged. With `/data/pi-agent` and `/data/claude` pre-seeded with known files (12 entries: six files and six directories, the two roots included), a start stopped at the first check by a receipt (S1b) or by `reset_pi_state` true (S2b) left every seeded entry unchanged (type, each file's sha256, size, mode, owner, inode and mtime, listed before `docker run` and after the container stopped), added nothing inside the seeded trees and wrote none of the other paths; the S1b receipt was unchanged and S2b left no receipt. Not verified: the real Supervisor (whether its watchdog restarts a stopped add-on; the HA UI), a real Home Assistant, the aarch64 image at runtime, a receipt that first appears at this third (final) check on a built image (tested only on synthetic files), other lookup errors and receipt forms (EIO, EACCES, a symlink or a directory as the receipt; tested only on synthetic files), the real bashio options cache during a start, other data of a real install (the pre-seeded run used a few known files, not what a real install holds), a seeded entry deleted and re-created with identical metadata during the start (the listings before and after would not show it), an upgrade on 0.1.21 data with a receipt in place (the stop check is the same, but this was not run), and the image the release builds after the merge (built from the merged tree, which may also contain other pull requests merged before this one, such as #40; #37, already merged into this branch, renames only a translation file, which is not part of the image). It detects, it does not lock: the writes of steps 4–8 stay, and a receipt created after this check is seen by the next start's first check.
10. `nginx-direct` (a separate, always-enabled longrun) self-gates on `direct_password` at its own startup rather than being toggled by `init-woow` — s6-rc compiles its bundle membership once per boot, so a service disabled this boot cannot be enabled again until the next one. Idling (`sleep infinity`) when off costs nothing.

## Why settings.json merge order is safe

`init-woow` runs **before** `init-code-server`. Trace through what happens on a fresh install:

1. `init-woow` creates `/data/vscode/User/settings.json` (copying upstream's own default if present, else `{}`) and merges in the 6 required keys.
2. `init-code-server` then checks `bashio::fs.file_exists '/data/vscode/User/settings.json'` — **true**, since step 1 already created it — so it does **not** overwrite it with the bare default.
3. `init-code-server`'s hash-upgrade check computes the file's sha512 and compares it against 14 known "this is still the untouched default" hashes. Since the file already carries our merged ACP keys, its hash will not match any of them, so this check is also a no-op.

Net effect: our merge always wins, upstream's default-settings logic never fires after the first boot, and a user's own edits to `settings.json` (anything outside the 6 required keys) survive every restart.

## Why there is no nginx, and must never be a `serviceWorker.register` shim

The upstream vscode image ships **no nginx at all** (verified: `/etc/nginx` does not exist in the base image before this add-on installs it) — HA Supervisor ingress talks to code-server's own HTTP server directly. The sibling `Woow_ha_pi_agent_add_on` add-on, by contrast, fronts its Next.js app with an nginx that does response-body rewriting: an `</head>` shim that **replaces `navigator.serviceWorker.register` with a fake stub**, needed there because that app's own client-side router breaks under a path-prefixed ingress URL.

**That pattern must never be copied here.** code-server does not need it — it already emits every asset, webview, and ServiceWorker URL as relative to wherever it's mounted (`data-settings='{"base":"."}'`), so the ingress prefix is transparent to it. Stubbing `serviceWorker.register` would not fix a problem code-server has; it would **create** one, by preventing the ACP chat webview's own ServiceWorker from ever registering. The only nginx in this add-on (`nginx-direct`) does pure `proxy_pass` + `auth_basic` + WebSocket-upgrade headers, no `sub_filter`, no body rewriting, and is off by default.

## Persistent state

| Path | What | Backed up |
|---|---|---|
| `/data/pi-agent` | pi's entire state (see DOCS.md) | yes, minus `models-store.json` and `*.jsonl.tmp` |
| `/data/vscode` | code-server's IDE settings/extensions/workbench state | yes, minus `logs/` and `CachedProfilesData/` |
| `config_path` (default `/share/projects`) | the actual workspace | governed by whatever backs up `/share` |

## Versioning discipline

`PI_CODING_AGENT_VERSION`, `PI_ACP_VERSION`, `ACP_CLIENT_VERSION` are pinned build args, matching `PARITY_CONTRACT.md`. Bump all three WOOWTECH code-server repos (this one, the podman package, the k3s chart) in the same PR set — see the contract for why (pi's session/skill/model schema must not drift between what each deployment's own build ships).

## Where to look when something breaks

| Symptom | Look here |
|---|---|
| Add-on won't start / immediately unhealthy | `ha addons logs woow_ha_code_server` — check for `init-woow` errors before `code-server` even attempts to start |
| `config_path does not exist` fatal from `init-code-server` | `init-woow` didn't run, or the dependency marker is missing — check `rootfs/etc/s6-overlay/s6-rc.d/init-code-server/dependencies.d/init-woow` exists in the built image |
| Terminal `pi` prompts for login even after `pi login` in the chat panel | Check `/run/s6/container_environment/PI_CODING_AGENT_DIR` inside the container, and confirm the shell session's parent went through `with-contenv` |
| ACP sidebar icon never appears | `settings.json`'s `security.workspace.trust.*` keys — verify with `tests/smoke-parity.sh` |
| Chat webview blank | Follow the F1/F2 ladder in DOCS.md; check for `SecurityError`/`ServiceWorker` in the browser console per `tests/smoke-acp-webview.md` |
| `reset_pi_state` blocks startup | The option or a receipt left by an earlier reset requires review. The add-on log shows a `reset_pi_state:` line with the reason, then `init-woow: start stopped for review by the reset_pi_state check …` and s6-rc's `unable to start service init-woow: command exited 1`, after which the container stops (as on the built image in step 9). Since 0.1.22 the reset no longer removes files, clears receipts or saves the add-on's options (step 2 of `init-woow` can still POST `ingress_panel` to the Supervisor before the first check), and the add-on has no way yet to clear a receipt; a receipt kept from 0.1.21 is expected to stop every start, also with the option off (an upgrade on 0.1.21 data with a receipt was not run). DOCS.md's "Before updating from 0.1.21" and "Recovering from a stopped start" say what to do; the helper's option-on and receipt/unknown messages point to the latter. |
| `packages` / `init_commands` never ran | `init-user` waits for `init-woow` (`rootfs/etc/s6-overlay/s6-rc.d/init-user/dependencies.d/init-woow`); look for an `init-woow` error, such as a failed reset check |
