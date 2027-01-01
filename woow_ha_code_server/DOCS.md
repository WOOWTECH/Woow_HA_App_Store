# Woow Code Server

## What it is

A Home Assistant Supervisor add-on that layers the [pi coding agent](https://github.com/earendil-works/pi), [pi-acp](https://www.npmjs.com/package/pi-acp), and the [ACP Client](https://open-vsx.org/extension/formulahendry/acp-client) chat sidebar onto the Home Assistant Community App Store's [Studio Code Server](https://github.com/hassio-addons/addon-vscode) (`code-server` 4.135.0). Everything upstream provides — ingress, the `ha` CLI, the Home Assistant / YAML / MDI extensions, the persistence conventions — is unchanged; this add-on adds exactly four things: Node 22, pi + pi-acp, the ACP Client extension, and one startup script.

This is one of three aligned WOOWTECH deployments (podman, this HA add-on, and a k3s Helm chart) that share the same pi version, the same pi state layout, and the same required `settings.json` keys. See [`PARITY_CONTRACT.md`](https://github.com/WOOWTECH/Woow_podman_code_server_package/blob/main/PARITY_CONTRACT.md) for the cross-platform contract.

pi's state (login, sessions, skills, model config) is **private to this add-on** — it is not shared with any other add-on, including the separate `Woow HA Pi Agent` add-on.

## First run

1. Install and start the add-on.
2. Open the web UI (sidebar panel, auto-enabled on first boot).
3. Open a terminal inside code-server and sign pi in:
   ```
   pi login
   ```
   This writes the credential (an OAuth pair) into this add-on's own `/data/pi-agent/auth.json`. Nothing is pre-configured — there is no shared provider key to inherit from anywhere.
   To use the separate Codex agent, run `codex login --device-auth` in the same terminal; its credential lives in `/data/pi-agent/codex` and is included in add-on backups.
4. Bottom status bar should show the ACP adapter connected; the right-side chat panel now talks to that login.

## Configuration

| Option | Type | Default | Notes |
|---|---|---|---|
| `log_level` | `trace`\|`debug`\|`info`\|`notice`\|`warning`\|`error`\|`fatal` | `info` | How much the add-on's startup scripts **and code-server itself** log. code-server gets `--log`: `trace`, `debug`, `info` and `error` as named, `notice` → `info`, `warning` → `warn`, `fatal` → `error`. Until 0.1.21 only the startup scripts followed it. Since 0.1.26 the startup scripts and code-server's terminal process never log more than `info`, because their `trace` and `debug` lines contained passwords and terminal content. See "Log level and secrets". |
| `config_path` | string | `/share/projects` | The folder code-server opens on startup. Must exist under one of the mapped shares. |
| `packages` | list of string | `[]` | Inherited from upstream. Escape hatch, unused by this add-on's own wiring. Runs as root after this add-on's own startup steps (reset checks, pi-state seeding) have finished, and sees the environment they publish, including `PI_*`, `CLAUDE_CONFIG_DIR`, `CODEX_HOME`, `DISABLE_AUTOUPDATER`, the `env_vars` entries, and `ANTHROPIC_API_KEY` when `anthropic_api_key` is set (code-server's terminals already get the same values). Earlier versions could run it before or during those steps, so a command that prepared something for them no longer runs first. When the reset checks stop the start it does not run at all: upstream's `init-user`, which runs it, waits for this add-on's startup script and was not started when that script stopped (seen on a built image; see `/data/.woow-reset-pi-state` below). |
| `init_commands` | list of string | `[]` | Inherited from upstream. Escape hatch, unused by this add-on's own wiring. Runs as root after this add-on's own startup steps (reset checks, pi-state seeding) have finished, and sees the environment they publish, including `PI_*`, `CLAUDE_CONFIG_DIR`, `CODEX_HOME`, `DISABLE_AUTOUPDATER`, the `env_vars` entries, and `ANTHROPIC_API_KEY` when `anthropic_api_key` is set (code-server's terminals already get the same values). Earlier versions could run it before or during those steps, so a command that prepared something for them no longer runs first. When the reset checks stop the start it does not run at all: upstream's `init-user`, which runs it, waits for this add-on's startup script and was not started when that script stopped (seen on a built image; see `/data/.woow-reset-pi-state` below). |
| `timezone` | string (optional) | empty | IANA time zone, for example `Asia/Taipei`, for the IDE, its terminals and the programs started there. Empty follows the Home Assistant system time zone. See "Time zone". |
| `pi_default_provider` | string (optional) | empty | Applied only when this add-on's pi has no `settings.json` yet — i.e. before the first `pi login`. |
| `pi_default_model` | string (optional) | empty | Paired with `pi_default_provider`. |
| `git_user_name` | string (optional) | empty | Default author name for Git commits in the terminal and Pi, up to 100 characters. |
| `git_user_email` | string (optional) | empty | Default email for commits, for example `you@example.org`. |
| `direct_password` | password (optional) | empty | **F2 fallback — see below.** Leave empty unless the ACP chat sidebar does not render under HA ingress for you. |
| `reset_code` | string (optional) | empty | Since 0.1.27. Resets the agent state once per confirmation code: `NEW` prints a code in the add-on log, the code runs the reset. See "Resetting the agent state". |
| `reset_pi_state` | bool | `false` | Disabled since 0.1.22: this switch no longer resets anything; use `reset_code`. An enabled option or a receipt left by an earlier reset (below) stops startup for review; the reset deletes nothing and no longer saves the add-on's options. The option is read through bashio's cache, which the add-on's first option read of a start fills (per bashio v0.19.0's source; not inspected in a built image), so turning it on while the add-on is starting is not noticed by that start. |
| `acknowledge_reset_receipt` | string (optional) | empty | Since 0.1.23. Leave it empty. Only for an install where every start stops on a receipt left by 0.1.21: the receipt id shown in the stop line, to keep that receipt under a new name and start. See "Recovering from a stopped start". Clear it after the add-on has started; while it is set and there is no receipt, each start logs a warning. |
| `env_vars` | list of `{name, value}` | `[]` | Advanced escape hatch, exported to code-server, its extension host, and every integrated terminal. A `LOG_LEVEL` entry is used only when it is a number (bashio's own level, for example `5`); until 0.1.26 a text such as `trace` there kept the add-on from starting. Use the `log_level` option instead. |

### Time zone

Since 0.1.26 `timezone` sets the time zone (`TZ`) of code-server, its terminals and extensions, Pi, Claude Code, Codex and the connectors. It decides, for example, what `date` prints and the time zone recorded in new Git commits. Before 0.1.26 the option had no effect: everything kept the Home Assistant system time zone.

- Empty (the default) follows the Home Assistant system time zone, as before.
- An unknown name changes nothing and leaves a warning in the add-on log. Names are case-sensitive, and old aliases such as `US/Pacific` are not in the image; use `America/Los_Angeles`.
- A `TZ` entry in `env_vars` takes priority over this option.
- Home Assistant itself and files that already exist are not changed.

### Log level and secrets

Since 0.1.26 the add-on keeps secrets out of the lines below at every `log_level`:

- **Startup scripts.** Until 0.1.25, `trace` wrote all of the add-on's options to the add-on log, including `direct_password`, `anthropic_api_key` and the `env_vars` values. `debug` and `trace` also wrote the passwords of the MySQL (MariaDB) and MQTT (Mosquitto) services when those are available. The startup scripts now log `info` at most.
- **code-server's environment.** From 0.1.21 to 0.1.25, `debug` and `trace` wrote code-server's environment whenever a terminal opened, and `trace` also when the IDE started: `anthropic_api_key`, the `env_vars` values and the add-on's Supervisor token. It went to the add-on log and to files in `/data/vscode/logs`. Now only the names of the variables are written.
- **Terminal content.** From 0.1.21 to 0.1.25, `trace` wrote everything typed and shown in the IDE's terminals to `/data/vscode/logs`, and `debug` wrote the command lines. The terminal process now logs `info` at most.
- **OAuth sign-ins (since 0.1.27).** Until 0.1.26, at `trace`, the IDE wrote the token request of an OAuth sign-in, for example to an MCP server, to its log, including the client secret. Now only the names of its fields are written.
- **Settings database (since 0.1.28).** In code-server 4.151.0, when `log_level` is `trace` and `VSCODE_TRACE_STORAGE` is set (for example in `env_vars`), the IDE's settings database logs every statement and every item it writes, with the stored values. The add-on writes the statements and the item names without the values. Earlier versions of the add-on did not have these lines, so nothing needs to be done about them.
- **GitHub token and passwords in `env_vars` (since 0.1.28).** From 0.1.21 to 0.1.27, at `trace`, the IDE wrote its start arguments to its log, and `GITHUB_TOKEN`, `PASSWORD` and `HASHED_PASSWORD` entries in `env_vars` were among them (code-server passes them on as `github-auth`, `password` and `hashed-password`). That line also went to the add-on log and so to the Home Assistant host's log. Now `github-auth`, `password` and `hashed-password` are written as `<redacted>`. `PASSWORD` and `HASHED_PASSWORD` do not log in to this add-on (it uses `--auth none`), but the same password may be in use elsewhere.

`debug` and `trace` are still very detailed: they contain, for example, file paths, extension names and what extensions log themselves. Use these levels while troubleshooting, and read such a log before you share it. Programs you start, and `packages` or `init_commands`, can still print secrets of their own.

**If you have used `trace` or `debug` before 0.1.26, signed in to an MCP server from the IDE at `trace` before 0.1.27, or had a `GITHUB_TOKEN`, `PASSWORD` or `HASHED_PASSWORD` in `env_vars` at `trace` before 0.1.28:**

1. Set `log_level` back to `info` and restart the add-on.
2. Change the direct access password, the Anthropic API key and the secrets in `env_vars` that were set at the time, the MySQL and MQTT passwords if you use those services, and any secret you typed or displayed in a terminal. If you signed in to an MCP server from the IDE while `trace` was set, also renew that sign-in and its client secret. If `env_vars` had a `GITHUB_TOKEN` while `trace` was set, revoke that token on GitHub and make a new one; if it had a `PASSWORD` or `HASHED_PASSWORD`, change that password wherever else you use it. The Supervisor token needs no action: the Supervisor issues a new one at every start of the add-on.
3. Open the IDE once after that restart, so that it starts a new log folder. Then delete every older folder in `/data/vscode/logs`, for example in the IDE's terminal with `ls /data/vscode/logs` and `rm -r /data/vscode/logs/<folder>`. The folder names are dates and times; keep only the one created after the restart.
4. Updating does not remove old lines from the Home Assistant host's log. Backups of the add-on leave out `/data/vscode/logs`.

### Git author defaults

Set either or both options and restart the add-on. The default applies inside this
container, after the existing system settings. Personal and repository Git settings
and explicit Git environment overrides still take priority. An explicit
`GIT_CONFIG_SYSTEM` selects your own system file. Clearing an option and restarting
restores normal Git lookup for that field. These options leave login credentials and
existing Git files alone. A commit may publish the name and email.

## Where state lives / what is backed up

- `/data/pi-agent` — pi's entire state: `auth.json` (the login credential, mode 600), `settings.json` (provider/model choice), `sessions/`, `skills/`, `home/.pi/` (the pi CLI's own homedir-relative files). Included in HA backups except `models-store.json` (a refetchable cache) and `sessions/*.jsonl.tmp`.
- `/data/vscode` — code-server's own IDE settings, extensions the user installs into `/data` (not the built-in ones this add-on ships), and workbench state. Managed by upstream, unchanged by this add-on except the `settings.json` merge described below.
- `config_path` (default `/share/projects`) — your actual workspace files. Not add-on-specific; it is whatever you pointed `config_path` at.
- `/data/.woow-maintenance` — exists only after `reset_code` was used: the current code, the receipts, the report of the last reset, and removed data until it is deleted. The code and the removed data are left out of backups. Do not edit it.
- `/data/.woow-reset-pi-state` — a receipt left by an earlier version's reset is kept as it is; its presence stops startup for review. It is not proof of a completed reset. Since 0.1.23 a receipt in 0.1.21's format can be acknowledged with `acknowledge_reset_receipt`; it is then kept as `/data/.woow-reset-pi-state.acknowledged-<id>`, which does not stop startup (see "Recovering from a stopped start"). Startup looks for it before preparing the workspace, before seeding `/data/pi-agent`, and once more as the last step of its own startup script. A receipt that appears before that last check, or a failed lookup, makes the startup script exit with an error; code-server, `packages` and `init_commands` then do not start (the built-image runs below observed this only at the first check; for the last check it rests on synthetic tests, which show only the script's error exit), while services that do not wait for that script, for example the F2 direct-access server (`nginx-direct`) and upstream's `init-mysql` and `init-mosquitto`, start and are stopped again when the add-on stops. This was verified on the amd64 image CI built in a stacked test pull request (#42) from the add-on files of this pull request (#41) at an earlier commit (the later commits change only documentation, option descriptions, comments, one of them in the startup script, and the wording of two of the reset helper's stop messages, which now end with a pointer to this Documentation; `docs/ARCHITECTURE.md` names the commits and the test runs), run on fresh data under the WOOW App Store upgrade test's mock Supervisor: with a receipt present, with `reset_pi_state` on, and with a failed receipt lookup (ENOTDIR, induced through the helper's `WOOW_RESET_RECEIPT` path override, set to a path whose parent is a regular file), the startup script exited 1 at the first check, s6 reported that it could not start it, code-server, `init-user` and `woow-connectors` did not start, and the container stopped (exit 1, about 3 s after it started); nothing that startup writes after the first check was written and the receipt was left unchanged. A repeat run on the same image content (nothing the image is built from had changed, and every layer of the image came from the first run's build cache, so it is not an independent rebuild) started with `/data/pi-agent` and `/data/claude` pre-seeded with known files (12 entries, files and directories): a start stopped at the first check by a receipt, or by `reset_pi_state` on, left every seeded entry unchanged (file contents by sha256, and size, mode, owner, inode and mtime, listed before the start and after the container stopped). Not verified: the real Supervisor (whether its watchdog restarts a stopped add-on, and what the Home Assistant UI shows), a real Home Assistant, the aarch64 image at runtime, a receipt that first appears at the last check (tested only on synthetic files), other failed lookups and receipt forms (EIO, EACCES, a symlink or a directory as the receipt; tested only on synthetic files), bashio's real options cache during a start, other data of a real install (the pre-seeded run used a few known files, not what a real install holds), a seeded entry deleted and re-created with identical metadata during the start (the listings before and after would not show it), an upgrade on 0.1.21 data with a receipt in place, and the image the release builds after the merge (built from the merged tree, which may also contain other pull requests merged before this one, such as #40; #37, already merged into this branch, renames only a translation file, which is not part of the image). These checks detect, they do not lock the file: what was seeded before the last check stays as written, and a receipt created after it is found only by the next start. `init_commands` cannot serve as a way out: they do not run when the start is stopped. Anyone who updates from 0.1.21 with a receipt still in place (0.1.21 leaves one when a reset ran but the option could not be turned off) is expected to see every start stop, also after the option is turned off, until the receipt is acknowledged (the stop check is the same as above, but such an update was not run). If the Supervisor's watchdog restarts the add-on after such a stop, each restart is expected to stop at the first check again (not verified). See "Before updating from 0.1.21" and "Recovering from a stopped start" below.

## Resetting the agent state

Since 0.1.27. A reset signs Pi, Claude Code, Codex and the built-in connectors out and deletes their data in this add-on. It cannot be undone. If you may want old sessions or logins back, take a backup of the add-on first.

1. In the Configuration tab, check that **Reset pi state (unavailable)** is off. Enter `NEW` in **Reset confirmation code** (`reset_code`), save, and restart the add-on. This deletes nothing.
2. In the Log tab, find the lines that start with `reset_code:`. They show the code, for example `RESET-7K3F-9QXD`, until when it is valid (24 hours), and what the reset would delete. They warn about files that this add-on does not know, and about Git worktrees made by Agent Connect.
3. Enter the code in place of `NEW` and save. **From now on any restart runs the reset**, also the restart after a backup of the add-on, after an update, or by the watchdog. Do not save the code before you are ready. Changed your mind? Clear the field and save.
4. Restart the add-on and look at the Log tab. It says what was removed, what could not be removed, and what was kept. The same report is in `/data/.woow-maintenance/last-reset`.
5. Clear the field and save, then sign in again. If you forget to clear it, nothing is deleted again; each start only says that the code was already used.

| Deleted | Kept |
|---|---|
| everything in `/data/pi-agent` that is not in the other column: logins (`auth.json`, `claude/`, `codex/`), `sessions/`, `skills/`, `shared/`, `mcp.json`, settings and model lists, `npm-global/`, `connectors/`, and files you put there yourself | in `/data/pi-agent`: `home/` except `home/.pi`, `extensions/`, `ide-user/`, `omnigent/` |
| `/data/pi-agent/home/.pi` | your workspace (`config_path`) |
| `/data/claude`, the Claude folder of 0.1.6 | `/data/vscode` (IDE settings and extensions), `/data/.ssh`, `/data/git`, shell history, the add-on's options |

- `connectors/` holds the sign-ins of the built-in Omnigent and Agent Connect connectors. It also holds the **Git worktrees that Agent Connect made** (`connectors/paseo/daemon/worktrees`). Uncommitted work in them is lost; commit and push it first.
- The API key in `anthropic_api_key` is an option, not agent state. It stays.
- If the workspace is inside a folder that would be deleted, no code is issued and nothing is reset.
- A wrong, used or expired code never stops the add-on and deletes nothing. The log says which it was. Enter `NEW` to get a new code.
- If a reset is cut off, for example by a power failure, the next start does not repeat it, because newer data may already be there. The log and the report say what had been removed. To remove the rest, start again with `NEW`.
- If something cannot be removed, the reset is recorded as failed, with the reason for each item, and is not repeated. When `/data/claude` cannot be removed, nothing else is, because startup would copy the old login in it back.
- The data is first moved to `/data/.woow-maintenance/trash` and deleted there. With a lot of data this goes on in the background after the IDE has started. Disk space is free when that folder is gone.
- Restoring a backup of the add-on does not repeat a reset, even when its options still hold a code: the current code is not in the backup. Going back to a snapshot of the whole machine is different. If the snapshot was taken after you saved the code and before the restart, and the code is less than 24 hours old, the reset runs again at the next start.
- The code is not a password. Using it takes the right to change this add-on's options and restart it.
- Every start still stops while **Reset pi state** is on or a receipt of 0.1.21 exists (next sections). The code is then not used up.

## Before updating from 0.1.21

0.1.21 leaves a receipt (`/data/.woow-reset-pi-state`) when a reset ran but it could not turn the option off. From 0.1.22 on, every start stops while a receipt exists, also with the option off. Since 0.1.23 such a receipt can be acknowledged in the add-on's options (see "Recovering from a stopped start"), but checking for one while you are still on 0.1.21 avoids the stop:

1. In the Configuration tab, make sure **Reset pi state (one-shot)** (`reset_pi_state`) is off; if it is on, turn it off and save. Its description says it turns itself off; check anyway. Do this first: anything that restarts the add-on, a backup included (the add-on is stopped and started again for a backup), runs 0.1.21's reset if the option is on and there is no receipt.
2. Open the add-on, open a terminal, and run:

       ls -ld /data/.woow-reset-pi-state

   - `No such file or directory`: there is no receipt. You can update.
   - A line that starts with `-`: there is a receipt. Go on with step 3.
   - Anything else (`Permission denied`, `Input/output error`, `Not a directory`, or a line that starts with `l` or `d`): the state is unknown. Do not update yet; open an issue on this add-on's GitHub repository.
3. Restart the add-on once (it is still 0.1.21). With the option off, 0.1.21 removes only the receipt and no other data.
4. Run the command from step 2 again. Update only once it says `No such file or directory`. If the file is still listed, do not update and do not delete it; open an issue on this add-on's GitHub repository.

The log alone is not a reliable check: 0.1.21 writes "removed the receipt of the last reset" at `info` level, which `log_level` `notice` and above hide; it writes nothing when there is no receipt; and it writes that line even when removing the file failed. The `ls -ld` check works at every `log_level`.

These steps follow 0.1.21's code (its reset helper and startup script) and were checked on synthetic files only; they were not run on a real Home Assistant or in a built 0.1.21 image.

## Recovering from a stopped start

If a start stops with `reset_pi_state: the option is on, …`: turn **Reset pi state (unavailable)** (`reset_pi_state`) off in the Configuration tab, save, and start the add-on again. Since 0.1.22 the option resets nothing, so leave it off; since 0.1.27 `reset_code` can reset (see "Resetting the agent state").

If every start stops with a line that starts with `reset_pi_state: receipt /data/.woow-reset-pi-state`:

- The stopped start leaves the files in `/data/pi-agent` and `/data/claude` as they are and keeps the receipt. This was seen on a CI-built amd64 image with a few known files in those folders (see `/data/.woow-reset-pi-state` above), not on a real install. The stop line goes to the log without passing through bashio's level filter, so it is printed at every `log_level`.
- Keep the add-on installed. Acknowledging a receipt needs 0.1.23 or later; per the Supervisor's source, a stopped add-on can be updated without uninstalling it (not tried on a real Home Assistant).
- If the line shows a receipt id, for example `reset_pi_state: receipt /data/.woow-reset-pi-state is present (receipt id 2026-12-12T01:02:03Z); start stopped for review. …`, acknowledge the receipt:
  1. In the add-on's Log tab, copy the receipt id from that line (`2026-12-12T01:02:03Z` in the example).
  2. In the Configuration tab, make sure **Reset pi state (unavailable)** (`reset_pi_state`) is off.
  3. Paste the id into **Acknowledge reset receipt** (`acknowledge_reset_receipt`), exactly as shown, without spaces.
  4. Save.
  5. Start the add-on. It keeps the receipt as `/data/.woow-reset-pi-state.acknowledged-<id>` and starts. With `log_level` `info` (the default) or more verbose, the log shows `init-woow: reset receipt <id> acknowledged and kept under a new name …`.
  6. Clear **Acknowledge reset receipt** and save. While it is set and there is no receipt, each start logs a warning asking you to clear it.
- What acknowledging does: it gives the receipt a new name in the same folder, and nothing else. It does this only when `reset_pi_state` is off, the receipt is a regular file of at most 64 bytes that holds an id in the format 0.1.21 writes (a time such as `2026-12-12T01:02:03Z`, with or without one newline at the end), and the option is exactly that id. It deletes nothing, changes no option, does not contact the Supervisor, and does not bring back what the 0.1.21 reset removed. Only the first reset check of a start uses the option; the two later checks only look for a receipt.
- If the line says that `acknowledge_reset_receipt` does not match the receipt, copy the id that line shows and repeat steps 3 to 5.
- If the line says that the receipt's content is not a receipt id, that it is not a regular file, that its new name already exists, or that looking it up failed: the option cannot release it. Do not delete anything; open an issue on this add-on's GitHub repository and include that line.
- If the line says that acknowledging the receipt failed: nothing was deleted, and the receipt is under its old name, its new name, or both. Do not delete or rename anything. Starting the add-on once more with the same options deletes nothing either, and may go through if the error was temporary. If it stops again, open an issue on this add-on's GitHub repository and include the stop lines.
- These steps were checked on synthetic files and, in this add-on's CI, on its amd64 image under a mock Supervisor; not on a real Home Assistant.
- Restoring a backup taken on 0.1.21 is not a safe way back. Per the Supervisor's source, if the add-on was running when that backup was taken, the restore starts it right away, with the options stored in the backup, before you can change them. If **Reset pi state (one-shot)** is on in that backup and the backup holds no receipt, 0.1.21 deletes `/data/pi-agent` and `/data/claude` at that start.
- If you need help, open an issue on this add-on's GitHub repository.
- Last resort, only if acknowledging the receipt does not work for you and you cannot wait for help: uninstall the add-on and install it again. This deletes all of `/data`: the pi, Claude Code and Codex logins, sessions, skills, shared MCP and connector logins, the IDE settings and extensions in `/data/vscode`, SSH keys, git identity, shell history and the add-on's options. Your workspace (`config_path`, by default `/share/projects`, unless you set it under `/data`) and `/config` are kept. Before you uninstall, take a backup of this add-on (per the Supervisor's source, a backup does not start a stopped add-on) and write down your options; after installing again, fill in the options and sign in to pi, Claude Code and Codex again.

## The ACP chat webview — status and fallback ladder

The right-side chat panel is a VS Code webview, and webviews need a browser-trusted secure context to register their ServiceWorker. Home Assistant's own ingress origin (`https://<your-ha-host>/...`) is normally exactly that, and the ingress path-prefix does not interfere with a webview's own relative-URL scoping — this has been verified end-to-end against a live Home Assistant instance (built-in webview rendering, ServiceWorker registering correctly under a real ingress token path, integrated terminal working over the ingress WebSocket).

Open the add-on from Home Assistant's **HTTPS** URL. Up to 0.1.27, on an HTTP LAN URL such as `http://<HA-IP>` (older installations may still use `http://<HA-IP>:8123`), the editor shell loaded while the chat webview stayed blank: the browser reports `isSecureContext=false`, provides no `navigator.serviceWorker`, and code-server reports that `crypto.subtle` is unavailable. The 0.1.8 live test on HAOS confirmed that the same ingress session renders the ACP webview and returns Pi, Claude, and Codex replies through `https://woowtech-ha.woowtech.io`. From 0.1.28 the new base (hassio-addons vscode 8.0.0) lets VS Code webviews open on HTTP pages too, but the chat sidebar has not been tested that way, so keep using HTTPS.

- **F0 (default):** ship as-is. If it works for you (it should), there is nothing else to do.
- **F1 (always available, zero configuration):** the terminal `pi` command is the guaranteed-working surface regardless of webview status — a `pi` task is available in the Command Palette (`Tasks: Run Task` → `pi`) for one-keystroke access. The ACP Client extension's status bar and tree view work independently of its webview panel.
- **F2 (opt-in fallback):** if the chat sidebar genuinely does not render for you, set `direct_password` and map port `1338` in the add-on's Network settings. This puts code-server behind a second, non-ingress front on a path root with your own reverse-proxy/tunnel providing a trusted cert in front of it (e.g. a Cloudflare Tunnel route to `<home-assistant-host>:1338`), which is the same topology the k3s deployment uses and is provably compatible with webviews. **Never expose port 1338 without `direct_password` set** — the underlying code-server runs with its own authentication disabled (it normally relies entirely on HA's ingress session).

## Security

- Home Assistant Supervisor ingress is the only authentication gate by default; code-server itself runs `--auth none`.
- The optional F2 direct port (1338) adds HTTP Basic auth via `direct_password`, but that is a second gate you opt into, not a replacement for keeping the port unmapped by default.
- `/config`, `/backup`, `/addons`, `/share`, `/ssl`, `/media`, and all other add-ons' configs are mounted read-write — this add-on has broad HAOS access by design (it's a code editor for your whole HA install). Treat it like root shell access to your Home Assistant.
- pi's only credential is an OAuth pair in `/data/pi-agent/auth.json`. Anyone with a shell in this add-on's container (i.e. anyone who can reach the IDE) can read it.

## Codex sandbox

Codex's own sandbox does not run inside this add-on. Home Assistant Supervisor starts add-ons under Docker's default AppArmor policy, and that policy denies mounts. Codex's sandbox uses bubblewrap (`bwrap`), whose first step is a mount, so a sandboxed Codex command fails before it starts:

```
woow-codex: Codex's sandbox cannot start: this container's security policy (for example AppArmor) denies mounts. See security/codex/README.md in this image's source repository (on Home Assistant: the add-on Documentation, section "Codex sandbox").
bwrap: Failed to make / slave: Permission denied
```

The first line comes from the add-on; the second is bubblewrap's own error. Codex's Landlock-only fallback is not an alternative: Codex refuses it for workspace-limited modes (verified on 0.167.0 and 0.172.0).

This is a deliberate choice. Making the sandbox work would mean loosening the add-on's AppArmor confinement (a custom profile that allows mounts and user namespaces, or turning AppArmor off), and the Supervisor already runs add-ons without seccomp, so AppArmor is the remaining layer. The add-on keeps the default policy and requests no extra privileges.

What this means for you:

- Commands you approve, or that Codex runs with escalated permissions, do run, with this add-on's full access (see Security above: treat it like a root shell on your Home Assistant). Read a command before you approve it.
- Commands Codex would run inside its sandbox without asking fail with the error above. Codex does not get a restricted read-only or workspace-only mode here.
- The add-on does not change your Codex sandbox or approval settings. Do not set `sandbox_mode = "danger-full-access"` to silence the error unless you accept that Codex then runs every command with the add-on's full access, without asking.
- Outside Home Assistant, the sandbox passed a probe in Docker, rootless Podman and Kubernetes under explicitly provisioned host profiles (2026-11-10); none of them has been re-probed on Codex 0.167.0 or 0.172.0. See `security/codex/README.md`.

## Migrating from the community `vscode` add-on mirror

Nothing required. This add-on has a different slug (`woow_ha_code_server`) and therefore its own `/data`, so its pi state starts empty and correctly versioned rather than inheriting anything from an older install. The community mirror add-on is untouched and can keep running side by side.
