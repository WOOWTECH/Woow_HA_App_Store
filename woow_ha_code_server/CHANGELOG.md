# Changelog

## 0.1.21

- **`reset_pi_state` now runs once and really turns itself off.** It used to ask the Supervisor to save only `reset_pi_state: false`; the Supervisor checks a saved configuration against the whole option list and refused that one (other options are required), while the log still said "auto-reverted". The option stayed on, so every later start (restart, update, host reboot) wiped `/data/pi-agent` again, including logins made after the reset. Now the add-on saves all of its options with the switch off, reads them back, and logs the real outcome. If the switch still cannot be turned off, the log says so at error level and a receipt (`/data/.woow-reset-pi-state`) stops later starts from removing anything again until you turn the option off.
- **A reset signs Claude Code out as well.** On add-ons that ran 0.1.6, the old Claude state in `/data/claude` was copied back into the emptied store right after a reset, so an old Claude login came back. A reset now removes `/data/claude` together with `/data/pi-agent`.
- **`log_level` now also sets code-server's own log level** (`--log`): `trace`, `debug`, `info` and `error` as named, `notice` → `info`, `warning` → `warn`, `fatal` → `error`. Until now only the add-on's startup scripts followed it. The default (`info`) is code-server's normal level.
- A reset removes the pi, Claude Code and Codex logins, sessions, skills, shared MCP and connector logins, and keeps the workspace, IDE settings and extensions, SSH keys and git identity, and the other options: the same as the podman package's reset. PARITY_CONTRACT 1.5 records the reset for all three code-server platforms.
- Pi, Claude Code, Codex, extensions, the option list, the base image and the data layout are unchanged.

### 繁體中文

- **「重置 pi 狀態」現在只執行一次，並且真的會自己關掉。** 以前只請 Supervisor 存 `reset_pi_state: false` 這一項；Supervisor 會拿整份選項清單檢查，缺了必填選項就拒絕，日誌卻照樣寫「auto-reverted」。選項一直開著，之後每次啟動（重啟、更新、主機重開機）都會再清空一次 `/data/pi-agent`，連重置後重新登入的也會被清掉。現在會把全部選項連同關掉的開關一起存回去、再讀回確認，日誌寫實際結果；如果還是關不掉，會用 error 等級記錄，並留下收據（`/data/.woow-reset-pi-state`），在你手動關掉之前，之後的啟動都不會再刪任何東西。
- **重置也會登出 Claude Code。** 跑過 0.1.6 的外掛，重置後會把 `/data/claude` 裡的舊 Claude 狀態複製回清空的目錄，舊的 Claude 登入因此又回來。現在重置會連同 `/data/pi-agent` 一起刪除 `/data/claude`。
- **「日誌等級」現在也會設定 code-server 本身的記錄等級**（`--log`）：`trace`、`debug`、`info`、`error` 照原名，`notice` → `info`、`warning` → `warn`、`fatal` → `error`。以前只有外掛的開機腳本會照這個設定。預設值 `info` 就是 code-server 平常的等級。
- 重置會刪除 pi、Claude Code、Codex 的登入、sessions、skills、共用 MCP 與連線器登入，保留工作區、IDE 設定與擴充套件、SSH 金鑰與 git 身分，以及其他選項，與 podman 套件的重置相同。三個 code-server 平台的重置記錄在 PARITY_CONTRACT 1.5。
- Pi、Claude Code、Codex、擴充套件、選項清單、base image 與資料目錄結構都不變。

## 0.1.20

