# Woow HA Pi Agent

## What it is

A single Home Assistant Supervisor add-on that installs [`@agegr/pi-web`](https://github.com/agegr/pi-web) — a browser workspace for the [`pi`](https://github.com/earendil-works/pi) coding agent — plus the full [`pitch_video`](#video-pipeline-v0110) pipeline (ffmpeg / Playwright / edge-tts / rclone).

AI providers (GLM, MiniMax, OpenAI, OpenRouter, Anthropic, DeepSeek, Groq, …) are configured **inside the pi-web UI** — open the Models panel, paste a key, done. No addon restart, no HA config edit.

pi-web imports `@earendil-works/pi-coding-agent` as an in-process SDK, so there is no separate agent daemon — one process handles both UI and inference.

## Installation capacity

Before selecting **Install** or **Update**, check the HAOS data disk and require
at least **10 GB free**. Downloading and unpacking the image needs temporary
space in addition to existing add-ons, backups and images. The 2026-10-26
Supervisor test filled the disk and failed when installing 0.15.0 with only
2.1 GB available. Recover capacity or expand storage before retrying; do not
treat the 10 GB threshold as a measurement of the installed image size.

Local source builds need more space for dependencies, build layers and caches.
Use the official GitHub image build workflow if the HAOS disk lacks that
capacity. Supervisor pulls the image before the add-on can start: runtime
checks cannot guard this earlier download. Perform the check before invoking
Supervisor's install/update operation.

## Configuration

The addon settings page holds **container-level knobs only**. Everything AI-related lives inside pi-web now.

| Option | Type | Default | Notes |
|---|---|---|---|
| `log_level` | `error` \| `warn` \| `info` \| `debug` | `info` | Applied to bashio (startup/init) AND exported as `LOG_LEVEL` for pi-web's Next.js pino logger. Switch to `debug` when troubleshooting video pipeline or Playwright issues; `warn` to silence chatty info messages. |
| `timezone` | string (optional) | `Asia/Taipei` | Default for new installations. Enter another IANA time zone, such as `Asia/Tokyo` or `America/New_York`. Leave empty to inherit the container time zone, or enter `UTC` to select it explicitly. Save and restart the app to apply the change to log timestamps, session file names and subtitle timing. |
| `reset_video_tools` | bool | `false` | One-shot: on boot, wipes `/data/pi-agent/venv`, `/data/pi-agent/playwright-cache`, and the install sentinel, forcing `video-tools-init` to re-download the full 720MB tool set. **Auto-toggles back to `false` via Supervisor API after execution** so you don't get stuck in a redownload-every-restart loop. |
| `env_vars` | list of `{name, value}` | `[]` | Advanced escape hatch. Each entry becomes a `KEY=VALUE` export into the pi-web process (proxy config, provider base-URL overrides, Playwright download mirrors, etc.). `name` is validated against `^[A-Za-z_][A-Za-z0-9_]*$` — invalid names are skipped with a warning line in Logs rather than crashing the whole script. **Not** the place for AI provider keys — those live in the pi-web UI. |

**Upgrading to 0.15.37.** A missing timezone key picks up the new default. Explicitly saved settings, including an empty string, take precedence. If you set `TZ` in `env_vars`, it overrides the time zone of the Pi Web process after the system time zone is set.

### AI provider keys — migration from ≤v0.12.x

v0.13.0 removes the seven `*_api_key` addon options. If you had keys pasted there:

1. Upgrade the addon.
2. Open **Pi Agent** (sidebar) → **Models** panel.
3. Add each provider and paste its key. Keys are stored inside `/data/pi-agent/` (persistent, backed up by HA snapshots).
4. Removed values in your old `/data/options.json` are ignored — HA drops keys not present in the new schema on first save.

There is **no auto-import** from the old addon options — those values are only visible to the Supervisor, and pi-web has its own storage. The addon logs no longer show a per-provider self-check line either; use the Models panel's "Test" button in pi-web instead.

## Accessing the UI

pi-web is served through **HA Supervisor Ingress** at `/hassio/ingress/woow_ha_pi_agent` — no ports are published on the LAN. Two easy entry points:

- **Open Web UI** button on the add-on's Info tab
- **Pi Agent** entry in the HA sidebar (visible to admins only; controlled by `panel_admin: true` in `config.yaml`)

Because the URL rides on your existing Home Assistant hostname/port, it works transparently over HA's local network, Nabu Casa remote UI, or any reverse proxy already fronting HA. No `extra_allowed_hosts` / whitelist config is required — nginx rewrites the upstream `Host` header to `localhost` so pi-web's `isApiRequestAllowed()` always passes.

### HAOS virtual-machine networking

On the PaaS KubeVirt deployment, the HAOS VM uplink has MTU 1450 while HAOS's default `hassio` Docker bridge has MTU 1500. That mismatch can let DNS resolve while HTTPS traffic from an add-on stalls. The add-on therefore uses HAOS host networking for outbound traffic. Its nginx listener binds only the Supervisor bridge gateway `172.30.32.1:30142`, accepts only the Supervisor ingress peer `172.30.32.2`, and proxies to loopback-only pi-web on `127.0.0.1:30141`. Browser traffic still enters through authenticated Home Assistant Ingress; no LAN listener is opened.

The sidebar entry is enabled automatically on every boot via a Supervisor API POST — fresh installs get the sidebar tile without hunting for the "Show in sidebar" toggle.

## Watchdog

`config.yaml` declares `watchdog: http://[HOST]:[PORT:30142]/api/home`. HA Supervisor probes that URL periodically, and restarts the add-on if pi-web stops responding. The nginx front proxies `/api/home` to pi-web without auth so the Supervisor probe hits a live handler.

## Data locations

| Path | Contents | Persistent? |
|---|---|---|
| `/data/pi-agent/sessions/` | pi session `.jsonl` files (one per conversation) | Yes — per-addon, backed up by HA snapshots |
| `/data/pi-agent/models.json` | Provider + model registry (editable via pi-web UI) | Yes — user edits survive restarts |
| `/data/pi-agent/auth.json` | OAuth tokens for providers configured via `/login` | Yes |
| `/data/pi-agent/ai-accounts/` | Saved Claude Code / Codex logins from **Settings → AI 帳號** (folders 0700, files 0600) | Yes — included in HA backups, like the CLIs' own login files |
| `/data/pi-agent/home/pi-cwd-*/` | Ephemeral worktrees created by the pi coding agent (via `HOME=$DATA_DIR/home`) | Yes — survives addon updates |

Before v0.10.0, `pi-cwd-*` worktrees landed on the container root filesystem and vanished on every image update. `HOME` is now redirected into `/data/pi-agent/home` so the pi coding agent's default workspaces persist alongside sessions.

## CJK filenames (v0.14.0)

Upstream `@earendil-works/pi-coding-agent` folds U+00A0, U+2000–200A, U+202F, U+205F and **U+3000 IDEOGRAPHIC SPACE** to an ASCII space on every read, write and edit, and builds its read fallback chain from the already-folded path. Untreated, that produces two silent failures:

- a write to `台灣　報告.txt` lands at `台灣 報告.txt`, while the success message is built from the path you asked for — *"Successfully wrote 10 bytes"* to a file that does not exist;
- two files differing only by space type **cross-read**: ask for `Q1　報告.txt` and you get the contents of `Q1 報告.txt`, with no error raised.

U+3000 is ordinary in Traditional Chinese and Japanese filenames, so this is data loss with a success message rather than an edge case.

Since v0.14.0 the image patches this at build time (`patches/fix-unicode-space-paths.mjs`). Folding becomes a **read-only fallback** — a path pasted with a non-breaking space from a web page still resolves — while writes always land exactly where you asked. The patch asserts every hunk it applies, so a future `PI_WEB_VERSION` bump fails the build rather than shipping an image that quietly lost the fix.

Still unfixed upstream as of pi-coding-agent 0.85.1.

## Moving between a chat and Settings

Upstream `@earendil-works/pi-coding-agent` caches extension code for **one** working folder and empties that cache whenever a load asks for another folder. Pi Web opens chats in the project folder, but Settings, the model list, login/logout and the MCP connection test use `/data/pi-agent`. Every move between a chat and Settings therefore evaluated every installed extension again: 25.9 s with eight extensions on a real install, during which Pi Web answered nothing and the MCP page reported "Pi Web 沒有及時回應".

The image keeps one cache per folder, for the four most recently used folders (`patches/fix-extension-cache-per-cwd.mjs`). Within one folder nothing changes, and an explicit reload still reads every extension again. The patch asserts every hunk it applies, so a Pi Web or SDK bump (`PI_WEB_VERSION`, `patches/pi-web-source/build-pins.json`) that changes the loader fails the build rather than shipping without the fix. `patches/tests/extension-cache-live.test.mjs` checks the SDK of every build: a chat and Settings, alternating, evaluate an extension once each.

Still unfixed upstream as of pi-coding-agent 1.8.0.

## Video pipeline (v0.11.0+)

The addon ships every CLI the `pitch_video` workflow (TTS → capture → segments → xfade → SRT → burn → verify → Drive upload) needs. Split across two layers:

**Baked into the image** (survive addon restart automatically):

- `python3` + venv/pip
- `ffmpeg` / `ffprobe` (with `libass`, `libx264`, `aac`)
- `fonts-noto-cjk`, `fonts-noto-color-emoji`, `fontconfig` — CJK + emoji subtitle burn
- `rclone` (current .deb, not Debian's stale package)
- Chromium runtime shared libs (`libnss3`, `libatk-bridge2.0-0`, `libcups2`, `libxcomposite1`, `libxdamage1`, `libxrandr2`, `libgbm1`, `libpango-1.0-0`, `libcairo2`, `libasound2`, `libatspi2.0-0`)

**Downloaded to `/data/pi-agent/` on first boot** (persist across addon updates, ~720MB total):

- `/data/pi-agent/venv/` — Python venv with `playwright`, `edge-tts`, `pyyaml`, `mutagen`
- `/data/pi-agent/playwright-cache/` — Chromium browser binary (via `PLAYWRIGHT_BROWSERS_PATH`)

Bootstrap is handled by the `video-tools` s6-overlay longrun, which runs the `video-tools-init` script in the background (stopping the add-on mid-install interrupts it; the next start discards the unfinished venv and installs again), gated by the sentinel `/data/pi-agent/.video-tools-installed`. Cold-boot install runs once (may take 3-8 min on Raspberry Pi 4 / slow networks); subsequent boots exit in <100ms.

### First-run: configure rclone for Google Drive

The video pipeline's `push_drive.sh` uploads via `rclone`. The addon can't run `rclone config` non-interactively (OAuth needs a browser), so the token has to be minted once by the user:

```sh
# From the addon's Terminal tab (or `docker exec -it addon_woow_ha_pi_agent bash`):
rclone --config=/data/pi-agent/rclone/rclone.conf config
# Follow the prompts: n (new remote) → name it e.g. WOOWTECH → drive (Google Drive)
# → paste your client_id/secret (or use rclone's default) → autoconfig? y →
# a browser tab opens; sign in; paste the returned token back.
```

The `rclone.conf` file is **inside** the HA snapshot backup (unlike the venv, the Chromium cache and the download caches in `home/.cache` and `omnigent-plugin/uv-cache`, which are excluded), so restoring a snapshot restores your Drive token.

### Project layout

Place per-video project directories under `/data/pi-agent/projects/`:

```
/data/pi-agent/projects/pitch_video/
├── script.yaml
├── timeline.json
├── video/
│   ├── tts.py
│   ├── capture.py
│   ├── build_segments.sh
│   ├── concat_xfade.py
│   ├── build_srt.py
│   ├── build_final.sh
│   ├── verify.py
│   └── push_drive.sh
├── clips/          ← Playwright output (excluded from HA snapshot)
├── segments/       ← ffmpeg intermediate (excluded from HA snapshot)
└── final.mp4       ← included in snapshot
```

The `pi-web/run` script exports `PATH=/data/pi-agent/venv/bin:$PATH` + `PLAYWRIGHT_BROWSERS_PATH` + `RCLONE_CONFIG` before `exec pi-web`, so any shell the pi coding agent spawns to run `python3 video/tts.py` transparently picks up the venv python, the browser cache, and the rclone config.

### Retry a failed install

If `video-tools-init` fails mid-download (e.g. network blip) the pi-web UI still works, but the video pipeline steps will fail. To retry:

```sh
rm /data/pi-agent/.video-tools-installed
# Then restart the addon from the HA UI.
```

Logs from each retry show up in the addon Logs tab under the `video-tools-init` prefix.

### Env variables set for you

| Variable | Value | Used by |
|---|---|---|
| `PATH` (prefix) | `/data/pi-agent/venv/bin` | `python3`, `playwright`, `edge-tts` resolve to venv |
| `PLAYWRIGHT_BROWSERS_PATH` | `/data/pi-agent/playwright-cache` | Playwright locates its persistent Chromium |
| `RCLONE_CONFIG` | `/data/pi-agent/rclone/rclone.conf` | `rclone` uses the persistent OAuth token |

## Security notes

- pi-web has **no application-level authentication**. Access control is delegated to Home Assistant: only HA users can hit the ingress endpoint, and the sidebar tile is gated to admins via `panel_admin: true`.
- Provider API keys are stored **inside pi-web** under `/data/pi-agent/` (persistent, covered by HA snapshots). Neither the addon nor pi log the values. Since v0.13.0 the addon `options.json` no longer holds any AI keys — rotate them in the pi-web Models panel.
- The `env_vars` escape hatch is unvalidated *content-wise* — anything you set becomes a process env var. Do not paste secrets you would not otherwise trust in `/data/options.json`; that file lives on the HA host disk and is snapshotted with backups.
- The nginx `X-Ingress-Path` header is whitelist-validated against `^/api/hassio_ingress/[A-Za-z0-9_-]{16,128}$` before it can reach any `sub_filter` body-rewrite or the shim's `window.__INGRESS_PATH__` literal — defense-in-depth against a misconfigured upstream proxy letting the client shape the header.
- **The browser terminal (v0.14.0) is a root shell in the add-on container**, reachable from the UI at `POST /api/terminal`. This is not a new trust boundary: the agent's `bash` tool has always run arbitrary commands in the same container with the same privileges, so anyone who could open a chat could already do everything the terminal allows. What changed is that it is now direct rather than model-mediated. HA login plus `panel_admin: true` remain the controls. pi-web (0.12.0 and later; 0.25.0 since add-on 0.16.0) includes the upstream password-bypass fix; its `PI_WEB_PASSWORD` Basic Auth is deliberately not set — a second password in front of an already-authenticated Ingress endpoint is friction without a matching gain.

## Troubleshooting

- **UI loads but chat returns 401** — API key wrong. Open the **Models** panel inside pi-web, edit the failing provider, paste a fresh key, and hit **Test**. No addon restart needed. (Reminder: as of v0.13.0, keys live inside pi-web, **not** in the addon Configuration tab.)
- **Chat returns 402 / 429** — auth OK but out of credits / rate-limited. Refill the provider account or switch to another provider from the Models dropdown.
- **"Open Web UI" button does nothing / 404 from ingress** — reload HA (`ha core restart`); the ingress token is minted at add-on start and occasionally needs the Supervisor to re-register the panel.
- **Assets 404 under ingress prefix (blank page, network tab shows `/_next/...` 404s)** — should be handled by the nginx sub_filter wrapper + injected `</head>` shim (fetch / EventSource / XHR / history / setAttribute / property-setter interception). Check `ha addons logs b9cf5676_woow_ha_pi_agent` for nginx errors; look for a request path that does not start with `X-Ingress-Path`, which means Supervisor didn't inject the header.
- **Sidebar tile missing** — the Supervisor API POST during boot occasionally fails on slow supervisors. Toggle "Show in sidebar" manually on the add-on's Info tab.
- **Worktree disappeared after addon update** — should not happen since v0.10.0 (`HOME=/data/pi-agent/home`). If you upgraded from ≤v0.9.1, pre-existing worktrees were on the ephemeral rootfs and did not carry over — recreate them under `HOME` this time.


## Pi Web 0.25.0 (0.16.0)

0.16.0 起內建 Pi Web 0.25.0（上游 v0.25.0 `167d493f`，Next.js 16.5.1、Pi SDK 1.11.0），仍從固定的上游原始碼建置，並套用三支與 PaaS k3s、Podman 相同的原始碼補丁（`patches/pi-web-source/build-pins.json`）：依賴安全版本、預覽密鑰穿過連結輪替（`.next` 由 root 擁有、服務以 UID 1000 執行）、設定頁的 Omnigent／Agent Connect／AI 帳號分頁。

- `pi-web update` 在 add-on 內停用（會裝上未修補的 npm 版）；要新版 Pi Web 請更新 add-on。`PI_WEB_SKIP_VERSION_CHECK=1`，不顯示「有新版」提示。
- 0.25 的執行紀錄 `/data/pi-agent/pi-web-run` 不進 HA 備份。
- Ingress：nginx 在 `</head>` 注入的路徑改寫照舊以 `/api/`、`/_next/` 等前綴比對，0.25 新增的路由（Debug 面板、`@` 路徑補完、HTML 預覽、HTTP proxy、通知、佇列模式、外掛啟用／停用）都在 `tests/shim-routes.mjs` 裡檢查。檔案樹「下載」（直接指定 `a.href`）、「查看完整歷史」（`window.open`）與 HTML 預覽的「點選元素」也經過 ingress 前綴。
- 退回 0.15.46 時對話紀錄仍讀得到（SDK 對話格式第 3 版未變）。

## Omnigent

映像已包含固定的 `pi-omnigent-plugin v0.3.34`、Python 3.12 與 Omnigent SDK 0.16.0。首次啟動自動註冊插件，不建立設定對話；連線綁定資訊只在 **Settings → Omnigent** 輸入。

1. 開啟 HA 側邊欄的 Pi Agent，進入 **Settings → Omnigent**（緊接 MCP；手機在設定的分頁清單點選）。原生設定分頁會開啟受 HA ingress 保護的設定表單。
2. 每次全新設定都需輸入 Server URL、帳號及密碼；不內建預設 server、不沿用另一容器的登入。密碼欄位遮罩，送出／離開頁面後清空，不存於對話。
3. 登入後查看目前已安裝引擎與模型。缺少供應商授權時，在 **Settings → AI 帳號** 完成 Claude Code／Codex 官方登入（或在同一 addon 的終端執行），或在 Pi Web Models 設定 Pi 模型。
4. 選擇引擎及模型後按 **驗證實際對話**。此動作才會建立測試對話並使用模型額度；全部已安裝引擎實際回覆並停止測試後才顯示 ready。
5. 按 **開啟 Omnigent**，在服務端選擇主機、引擎、模型與模組進行一般對話。取消連線只影響此 addon；既有歷史對話保留。

主機離線時（例如 host 程序因記憶體不足結束），設定頁會顯示 **重新連線**：以此 addon 先前完成的登入恢復同一個 host，不需輸入密碼，也不發送模型訊息。設定頁會顯示插件回報的問題原因碼；插件提供提示時，依頁面語言顯示下一步。若主機身分已被另一個 Omnigent 帳號使用（`NEEDS_RESET_ID`），在 addon 終端執行 `omnigent host reset-id --yes`，再於設定頁重新登入；server 上原本的 host 記錄不會自動刪除。背景啟動與恢復的結果會以狀態與原因碼寫入 addon 日誌。

此版本使用 **Pi Web 0.25.0**（0.16.0 起），原生 Omnigent 設定分頁與獨立頁使用相同的私有 bridge。Pi Web 0.25 在設定開著時保留看過的分頁，關閉設定才會卸載登入表單；在表單按 Escape 可關閉設定。Addon 內的 `pi-omnigent` 會拒絕 `install-ui`、`activate`、`install-host` 與 `launch-web`：它們會建立只支援 Pi Web 0.10 的介面副本或第二個 Pi Web 啟動器；其他指令照常交給插件。連線資料只由設定頁表單處理。

既有自訂插件來源、連線資料與原生 Plugins 停用狀態都保留；移除插件後重啟不會自動裝回。需要恢復時在 Plugins 新增本機來源 `/opt/woow/pi-omnigent-plugin`，或安裝公開 GitHub source。來源與首次註冊記錄位於 `/data/pi-agent/omnigent-plugin/image-seed.json`。底層套件、host 身分及設定沿用原插件路徑並包含於 HA 備份。

本頁經由原有 Supervisor ingress 驗證與 nginx 來源限制，後端只監聽 `/run/pi-agent-settings/omnigent-ha.sock`（0.15.33 起移出資料夾：`/data/pi-agent` 設成 700 也不影響本頁與 Agent Connect 頁）。不新增 LAN 連接埠。映像不包含 server 憑證或模型登入，不自動安裝或更新缺少的引擎。

## Agent Connect 0.1.30 and Omnigent 0.3.45 (0.16.0)

HA `0.16.0` bundles the Agent Connect `0.1.30` and Omnigent `0.3.45` GitHub
Release archives (SHA-256 `1d2b00f4aa04c59b09e81d797a78e2679c0a7ce0d8931b498834d8582d7816f8` and
`89b69e8fe989d240cd2522bd3462f245e7d7da37a1dd2523885120ceeee25ccc`). Agent Connect 0.1.30 declares the Pi SDK
as a peer dependency, so Pi Web 0.25 no longer shows a warning about
`/opt/woow/pi-paseo-plugin/package.json` in every new chat (it covered the
first reply). Nothing else changes for users: the Paseo daemon, runtime,
pairing data and Better Paseo stay the same, and Omnigent 0.3.45 is 0.3.44's
code. See the [pair note](docs/AGENT_CONNECT_0.1.30_PAIR.md).

## Agent Connect 0.1.29 and Omnigent 0.3.44 (0.15.42)

HA `0.15.42` bundles the Agent Connect `0.1.29` and Omnigent `0.3.44` GitHub
Release archives (SHA-256 `49ac82a60d8ef0bcd71acb1ca822bcec83e80ac7a34f13e37ae1f0582715adb7` and
`bcad5ea3d032240f943c1b55266c3e0c110785efe61b1ac11757f5e442bb7091`; combined patch
`5762db121641d8c686003d57c45a0b31264022d9357f1bcbcf35e0246e7356b6`). Paseo stays on the official daemon
0.18.1; the runtime is now `0.18.1-r1-650ff47586d4` because its dependency lock
took security updates. Agent Connect 0.1.29 no longer hangs at 「啟動中」 after a
stop followed by a start, corrects an older group-readable identity file to
0600, reports an error code that the settings page explains, and turns
dictation off by default (see below). Omnigent 0.3.44 accepts Agent Connect
0.1.29 and 0.1.28. The update restarts the add-on; if Settings → Agent Connect
still reports `RESTART_REQUIRED`, press 「停止服務」 and then 「啟動服務」 once.
Pairing, server identity, workspaces, Tasks data and configuration are kept.
See the [pair note](docs/AGENT_CONNECT_0.1.29_PAIR.md).

**語音聽寫（dictation）預設關閉。** Paseo 0.18.1 本身預設開啟，第一次啟動會下載約 630 MB 的語音模型。Agent Connect 0.1.29 起，`/data/pi-agent/pi-paseo/daemon/config.json` 沒有 `features.dictation.enabled` 時寫入 `false`；您設過的值保留。要用聽寫：在 Paseo App 的主機設定打開，或把該值改成 `true`（服務執行中會即時套用）。舊版已下載的模型不會自動刪除；0.15.44 起不再進 HA 備份；0.15.45 起映像內有 `bzip2`，下載的模型能解壓、聽寫能就緒；還原 HA 備份後，啟動時會把 Agent Connect／Paseo 身分檔權限改回 0600／0700，不必再手動 chmod；不用的話，停止 Agent Connect 後刪除 `/data/pi-agent/pi-paseo/daemon/models/local-speech`。

## Agent Connect 0.1.28 and Omnigent 0.3.43 (0.15.29)

HA `0.15.29` bundles the Agent Connect `0.1.28` and Omnigent `0.3.43` GitHub
Release archives with their exact adapter and combined-patch digests, and the
official Paseo daemon 0.18.1 with runtime `0.18.1-r1-5c179b2ea977` and the Better Paseo
Tasks builtin rebuilt from woowtech-smart `15153f0c`. Omnigent 0.3.43
accepts only Agent Connect 0.1.28, so the two always move together. The update
restarts the add-on; Paseo keeps its server ID, keys, pairing, workspaces,
Tasks data and configuration. A Paseo switched off under Agent Connect
0.1.4–0.1.23 stays off. Archive hashes, release URLs and provenance are in
`candidate-packages/manifest.json` and `cli-runtime/versions.json`; see the
[pair note](docs/AGENT_CONNECT_0.1.28_PAIR.md).

## Smart Tasks (Agent Connect 0.1.25; historical 0.15.26 behavior)

The built-in Better Paseo 1.7.0 adds Tasks to the official Paseo 0.17.4 daemon. Tasks are on by default; chat enhancements and automatic update checks are off, and plugin self-update is managed by the add-on bundle. Restarting activates runtime `0.17.4-r2-a651f42711da`. Existing pairing and Paseo data, including server identity, conversations, settings and Tasks records, remain in place. No re-pairing or data reset is required. See [HA integration, Ingress and upgrade notes](docs/PASEO_HA.md#smart-tasks-01526).

## Agent Connect（Paseo）

映像已包含 Agent Connect 0.1.30、Better Paseo 1.7.0 與預先安裝的 Paseo 0.18.1（runtime `0.18.1-r1-650ff47586d4`）。**Settings → Agent Connect**（緊接 Omnigent）可在 Woowtech Smart、Apporo Smart 與 Paseo 之間擇一，沿用本機 Claude Code、Codex 與 Pi 的登入，透過加密 relay 連線；不建立設定對話，只有按下配對按鈕才開始配對。

1. **Paseo 選項現在開啟官方網站 https://app.paseo.sh/**（新分頁），與兩個 Smart 選項各自開啟自己的官方網站相同。Add-on 不再內建或提供 Paseo 網頁（`/paseo-web`）。
2. 按 **產生連線連結** 後，只接受 `https://app.paseo.sh/#offer=<base64url>` 這個固定格式（Smart 選項則是各自官方網站的同格式連結）；其他網址、連接埠、路徑或查詢字串一律拒絕。
3. 更新後請重新啟動 Add-on（Supervisor 套用更新時會自行重啟）。先前透過舊的 `/paseo-web` 配對過的瀏覽器，需要在 app.paseo.sh 重新配對一次：開啟設定頁、產生連結並開啟。主機身分、供應商登入與對話保留；舊的 `/paseo-web` 分頁與書籤不再可用。
4. 「允許代理彼此協作」開關（Agent Connect 0.1.22 起，預設關閉）不在此設定頁；本頁只儲存連線標的，不會變更它。
5. 已知差異：先前內建的 Paseo 網頁帶有兩項顯示修補，上游尚未合併（getpaseo/paseo#7908）：回覆途中重新整理時回覆重複顯示，以及長回覆在重新連線後被截斷。官方網站可能再次出現這兩個情況。我們在 2026-11-25 的自測中，app.paseo.sh 0.17.4 搭配 0.11.2 的 daemon 兩者都沒有重現，但無法保證。主機上的對話本身不受影響。

HOME 裡只含舊版本的 runtime 不再觸發多餘的約 0.7 GB 安裝：啟動器會改選已就緒的映像 runtime。能供已註冊插件使用的持久 runtime 仍優先；明確指定的 `PI_PASEO_RUNTIME_DIR` 不被取代。選擇時不搬移或刪除使用者檔案。0.17.4 會轉換部分語音設定與 agent 記錄；新預設值、Smart 配對限制與退回舊版的步驟見 [HA Ingress、升級與驗證說明](docs/PASEO_HA.md)。

## AI 帳號（Claude Code／Codex 登入）

**Settings → AI 帳號**（緊接 Agent Connect）管理這台主機上 Claude Code 與 Codex 的登入：可以存好幾個帳號，一次用一個，一鍵切換。不用開終端機。

1. **登入**：Claude Code 按「登入」後，頁面給出官方登入頁連結（新分頁），在官方網站登入、授權後把頁面顯示的授權碼貼回來；Codex 則顯示一組一次性代碼，到 OpenAI 的裝置登入頁輸入，完成後頁面自動更新。若 OpenAI 頁面說不能用裝置碼登入，到 ChatGPT 設定的「安全性」開啟 Codex 的裝置碼登入後重試。
2. 每次登入都在 `/data/pi-agent/ai-accounts/.login-*` 的暫存資料夾進行（`CLAUDE_CONFIG_DIR`／`CODEX_HOME` 指向它），成功才換成使用中的登入；失敗、取消或 15 分鐘逾時都不會動到原本的登入，暫存資料夾隨即刪除。同一時間只能有一個登入在進行。
3. **切換**：先把目前使用中的登入存回（CLI 會自動更新權杖，存的是最新的），再換上選的帳號。Claude Code 只替換 `~/.claude/.credentials.json` 的 `claudeAiOauth` 與 `~/.claude.json` 的 `oauthAccount`，MCP 登入與其他設定不動；Codex 替換 `~/.codex/auth.json`（是連結時寫到連結指向的檔案）。有設 `CLAUDE_CONFIG_DIR`／`CODEX_HOME` 環境變數時以它們為準。
4. 切換後，**新開的對話**才會用新帳號；已開著的對話（包括 Omnigent、Agent Connect 的對話）請關掉重開。不會自動重啟任何程式。
5. **移除**只刪這台主機存的副本，不會登出或撤銷官方帳號；要撤銷請到官方網站的帳號設定。使用中的帳號不能移除。**登出（保留存檔）**把使用中的登入存起來後移除，之後可一鍵切回；不會呼叫 CLI 的 logout（那會向官方撤銷）。
6. 不是從本頁登入的帳號（例如在終端登入的）也會顯示為「目前使用」，可以按「儲存這個登入」；切換時也會自動先存起來，不會遺失。
7. **頁面靠權杖認帳號，不只看名稱。** Claude Code 把權杖（`.credentials.json`）和帳號名稱（`~/.claude.json` 的 `oauthAccount`）分開存，還開著的舊對話可能把舊帳號的名稱寫回去，所以：存過的權杖一律歸它原本的帳號（`ai-accounts/claude/state.json` 只記雜湊，不記權杖）；Claude Code 自己更新權杖時，後端每 5 秒看一次登入檔，新權杖接在原本的帳號後面；名稱和權杖一起換了，才當成在別處重新登入的帳號。登入檔 2 秒內剛被寫入時先不判斷；這時若一定要存目前的登入（例如按了切換），會另存成一份沒有名稱的副本，不會混進別的帳號，確認後可以移除。Claude Code 讀不了的 `.credentials.json` 會改名成 `.credentials.json.unreadable-<時間>` 留在原處，不會直接蓋掉；切換寫到一半失敗時，會把原本的權杖放回去。存檔壞掉的副本不會被寫入，也可以直接移除。**已知限制**：還開著的舊對話若自己換了新權杖並寫回登入檔，或同一個 5 秒內權杖和名稱都被換掉，本機分不出那是誰的權杖（Claude Code 2.1.350 換權杖前會鎖檔並重讀，正常不會這樣）；發現帳號不對時，用「新增帳號／重新登入」重新登入那個帳號即可修正。
8. 附加元件設定的 `env_vars` 若含 `CLAUDE_CODE_OAUTH_TOKEN`、`ANTHROPIC_API_KEY` 或 `ANTHROPIC_AUTH_TOKEN`，Claude Code 會優先用它們，頁面會提醒（只顯示名稱）。

只管理這台主機；Pi 本身的模型登入在 **Models**。登入連結與代碼只出現在這個受 HA 保護的頁面，不寫入日誌；日誌只記錄階段與原因碼。後端只監聽 `/run/pi-agent-settings/ai-accounts-ha.sock`，不新增連接埠。存的登入副本與 CLI 自己的登入檔一樣是明文 JSON（0600），包含在 HA 備份裡。

## HA 0.15.31 非 root 執行

Pi Web 與其 provider／終端機使用固定 UID/GID 1000，沿用原持久 HOME。
升級只移轉私有資料所有權；自訂外部 root-only 路徑需另外指定存取權。
移轉範圍、拒絕條件、回復與驗證限制請見 [非 root 執行說明](docs/NONROOT_RUNTIME.md)。