- When Codex's sandbox is blocked inside the add-on, the error now starts with one line that says why and where to read more: `woow-codex: Codex's sandbox cannot start: this container's security policy (for example AppArmor) denies mounts. See security/codex/README.md in this image's source repository (on Home Assistant: the add-on Documentation, section "Codex sandbox").` bubblewrap's own error, the command's output and its exit code are unchanged, and nothing is printed when the sandbox works or fails for another reason.
- The cause, which 0.1.19 listed as unverified, is now verified: the Supervisor starts the add-on under Docker's default AppArmor policy, and that policy denies the mount bubblewrap needs. The add-on keeps that policy and asks for no extra privileges; the new Documentation section "Codex sandbox" explains what this means for approving Codex commands and why `danger-full-access` is not a fix.
- Pi, Claude Code, Codex, your Codex sandbox and approval settings, extensions, options, the base image and the data layout are unchanged.

## 0.1.19

- Update the agents: Pi 1.7.0 (pi-acp 0.0.35), Claude Code 2.1.331 (terminal, sidebar adapter 0.114.0 and extension), and Codex 0.172.0 (codex-acp 2.12.1). Same versions as the podman and PaaS code-server packages (PARITY_CONTRACT 1.4).
- Terminal `pi` keeps its usual scrolling screen. Pi 1.x opens full-screen by default; at every start the add-on adds `"tuiMode": "regular"` to `/data/pi-agent/settings.json` if the key is missing. A value you set yourself, including `"fullscreen"`, is never changed.
- If your Pi default model is `openai-codex` `gpt-5.5`, which Pi 1.4 removed, it becomes `gpt-5.6-sol` at the next start. Other providers and models are left alone. Your logins and Pi history are kept.
- Pi now installs from a locked dependency list, so every build of this version has exactly the same Pi files.
- Omnigent's "Refresh shared MCP" works with the new Pi and Claude Code. Pi refresh now also waits for servers whose tools are only reached through codemode.
- A bash command that pi runs and that is killed by a signal is now reported as failed (exit code 143 for SIGTERM). This was fixed in Pi itself, so the old check script `f4-signal-repro.mjs` is gone.
- Start no longer makes Home Assistant log `ValueError: Overwriting panel local_woow_ha_code_server` (and the Supervisor `Failed to update the Ingress panel`). The add-on asked to turn the sidebar panel on at every start; it now checks first and asks only when the panel is off, so a new install still gets the panel. This also happened on 0.1.18.
- Known limitation, documented: on the Home Assistant add-on Codex's own sandbox (bubblewrap) does not work under the HA Supervisor. A sandboxed Codex command fails with `bwrap: Failed to make / slave: Permission denied`; commands you approve, or that Codex runs with escalated permissions, do run. 0.1.18 behaves the same, so this is not a regression. The add-on's AppArmor profile and privileges are unchanged. Details: `security/codex/README.md`.
- Options, the base image and the data layout are unchanged.

## 0.1.18

- Add `bzip2` to the image. Paseo's local speech models (dictation and voice mode) are `.tar.bz2` archives, and GNU tar needs the `bzip2` program to unpack them. Without it every model download failed with `tar exited with code 2` and the downloaded archive stayed in `/data`. When Agent Connect (Paseo) runs with dictation left on, which is Paseo's default, its next start downloads and unpacks the default English dictation model (about 660 MB in `/data`); an archive left by an earlier failed download is reused and then removed. For Chinese, open the Paseo web app's host **Voice** settings and choose SenseVoice for Speech-to-text, and Kokoro (Chinese and English) for Speaking. The build now unpacks a test archive.
- Docs: the HTTP example in `DOCS.md` and the README now reads `http://<HA-IP>`, because Home Assistant 2026.11 serves HTTP on port 80 under Supervisor. Opening the add-on from the HTTPS address is still required.
- Pi, Claude Code, Codex, extensions, the base image, options and the data layout are unchanged.

## 0.1.17

- Upgrade the bundled Paseo connector to Agent Connect 0.2.0, retaining the `woowtech.paseo` extension ID, commands and saved settings.
- Add complete Paseo, Woowtech Smart and Apporo Smart profiles with target-bound private pairing and persistent pending-configuration guidance.
- Pin Paseo 0.17.5 with atomic staged SDK installation, verified older-runtime control, guarded same-conversation MCP refresh and root-compatible Claude launch options.
- Use the R4 generation with esbuild 0.28.2 and verified Go 1.26.5 binaries; retain immutable R3 control and require the rebuilt image's security comparison.
- Support explicitly selected Paseo, Woowtech and Apporo targets in the live browser acceptance tools, including both production workspace picker layouts.
- Preserve provider homes, stable host identity and manual-stop state. Candidate image and authenticated provider acceptance are tracked in the connector acceptance report.

## 0.1.16

- Fix: terminal `pi`, the ACP sidebar's pi and Omnigent's pi no longer fold Unicode spaces in file paths. Reading `Q1<U+3000>報告.txt` returned the contents of the neighbouring `Q1 報告.txt`, and writing or editing a path with U+3000 (ideographic space) or U+202F landed on the ASCII-space name instead. Since pi 0.84.3 the `pi` command runs a bundled copy of the path code that our Unicode-space patch did not reach, so add-on versions shipped with pi 0.84.3–0.99.1 still had this bug; the patch now covers the bundle too, and the build checks the bundle's own read/write/edit tools (pipeline #222). Details: `KNOWN_UPSTREAM_ISSUES.md`, F1.
- Reading a path pasted with a no-break space still finds the ASCII-space file. Pi, Claude Code, Codex, extensions, the base image, options and the data layout are unchanged.

## 0.1.15

- Start no longer logs two `ERROR: Got unexpected response from the API: Service not enabled` lines when no MariaDB or Mosquitto add-on is running. The upstream `init-mysql` and `init-mosquitto` probes asked `GET /services/<name>`, and bashio logs that refusal at ERROR even though the probe tries to discard it. They now read the service's `available` flag from `GET /services`, which never errors. When MariaDB or Mosquitto is running, the MySQL and Mosquitto client configuration is written as before.
- Pi, Claude Code, Codex, extensions, the base image, options and the data layout are unchanged.

## 0.1.14

- Paseo / Omnigent extensions 0.1.6 release connector controls when an action completes, without waiting for notification dismissal.
- Paseo refresh reports recognized native-session RPC failures with guidance to open the original Paseo Web conversation, wait for history and idle, then refresh. Private diagnostic details remain hidden.

## 0.1.13

- Paseo / Omnigent extensions 0.1.5 add an explicit **Refresh shared MCP** action for an existing conversation, with idle and native-context guards and managed-server removals. Paseo supports Claude/Codex/Pi; Omnigent supports Codex native reload, guarded Claude reload and prepared Pi native sessions. Existing Pi sessions require explicit operator preparation before refresh.
- Explicit cold-resume helpers bind the original Claude/Codex/Pi native ID and full history prefix. Codex adopts the verified original transcript without reconstructing it. Helpers verify the attached native process and refuse a fresh-session fallback. Shared MCP writes preserve concurrent native preferences under the native configuration lock.
- Pi orphan/inactivity cleanup retains native JSONL history and still removes disposable empty bridges. Explicit user deletion is unchanged.
- Paseo panel guidance explains the native workspace download flow: open the file, then Explorer → Files → right-click → Download.
- Preserve user settings, model logins, native conversation IDs and unrelated MCP entries.

## 0.1.12

- Node 22.23.2 → 22.23.4（Node.js 安全性更新），執行環境的 Node 與打包 connector 插件的建置階段一起更新。pi、Claude Code、Codex、各插件、base image 與 hash 釘住的共用檔案都不變。
- 升版比較開始檢查資料：新增 `upgrade-check/seed` 與 `verify`。升級後 `/data/pi-agent` 的使用者檔案、`/data/vscode/User/settings.json` 的使用者設定與自訂 ACP agent 都要保留不變，且 `init-woow` 合併後 `pi`、`claude`、`codex` 三個 agent 都在。
- PARITY_CONTRACT 的 P09 改為檢查 `claude`、`codex`、`pi` 都在，不再要求「剛好只有這幾個」，使用者自行加的 agent 不會讓 parity 檢查失敗；並同步 podman 套件 2026-11-09 的擴充套件說明（HA 不採用 podman 的擴充套件 volume，`/data/vscode/extensions` 本來就會保留）。
- 選項與資料目錄結構不變。

## 0.1.11

- 發布已合併的 Codex 容器 sandbox 相容性修正；終端與 ACP 使用同一個 scoped bubblewrap launcher，保留原有登入及 sandbox 設定。
- 收錄 Pi Responses 設定工具與回歸測試；工具僅在使用者明確執行時調整指定 provider 的 GPT-6 模型，啟動及升級不會自動改寫模型設定或登入。
- 本版不變更 HA Supervisor 的 AppArmor／seccomp 或全域安全政策。隔離行為已在獨立 Docker probe 驗證，但 Supervisor 管理的正式 add-on 政策仍未驗證，升級本身不代表其 namespace／mount 限制已解決。細節見 [sandbox 說明](security/codex/README.md)。

## 0.1.10

- 新增可在 Extensions 頁面管理的 Paseo 與 Omnigent 插件，以及固定版本 runtime。
- 支援 Paseo Web 配對與 Omnigent 主機連線；共用本部署三代理的 skills 與 MCP。
- 連線及手動停止狀態保存在既有資料卷，升級保留模型登入。
- Omnigent 模型選單支援 Pi 原生授權的 LiteLLM 等自訂 provider，保留完整模型 ID。
- 更新 Python 3.12.16、uv 0.13.7、esbuild 0.28.2，通過新版映像的升版比較。

## 0.1.9

- Codex CLI 0.167.0 與 Codex ACP 2.6.0 的相依套件改用固定 lockfile；ACP 面板使用相同 CLI。
- 三代理共用 skills 與 MCP 來源；升級保留原資料、模型登入及設定備份。
- 不支援的 MCP 權限或 OAuth 選項會阻擋遷移，不會靜默遺失。


## 0.1.6

- **PARITY_CONTRACT 1.1 — same-day bump with the podman package and the k3s chart.** code-server **4.139.1** (base `hassio-addons/vscode` 7.0.0 → **7.2.0**; its rootfs and s6 layout are unchanged), pi **0.99.1**, pi-acp **0.0.34**. The Unicode-space patch still applies to both `path-utils.js` copies and `f1-verify.mjs` runs in the build.
- **Claude Code is built in.** `claude` 2.1.285 on every terminal PATH; a second **Claude Code** agent in the ACP chat sidebar (`claude-agent-acp` 0.84.0), merged into existing `settings.json` on the next start like the pi agent; and the official Claude Code extension. One state dir for all three: `/data/pi-agent/claude` (0700), so one `claude` login survives restarts and updates. Self-update is off (`DISABLE_AUTOUPDATER=1`) — versions move with this add-on.
- **New option `anthropic_api_key`** (optional, password field). Leave it empty to sign in with `claude` in the terminal; set it to use an API key instead.
- New shared file `/etc/profile.d/claude.sh`, hash-pinned with the other shared files.

## 0.1.5

- **Documents the upstream signal-reporting bug, and ships a one-command check for it.** A bash command killed by a signal from outside pi's control — the OOM killer, an external `kill`, SIGSEGV, a `timeout` in the user's own command string — is returned to the model as a *successful* tool call with whatever partial output it produced (`isError: false`), so the agent cannot tell "the build finished" from "the build was OOM-killed halfway". This is an upstream bug in pi and is **not** patched out of the image: unlike the Unicode-path fix, the correct behaviour is a change to pi's tool contract, not a local rewrite. `KNOWN_UPSTREAM_ISSUES.md` records the root cause (`waitForChildProcess` registers `(code) => …` for Node's `(code, signal)` events and drops the signal), and `patches/f4-signal-repro.mjs` proves it with no model call and no auth — exit 3 means a future pi bump fixed it.

- No behaviour change to the add-on itself.

## 0.1.4

- **`npm install -g` installed to a directory that is not on the login `PATH`.** npm's prefix here was `/opt/node22`, and only the `pi` / `pi-acp` symlinks in `/usr/local/bin` are reachable from a login shell — so a package installed with `npm install -g` reported success and was then "command not found" in the very terminal it was installed from. Caught by `tests/smoke-toolchain.sh` running against the live 0.1.3 add-on, which is the reason that test asserts the binary is on `PATH` rather than stopping at "the install exited 0". The prefix is now `/opt/npm-global`, the same path the podman package and k3s chart use, with `rootfs/etc/profile.d/npm-global.sh` putting it back on `PATH` for login shells. pi and pi-acp are unaffected: they install with an explicit `--prefix /opt/node22` and are symlinked into `/usr/local/bin`.

## 0.1.3

- **`extensions.autoUpdate` was leaving auto-update ON.** code-server 4.135.0 declares this setting as `{type: "string", enum: ["on","off"], default: "on"}` — it stopped being a boolean — and the workbench decides with `getAutoUpdateValue() !== "off"`. All three WOOWTECH packages seeded `false`, which fails schema validation, falls back to the default, and enables auto-update: exactly what pinning this setting is meant to prevent, since the ACP Client extension must not update itself out from under the pinned 0.2.0. The smoke test asserted `== false`, so it was green on the broken value. Seed and assertion are now `"off"` across all three repos. Verified by reading the schema and the decision site out of this build's own workbench bundle, not from upstream docs — `onlyEnabledExtensions`, the value upstream VS Code uses, does not appear in this build at all.

## 0.1.2

- **Stops silent Unicode-space path corruption.** pi folds U+00A0, U+2000-200A, U+202F, U+205F and U+3000 to an ASCII space on every read, write and edit, and builds its read fallback chain from the already-folded path — so the exact path the caller asked for is never tried. With `Q1　報告.txt` (U+3000) and `Q1 報告.txt` (ASCII) both present, reading the first returned the **second** file's contents with `isError: false`, and writing to the first overwrote the second. U+3000 IDEOGRAPHIC SPACE is ordinary in Traditional Chinese and Japanese filenames, so on a zh-TW install this is data loss, not an edge case. `patches/fix-unicode-space-paths.mjs` (byte-identical with the podman package) turns the folding into a read-only *fallback*: the exact path is tried first and writes are never rewritten, while a path pasted with a non-breaking space still resolves. The build fails rather than skipping if upstream refactors the file.

- **Ships `patches/f1-verify.mjs` inside the image, and the smoke tests run it.** This is the more important half. The original incident was not a broken patch script — it was a patch script that existed in a sibling repo and was never invoked, which no build-time assertion can catch. The verifier asserts the marker is present in *every* `path-utils.js` copy **and** that the behaviour is correct against a real filesystem. CI additionally asserts the Dockerfile still calls both scripts.

- **`pi-code` carries git identity across the HOME switch.** `pi-code` re-points `HOME` at the pi state volume, which means the ACP panel's pi resolved a different `~/.gitconfig` from the terminal's pi — the same repo could get commits from two different authors. It now captures the login HOME's `.gitconfig` into `GIT_CONFIG_GLOBAL` before overwriting `HOME`. Not reproducible on HA (both are root), but `pi-code` is byte-identical across all three deployments, so the fix and its hash land here too.

- **Corrects two false comments.** `/etc/profile.d/pi.sh` and the podman package's Containerfile both claimed the `~/.pi` symlink was a `$HOME/.pi` fallback that "resolves to the same store". It is not: only `agent/skills` lives under it, and a pi started without `PI_CODING_AGENT_DIR` finds its skills and then fails with "No API key found" — verified. It is now described as the skills bridge it is, with a note explaining why symlinking `auth.json` in would make things worse (pi rewrites it write-temp-then-rename on OAuth refresh, splitting the credential store).

- **Comments in the shared files are now platform-neutral, and CI enforces it.** The 0.1.1 copies of `pi-code` and `pi.sh` were verbatim podman-package files whose comments named `/home/coder` and "the .197 podman host" — this image runs as root and has no `coder` user, and its `~/.pi` symlink is created at runtime by `init-woow`, not by the image build. A reader debugging "will the symlink come back after a rebuild?" was actively misled. CI now fails on any `/home/coder` in `Dockerfile`, `rootfs/` or `patches/`.

- **`tests/smoke-toolchain.sh` (new).** pip/venv, `npm install -g` (including the result being on `PATH` in a *login* shell), `git commit`, panel-vs-terminal git identity, and `pi` resolving identically in login and non-login shells. Every check exists because the 2026-09 field test found it broken on a deployment that passed all the other suites. HA passes all of them unchanged — it inherits pip and runs as root — which is exactly why they are worth asserting rather than assuming.

- **`/opt/pi-agent-skel/npm-global/bin`** added so `/data/pi-agent` has the same shape on all three deployments, and `npm install -g --prefix /data/pi-agent/npm-global <pkg>` is a working recipe for a global that survives a restart.

## 0.1.1

- **Sync `pi-seed` with the fix found deploying the k3s sibling.** `pi-seed`'s `chmod 700` on the pi state directory requires owning it, not just having write access — on a fresh k3s PVC (root-owned even after `fsGroup` grants group-write) this crash-looped the initContainer forever under `set -eu`. This add-on's own `init-woow` runs as root, so the bug never manifested here, but `pi-seed` is byte-identical across all three deployments and hash-pinned in `rootfs/opt/SHA256SUMS` — re-vendored from `Woow_podman_code_server_package` to keep it that way. No behavior change on HA.

## 0.1.0

- **Initial release.** Layers pi 0.83.0, pi-acp 0.0.33, and the ACP Client 0.2.0 chat sidebar onto `ghcr.io/hassio-addons/vscode:7.0.0`.

- **Replaces unversioned `init_commands` wiring.** The community `vscode` mirror add-on gets its pi install from ad-hoc `packages`/`init_commands` options typed into the add-on's Info tab — no version pin, no repo, no CI. The live install on that path had drifted to pi 0.74.2 with Node 20, silently, because nothing asserted a version. This add-on pins pi 0.83.0 and Node 22 in the image itself, verified by a build-time assertion (`test "$(pi --version)" = "0.83.0"`).

- **Adds pi-acp + the ACP Client extension.** Neither exists on the `init_commands` path — only a bare `pi-ha` terminal wrapper does. This add-on adds the full ACP chat sidebar, matching the podman package's feature set.

- **Settings applied via an idempotent `jq` merge, not a baked default.** Upstream's `init-code-server` only re-copies its own default `settings.json` when the live file's sha512 matches one of 14 known-default hashes — a new default baked into the image would never reach an existing install. `init-woow` merges the required ACP + workspace-trust keys into whatever settings.json already exists, unconditionally, every boot, preserving any unrelated user edits.

- **PI_\* environment reaches the extension host and every integrated terminal**, not just a separate wrapper binary — written to `/run/s6/container_environment/` so upstream's own `with-contenv` service inherits it. Fixes the class of bug where `pi-ha` works but plain `pi` in a terminal re-prompts for login.

- **pi state is private to this add-on.** `/data/pi-agent` is this add-on's own Supervisor-managed `/data`, seeded by `pi-seed` (byte-identical to the podman package and the k3s chart — see `rootfs/opt/SHA256SUMS`). Nothing is shared with the separate `Woow HA Pi Agent` add-on or with the podman/k3s deployments; each authenticates its own pi via one `pi login`.

- **F1/F2 fallback ladder for the ACP chat webview**, in case Home Assistant ingress ever behaves differently on some installs than the one this was verified against: a seeded `pi` terminal task (F1, always present) and an optional non-ingress direct port with HTTP Basic auth (F2, opt-in via `direct_password`).
