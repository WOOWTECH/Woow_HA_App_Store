## 0.16.1

- 修正：還原 HA 備份後，金鑰檔不再讓容器裡每個帳號都讀得到。HA 還原把檔案寫回成 0644、資料夾 0755（備份裡是 0600／0700），而 Pi Web 會原地改寫 `settings.json`、`models.json`，所以會一直保持 0644。現在 `pi-agent-init` 每次啟動（在 `ownership.py` 之後、任何服務啟動之前）用 `identity_modes.py` 把下列項目改回只有本人可讀寫：
  - 檔案拿掉群組與其他人的權限（0644→0600）：`settings.json`、`models.json`、`auth.json`、`mcp.json`、`home/.claude/.credentials.json`、`home/.claude.json`、`home/.codex/auth.json`、`home/.codex/config.toml`、`rclone/rclone.conf`（都在 `/data/pi-agent/` 底下）。
  - 資料夾改回 0700：`ai-accounts/`、`home/.claude/`、`home/.codex/`、`rclone/`。
  - 0.15.45 起的 Agent Connect／Paseo 身分檔照舊處理。
- 規則和身分檔相同：只處理存在、擁有者是 UID 1000 的項目；不建立、不讀、不改內容；不跟隨符號連結（金鑰路徑或上層是連結就不動），硬連結的檔案不動；可以重跑；失敗只記警告，不擋啟動。
- 測試：`tests/identity-modes.test.py` 加入金鑰檔與資料夾、別的擁有者不動、外連符號連結與硬連結不動；`tests/ha-nonroot` 真映像以 0644／0755 種子模擬還原，確認啟動後回到 0600／0700。
- 只改權限，設定內容、登入狀態與對話都不變；不必重新登入或重新設定。

- Fix: after an HA restore, secret files are no longer readable by every account in the container. A restore writes files back as 0644 and directories as 0755 (the backup holds 0600/0700), and Pi Web rewrites `settings.json` and `models.json` in place, so they stayed 0644. At every start `pi-agent-init` (after `ownership.py`, before any service) now has `identity_modes.py` give these entries under `/data/pi-agent/` their private modes back: files lose group and other bits (0644→0600) — `settings.json`, `models.json`, `auth.json`, `mcp.json`, `home/.claude/.credentials.json`, `home/.claude.json`, `home/.codex/auth.json`, `home/.codex/config.toml`, `rclone/rclone.conf`; directories 0700 — `ai-accounts/`, `home/.claude/`, `home/.codex/`, `rclone/`. The Agent Connect / Paseo identity entries (since 0.15.45) are handled as before.
- Same rules as for the identity files: only existing entries owned by UID 1000; nothing is created, read or rewritten; symbolic links are not followed (a link at the path or in a parent leaves it alone) and hard-linked files are left alone; safe to re-run; a failure only logs a warning and never stops the start.
- Tests: `tests/identity-modes.test.py` covers the secret files and directories, other owners, links out of the data folder and hard links; the `tests/ha-nonroot` image test seeds 0644/0755 like a restore and checks 0600/0700 after start.
- Modes only: settings, logins and chats are unchanged; no new sign-in or setup is needed.

## 0.16.0

- Pi Web 從 0.12.0 升到 **0.25.0**（上游 `agegr/pi-web` v0.25.0 = `167d493f`，Next.js 16.5.1、Pi SDK 1.11.0）。照舊從固定的上游原始碼建置，不用 npm 的預編譯版。共用 runtime 0.1.6、Paseo daemon 0.18.1 不換。
- 三支原始碼補丁跟 PaaS k3s、Podman 逐位元組相同（`patches/pi-web-source/build-pins.json` 的 `sourcePatches`，依序套用，套用前先驗 sha256）：
  - 依賴：與 Native 0.2.25 相同的 package.json/lock（parse5 8.1.1、semver 7.8.6、dompurify、ws 8.23.1、es-toolkit、hast-util-* 的 overrides；HA 原本多的 ws override 已內含），加上固定的 Next build id。建置時的 `npm audit --audit-level=high` 照舊擋關。
  - 預覽密鑰輪替：0.25 上游每次啟動都轉兩個密鑰檔，轉不了就拒絕啟動，但暫存檔寫在 root 擁有的 `.next` 裡，服務帳號（UID 1000）會一直起不來。補丁改成穿過連結寫進 `/var/cache/pi-agent-preview`。原本的 `preview-rotation.patch` 刪除。
  - 設定分頁：Omnigent、Agent Connect、AI 帳號三個分頁改成原始碼補丁（id、標籤、順序、`?embedded=1` 網址都和 0.12 相同）。框架網址在瀏覽器端用 nginx 注入的 `window.__INGRESS_PATH__` 組出，不再修改編譯後的 chunk（`patch-omnigent-settings.mjs`、`print-compiled-settings-pins.mjs` 刪除）。
- 不再需要的修補：ChatGPT 登入的裝置 ID（0.25 上游自己傳，`patch-chatgpt-device-id.mjs` 刪除，改成測試確認接線還在）、全形空白檔名（SDK 1.11 上游已修，`fix-unicode-space-paths.mjs` 換成 Native 0.2.25 版，只回報 upstream already fixed，並以真 SDK 實測）。擴充快取每資料夾一份（`fix-extension-cache-per-cwd.mjs`）照 SDK 1.11 的 `pathsEqual()` 重寫，仍然需要。
- `pi-web update`：0.25 新增的指令會裝 npm 上未修補的 Pi Web，`/usr/local/bin/pi-web` 改成 wrapper（`patches/pi-web-wrapper.sh`），`update` 和 `update --check` 一律拒絕；映像另設 `PI_WEB_SKIP_VERSION_CHECK=1`，不顯示「有新版」提示。
- 外掛換成已發布的 Agent Connect **0.1.30**（v0.1.30 = `0cf022b7`，sha256 `1d2b00f4…`）與 Omnigent **0.3.45**（v0.3.45 = `c4176e0c`，sha256 `89b69e8f…`）。Pi Web 0.25（SDK 1.11）只要外掛的 package.json 把 Pi SDK 列在 `dependencies`，每開一個新對話就在右上角跳出「Host-provided extension packages must be declared in peerDependencies…」警告，還會蓋住第一則回覆；Agent Connect 0.1.30 改成 `peerDependencies`（`"*"`），改用 Pi Web 自己的 SDK，警告不再出現。Omnigent 0.3.45 程式與 0.3.44 相同，只是配對資料改認 0.1.30（仍接受 0.1.29、0.1.28）。adapter 補丁、Paseo runtime `0.18.1-r1-650ff47586d4`、Better Paseo 都沒變。`tests/versions.test.mjs` 另檢查內建的外掛都沒有把 Pi 主機套件列在 `dependencies`。[配對說明](docs/AGENT_CONNECT_0.1.30_PAIR.md)。
- 備份：再排除 `**/pi-agent/pi-web-run`（0.25 記錄執行中 server 的 pid／port，每次啟動重寫）。還原端（PaaS）逐字比對 `backup_exclude`，加入這一項之前會顯示清單不符。
- 行為改變：
  - 設定畫面：0.25 在設定開著時保留看過的分頁（隱藏），所以 Omnigent 分頁的登入表單改成「關閉設定時」才卸載，切到別的分頁不再清空。手機的設定改成先列出分頁、進入後有「返回」，不再是下拉選單。
  - 預覽密鑰轉不了時，log 訊息改成上游的「Cannot start pi-web safely. .next/server/preview-props.json could not be read.」，不再附 EACCES 等錯誤碼。
  - 0.13～0.25 的上游新功能（Debug 面板、side chat、HTML 預覽、web cards、佇列模式、通知設定、外掛停用／啟用等）都在。Ingress 路徑改寫照舊以 `/api/` 前綴比對，新路由已加進 `tests/shim-routes.mjs`。
- Ingress 修正（nginx 在 `</head>` 注入的路徑改寫）：
  - 檔案樹右鍵「下載」：0.25 改成建立 `<a>` 後直接指定 `a.href = "/api/files/…?type=download"` 再點，不經過 `setAttribute`，所以會從 HA 本體下載而失敗。現在 `<a>` 的 `href` 與 `<iframe>` 的 `src` 直接指定時也加上 ingress 前綴（已加過的不重複）。
  - 「查看完整歷史」用 `window.open("/api/sessions/<id>/export?inline=1")` 開新分頁，以前（0.12 起）會開到 HA 本體；現在 `window.open` 的網址也加前綴。
  - HTML 預覽的「點選元素」：預覽框回報的頁面路徑帶 ingress 前綴，上游拿它跟沒有前綴的框架網址比對，比不到就不插入提及。現在只針對 `pi-web/picked` 這一種訊息、只在路徑以 `<前綴>/api/html-preview/` 開頭時去掉前綴，其他訊息原樣交給上游；上游原本對頁面路徑的檢查照舊。
  - `tests/shim-routes.mjs` 加 17 項：直接指定 `a.href`／`iframe.src`（含已加前綴、外部網址、blob 網址不動）、`window.open`、點選元素訊息（去掉前綴、其他訊息與 html-preview 以外的路徑不動、移除監聽）。
  - 整段注入程式是 nginx 的一個參數，nginx 上限 4096 bytes，超過就整個起不來（`too long parameter`）。路徑判斷改寫得更精簡（行為相同，原有路由測試全過），目前 4008 bytes；`tests/shim-routes.mjs` 另檢查長度。
- 退回 0.15.46：SDK 的對話格式仍是第 3 版，舊版讀得到 0.16.0 的對話；0.25 寫進 settings.json 的新鍵舊版會忽略。
- 測試：`tests/preview-rotation.test.mjs` 改寫成 0.25 的介面；`tests/omnigent-native-browser.mjs` 改成 0.25 的設定畫面（手機的分頁清單、分頁保留到關閉設定）；`tests/versions.test.mjs` 檢查三支補丁的 sha256、套用順序、wrapper 與 Dockerfile／CI 不再引用舊補丁；映像 smoke 檢查 `pi-web version`＝0.25.0、`pi-web update` 被拒；CI 另跑共用的 `container-layout-live`、`chatgpt-device-id-upstream`、`pi-sdk-cjk-paths`。

- Pi Web moves from 0.12.0 to **0.25.0** (upstream `agegr/pi-web` v0.25.0 = `167d493f`, Next.js 16.5.1, Pi SDK 1.11.0), still built from the pinned upstream source. Shared runtime 0.1.6 and Paseo daemon 0.18.1 stay.
- Three source patches, byte-identical with the PaaS k3s and Podman packages (`sourcePatches` in `patches/pi-web-source/build-pins.json`, applied in order, each hash-checked first): the dependency overrides of native 0.2.25 plus a fixed Next build id (the `npm audit --audit-level=high` gate stays); preview-secret rotation that writes through the links into `/var/cache/pi-agent-preview` (upstream 0.25 rotates at every start and refuses to start when it cannot, but put its temp file in the root-owned `.next`; replaces `preview-rotation.patch`); and Settings › Omnigent, Agent Connect and AI 帳號 as source, with the same ids, labels, order and `?embedded=1` addresses as 0.12, the frame address built in the browser from nginx's `window.__INGRESS_PATH__` (replaces the compiled-chunk patch).
- No longer patched: the ChatGPT sign-in device ID (Pi Web 0.25 passes it; a test fails the build if that wiring goes away) and CJK spaces in paths (fixed in SDK 1.11; the native 0.2.25 patcher reports "upstream already fixed" and a live SDK check runs). The per-folder extension cache patch is rewritten for SDK 1.11's `pathsEqual()`.
- `pi-web update` (new in 0.25) would install an unpatched npm Pi Web: `/usr/local/bin/pi-web` is now a wrapper that refuses `update` and `update --check`; the image sets `PI_WEB_SKIP_VERSION_CHECK=1`.
- The plugins move to the published Agent Connect **0.1.30** (v0.1.30 = `0cf022b7`, sha256 `1d2b00f4…`) and Omnigent **0.3.45** (v0.3.45 = `c4176e0c`, sha256 `89b69e8f…`). Pi Web 0.25 (SDK 1.11) shows "Host-provided extension packages must be declared in peerDependencies…" in every new chat for an extension that lists the Pi SDK in `dependencies`, and the toast covered the first reply; Agent Connect 0.1.30 declares it as a peer (`"*"`) and uses Pi Web's SDK, so the warning is gone. Omnigent 0.3.45 is 0.3.44's code with pair metadata for 0.1.30 (0.1.29 and 0.1.28 still accepted). The adapter patch, Paseo runtime `0.18.1-r1-650ff47586d4` and Better Paseo are unchanged. `tests/versions.test.mjs` also checks that no bundled extension lists a host-provided Pi package in `dependencies`. [Pair note](docs/AGENT_CONNECT_0.1.30_PAIR.md).
- Backups also leave out `**/pi-agent/pi-web-run` (0.25's records of running servers, rewritten at every start). The PaaS restore side compares `backup_exclude` verbatim and reports a mismatch until it knows this entry.
- Behaviour changes: Pi Web 0.25 keeps visited Settings sections mounted (hidden) while Settings is open, so the Omnigent sign-in form is cleared when Settings closes rather than when another tab is chosen; on a phone, Settings opens at a section list with Back instead of a drop-down. A failed preview rotation logs upstream's "Cannot start pi-web safely. … could not be read." without an error code.
- Ingress fixes in the injected `</head>` shim: the 0.25 file tree's right-click "Download" assigns `a.href = "/api/files/…?type=download"` and clicks it without `setAttribute`, so it downloaded from HA Core and failed; `<a>` `href` and `<iframe>` `src` property assignments now get the ingress prefix too (never twice). "View full history" (`window.open("/api/sessions/<id>/export?inline=1")`, broken under Ingress since 0.12) now opens through the prefix. The HTML preview's element picker reports the frame's prefixed path, which upstream compared with the unprefixed frame address, so picks were dropped; the shim strips the prefix from `pi-web/picked` messages whose page starts with `<prefix>/api/html-preview/` and passes every other message through untouched. `tests/shim-routes.mjs` has 17 new cases. The whole shim is a single nginx parameter, which nginx caps at 4096 bytes (`too long parameter` stops it from starting); the path predicate is written more compactly (same behaviour, all existing route cases pass), now 4008 bytes, and the test checks the size.
- Rolling back to 0.15.46 keeps conversations readable (SDK session format 3 unchanged); 0.12 ignores the new settings.json keys.

## 0.15.46

- 修正：記錄等級選 `warn` 後 add-on 起不來（`FATAL: Unknown log_level: warn`，容器停止）。設定頁提供 `warn`（與 PaaS、Podman 相同），但基底映像的記錄等級設定程序和 bashio 只認得 `warning`。現在 `warn` 對 bashio 視為 `warning`，pi-web 照樣收到 `LOG_LEVEL=warn`。原本選了 `warn` 而起不來的 add-on，升級後不用改設定就能啟動。
- 建置時以 sha256 鎖定基底映像的記錄等級程序；換基底版本時建置會失敗，要重新檢查這個修正。
- 測試：已安裝映像 CI 另以 `log_level: warn` 開機一次，確認容器持續執行、pi-web 程序的 `LOG_LEVEL` 是 `warn`。

- Fix: choosing `warn` as the log level stopped the add-on (`FATAL: Unknown log_level: warn`). The settings page offers `warn` (same as PaaS and Podman), but the base image's log-level oneshot and bashio only know `warning`. `warn` now means `warning` to bashio; pi-web still gets `LOG_LEVEL=warn`. An add-on that would not start with `warn` starts after the update without a settings change.

## 0.15.45

- 修正：語音聽寫裝得起來了。映像檔加入 `bzip2`（自己一層，約 0.1 MB）。Paseo 用 `tar xf` 解壓下載的語音模型（sherpa-onnx `*.tar.bz2`，預設約 482 MB），GNU tar 要呼叫 `bzip2`；底層映像沒有它，所以到 0.15.44 為止模型下載完都解壓失敗（`tar exited with code 2`），聽寫一直不會就緒。建置時用 `bzip2` 壓縮再解壓一次當檢查；CI 的映像測試以服務帳號對真的 `.tar.bz2` 跑 `tar xf`。
- 修正：用 HA 備份還原後 Agent Connect 不再停在 `DAEMON_IDENTITY_UNSAFE`。HA 還原把檔案寫回 0644、資料夾 0755（備份裡是 0600／0700），Agent Connect 只接受 0700 的 `pi-paseo/`、`pi-paseo/daemon/` 和沒有群組／其他人權限的身分檔，之前要手動 chmod。現在 `pi-agent-init` 在 `ownership.py` 之後、任何服務啟動之前，對固定清單裡**存在的**項目：資料夾改回 0700、檔案拿掉群組與其他人的權限（0644→0600）。清單照 Agent Connect 0.1.29 原始碼列出：`pi-paseo/` 與 `pi-paseo/daemon/` 兩個資料夾，`runtime.lock`、`daemon-instance.private.json`、`daemon/.pi-paseo-owner.json`、`daemon/.pi-paseo-pid-transition.guard`（這四個是證明檔，有群組／其他人權限就拒絕），`daemon/daemon-keypair.json`、`daemon/server-id`、`daemon/cli-client-id`、`daemon/config.json`、`daemon/paseo.pid`，以及 `host-registration.json`、`pairing.private.json`、`state.json` 等 Agent Connect 自己寫成 0600 的狀態檔。不建立、不讀、不改內容（同一個 inode、內容與修改時間不變）；不存在、是符號連結、不是服務帳號擁有、有硬連結或不是一般檔案的一律不動；每一層都用 O_NOFOLLOW 開啟、在開啟的描述元上改權限；重跑不會再改任何東西；失敗只記警告、不擋啟動（Agent Connect 自己仍會檢查並拒絕）。
- 備份：再排除三項（本人 2026-12-25 選定），只改 `backup_exclude`：
  - `**/ai-accounts/.login-*`：AI 帳號分頁網頁登入進行到一半時的私人資料夾（`ai-accounts/.login-XXXXXX`，含該次登入的秘密，下次啟動會清掉）。已儲存的帳號（`ai-accounts/<provider>/<id>/`）照舊在備份裡。
  - `**/home/.codex/packages`：Codex app-server 自行安裝的整份 Codex（約 430 MB），含一個指向映像外的絕對路徑符號連結 `current`；Codex 需要時會再裝。
  - `**/home/.local/share/pi-paseo/runtime`：舊版或手動安裝存在 HOME 的 Paseo runtime（每個版本約 0.7 GB）。還原後沒有它時，啟動器用映像內建的 `/opt/woow/paseo-runtime`（`runtime-dir.mjs`：沒有存放的 runtime 就直接用內建，不問外掛）；若當時用的外掛需要映像沒有的 runtime 版本，外掛會重新下載。
- 測試：`tests/identity-modes.test.py`（新）：還原後的權限改回、其他檔案不動、重跑不變、全新安裝不建立任何東西、只收窄不放寬、符號連結／硬連結／FIFO／別人的檔案／被換成連結的資料夾都不動、`pi-agent-init` 在 ownership 之後呼叫且失敗不擋啟動；CI 另外解開內附的 Agent Connect 封裝，檢查外掛原始碼裡 `stateDir`／`paseoHome` 下的每個狀態檔都在清單裡。`tests/backup-exclude-contract.test.py` 新增 3 項：三種新路徑（含登入資料夾裡的 Codex 連結、舊 runtime 的 sherpa 語音庫）要被排除；已儲存的帳號、`.codex` 其他內容、`home/.local/share/pi-paseo` 的其他檔案、工作區裡同名資料夾、Paseo 身分檔要留著；拿掉任一新項目就有路徑不過。映像測試（`tests/ha-nonroot`）：種子把 `server-id`、`daemon-keypair.json`、`image-seed.json` 設成 0644、兩個資料夾 0755，啟動後要是 0600／0700 且 inode、內容、修改時間不變；新增 `speech-archive` 檢查服務 PATH 有 `bzip2`、真的 `.tar.bz2` 能解開。

- Fix: dictation can be installed. The image now has `bzip2` (its own layer, about 0.1 MB). Paseo unpacks a downloaded speech model (sherpa-onnx `*.tar.bz2`, about 482 MB by default) with `tar xf`, and GNU tar runs `bzip2` for it. The base image has none, so up to 0.15.44 every download failed to unpack (`tar exited with code 2`) and dictation never became ready. The build compresses and decompresses a sample with `bzip2` as a check; the CI image test runs `tar xf` on a real `.tar.bz2` as the service user.
- Fix: Agent Connect no longer stops with `DAEMON_IDENTITY_UNSAFE` after restoring an HA backup. An HA restore writes files back as 0644 and folders as 0755 (the backup holds 0600/0700). Agent Connect accepts `pi-paseo/` and `pi-paseo/daemon/` only at 0700 and its identity files only without group or other bits, so a manual chmod was needed. Now `pi-agent-init`, after `ownership.py` and before any service starts, goes through a fixed list and, for each entry that **exists**, sets a folder to 0700 and removes group and other bits from a file (0644 -> 0600). The list follows the Agent Connect 0.1.29 source: the folders `pi-paseo/` and `pi-paseo/daemon/`; `runtime.lock`, `daemon-instance.private.json`, `daemon/.pi-paseo-owner.json` and `daemon/.pi-paseo-pid-transition.guard` (proof files, refused with any group/other bit); `daemon/daemon-keypair.json`, `daemon/server-id`, `daemon/cli-client-id`, `daemon/config.json`, `daemon/paseo.pid`; and the state files Agent Connect itself writes 0600 (`host-registration.json`, `pairing.private.json`, `state.json` and others). Nothing is created, read or rewritten (same inode, contents and modification time). An entry that is missing, a symlink, not owned by the service user, hard-linked or not a regular file is left alone. Every component is opened with O_NOFOLLOW and the mode is changed on the open descriptor. A second run changes nothing. A failure only logs a warning and never blocks the start (Agent Connect still checks and refuses on its own).
- Backups: three more exclusions (the owner's choice, 2026-12-25); only `backup_exclude` changes:
  - `**/ai-accounts/.login-*`: the private folder of a web sign-in in the AI accounts tab that is still in progress (`ai-accounts/.login-XXXXXX`, holding that sign-in's secrets; swept at the next start). Saved accounts (`ai-accounts/<provider>/<id>/`) stay in the backup.
  - `**/home/.codex/packages`: the full Codex copy that the Codex app-server installs for itself (about 430 MB), with an absolute `current` symlink that points outside the backup. Codex installs it again when needed.
  - `**/home/.local/share/pi-paseo/runtime`: a Paseo runtime saved in HOME by older versions or a manual install (about 0.7 GB per release). Without it after a restore, the launcher uses the runtime built into the image, `/opt/woow/paseo-runtime` (`runtime-dir.mjs`: with no saved runtime the bundled one is used without asking the plugin). If the plugin in use needs a runtime release the image does not have, the plugin downloads it again.
- Tests: `tests/identity-modes.test.py` (new): modes restored after a restore, other files untouched, a second run changes nothing, a fresh install gets nothing created, modes are only narrowed, symlinks, hard links, FIFOs, other owners and a folder replaced by a link are left alone, and `pi-agent-init` calls it after ownership with a fallback that does not block the start. CI also unpacks the vendored Agent Connect package and checks that every state file the plugin source names under `stateDir`/`paseoHome` is on the list. `tests/backup-exclude-contract.test.py` has three new cases: the three new paths (including Codex links inside a login folder and the sherpa speech libraries of an old runtime) must be excluded; saved accounts, the rest of `.codex`, other files in `home/.local/share/pi-paseo`, same-named folders in a workspace and the Paseo identity files must stay; removing any new entry makes paths fail. Image test (`tests/ha-nonroot`): the seed sets `server-id`, `daemon-keypair.json` and `image-seed.json` to 0644 and both folders to 0755; after start they must be 0600/0700 with the same inode, contents and modification time. The new `speech-archive` check requires `bzip2` on the service PATH and unpacks a real `.tar.bz2`.

## 0.15.44

- 備份：語音模型和 Codex 的暫存連結不再放進 Home Assistant 備份，其他行為不變（只改 `backup_exclude`）。
  - `**/daemon/models/local-speech`：Paseo 的本機語音模型（聽寫與語音；sherpa-onnx Parakeet、Whisper、TTS 語音、silero VAD），整個資料夾，含 `.downloads/` 裡的下載檔（預設約 482 MB）、下載到一半的 `*.tmp-*`、解壓中的 `*.extracting/` 和已解壓的模型。本 add-on 出過的每一版 Paseo（0.15.5～0.15.43 內建的 0.11.2、0.17.4、0.17.5、0.18.1）都放在 `pi-agent/pi-paseo/daemon/models/local-speech`，所以從舊版升上來、早就下載過模型的機器也一併排除。
  - `**/home/.paseo/models/local-speech`：手動執行 Paseo 指令（沒有經過 Agent Connect）時的上游預設位置。
  - `**/home/.codex/tmp`：Codex 每次啟動重建的 `tmp/arg0`、`tmp/arg0-linux` 符號連結（指向映像檔裡的程式）；PaaS 還原端會把它們判成不安全項目、拒收整份備份。
  - 用 2026-12-25 一份真實 0.15.43 備份的檔名清單照 Supervisor 的比對方式重算：解壓後 486.1 MB 變成 3.7 MB，少掉的只有語音模型資料夾和 `home/.codex/tmp`；Agent Connect 與 Paseo 的身分檔（`pi-paseo/host-registration.json`、`daemon/daemon-keypair.json`、`daemon/server-id` 等）、登入檔、對話紀錄、工作區與四個技能連結都照舊在備份裡。
  - 還原後要用聽寫時，Paseo 會自動重新下載模型。語音聽寫預設仍是關閉（0.15.42 起）。
  - 實機（HAOS 18.4、Supervisor 2026.12.4）：同一台從 0.15.43 原地升到 0.15.44，升級前打開聽寫下載的模型（482,424,266 bytes）升級後還在磁碟上；同一份資料的 add-on 備份，資料部分從 482,988,675 bytes 變成 572,403 bytes，備份裡沒有任何語音模型檔、沒有 `.codex/tmp`，只剩四個技能連結；還原後語音模型資料夾不見了，打開聽寫會自動重新下載。
  - 已知問題（舊版就有，這一版沒有改）：映像檔裡沒有 `bzip2`／`lbzip2`，模型下載完成後解壓會失敗（`tar exited with code 2`），所以 HA 上聽寫目前裝不起來；用 HA 自己的備份還原後，Paseo 的身分檔權限變成 0644，Agent Connect 會拒絕啟動（`DAEMON_IDENTITY_UNSAFE`），還原 0.15.43 的備份也一樣。
  - 還原端（PaaS）要逐字比對 `backup_exclude` 清單，新清單在還原端加入 0.15.44 之前會顯示清單不符。
- 測試：`tests/backup-exclude-contract.test.py` 新增 3 項：每一種語音模型路徑（含舊版位置）和 Codex 連結都要被排除；Paseo 身分檔、Codex 登入與對話、技能連結、使用者自己名為 `models/local-speech` 或 `tmp` 的資料夾都要留在備份。換回 0.15.43 的清單有 17 個樣本路徑不過。

- Backups: speech models and Codex's temporary links no longer go into Home Assistant backups. Nothing else changes (only `backup_exclude`).
  - `**/daemon/models/local-speech`: Paseo's local speech models (dictation and voice; sherpa-onnx Parakeet, Whisper, TTS voices, silero VAD), the whole folder, including the download in `.downloads/` (about 482 MB by default), partial `*.tmp-*` downloads, `*.extracting/` folders and extracted models. Every Paseo this add-on shipped (0.11.2, 0.17.4, 0.17.5 and 0.18.1 in 0.15.5–0.15.43) keeps them in `pi-agent/pi-paseo/daemon/models/local-speech`, so machines upgraded from older versions that already downloaded a model are covered too.
  - `**/home/.paseo/models/local-speech`: upstream Paseo's default location when the Paseo CLI is run by hand (not through Agent Connect).
  - `**/home/.codex/tmp`: the `tmp/arg0` and `tmp/arg0-linux` symlinks Codex recreates at every start (they point into the image); the PaaS restore side rejects them as unsafe entries and refuses the whole backup.
  - Replaying Supervisor's matching over the file list of a real 0.15.43 backup from 2026-12-25: 486.1 MB unpacked becomes 3.7 MB; only the speech model folder and `home/.codex/tmp` drop out. The Agent Connect and Paseo identity files (`pi-paseo/host-registration.json`, `daemon/daemon-keypair.json`, `daemon/server-id` and others), sign-in files, sessions, workspaces and the four skill links stay in the backup.
  - After a restore, Paseo downloads the model again when dictation is on. Dictation stays off by default (since 0.15.42).
  - On a real machine (HAOS 18.4, Supervisor 2026.12.4), one add-on was updated in place from 0.15.43 to 0.15.44. The model downloaded before the update (482,424,266 bytes) was still on disk afterwards. The data part of the add-on backup went from 482,988,675 to 572,403 bytes. The backup had no speech model file and no `.codex/tmp`, and the only links left were the four skill links. After a restore the speech model folder was gone, and turning dictation on downloaded the model again.
  - Known issues (already in earlier versions; not changed here): the image has no `bzip2` or `lbzip2`, so unpacking a downloaded model fails (`tar exited with code 2`) and dictation cannot finish installing on HA. After a restore from an HA backup, Paseo's identity files come back with mode 0644 and Agent Connect refuses to start (`DAEMON_IDENTITY_UNSAFE`). Restoring a 0.15.43 backup does the same.
  - The restore side (PaaS) compares the `backup_exclude` list word for word, so it reports a list mismatch until it adds 0.15.44.
- Tests: three new cases in `tests/backup-exclude-contract.test.py`: every speech model path (old locations included) and the Codex links must be excluded; the Paseo identity files, Codex sign-in and sessions, skill links and a user's own folder named `models/local-speech` or `tmp` must stay. With the 0.15.43 list, 17 sample paths fail.

## 0.15.43

- 修正：Home Assistant Core 執行中重新啟動本 add-on（手動重啟、watchdog、更新 add-on）時，Core 記下 `ValueError: Overwriting panel local_woow_ha_pi_agent`（ERROR，附 traceback），Supervisor 記下 `Failed to update the Ingress panel`（WARNING）。原因：`pi-agent-init` 每次啟動都送 `{"ingress_panel": true}`，原本的註解說面板已開時是 no-op，其實不是：Supervisor 收到就重新註冊面板，Core 拒絕覆蓋已存在的面板。現在先讀 `/addons/self/info`，面板是關的才送；已開就只記一行 info；讀不到（Supervisor 沒回應或回應裡沒有 `ingress_panel`）就記 WARNING、不送，因為面板已開時盲送正是錯誤的來源，這時請在資訊頁手動打開「在側邊欄顯示」。讀取和寫入一樣優先走 add-on 自己的 Unix socket，沒有 socket 才退回 TCP 加 token；用 curl 而不用 bashio 的 API 函式（呼叫失敗時會記 ERROR）。與 code-server add-on 的修正相同（pipeline #279）。第一次安裝或完整還原後（面板是關的）行為不變：照樣自動打開側邊欄。
- 測試：`tests/supervisor-socket.test.py` 新增 6 項（面板開：不送、info 經 socket 且不帶 Authorization；面板關：送一次；回應無法解讀：WARNING、不送；沒有 socket 時退回 TCP；兩者都沒有時不呼叫；init 只呼叫 `ensure_ingress_panel`）。已安裝映像 CI 的假 Supervisor 在 `/addons/self/info` 回 `ingress_panel: false`，`verify.py` 檢查 GET `/addons/self/info` 出現在請求紀錄裡，並照舊檢查 POST。

- Fix HA Core logging `ValueError: Overwriting panel local_woow_ha_pi_agent` (ERROR, with a traceback) and the Supervisor logging `Failed to update the Ingress panel` (WARNING) whenever this add-on starts while Core is running (manual restart, watchdog, add-on update). `pi-agent-init` posted `{"ingress_panel": true}` on every start; its comment called that a no-op once enabled, but it is not: the Supervisor re-registers the panel on every such POST and Core refuses to overwrite an existing one. It now reads `/addons/self/info` first and posts only when the panel is off; when it is on it logs one info line; when the state cannot be read (no answer, or no `ingress_panel` in it) it logs a WARNING and sends nothing, because a blind POST is what causes the error when the panel is on — turn on "Show in sidebar" on the Info tab in that case. The read uses the same transport as the write (the add-on's own Unix socket first, TCP with the token only without one) and plain curl rather than bashio's API helpers, which log a failed call at ERROR. Same fix as the code-server add-on (pipeline #279). A first install or a full restore (panel off) still turns the sidebar entry on.
- Tests: six new cases in `tests/supervisor-socket.test.py` (panel on: no POST, the info GET goes over the socket without an Authorization header; panel off: one POST; unreadable answer: WARNING, no POST; TCP fallback without a socket; no call without socket or token; the init calls only `ensure_ingress_panel`). The installed-image CI's fake Supervisor answers `ingress_panel: false` on `/addons/self/info`, and `verify.py` checks that GET `/addons/self/info` is in the request audit, next to the existing POST check.

## 0.15.42

- 設定 → Agent Connect：按「啟動服務」後，頁面每秒查一次狀態（原本每次回應後再等 3 秒），最長仍是 120 秒，確認啟動後立刻停止查詢。照 pi1 實測的時間線（按下後 10.5 秒 Paseo 起來、每次查詢約 1.2 秒），「服務已啟動」平均早約 1.4 秒出現。
- 啟動失敗時，頁面依外掛的錯誤代碼用白話說明原因（例如 DAEMON_IDENTITY_UNSAFE：背景服務的身分檔權限太寬，常見於舊版留下的檔案），不再只寫「請查看外掛紀錄」。bridge 只傳出代碼與時間（`errorCode`、`errorAt`），而且只放行外掛自己的代碼；Node 或系統的代碼一律顯示為 RUNTIME_FAILED。上一次啟動留下的錯誤不會再讓這次啟動提早結束。
- 外掛沒有排程啟動時（例如 Agent Connect 0.1.28 遇到 0.11.2 時代留下的停止紀錄，pi1 實際遇過），頁面看到啟動的回應就立刻說明，不再空等 120 秒。
- 內建 Agent Connect 0.1.29 與 Omnigent 0.3.44 正式版（GitHub Release 封存檔 SHA-256 `49ac82a60d8ef0bcd71acb1ca822bcec83e80ac7a34f13e37ae1f0582715adb7`、`bcad5ea3d032240f943c1b55266c3e0c110785efe61b1ac11757f5e442bb7091`；combined patch `5762db121641d8c686003d57c45a0b31264022d9357f1bcbcf35e0246e7356b6`；Agent Connect 的 adapter `22d3a604…` 不變）。Agent Connect 0.1.29：先停止再啟動不會卡在「啟動中」（pi1 遇過）；舊版留下、權限多了群組位元的身分檔（例如 0660）會自動改回 0600；狀態帶錯誤代碼，設定頁可以顯示原因；Paseo runtime 的依賴安全更新（hono 4.13.28、parse5 8.1.1、cross-spawn 7.1.2），runtime 改為 `0.18.1-r1-650ff47586d4`（映像已預先裝好）。Omnigent 0.3.44 接受 Agent Connect 0.1.29 與 0.1.28，程式碼與 0.3.43 相同，只更新配對與 Pi Web adapter 的依賴 pin。
- **語音聽寫預設關閉**：Paseo 0.18.1 預設開啟本機語音聽寫，第一次啟動會下載約 630 MB 的語音模型。Agent Connect 0.1.29 寫 daemon 設定時，`config.json` 沒有 `features.dictation.enabled` 就寫入 `false`；您自己設過的值（`true` 或 `false`）保留。要用的話在 Paseo App 的主機設定打開，或把 `/data/pi-agent/pi-paseo/daemon/config.json` 的 `features.dictation.enabled` 改成 `true`。0.15.29～0.15.41 已經下載的模型不會自動刪除，也會進 HA 備份；不用聽寫的話，停止 Agent Connect 後可以刪掉 `/data/pi-agent/pi-paseo/daemon/models/local-speech` 收回空間。
- **Agent Connect 可能要重新啟動一次**：runtime 換了版本。更新 add-on 時 Supervisor 會重啟容器，舊的 Paseo 已經結束，通常直接用新版啟動。如果設定頁顯示需要重新啟動（`RESTART_REQUIRED`，表示還有舊版 daemon 在服務），請按一次「停止服務」再按「啟動服務」，之後就換到新版。配對、主機身分、工作區、Tasks 資料與設定都保留；可以退回 0.15.41（Agent Connect 0.1.28，runtime `0.18.1-r1-5c179b2ea977`）。
- AI 帳號：`store.mjs` 換成 Podman 與原生版的同一份檔案（多了 `linkPolicy`／`containRoot`／`claudeCredentials` 選項）。本 add-on 不使用這些選項，登入、切換、登出的行為不變。
- Pi Web 0.12.0：建置時的 `npm audit --audit-level=high` 從 2026-12-22 起擋下 4 個新公布的 high（es-toolkit GHSA-mc5p-3gj7-h877；parse5 GHSA-wp8c-jm64-5g84，經 hast-util-raw／hast-util-from-html）。原始碼 patch 的 package-lock 只在原本的版本範圍內更新三個套件（es-toolkit 1.54.0、hast-util-raw 9.2.2、hast-util-from-html 2.1.0，後兩者改用 parse5 8.1.1），`package.json` 不變；現在 0 個 high／critical。重建後設定頁的編譯產物雜湊跟著變，`patches/patch-omnigent-settings.mjs` 的 pin 依 CI 的 `print-compiled-settings-pins.mjs` 報告更新（換的內容不變）。
- 這三個檔案（`app.js`、`bridge.mjs`、`store.mjs`）與 Podman 0.12.0-r15 位元組相同。
- 測試：新增 `tests/paseo-settings-page.test.mjs`（假時鐘重播 pi1 的時間線，8 項）、`tests/ai-accounts-contain.test.mjs`（7 項）並加進 CI；`tests/paseo-ha.test.mjs` 與 `tests/paseo-contract.test.mjs` 加上新欄位；`tests/paseo-settings-browser.mjs` 用 Chromium 重播同樣的時間線（本機執行，不進 CI）。

- Settings → Agent Connect: after 啟動服務 the page asks for the status every second (it asked 3 s after each answer), still for at most 120 s, and stops as soon as the start is confirmed. On the timelines measured on pi1 (Paseo up 10.5 s after the click, 1.2 s per status answer) 「服務已啟動」 shows about 1.4 s sooner on average.
- When a start fails, the page says why in plain Traditional Chinese from the plugin's own error code (for example DAEMON_IDENTITY_UNSAFE: the daemon's identity file is too open, as left by an older release) instead of only 「請查看外掛紀錄」. The bridge passes only the code and its time (`errorCode`, `errorAt`) and only the plugin's own codes; a Node or system code becomes RUNTIME_FAILED. An error left from an earlier start no longer ends a new one.
- When the plugin does not schedule the start (Agent Connect 0.1.28 with an off left from the 0.11.2 era, as found on pi1), the page says so with the start's answer instead of waiting 120 s.
- Bundle the Agent Connect 0.1.29 and Omnigent 0.3.44 GitHub Release archives (SHA-256 `49ac82a60d8ef0bcd71acb1ca822bcec83e80ac7a34f13e37ae1f0582715adb7` and `bcad5ea3d032240f943c1b55266c3e0c110785efe61b1ac11757f5e442bb7091`; combined patch `5762db121641d8c686003d57c45a0b31264022d9357f1bcbcf35e0246e7356b6`; the Agent Connect adapter `22d3a604…` is unchanged). Agent Connect 0.1.29: a stop followed by a start no longer stays at 「啟動中」 (seen on pi1); an identity file left by an older release with group bits (for example 0660) is corrected to 0600; the status carries an error code that the settings page explains; the Paseo runtime takes security updates (hono 4.13.28, parse5 8.1.1, cross-spawn 7.1.2), so the runtime is now `0.18.1-r1-650ff47586d4` (preinstalled in the image). Omnigent 0.3.44 accepts Agent Connect 0.1.29 and 0.1.28; its code is 0.3.43's, with the new pairing and the Pi Web adapter dependency pins.
- **Dictation is off by default.** Paseo 0.18.1 turns local dictation on by default and downloads a speech model of about 630 MB on its first start. When Agent Connect 0.1.29 writes the daemon config and `config.json` has no `features.dictation.enabled`, it writes `false`; a value you set (`true` or `false`) is kept. To use it, turn it on in the Paseo app's host settings or set `features.dictation.enabled` to `true` in `/data/pi-agent/pi-paseo/daemon/config.json`. A model already downloaded under 0.15.29–0.15.41 is not deleted and is part of HA backups; if you do not use dictation, stop Agent Connect and delete `/data/pi-agent/pi-paseo/daemon/models/local-speech`.
- **Agent Connect may need one restart.** The runtime revision changed. Supervisor restarts the container when it applies the update, so the old Paseo has ended and the new one normally starts directly. If the settings page reports that a restart is needed (`RESTART_REQUIRED`: an older daemon is still serving), press 「停止服務」 once and then 「啟動服務」; it then runs the new release. Pairing, server identity, workspaces, Tasks data and settings are kept; rolling back to 0.15.41 (Agent Connect 0.1.28, runtime `0.18.1-r1-5c179b2ea977`) works.
- AI 帳號: `store.mjs` is now the same file as Podman and Native (new `linkPolicy`/`containRoot`/`claudeCredentials` options). This add-on does not use them; login, switch and sign-out behave as before.
- Pi Web 0.12.0: since 2026-12-22 the build's `npm audit --audit-level=high` stopped on 4 newly published highs (es-toolkit GHSA-mc5p-3gj7-h877; parse5 GHSA-wp8c-jm64-5g84 through hast-util-raw and hast-util-from-html). The source patch's package-lock moves three packages within their existing ranges (es-toolkit 1.54.0, hast-util-raw 9.2.2, hast-util-from-html 2.1.0, the last two now on parse5 8.1.1); `package.json` is unchanged and the audit reports no high or critical. The rebuilt settings bundle has new hashes, so the pins in `patches/patch-omnigent-settings.mjs` follow CI's `print-compiled-settings-pins.mjs` report (the replacements themselves are unchanged).
- These three files (`app.js`, `bridge.mjs`, `store.mjs`) are byte-identical to Podman 0.12.0-r15.
- Tests: new `tests/paseo-settings-page.test.mjs` (pi1 timelines on a fake clock, 8 tests) and `tests/ai-accounts-contain.test.mjs` (7 tests), both in CI; `tests/paseo-ha.test.mjs` and `tests/paseo-contract.test.mjs` cover the new fields; `tests/paseo-settings-browser.mjs` replays the same timelines in Chromium (run locally, not in CI).

## 0.15.41

- 備份：`home/.cache`（uv、npm 與各 CLI 的快取）和 Omnigent 外掛的 uv 下載快取（`omnigent-plugin/uv-cache`）不再放進 Home Assistant 備份。舊規則 `**/home/**/.cache/**` 其實擋不到 `home/.cache`：Supervisor 用完整路徑從右邊比對，`**` 只算一層。2026-12-19 的一份真實備份（檔案 2,944,716,800 bytes）裡還帶著這兩個資料夾，解壓後分別是 411 MiB 和 539 MiB；照新規則，備份檔約 2.43 GB（少約 0.5 GB）。
- 沒有排除的：`omnigent-plugin/uv`（已安裝的工具）、`home/.pi/agent/npm/node_modules`（已安裝的 Pi 套件）、對話紀錄與登入檔（`home/.claude`、`home/.codex` 等），都照舊在備份裡。
- 行為改變：舊規則會排除「`home` 底下一層資料夾裡的 `.cache`」的內容（例如某個工作目錄裡的 `.cache`），新規則不排。這種資料夾會進備份，備份可能變大，不會少資料。
- `home/.cache` 是整個 add-on 的快取目錄。您自己裝的工具如果把登入權杖或下載的模型放在那裡，還原後要重新登入或下載。
- 還原後，快取會在用到時重新下載，第一次使用會慢一些。「還原到另一台機器後第一次啟動」這一版還沒有實機驗證。
- 測試：新增 `tests/backup-exclude-contract.test.py`，照 Supervisor 的比對方式逐一檢查樣本路徑（換回舊規則有 5 個樣本路徑和 1 個守門檢查不過），並加進 CI。在真的 Supervisor 2026.12.4 上用兩個不啟動的測試 add-on 驗過：同一份假資料，舊規則備份 36.7 MB，新規則 3.2 MB，少的只有這兩個資料夾。

- Backups: `home/.cache` (uv, npm and CLI caches) and the Omnigent plugin's uv download cache (`omnigent-plugin/uv-cache`) no longer go into Home Assistant backups. The old rule `**/home/**/.cache/**` never matched `home/.cache`: Supervisor matches the full path from the right, and `**` stands for exactly one segment. A real backup from 2026-12-19 (a 2,944,716,800-byte file) still carried both folders, 411 MiB and 539 MiB unpacked; with the new rules the backup file is about 2.43 GB (about 0.5 GB smaller).
- Still in the backup: `omnigent-plugin/uv` (installed tools), `home/.pi/agent/npm/node_modules` (installed Pi packages), sessions and sign-in files (`home/.claude`, `home/.codex` and the like).
- Changed behaviour: the old rule left out the contents of a `.cache` folder one level below `home` (for example inside a working directory); the new rules do not. Such a folder is now backed up, so a backup can grow, and nothing is lost.
- `home/.cache` is the cache folder of the whole add-on. If a tool you installed yourself keeps a sign-in token or downloaded models there, sign in or download again after a restore.
- After a restore the caches are downloaded again when they are needed, so the first use is slower. The first start after a restore on another machine has not been verified on a real machine for this version.
- Tests: new `tests/backup-exclude-contract.test.py` replays Supervisor's matching on sample paths (with the old rules, 5 sample paths and 1 guard check fail) and runs in CI. Checked on a real Supervisor 2026.12.4 with two never-started test add-ons: the same fake data gave a 36.7 MB backup with the old rules and 3.2 MB with the new ones, and only these two folders were missing.

## 0.15.40

- 設定頁外觀：Omnigent、Agent Connect、AI 帳號三個分頁改用 Pi Web 設定本身的樣式（字級、欄位、按鈕、說明文字、間距），並跟著 Pi Web 的主題（淺色、深色、霧青、薔薇、松夜）變化；之前這三頁一直是瀏覽器預設的白底樣式。狀態列固定在頁面上方；AI 帳號以圓點和「使用中」標出目前的帳號；「移除」、「停止服務」、「取消此主機連線」改成紅色；狀態改用中文（例如「需要登入」、「Claude Code：可用」）；用詞與 Pi Web 一致（外掛、模型）。功能、欄位和按鈕都沒有變。
- 「Agent Connect」分頁標籤比原生分頁寬，之前會壓到旁邊的「Omnigent」；現在只有這個分頁依文字加寬。
- 測試：原生設定的瀏覽器測試檢查每個分頁標籤都在自己的分頁內；設定 patch 測試確認只有 Agent Connect 分頁加寬。

- Settings look: the Omnigent, Agent Connect and AI 帳號 tabs now use Pi Web's own settings styles (type sizes, fields, buttons, help text, spacing) and follow Pi Web's theme (light, dark, mist, rose, pine); these pages used to show the browser's default white style. The status line stays at the top; AI 帳號 marks the account in use with a dot and "使用中"; "移除", "停止服務" and "取消此主機連線" are red; states are shown in Chinese (for example "需要登入", "Claude Code：可用"); wording matches Pi Web (外掛, 模型). Features, fields and buttons are unchanged.
- The "Agent Connect" tab label is wider than a native tab and overlapped "Omnigent"; only that tab now widens to fit its label.
- Tests: the native settings browser test checks that every tab label stays inside its tab; the settings patch test checks that only the Agent Connect tab is widened.

## 0.15.39

- 修正：設定 → AI 帳號把「權杖是空的」Claude Code 登入檔當成目前使用的帳號（woowtech-ha 發現：`claude auth status` 說沒登入，頁面卻顯示 `~/.claude.json` 裡的帳號；這種檔也可能被存成帳號，切換過去仍然沒登入）。現在至少要有一個非空的權杖才算登入，Codex 的 `auth.json` 也一樣。空的登入檔顯示為未登入、不能存、「登出（保留存檔）」不動它，下次登入或切換時直接換掉、不會先存成帳號。已存的帳號不受影響。
- 測試：AI 帳號測試加上空白權杖的情況（頁面、存檔、登出、下一次登入），並把測試時鐘提前 1 毫秒，修掉偶發失敗（與 Podman 0.12.0-r11 相同）。

- Fix: Settings → AI 帳號 treated a Claude Code login file whose tokens are blank as the active login (found on woowtech-ha: `claude auth status` reported no login while the page showed the account still named in `~/.claude.json`; such a file could also be saved as an account, and switching to it signed nothing in). A login now needs at least one non-empty token; the same holds for Codex `auth.json`. A blank file is shown as no login, cannot be saved, is left alone by "sign out (keep the copy)", and the next login or switch replaces it without saving it. Saved accounts are unchanged.
- Tests: the AI accounts tests cover blank logins (page, save, sign-out, the next login), and the test clock runs 1 ms ahead to remove an intermittent failure (as in Podman 0.12.0-r11).

## 0.15.38

- 新增「AI 帳號」設定分頁（Settings → AI 帳號，緊接 Agent Connect）：在網頁登入 Claude Code 與 Codex，不用開終端機。Claude Code 開官方登入頁、把授權碼貼回來；Codex 顯示一次性代碼，到 OpenAI 裝置登入頁輸入。每個 CLI 可以存好幾個帳號，一次用一個，一鍵切換；切換前先把目前的登入存回，不會遺失。只管理這台主機，不顯示用量。
- 登入在暫存資料夾進行，成功才換掉使用中的登入；失敗、取消或 15 分鐘逾時都不動原本的登入。移除與「登出（保留存檔）」都不會向官方撤銷登入。登入連結與代碼只出現在受 HA 保護的頁面，不寫入日誌。
- 切換後，新開的對話才會用新帳號；已開著的對話請關掉重開。存的登入副本在 `/data/pi-agent/ai-accounts/`（0600，包含在 HA 備份裡）。說明見 DOCS「AI 帳號」一節。

- New "AI 帳號" (AI accounts) settings tab (Settings → AI 帳號, next to Agent Connect): log in Claude Code and Codex from the web page, without a terminal. Claude Code opens the official sign-in page and takes the code back; Codex shows a one-time code for the OpenAI device page. Each CLI can keep several saved accounts, one active at a time, switched with one click; the active login is saved back before every switch, so none is lost. The page manages this host only and shows no usage.
- A login runs in a temporary folder and replaces the active login only when it succeeds; a failure, cancel or the 15-minute limit leaves the active login unchanged. Removing a copy or "sign out (keep the copy)" never revokes anything at the provider. The sign-in link and code appear only on the HA-protected page, never in logs.
- After a switch, new conversations use the new account; close and reopen conversations that are already open. Saved copies live in `/data/pi-agent/ai-accounts/` (0600, included in HA backups). See the "AI 帳號" section of DOCS.

## 0.15.37

- 新安裝的 Pi Agent 預設使用台北時區（`Asia/Taipei`），與 Podman 及 PaaS 的設定一致。可輸入其他 IANA 時區，或留空沿用容器時區。儲存後請重啟外掛。需要固定使用 UTC 時，請填入 `UTC`。
- New installations default to `Asia/Taipei`, matching the Podman and PaaS settings. Enter another IANA time zone or leave the field empty to inherit the container time zone. Save and restart the app to apply a change. To use UTC explicitly, enter `UTC`.
- 升級前請確認時區。未儲存時區鍵的安裝也會採用新預設值。已有的時區或明確留空的值優先保留。若在額外環境變數中設定 TZ，Pi Web 程序以該值為準。
- Before upgrading, check the time zone. A missing key picks up the new default. Saved values, including an explicit empty string, still take precedence. An extra TZ environment variable overrides the time zone of the Pi Web process.

## 0.15.36

- 修正：Home Assistant 的 add-on「設定」分頁對繁體中文使用者一直顯示英文的選項名稱與說明。原因：Home Assistant 只載入以它自己的語言代碼命名的翻譯檔，繁體中文的代碼是 `zh-Hant`，而翻譯檔原本叫 `translations/zh-tw.yaml`，所以沒有被載入。檔案改名為 `translations/zh-Hant.yaml`，內容不變；四個選項（記錄等級、時區、重置影片工具、額外環境變數）現在會顯示繁體中文的名稱與說明。英文翻譯、選項本身與其他行為都不變，不需要任何移轉。

- Fix the add-on's Configuration tab showing the English option names and descriptions to Traditional Chinese users. Home Assistant loads only translation files named after its own language codes, and Traditional Chinese is `zh-Hant`; the file was `translations/zh-tw.yaml`, so it was not loaded. It is now `translations/zh-Hant.yaml` with the same content, and the four options (log level, timezone, reset video tools, extra environment variables) show their Traditional Chinese names and descriptions. The English translation, the options themselves and everything else are unchanged; nothing needs to be migrated.

## 0.15.35

- 修正：啟動時 Supervisor 記下 `App local_woow_ha_pi_agent called the Supervisor API over TCP`，並建立 `deprecated_tcp_api_request` 修復提示。原因：Supervisor 現在把「帶 app token 經 `http://supervisor`」也算成經 TCP，正規路徑是 app 自己的 Unix socket（`SUPERVISOR_SOCKET`，不用 token）。映像改用 bashio v0.20.0（固定 sha256，會走 socket），基底的啟動 banner 改用 `bashio::app.*`，避免每次啟動出現 4 行棄用警告；`pi-agent-init` 寫入選項時也優先走 socket，沒有 socket 時才退回 TCP 加 token。
- 新增檢查：`tests/supervisor-socket.test.py`（已加入 CI）。已在 HAOS 18.1、Supervisor 2026.12.0 實測：啟動以及停止後再啟動，都沒有 `over TCP`，也沒有修復提示；側邊欄選項照常寫入。

- Fix the Supervisor logging `App local_woow_ha_pi_agent called the Supervisor API over TCP` at start and raising a `deprecated_tcp_api_request` repair. The Supervisor now counts a token request to `http://supervisor` as TCP; the supported path is the app's own Unix socket (`SUPERVISOR_SOCKET`, no token). The image installs bashio v0.20.0 (sha256 pinned), which uses the socket, and the base start banner calls `bashio::app.*`, so starting no longer prints four deprecation warnings. `pi-agent-init` also writes options over the socket first and falls back to TCP with the token only when there is no socket.
- New check: `tests/supervisor-socket.test.py` (in CI). Tested on HAOS 18.1 with Supervisor 2026.12.0: no `over TCP` and no repair after a start and after a stop and start; the sidebar option is written as before.

## 0.15.34

- 修正：在對話與「設定」之間切換時，Pi Web 每次都把所有外掛重新載入一遍（woowtech-ha 裝了 8 個外掛，一次 25.9 秒），這段時間 Pi Web 不回應，MCP 頁會顯示「Pi Web 沒有及時回應」。原因：上游 `@earendil-works/pi-coding-agent`（1.1.0；到 1.8.0 仍未修）只替「一個」工作資料夾保留外掛快取，換資料夾就整個清空；對話用專案資料夾，設定、模型清單、登入／登出與 MCP 連線測試用 `/data/pi-agent`。映像在建置時修補 SDK 的 `extensions/loader.js`：每個資料夾各留一份快取（最近用過的 4 個）。同一個資料夾的行為不變；明確要求重新載入時仍會重讀全部外掛；每個資料夾第一次使用時仍會載入一次（不做預先載入）。
- 修補逐段比對上游程式碼，必須完全相符；Pi Web 或 SDK 升級（`PI_WEB_VERSION`、`patches/pi-web-source/build-pins.json`）後若 loader 的寫法變了，建置會失敗，不會在沒有修正的情況下出貨。
- 新增檢查：`patches/tests/extension-cache-patch.test.mjs`（離線：只套用一次、半套或其他寫法會被拒、任一檔案被拒時一個檔案都不寫、每資料夾一份快取、最近 4 個、重新載入後不會拿到舊的）；`patches/tests/extension-cache-live.test.mjs` 在每次建置的真 SDK 上計數：對話與設定交替時，一個外掛在每個資料夾只執行一次（含 Pi Web 實際呼叫的 `createAgentSessionServices`）。

- Fix Pi Web evaluating every installed extension again on each move between a chat and Settings (25.9 s with eight extensions on woowtech-ha), during which Pi Web answered nothing and the MCP page reported "Pi Web 沒有及時回應". Upstream `@earendil-works/pi-coding-agent` (1.1.0; unchanged as of 1.8.0) caches extension code for one working folder and empties the cache when a load asks for another. Pi Web opens chats in the project folder, while Settings, the model list, login/logout and the MCP connection test use `/data/pi-agent`. The image patches the SDK's `extensions/loader.js` at build time to keep one cache per folder, for the four most recently used folders. Within one folder nothing changes, an explicit reload still reads every extension again, and the first use of each folder still loads the extensions once (nothing is preloaded).
- The patch asserts every hunk against the upstream text, so a Pi Web or SDK bump (`PI_WEB_VERSION`, `patches/pi-web-source/build-pins.json`) that reshapes the loader fails the build instead of shipping without the fix.
- New checks: `patches/tests/extension-cache-patch.test.mjs` (offline: applies once; a half-patched or other shape is refused; the CLI writes no file when any file is refused; one cache per folder, four most recent, nothing from before a reload is served) and `patches/tests/extension-cache-live.test.mjs`, which counts evaluations on the SDK of every build: alternating a chat and Settings evaluates an extension once per folder, including through `createAgentSessionServices` as Pi Web calls it.

## 0.15.33

- 修正：`/data/pi-agent` 的權限是 700 時（只有擁有者能進的私有設定，例如 woowtech-ha），經 Home Assistant 打開「Omnigent」與「Agent Connect」設定頁一律得到 502。原因：nginx 的工作程序以 `nobody` 執行，連到 Unix socket 需要路徑上每一層資料夾的穿越權限，而兩個設定頁的 socket 放在資料夾裡。現在 socket 改放 `/run/pi-agent-settings`（`pi-agent-init` 每次啟動建立，UID/GID 1000、0711：可穿越、不可列出，裡面只有這兩個 socket）；資料夾維持原本的權限，add-on 不會為此放寬，nginx 也維持最低權限。0.15.32 以前留在資料夾裡的舊 socket 會在啟動時移除（只移除 socket，同名的其他檔案不動）。
- 受影響：資料夾權限為 700 的安裝（怎麼變成 700 的不一定，例如曾手動修改；add-on 自己建立時是 755）；權限為 755 的安裝原本就正常，升級後一樣正常。已用 `chmod 711 /data/pi-agent` 暫時處理的安裝可以保留，也可以在升級後改回 700。
- 新增檢查：已安裝映像 CI 的資料夾改為 700（與 woowtech-ha 相同），seam `bridges` 經真正的 nginx 打開兩頁，並檢查 socket 位置、擁有者與權限、舊 socket 已移除，以及一個對照：以 nginx 工作程序的帳號連 700 資料夾裡的 socket 會被拒、0711 的可以連上，因此 socket 若再被放回私有資料夾，這個 seam 會失敗。另有單元測試 `tests/settings-socket.test.mjs`（模式、舊 socket、拒絕連結與檔案、nginx／`pi-agent-init`／兩個 bridge 名稱一致）。

- Fix the Omnigent and Agent Connect settings pages answering 502 through Home Assistant whenever `/data/pi-agent` is private (0700, as on woowtech-ha). nginx's worker runs as `nobody`, connecting to a Unix socket needs search permission on every directory of its path, and both settings sockets were in the data directory. They now live in `/run/pi-agent-settings` (made by `pi-agent-init` at every start, UID/GID 1000, mode 0711: nginx can reach a socket by name, nobody can list the directory, which holds only these two sockets, 0666). The data directory keeps its mode, the add-on does not loosen it, and nginx keeps its least-privilege account. The sockets that 0.15.32 and earlier left in the data directory are removed at start (only if they are sockets; anything else with that name is kept). Both bridges listen through one helper, `rootfs/usr/local/lib/pi-launch/settings-socket.mjs`, which refuses a socket directory that is a link, a file or owned by another account and sets 0711 back when the mode differs.
- Affected: installs whose data directory is 0700, however it got there (the add-on itself creates it 0755; for example a manual change). Installs at 0755 worked and keep working. An install already worked around with `chmod 711 /data/pi-agent` can keep it or go back to 0700 after the upgrade.
- New checks. The installed-image CI fixture now makes the data directory 0700 like woowtech-ha and seeds the two old sockets there. Seam `bridges` opens both pages through the real nginx, checks the socket directory and sockets (owner, mode), that the old sockets are gone and that the data directory is still 0700, and runs a control: as nginx's worker account, a socket behind a 0700 directory is refused and behind 0711 is reached, so a socket moved back under a private directory fails the seam. Offline: `tests/settings-socket.test.mjs` (modes, stale and old sockets, refusal of a link, a file or an occupied path, and that nginx, `pi-agent-init` and both bridges name the same directory) and two more cases in `tests/paseo-launch.test.mjs`.

## 0.15.32

- 修正 0.15.31：在「Agent Connect」頁按「啟動服務」後一直停在未完成，「產生連線連結」按鈕不會亮，也產生不了配對連結。原因：服務改以 UID 1000 執行後，內建 Paseo 執行環境的兩個目錄仍屬 root，Agent Connect 每次啟動都要改這兩個目錄的權限而被拒絕（`EPERM`），因此服務從未就緒。映像只把這兩個目錄（不含任何檔案、不遞迴）交給 UID/GID 1000；執行環境內的程式碼仍屬 root、執行使用者不可寫。
- 新增兩道檢查：映像建置時以 UID/GID 1000 檢查上述兩類目錄可寫、其餘一律為 root 所有且不可寫；已安裝映像的 CI 現在會真的啟動 Agent Connect、等到就緒並產生配對連結（只檢查連結格式，不記錄連結）。CI 容器記憶體上限由 1 GiB 調為 2 GiB，因為官方 Paseo daemon 會一起啟動。
- 受影響：所有使用內建執行環境（`/opt/woow/paseo-runtime`）的安裝，包括 0.15.31 全新安裝與由 0.15.30 升級者；已配對的手機或瀏覽器在服務沒有啟動期間無法連線。暫時處置見 `docs/NONROOT_RUNTIME.md` 的〈回復〉。

- Fix the 0.15.31 regression where, on the Agent Connect page, starting the service never finished and no pairing link could be made. Cause: once the services ran as UID 1000, the bundled Paseo runtime directory (`/opt/woow/paseo-runtime`) and its release directory stayed root-owned. At every start Agent Connect chmods the runtime directory to 0700 and replaces the receipt `<release>/.pi-paseo-runtime.json` (plugin `privateDirectory`/`atomicJson`, from `installRuntime` and `markRuntimeReady`); a non-owner's chmod fails with `EPERM`, the plugin recorded phase `error`, and the page's 產生連線連結 button stayed disabled. The image now gives exactly those two kinds of directory (the runtime directory and each directory under `releases/`; not recursive, no file, not `releases/` itself) to UID/GID 1000. Every file stays root-owned and not writable by the runtime user, so the runtime's code cannot be swapped by it, and no 0.7 GB layer is duplicated.
- Two new checks. The image build runs a check as UID/GID 1000 (`patches/assert-paseo-runtime-owner.mjs`, offline test `tests/paseo-runtime-owner.test.mjs`): those directories are owned and writable, everything else in the runtime and in the plugin is root-owned and not writable. The installed-image CI (`tests/ha-nonroot/verify.py`, seam `agent-connect-pair`) now starts Agent Connect for real as the runtime user in a throwaway data directory through the add-on's own HTTP bridge, waits until it is running and reachable, and asks for a pairing link; it asserts only the shape `<origin>/#offer=<base64url>` and never prints it. The CI container memory limit is raised from 1 GiB to 2 GiB because the real Paseo daemon runs next to Pi Web.
- Affected: every install that uses the bundled runtime, new installs of 0.15.31 and upgrades from 0.15.30 alike. While the service cannot start, an already paired phone or browser cannot connect. Interim options are in `docs/NONROOT_RUNTIME.md` (回復).

## 0.15.31

- Pi Web、Paseo、provider、原生 worker 與終端機改以固定 UID/GID 1000 執行，保留官方 Claude root guard。
- 啟動前只移轉私有 `/data/pi-agent` 所有權，保留身分、憑證、停用狀態、MCP 與歷史；外部掛載不變。
- 共享資源與影音初始化同步降權，加入實際啟動與重啟的雙架構離線 CI。詳細移轉及回復方式見 `docs/NONROOT_RUNTIME.md`。
- 0.15.30 起的影片工具背景服務（`video-tools`）改為等 `pi-agent-init` 完成後才啟動；安裝程式降為 UID/GID 1000 執行，仍留在同一個程序群組，停止時一併結束。`user` 套組仍只含長駐服務。
- Agent Connect 0.1.28／Omnigent 0.3.43 配對封存檔、官方 Paseo 0.18.1 與來源 pin 不變。
- Pi Web 每次啟動輪替的預覽模式密鑰，現在涵蓋 Next 16.4 實際用來比對 `x-prerender-revalidate` 的 `.next/server/preview-props.json`（原本只輪替 `prerender-manifest.json`）：映像內公開的建置時預覽 ID 不再能略過 Pi Web 的 Host／Origin 檢查。CI 與已安裝映像檢查改為直接詢問執行中的伺服器。
- 預覽密鑰輪替失敗時，add-on 記錄會附上錯誤代碼（如 `EACCES`），不含路徑。映像建置最後一步把私有預覽密鑰檔交還 UID/GID 1000：建置期間以 root 啟動的冒煙測試會重寫這些檔案，不交還的話第一次啟動讀不到而一直重啟。

- Run Pi Web, Paseo, the providers, native workers and the browser terminal as the fixed UID/GID 1000 instead of root, keeping the official Claude root guard. Before any service starts, the oneshot `pi-agent-init` moves only the private `/data/pi-agent` tree from root to UID/GID 1000 (identity, credentials, disabled state, MCP and history are kept; external mounts are untouched). Details and rollback: `docs/NONROOT_RUNTIME.md`.
- The `video-tools` longrun added in 0.15.30 now waits for `pi-agent-init`; its installer drops to UID/GID 1000 without leaving its process group. The `user` bundle still holds only longruns, `pi-agent-init` is started as the dependency of Pi Web and `video-tools`.
- Rotate `.next/server/preview-props.json` together with `prerender-manifest.json` at every start. Next.js 16.4.6 compares the `x-prerender-revalidate` header with `server/preview-props.json`, so rotating only the manifest left the build-time preview id, which every published image contains, able to skip Pi Web's proxy (Host, Origin and Fetch-Metadata checks). The image now keeps both files in `/var/cache/pi-agent-preview` behind links and fails the build if Next stops writing the second one; the launcher refuses to start Next if either file cannot be rotated. CI starts the real launcher on a real Next build with the image layout, and the installed-image check asks the running server, and both require the published id to be refused and only the id of the launch to be honoured.
- When rotating the preview secrets fails, the add-on log now ends the warning with the error code (for example `EACCES`), never a path. The image build hands the private preview files back to UID/GID 1000 after its root-run smoke test: that test starts Pi Web as root and rewrites the files, and without the hand-back the first start cannot read them and keeps restarting.

## 0.15.30

- 修正第一次安裝影片工具期間停止 add-on 會被 Supervisor 強制終止（exit 137）的問題：安裝改在背景執行，停止時一起結束，下次啟動自動清掉沒裝完的部分重新安裝（[#58](https://github.com/WOOWTECH/Woow_ha_pi_agent_add_on/issues/58)）。
- 安全性：Pi Web 內的 cross-spawn 升到 7.1.2、ws 升到 8.23.1，修正新公布的漏洞。

- Fix [#58](https://github.com/WOOWTECH/Woow_ha_pi_agent_add_on/issues/58): stopping the add-on while the first-run video-tools install (venv, playwright, edge-tts, Chromium) was running ended in SIGKILL (exit 137) after Supervisor's 10 s. The install was an s6-rc oneshot, which holds stage2 open until it finishes. It is now the longrun `video-tools`: the installer runs in its own process group, a stop ends that group (SIGKILL after 2 s) and the service exits 0. The installer clears the sentinel and any half-built venv before rebuilding, and writes the sentinel only after every step succeeds, so an interrupted install is redone at the next start. Measured on an N2840 with no sentinel: three stops in 7.40, 7.38 and 7.43 s, no 137; the next start finished the install in 2 min 40 s.
- Security: Pi Web's npm `overrides` pin cross-spawn 7.0.6 → 7.1.2 (GHSA-ghv9-86vm-4v8m, GHSA-m6qr-m48x-3xhh, GHSA-w3gc-668g-rf8f; the injections are Windows-only, but they failed the build's `npm audit --audit-level=high` gate) and ws 8.22.0 → 8.23.1 (GHSA-37g9-w4hg-h9qr, memory exhaustion via automatic pongs). Both stay within the major version the Pi SDK and the OpenAI/Google GenAI clients declare; pi-coding-agent stays at 1.1.0, and only these two lock entries change. The built Next.js server and client chunks are unchanged. Unchanged and below the gate, as in 0.15.28: KaTeX 0.16.47 (low) and the SDK's minimatch (moderate).
- `timeout`, the s6 grace times, the bundled Agent Connect 0.1.28, Omnigent 0.3.43, Paseo 0.18.1, Pi Web 0.12.0 (Next.js 16.4.6) and all add-on options are unchanged.

## 0.15.29

- 內建 Agent Connect 0.1.28 與 Omnigent 0.3.43 正式版：官方 Paseo daemon 升到 0.18.1；Tasks 內建外掛重新編譯，帶進繁中用語、觸控與螢幕閱讀器標籤、看板選取狀態等修正；從 Agent Connect 0.1.4–0.1.23 升級時，不再把原本關閉的 Paseo 打開。

- Bundle the Agent Connect 0.1.28 GitHub Release archive (SHA-256 `da94791ed9dad247766b5e2821736726926e78a1e747c0b90df2dbfc207f59e0`; adapter `22d3a604d0c3ddc9305afe07f9f68524bec906fddb16636c08ac2783b4442a6c`, byte-identical to 0.1.27) and the Omnigent 0.3.43 GitHub Release archive (SHA-256 `a6a30b4f1180ab9f4efae91bda63a2d94cda0ee60e2714e8422addef3478e420`; combined patch `8d55d6824307023eed5ead7fa89080650d3981fae1746378db9a400fab8a9632`, unchanged). Omnigent 0.3.43 is 0.3.42's code with its combined adapter metadata naming Agent Connect 0.1.28; its installer refuses any other Agent Connect version, so the two archives move together.
- Upgrade the official Paseo daemon from 0.17.5 to 0.18.1 with the prebuilt runtime `0.18.1-r1-5c179b2ea977`. Of Agent Connect's three hash-pinned patches only the brand-identity patch moves to the 0.18.1 server file; the Tasks registry and both PID-lock copies are byte-identical to 0.17.5, and the stop budgets are unchanged. Outside the `@getpaseo/*` packages the runtime dependency tree is that of 0.15.28 (Claude Agent SDK 0.3.326).
- Rebuild the built-in Better Paseo 1.7.0 Tasks plugin from woowtech-smart `15153f0c178973d02e679e8bdbe2430404317ffe` (tasks chunk `e760236822f867c7`): Traditional Chinese wording, touch and screen-reader labels, and board selection fixes. Tasks stay on by default; chat enhancements, update checks and self-update stay off.
- Agent Connect 0.1.28 fixes [pi-paseo-plugin#29](https://github.com/WOOWTECH/pi-paseo-plugin/issues/29): a Paseo switched off under Agent Connect 0.1.4–0.1.23 (Paseo 0.11.2) stays off after the upgrade until it is enabled explicitly.
- Installing this update restarts the container through Supervisor. The first start runs Paseo 0.18.1 on the existing `/data/pi-agent/pi-paseo/daemon` home and keeps the server ID, keys, pairing, workspaces, Tasks data and configuration; Agent Connect's upgrade smoke covers that home going from 0.17.5 to 0.18.1 and back to 0.17.5.
- Keep Pi Web 0.12.0 (rebuilt from source with Next.js 16.4.6), the settings page and its Ingress bridge, shared runtime 0.1.6, Omnigent CLI 0.16.0, Claude Code 2.1.296, Codex 0.162.1 and all add-on options unchanged.

## 0.15.28

- 內建 Agent Connect 0.1.27 與 Omnigent 0.3.42 正式版：官方 Paseo daemon 升到 0.17.5，Tasks 修正手機看板選取狀態、設定連續儲存與快捷鍵錄製。

- Bundle the Agent Connect 0.1.27 GitHub Release archive (SHA-256 `aecf3bdff1505d3745ddc694f1e50fead50a0fc19b3fa2c82205174917143b6f`; adapter `22d3a604d0c3ddc9305afe07f9f68524bec906fddb16636c08ac2783b4442a6c`) and the Omnigent 0.3.42 GitHub Release archive (SHA-256 `7ffa8983e3bb2d9790f3122fd53db3e7adca4e24aed33f37aa4cc86bbeea5bb5`; combined patch `8d55d6824307023eed5ead7fa89080650d3981fae1746378db9a400fab8a9632`).
- Upgrade the official Paseo daemon from 0.17.4 to 0.17.5 with the prebuilt runtime `0.17.5-r4-8664f2c3f8f5` and the peer-matched Better Paseo Tasks payload: the phone board keeps its selection, settings can be saved repeatedly and shortcut recording works.
- Rebuild Pi Web 0.12.0 from its pinned upstream source with Next.js 16.4.6 (security remediation); session lists stay plain JSON under Next's own HTTP compression. The settings page and its Ingress bridge behave as in 0.15.27.
- Retain the 0.15.27 bridge behavior: start/stop progress, a saved target awaiting application, and an explicit stop/start to change the running brand. Pairing, host identity, conversations and Tasks data stay in the existing Paseo data directory; installing this update restarts the container through Supervisor.

## 0.15.27

- 設定頁 JavaScript 尚未載入時停用控制項，避免 Ingress 載入延遲期間可按卻沒有事件處理。

- Agent Connect immediately shows start/stop progress and follows asynchronous startup until the daemon responds. Paseo, Woowtech Smart and Apporo Smart no longer require a manual refresh to reveal a completed start.
- Show the running brand separately from a saved target awaiting application. Starting with an unapplied target gives explicit stop/start instructions; it never silently restarts existing conversations. Unsaved selections cannot start the previously saved brand.
- Bound settings requests and startup observation, explain expired pages and unknown timeout outcomes, and let Stop interrupt a slow background status read. No lifecycle command is automatically retried.
- Keep observing the transient pending-target state during startup, refuse overlapping settings writes from another HA page, and recover controls when returning from the browser's page cache.
- Validate the frozen Agent Connect 0.1.25 contract and all three brands' delayed startup in desktop and mobile browser fixtures. Runtime, authentication, pairing identity and conversation storage are unchanged; installing this add-on update still restarts its container through Supervisor.

## 0.15.26

- Bundle Agent Connect 0.1.25 with the official Paseo 0.17.4 daemon and runtime `0.17.4-r2-a651f42711da`. Better Paseo 1.7.0 is built into Paseo's verified builtin catalog, adding the Smart Tasks board, sidebar entry and settings panel while keeping the official daemon and Smart websites.
- Tasks are enabled by default. Chat enhancements and automatic update checks are disabled by default; plugin self-update commands are unavailable because the add-on controls the built-in plugin version.
- Updating and restarting keeps the existing pairing, server ID, keys, conversations and configuration in the same Paseo data directory. Tasks settings and records are stored there as well; no re-pairing or data reset is required. Rollback retains that directory and restores the matching earlier add-on package.
- Keep Omnigent plugin 0.3.34, shared runtime 0.1.6, Pi Web 0.12.0, and all existing HA pins and options unchanged.

## 0.15.25

- Bundle the exact reviewed Agent Connect 0.1.24 (was 0.1.20; same package `@woowtech/pi-paseo`, Paseo daemon 0.17.4 and runtime revision `0.17.4-r1-a651f42711da`). **The Paseo option now opens the official Paseo app at https://app.paseo.sh/ in a new tab**, the way Woowtech Smart and Apporo Smart already opened their own sites. The add-on no longer downloads, bundles or serves the patched Paseo web build it put at `/paseo-web` (Agent Connect 0.1.9-0.1.22): the image drops it, the settings page links nothing local, and nginx answers `/paseo-web` itself with a plain 404 (left to Pi Web, the old open link `/paseo-web/` was seen to be redirected to a URL without the Ingress prefix, which leaves Home Assistant Ingress).
- The settings page and its bridge accept only a pairing link of the exact form `https://app.paseo.sh/#offer=<base64url>` for Paseo, and for the two Smart options only their own origin with the same form; any other scheme, host, port, userinfo, path, query or fragment, another target's link, or a `/paseo-web` link is refused. The page's HTTP surface is unchanged: in-memory token, same-origin and Fetch Metadata checks, bounded JSON bodies, a strict CSP and no secrets in status. Its status no longer carries web-client fields and works with Agent Connect 0.1.22's `settings.agentCollaboration`.
- After updating, restart the add-on (Supervisor does so when it applies the update). A browser that was paired through the old `/paseo-web` page must pair once more on app.paseo.sh: open Settings → Agent Connect, generate a link and open it. The host identity, provider logins and conversations are retained; Paseo migrates some settings and agent records as described below. Old `/paseo-web` tabs and bookmarks no longer work. The plugin deletes the unused copy of the web client under `/data/pi-agent/pi-paseo/web-client` the next time its service starts.
- Known difference: the bundled Paseo web build carried two display fixes that upstream has not merged ([getpaseo/paseo#7908](https://github.com/getpaseo/paseo/pull/7908)): a reply that showed twice after a refresh in the middle of the reply, and a long reply cut short after a reconnect. The official app may show them again. In our own test on 2026-11-25, app.paseo.sh 0.17.4 with a Paseo 0.11.2 daemon reproduced neither, but that is not guaranteed. The conversation on the host is not affected either way.
- Agent Connect 0.1.21 accepts the group-writable (0664) `paseo.pid` that Paseo creates inside the private daemon home; other-write still fails closed. The "allow agents to collaborate" setting that 0.1.22 added (`agentCollaboration`, off by default) is not on the add-on's settings page, which forwards only the target and so cannot change it.
- The Agent Connect version, checksum, source commit and runtime revision are written once, in `cli-runtime/versions.json`, like the Omnigent plugin's; the Dockerfile, CI and the image smoke read them. New tests run the real 0.1.24 archive's status, target save and pairing-link code through the add-on's bridge, the settings page in a real browser, and the launcher the s6 service executes (in a unit test, and in the image smoke together with the Omnigent launcher and Pi Web), so a broken import there can no longer pass on a syntax check alone.
- At start, a failed Paseo registration (for example unreadable settings) no longer skips restoring an already registered Agent Connect: the two steps are separate and each logs its own failure.
- The Paseo runtime is now two image layers: the Claude Agent SDK's platform binary under `node_modules/@anthropic-ai` apart from everything else. The build step `patches/split-paseo-runtime.mjs` makes two trees of hard links that keep the full path, so the files, modes, owners and mtimes in the image are exactly those of one copy, and a self-check refuses any split that does not cover every file once. Reason: the runtime of the bundled Paseo 0.17.4 is about 236 MiB compressed as one layer, against the 256 MiB limit of the layer-size check that runs on `main` after the merge; split, the largest layer is about 164.5 MiB (Paseo 0.11.2: 162 MiB in one layer, 98 MiB split). These earlier source measurements still need final-image verification on both architectures.
- On a persisted-HOME upgrade, the launcher asks the registered plugin whether its saved runtime is ready. If only the image runtime is ready, it uses that instead of downloading roughly 0.7 GB into the old directory. Ready saved runtimes remain preferred; explicit `PI_PASEO_RUNTIME_DIR` overrides are unchanged. Selection never edits saved runtimes or daemon identity files. The required test job includes the new runtime-directory suite.
- The daemon upgrade retains the same home, server ID, keys and conversations. A live old daemon is controlled by its own verified release and needs stop/start; the add-on's container restart normally ends it first. Unsupported or missing old releases fail closed. The native smoke now verifies both CLI/server versions, the exact receipt, previous-boot PID recovery and controlled birth-proof recovery with identity files retained. The launcher's existing 5 s container-stop budget remains in force.
- Paseo 0.17.4 migrates legacy speech settings and agent feature records, so rollback may need config edits and agent option reselection. Idle runtime cleanup after 60 minutes and provider usage queries are enabled by default. For the Smart targets the plugin disables required protected relay security at each start and refuses incompatible offers; live Smart app pairing is still pending. See [upgrade and rollback details](docs/PASEO_HA.md#upgrade-and-lifecycle).
- Keep Omnigent plugin 0.3.34, shared runtime 0.1.6, Pi Web 0.12.0, add-on options, ports, architectures, user sessions and provider credentials. HA options do not need migration; Paseo data and rollback caveats are in [the upgrade notes](docs/PASEO_HA.md#upgrade-and-lifecycle).

## 0.15.24

- Stopping or restarting the add-on no longer ends with Supervisor killing it (`exited with non-zero exit code 137`, add-on state `error`). This happened when the stop arrived while the Paseo plugin supervisor was still starting: the Paseo launcher waited up to 30 s for it and never exited, and s6-overlay waits for that service without a limit, so Supervisor sent SIGKILL after its 10 s. Both node launchers in front of Pi Web now forward the signal, wait for their child, give their own cleanup a bounded time and then exit: the Paseo launcher within 5 s, the Pi Web/Omnigent launcher within 4 s (Pi Web is killed if it has not stopped after 3.5 s, and the Omnigent boot worker's process group after 1.5 s). On the N2840 test box a stop during start-up now takes about 7.4 s instead of 10.4 s plus SIGKILL, and an idle stop about 3.5 s.
- The Paseo and Omnigent settings sockets are still removed and the Omnigent boot worker still stops. A Paseo supervisor that is still activating when the 5 s run out is left to s6-overlay's final SIGTERM/SIGKILL; Paseo picks up again on the next start. Supervisor's `timeout` and the s6-overlay grace times are unchanged.
- Keep Omnigent plugin 0.3.34, Paseo 0.1.20, shared runtime 0.1.6, Pi Web 0.12.0, add-on options, ports, architectures, user sessions and provider credentials. No migration is needed.

## 0.15.23

- Preserve native session history, generated config and undelivered posts during automatic Omnigent maintenance. Apply the exact reviewed source patch to the pinned SDK at image build time; unknown source bytes fail the build. Explicit session deletion keeps its existing behavior. This change does not recover previously removed files.
- Add bounded synthetic seed/verify upgrade hooks to check file hashes, sizes, modes and ownership across the shared-data image upgrade. The hooks report file survival only; they do not claim automatic maintenance executed. Keep Omnigent 0.16.0 and all existing plugin/runtime pins. Actual HA upgrade acceptance remains separate from source and CI fixture checks.

## 0.15.22

- Bundle the exact reviewed Agent Connect 0.1.20, Omnigent plugin 0.3.34 and shared runtime 0.1.6 archives. Settings can select woowtech smart, Apporo smart or Paseo, one target at a time, while retaining the existing npm package names.
- Share MCP, skills and memory between Claude Code, Codex and Pi on the same host. Hosts retain independent data. Resource synchronization does not load user extensions or install a launcher; installed cold/warm MCP bridge gates cover the headless theme regression.
- Agent Connect preserves the selected brand and waits for the real supervisor shutdown. An older running runtime needs an explicit stop/start before the replacement revision is used.
- Keep Pi Web 0.12.0, add-on options, ports and architectures. The source-build path includes all three frozen archives and does not require publishing their npm versions first. CI uses a mock Supervisor; real user HAOS upgrade and provider acceptance remain separate.

## 0.15.21

- Settings → Omnigent no longer offers a Pi model that does not exist. The 0.15.20 model-options patch read every two-word line printed by `pi --list-models` as a model, but when Pi has nothing configured it prints a "No models available. Use /login …" notice on stdout (exit code 0) instead of a table, and that notice became a model called `No/models` that cannot start. The patch now reads only the rows under the `provider  model` header, so an add-on with nothing configured lists nothing again; gateways declared on the Models page and a real Pi login behave exactly as in 0.15.20.
- The patch also points `pi --list-models` at the agent directory it just read (`PI_CODING_AGENT_DIR`) and gives it 12 seconds instead of 30: Omnigent's server stops waiting for the host after 15 seconds, so a slow CLI now means an empty picker instead of an HTTP 504.
- Keep Omnigent plugin 0.3.31, Paseo 0.1.15, Pi Web 0.12.0, add-on options, ports, architectures, user sessions, provider credentials and authorized-host recovery. No migration is needed.

## 0.15.20

- Settings → Omnigent can now pick a Pi model when Pi runs on a gateway you configured yourself. Omnigent 0.16.0 lists an own-login Pi's models from `auth.json` and `models-store.json` only; Pi fills that store solely for providers whose catalog it fetches over the network, so an OpenAI-compatible endpoint added on the Models page (LiteLLM, Ollama, vLLM, any proxy) appeared in neither file and the "Configure Pi" dialog offered only "Default" — Pi could not be used through Omnigent at all, even though it answered normally in the terminal and in Pi Web. The image now patches that one fallback to ask `pi --list-models`, which already knows. A real Pi login still wins, so nothing changes for accounts signed in to Anthropic, OpenAI or any other built-in provider.
- The patch is the same script the root Pi Agent image's chart runs, is version-gated to Omnigent 0.16.0 and is applied with its unit tests at build time, so moving the Omnigent pin fails the build instead of quietly shipping an empty model picker.
- Keep Omnigent plugin 0.3.31, Paseo 0.1.15, Pi Web 0.12.0, add-on options, ports, architectures, user sessions, provider credentials and authorized-host recovery. No migration is needed.

## 0.15.19

- Bundle the checksum-verified public Omnigent plugin 0.3.31, the same generation that the root Pi Agent image 0.3.23 ships. Settings → Omnigent opens faster: engine version probes are cached for 10 minutes instead of 15 s (a replaced or removed engine is still probed at once), and when you are signed in the status and the model catalog are read at the same time. An empty Pi model list still runs `pi update --models`, but the page waits at most 5 s for it and the refresh finishes in the background.
- Keep Paseo 0.1.15, Pi Web 0.12.0, add-on options, ports, architectures, user sessions, provider credentials and authorized-host recovery. Omnigent is still bound only from Settings → Omnigent. No migration is needed.

## 0.15.18

- Bundle the checksum-verified public Omnigent plugin 0.3.30 and Paseo plugin 0.1.15, the same generation that the root Pi Agent image 0.3.22 ships. Settings → Omnigent shows the reason and the next step for each issue code in the page's language (a host owned by another account asks you to sign in with that account first; `reset-id` is the last resort) and offers 重新連線 for an authorized host that went offline; a plugin source switch keeps the approved login, and Paseo is no longer switched off by one. Omnigent is still bound only from Settings → Omnigent; no setup conversation is created or opened.
- The image no longer ships the unused musl Claude Code binaries (about 108 MiB smaller per architecture), applies the PaaS image's Omnigent system-reminder patch (the web chat no longer mirrors the context Claude Code injects), keeps every bundled version in `cli-runtime/versions.json`, and `pi-omnigent` only runs the commands that fit this add-on.
- Keep Pi Web 0.12.0, add-on options, ports, architectures, user sessions, provider credentials and authorized-host recovery. No migration is needed.

## 0.15.17

- Bundle the checksum-verified public Paseo plugin 0.1.14 (Omnigent plugin stays 0.3.29), the same generation that the root Pi Agent image 0.3.21 ships. Paseo no longer persists a user disable when its supervisor is only stopped (container restart, or a supervisor takeover after the plugin source changed), so a restart can no longer switch Paseo off; and an empty or error-cached provider model catalog is refreshed once after login, so a fresh login lists its models without a restart. Omnigent is still bound only from Settings → Omnigent; no setup conversation is created or opened.
- Keep Pi Web 0.12.0, add-on options, ports, architectures, user sessions, provider credentials and authorized-host recovery. No migration is needed.

## 0.15.16

- Bundle the checksum-verified public Omnigent plugin 0.3.29 and Paseo plugin 0.1.13, the same versions that the root Pi Agent image 0.3.20 ships, so the HA add-on, the PaaS image and the GitHub releases carry one plugin generation. Omnigent is still bound only from Settings → Omnigent; no setup conversation is created or opened. Plugin 0.3.29 words its status messages as "Settings → Omnigent" and adds no-op first-boot onboarding hooks for images that still call them.
- Settings → Paseo keeps using the add-on's own bridge (`/api/paseo`, started from the home directory), so the fresh-install fix in Paseo 0.1.13 for Pi Web's own `/api/plugin-paseo` route does not change this add-on; the plugin is bundled to stay aligned.
- Keep Pi Web 0.12.0, add-on options, ports, architectures, user sessions, provider credentials and authorized-host recovery. No migration is needed.

## 0.15.15

- Bundle Omnigent plugin 0.3.26 again, the same Settings-only plugin that the PaaS Pi Agent image `20261027.1105` ships. Installation, startup and restart bind only through Settings → Omnigent; no setup conversation is created or opened and the Settings link to one is gone. The runtime and tests return to the verified 0.15.13 behavior. Existing conversations, credentials, authorized-host recovery and model verification are unchanged.
- Version 0.15.14 is withdrawn: it bundled plugin 0.3.27, which created a saved `Omnigent 連線設定` conversation and linked it from Settings. Updating to 0.15.15 removes the link; a conversation already saved by 0.15.14 is left in place and can be deleted from Pi Web.
- Keep Pi Web 0.12.0, Paseo 0.1.12, add-on options, ports and architectures.

## 0.15.14 (withdrawn)

- Bundle Omnigent plugin 0.3.27. A fresh installation creates one retained `Omnigent 連線設定` conversation, with a direct link from Settings → Omnigent. Server URL, account and password remain in the masked Settings form; creating the conversation does not call a model.
- Keep Pi Web 0.12.0, Paseo 0.1.12, existing sessions, provider credentials, add-on options, ports and architectures. The browser and image gates verify the new conversation and reuse on restart.

## 0.15.13

- Bundle checksum-verified Omnigent plugin 0.3.26. After native Pi provider login, an empty authenticated model cache is refreshed on catalog or verification requests so the model picker can show available choices.
- Keep Pi Web 0.12.0, Paseo 0.1.12, the existing Settings pairing flow, add-on options, ports, architectures, user sessions and provider credentials. The runtime continues to use only engines already present in the image.

## 0.15.12

- Bundle the verified Paseo 0.1.12 archive. Paseo registration and service recovery no longer create or open a setup conversation; pairing remains an explicit action in Settings → Paseo.
- Remove the old setup-conversation link from the native Settings iframe. Preserve existing sessions, provider credentials, relay pairing state, service pause state, ingress routing, and Pi Web 0.12.0.

## 0.15.11

- Remove Omnigent first-home auto-navigation, setup conversation creation and the floating top-right link. Bind from Settings → Omnigent; preserve existing sessions and authorized host recovery.
- Bundle Omnigent plugin 0.3.24, keep the private ingress settings bridge and explicit model verification.

## 0.15.10

- Bundle public, checksum-verified Omnigent 0.3.21. Its bounded native package recheck prevents a temporary settings read failure from hiding a connected plugin in Pi Web; explicit disable remains immediate.
- Retain the 0.15.9 file-icon Ingress fix, Paseo 0.1.10, Pi Web 0.12.0 and previously authorized host identity. The native Omnigent UI adapter is unchanged from 0.3.20.
- No add-on options, ports, architectures, image names, provider credentials or session formats change. Provider login and real conversations still require operator verification on each installation.

## 0.15.9

- Fix Catppuccin file icons in the HA Supervisor ingress panel. The Pi Web settings patch already adds the ingress prefix to these CSS icon URLs; nginx was rewriting the same quoted `/icons/` literal in the compiled JavaScript, producing a duplicate prefix and 404 responses. Keep the icon path split in the compiled patch so nginx leaves that runtime expression intact.
- Verify the official Pi Web 0.12.0 client and server bundles after the nginx rewrite, and fetch a real icon through the nginx plus Supervisor path-strip browser fixture. Preserve the native Omnigent and Paseo settings, saved conversations, credentials, and existing host identity. No options, ports, architectures, image names, or stored data formats change.

## 0.15.8

- Bundle public, checksum-verified Paseo 0.1.10 and Omnigent 0.3.20. Preserve Pi Web 0.12.0, its native Ingress/settings integration, first-home navigation and the authorized-host recovery from 0.15.7.
- Bake Paseo native 0.11.2 runtime revision `0.11.2-r3-6d8dbe515479`. Both PID writers and recovery use the same persistent Linux flock guard; recovery requires private installation/process identity proof and never signals an unrelated process.
- Preserve trusted r2 status/stop fallback where that runtime is available. Healthy r2 activation requires a normal restart into r3; ambiguous legacy ownership fails closed without unsafe proof migration. The image bundles r3 only.
- Verify both baked native PID modules and competing flock exclusion in each architecture's network-disabled image gate, alongside the existing CLI/SDK/onboarding and fixed web-client checks. Preserve Store notification and local source-build hooks.
- No options, ports, architectures, image names, provider credentials or session formats change. Live Supervisor reboot and actual-account model acceptance are separate from these isolated source/image checks.

## 0.15.7

- Bundle public, checksum-verified Omnigent 0.3.19 while retaining Pi Web 0.12.0, Paseo 0.1.9 and existing provider/session data.
- Restore an already authorized host after a container restart when an unrelated process under another UID reuses its old PID, but only with complete saved/current kernel boot and process-start proof. Never signal that process; unverifiable identity still fails closed.
- Keep the first-home Omnigent setup auto-open and fresh URL/account/password flow from 0.15.6. No options, ports, architectures or data formats change.

## 0.15.6

- Bundle public, checksum-verified Omnigent 0.3.18 and preserve Paseo 0.1.9 from 0.15.5.
- Recover the same authorized host after stale PID reuse using the common plugin launch lock and process identity checks; never signal an unrelated process.
- Open the existing unfinished Omnigent setup conversation on an untouched first homepage, including mobile and bounded cold-boot waiting.
- Respect explicit links, remembered work, drafts and interactions, including before hydration; preserve Ingress paths and avoid navigation loops.
- Read local plugin metadata for eligibility without runtime probes or remote model calls.

## 0.15.5

- Bundle checksum-verified Omnigent 0.3.16 with explicitly authorized host recovery on boot; credentials alone do not authorize reconnect. Bundle Paseo 0.1.9, its locked daemon and the fixed web client. Retain Pi Web 0.12.0, existing Omnigent integration, provider login, sessions and settings.
- Add Paseo immediately after Omnigent in native desktop/mobile Settings. Use a private Unix socket and the existing HA Supervisor-only nginx authentication boundary.
- Adapt the deployed web client's HTML, router base, JS and assets to the validated HA Ingress prefix; cover deep-route refresh, pairing fragments, gzip and phone scrolling through real nginx browser tests.
- Serve rewritten hash-named client assets with private immutable caching and negotiated gzip; bound the per-prefix memory cache and verify encoded lengths, ETags, HEAD and 304 responses. HTML, setup and API responses remain private/no-store.
- Seed registration and a model-independent setup conversation once. Preserve disabled/removed packages and manual pauses across upgrades. No option or data migration is required.
- Build PR candidates from the generated local-source context even when the version number is intentionally unchanged; these builds do not publish or overwrite stable images.

## 0.15.4

- Bundle checksum-verified Omnigent plugin 0.3.16. Previously authorized hosts can resume after restart when the saved server, host identity, account and token still match; expired authorization returns to the settings conversation. Keep Pi Web 0.12.0, native Settings integration and existing engines.

## 0.15.3

- Bundle checksum-verified Omnigent plugin 0.3.15. The plugin now supports Paseo 0.1.9 in compatible Pi Web installs while retaining the 0.3.14 terminal diagnostics. This HA add-on keeps Pi Web 0.12.0, its native Omnigent settings integration and existing engines.

## 0.15.2

- Bundle checksum-verified Omnigent plugin 0.3.14, fixing terminal removal handling and connection verification diagnostics while retaining Pi Web 0.12.0 and the installed engines.

## 0.15.1

- Bundle checksum-verified Omnigent plugin 0.3.13 with runtime retention, native provider-error classification and actual verification-model receipts; retain Pi Web 0.12.0 and the existing installed engines.

- Add Omnigent immediately after MCP in Pi Web 0.12.0's native Settings tabs and mobile section picker. The section embeds the existing private HA settings page; the top-right entry and standalone Ingress `/omnigent` page remain available.
- Keep credentials out of the host UI: the embedded form is unmounted when leaving its section, conversation links navigate the parent, and Escape closes Settings. The existing Unix socket, token checks, origin checks and request limit are unchanged.
- Validate both official compiled bundles and all HTML/RSC/manifest references before patching. Rename the changed client asset using its content hash so upgrades do not reuse the old immutable browser cache. Unknown upstream builds fail before any patch is written.
- Add real compiled Chromium coverage on desktop, tablet and phone, plus fail-closed/idempotence tests against the official npm artifact.
- Build both PR architectures from the Store downloader's generated local source context after verifying source bytes, executable permissions, build inputs and source locks. Release builds keep their existing context.
- Add a manual post-release check for an exact Store commit and published version: verify catalog/release provenance, compile the freshly generated amd64 source context and smoke-test the loaded runtime offline without publishing or installing anything.
- Document the installation prerequisite of at least 10 GB free on the HAOS data disk, with additional space for source builds. Supervisor pulls images before add-on startup, so a runtime guard cannot enforce this prerequisite.

## 0.15.0

- Build and run image smoke tests on native amd64 and aarch64 GitHub runners, removing QEMU overhead from the ARM release path.
- Hash-lock all 94 Omnigent runtime dependencies. Resolve/compare Linux amd64 and aarch64 locks and enforce hashes in each actual image build. Remove the SDK's duplicate bundled Claude binary; it uses the existing pinned official Claude CLI on PATH, verified by the image smoke test.
- Fix a newly reproduced image-build failure in Pi Web 0.12: Pi SDK 1.1's caret dependencies selected codemode 1.4, which removed `MCP_TYPESCRIPT_PREAMBLE` and prevented the SDK from importing. Pin codemode, MCP and chord to the matching 1.1.0 runtime family and keep the live SDK/OAuth import checks.
- Bundle verified `pi-omnigent-plugin` 0.3.11 and Omnigent SDK 0.16.0 with Python 3.12 at image build time, for amd64 and aarch64. Startup does not download the plugin or install missing Claude/Codex/Pi engines; existing pinned image engines remain unchanged.
- Register the image plugin once and automatically create/reuse the **Omnigent 連線設定** conversation. Fresh setup always asks for server URL, username and a masked password. Existing plugin sources, login state, native disable and removal choices survive restarts/upgrades.
- Add an **Omnigent** entry in Pi Web opening an HA Ingress settings screen: fresh login, status, per-engine model selection, actual conversation verification, and confirmed disconnect. It uses the verified plugin backend and a private Unix socket behind the existing Supervisor-only nginx ingress; no additional TCP listener. Passwords are never included in persisted settings, logs or chat.
- Retain Pi Web **0.12.0** and its security fixes. This HA settings screen is separate from the 0.10-only native MCP-adjacent tab; the addon does not run `install-ui` or downgrade Pi Web. The full Omnigent UI opens from the page after login for model/module selection and normal conversations.
- Preserve session-specific `PI_CODING_AGENT_DIR` when the Pi launcher reads an inherited container environment script.
- Add lifecycle/security/wrapper regression tests and image smoke checks that load the real Pi extension, create exactly one setup conversation, discover the preinstalled SDK, and retain removal/disable choices without a server or model call.

## 0.14.9

- Fix Pi Web global MCP servers not reaching Claude Code or Codex in the browser terminal. The refresh launchers lived in `~/.local/bin`, but the terminal is a login shell whose rebuilt PATH skipped that directory, so `claude mcp list` and `codex mcp list` stayed empty until the add-on restarted. `/usr/local/bin/claude` and `/usr/local/bin/codex` are now wrappers that refresh the shared MCP/skills state before every launch, whatever PATH the caller has, then exec the pinned binaries.
- The refresh summary is discarded so `claude -p` / `codex exec` output stays machine-readable; a failed refresh is reported on stderr and the CLI still starts.
- Retire the `~/.local/bin` launchers written by 0.14.8 and earlier; user-owned binaries there are kept and keep precedence.
- The terminal's login shell puts `$HOME/.local/bin` back before the system bins, matching the pi-web service PATH.
- Tolerate two CLI launches refreshing the shared skills links at the same time.
- Fix `codex` exiting before its sign-in screen: Codex 0.162 runs `ps` to manage its background app-server, and the Debian base image had no `procps` ("failed to invoke ps for pid-managed app server"). The image now installs `procps`, as the Podman and k3s images already do.

## 0.14.8

- Fix public HTTPS from the add-on when HAOS runs in the PaaS KubeVirt overlay. The VM uplink is MTU 1450 while HAOS's default `hassio` Docker bridge is MTU 1500, which let DNS work but black-holed TLS traffic such as the Skills installer cloning GitHub repositories.
- Run the add-on on HAOS host networking for the egress path, while nginx binds only `172.30.32.1:30142` and accepts only the Supervisor ingress peer `172.30.32.2`. pi-web remains loopback-only. This preserves Home Assistant Ingress authentication and avoids exposing a LAN listener.
- Add a static regression contract for the host-network, Supervisor-only nginx listener, and loopback pi-web binding.

## 0.14.7

- Share Pi Web skills and global MCP only. Stop importing skills or MCP servers from portable plugin manifests; native Pi plugins/extensions remain Pi-only.
- Remove previously managed portable-plugin skill links and MCP entries safely, while preserving user-owned settings.
- Add lifecycle coverage for skill and global MCP add/update/remove through the persistent shared directory.

## 0.14.5

- Split runtime package groups and the Claude/Codex installs into bounded OCI layers. The combined CLI layer in 0.14.4 was 377 MiB and failed with `unexpected EOF` on a slow Home Assistant image pull.

## 0.14.4

- Upgrade pi-web to 0.12.0, which includes the upstream security fix for the pre-0.11.0 password bypass and Pi 1.0/MCP support.
- Fix ChatGPT subscription login by creating a durable installation UUID through the Pi SDK and passing it to the OAuth provider. The image build tests the actual SDK and OAuth provider, stopping before account approval.
- Preinstall Claude Code 2.1.296 and Codex 0.162.1 from a lockfile in the image. Existing user-local CLI binaries remain first on PATH and are not overwritten.

# Changelog

## 0.15.11

- Remove the Omnigent floating link, first-home auto-navigation and setup conversation creation. Bind only from the native Settings → Omnigent form; the private ingress bridge, model verification and authorized host recovery remain available.
- Bundle Omnigent plugin 0.3.24 with matching settings-only boot behavior. Preserve existing sessions and login state; stale setup records are ignored.

## 0.14.3

- **Fix: 0.14.2's slash repair never ran on the request that breaks the page.** The diagnosis in 0.14.2 was right and is unchanged; the patch was applied in only one of three places.

  `FS()` was wired into `window.fetch` only on the branch that handles a **string** argument. Next.js's RSC fetch builds its URL as `new URL(href, location.origin)` and hands `fetch` a **URL object**, so the one request that 404s the page went through the untouched branch. Everything else the app fetches *is* a string, which is why `/api/sessions`, `/api/home`, `/api/models` and the rest were correctly prefixed while the page still died — the shim looked like it was working.

  Confirmed on the live box after deploying 0.14.2, from the browser's own network log:

  ```
  GET /api/hassio_ingress/<token>?_rsc=QLBdCDjfpGkLRHBX   404   <- RSC prefetch, no slash
  GET /api/hassio_ingress/<token>                         404   <- hard navigation, page dies
  ```

  `FS()` now runs on all three argument shapes (string, `URL`, `Request`).

- **Independently confirmed that this can only be fixed client-side.** Measured against HA Core directly from the box: the slash-less URL returns `404` and the add-on's own log does not move (102 lines before, 102 after), while the same URL with the slash reaches the add-on. Core rejects the request before the Supervisor or the add-on ever sees it, so no amount of nginx configuration in this add-on can repair it — only the browser can, before the request leaves.

- **`tests/shim-routes.mjs` covers the argument shapes.** Verified to discriminate: against the 0.14.2 shim the URL-object and Request-object cases fail (the string case passes, exactly matching the deployed behaviour); against 0.14.3, **32 passed, 0 failed**. A stub bug was fixed along the way — the fake `Request` copied `init.url` over the repaired URL, which the real constructor does not do and which produced one false failure.

## 0.14.2

- **Fix (the real one): the UI rendered correctly and then became a Home Assistant `404: Not Found` about a second later.** Introduced by 0.14.0; 0.13.2 was unaffected. **0.14.1 did not fix this** — see the note below.

  Root cause, reproduced end to end with a real browser against the live ingress URL. Next.js App Router fires an RSC prefetch ~0.5-1 s after hydration, and builds that URL from the canonical pathname with the **trailing slash normalised off**:

  ```
  GET /api/hassio_ingress/<token>?_rsc=QLBdCDjfpGkLRHBX     <- no slash after the token
  ```

  Home Assistant Core routes ingress as `/api/hassio_ingress/{token}/{path}`. With no slash the route does not match, so **HA Core returns 404 before the Supervisor or this add-on ever sees the request** — which is exactly why the add-on's own nginx log stayed clean while the user saw a 404. Next.js then takes its failure path (`"Error occurred during navigation, falling back to hard navigation"`) and hard-navigates the document to that same slash-less URL, so the whole page turns into `404: Not Found`.

  Verified on the box: HA Core direct with the trailing slash -> `200`; without it -> `404: Not Found`; without it plus `?_rsc=` (the exact browser URL) -> `404`. Repairing that single request re-inserted the slash and the app loaded and stayed up.

  The shim was passing it through because of its own "already prefixed, leave it alone" early-out (`if (p.indexOf("/api/hassio_ingress/") === 0) return false`), added to prevent double-prefixing. The slash-less URL starts with the prefix, so it matched that guard. The shim never removed the slash — Next.js did — but the shim is the only layer that can put it back, because HA Core rejects the request before anything downstream runs. `FS()` now re-inserts it for the bare prefix, prefix + query and prefix + fragment, at every entry point (fetch / EventSource / XHR / pushState / replaceState).

- **Fix: `/provider-icons.svg` escaped the ingress prefix.** The client renders `<use href="/provider-icons.svg#...">` for provider logos, and that path was not in the shim's allowlist, so it went to HA Core and 404'd. Found by code inspection, not observed in a trace — it only renders in provider-model UI the first screen does not reach, so it broke icons, not the page. Added to the allowlist.

- **`tests/shim-routes.mjs` covers both.** Checked for discriminating power rather than assumed: against the 0.14.1 shim the trailing-slash block fails all three of its cases, including the exact failing RSC prefetch URL; against 0.14.2, **29 passed, 0 failed**.

### Note on 0.14.1

0.14.1 was released against a **wrong diagnosis**. It attributed the 404 to pi-web 0.9.0's new push code obtaining Home Assistant's own service worker through `navigator.serviceWorker.getRegistration()`, which the 0.14.0 shim did not stub. Browser traces later showed `/sw.js` was never requested and no service worker was ever registered, so that was not the cause of this bug. The hardening 0.14.1 added is kept — stubbing the whole `ServiceWorkerContainer` surface rather than only `register()` is still correct for an add-on that is a guest on another application's origin — but it fixed nothing user-visible. Upgrade straight to 0.14.2.

## 0.14.1

- **Fix: the UI showed the correct screen and then turned into a Home Assistant 404 about a second later.** Introduced by 0.14.0 (pi-web 0.9.0); 0.13.2 was unaffected.

  Root cause. The add-on runs in an iframe on the Home Assistant origin, and **Home Assistant registers its own service worker at scope `/` on that same origin** (`GET /service_worker.js` -> 200, `hass_frontend/service_worker.js`). pi-web 0.9.0 added push-notification code that reaches for a service worker registration. The v0.14.0 ingress shim replaced only `navigator.serviceWorker.register()` — it did **not** replace `getRegistration()`, `getRegistrations()`, `ready` or `controller`. So pi-web's push code called `getRegistration()`, got **Home Assistant's** worker back, and subscribed its own VAPID key to it.

  Evidence, measured on the live box rather than inferred: the add-on's own nginx logged **zero** 404s (so the 404 was never served by the add-on), while the same log showed `GET /api/push/config` -> 200 followed by `POST /api/push/subscribe` -> 200 — and a push subscription can only succeed against a *real* registration, of which the only one on that origin is Home Assistant's. The 0.8.4 -> 0.9.0 delta confirms the trigger: `pushManager` appears **0** times in the 0.8.4 client bundle and **2** times in 0.9.0 (`serviceWorker` goes 2 -> 6). 0.8.4 also registered a worker, but the old shim's `register()` stub was enough to contain it; 0.9.0's push path goes around that stub.

  Fix: `rootfs/etc/nginx/nginx.conf` now neutralises the whole `ServiceWorkerContainer` surface — `register`, `getRegistration`, `getRegistrations`, `ready` (a promise that never settles) and `controller` (null) — so pi-web cleanly concludes there is no service worker and skips the push path instead of latching onto Home Assistant's.

  **This is add-on specific.** The Podman and k3s packages serve pi-web at the root of their own origin, where registering a worker at scope `/` is correct behaviour; only the add-on is a guest on another application's origin.

  **Note for anyone who ran 0.14.0:** your Home Assistant push subscription may have been overwritten while 0.14.0 was installed. If HA notifications stopped arriving, re-enable them in Home Assistant.

- **`tests/shim-routes.mjs` now covers the service-worker surface.** The harness stubs a Home-Assistant-like worker registered at scope `/` and asserts every accessor is neutralised. Verified to discriminate rather than merely pass: against the v0.14.0 shim it reports **4 failures** (`getRegistration`, `getRegistrations`, `controller`, `ready`); against 0.14.1, **24 passed, 0 failed**.

## 0.14.0

- **Upgrade to pi-web 0.9.0** (from 0.8.4) and the pi coding agent 0.85.1 (from 0.83.0).

- **New: a browser terminal inside the add-on UI.** pi-web 0.9.0 ships its own terminal — `POST /api/terminal` opens a PTY, `/api/terminal/<id>/events` streams the output back over SSE. It runs in the add-on container with the same `$HOME`, the same `/data/pi-agent` volume and the same `PATH` as the agent, so `pi install <skill>`, `pi config` and an interactive TUI session are all reachable from the HA sidebar without an SSH session. SSE is a good fit for Ingress: `ingress_stream: true` and the sidecar's `proxy_buffering off` were already in place for chat streaming.

- **`SHELL=/bin/bash` baked into the image.** The terminal spawns `process.env.SHELL || "/bin/sh"` with `["-l"]`. Debian's `/bin/sh` is dash, so without this every terminal session would silently lose history, tab completion and bash arrays while still looking like it worked.

- **The Dockerfile is now multi-stage, because 0.9.0 needs a C++ compiler to build.** The terminal depends on `node-pty` 1.1.0, a native addon that ships prebuilt binaries for darwin and win32 only — on linux its install script falls through to `node-gyp rebuild`. Measured against the 0.13.2 image, which has neither `make` nor `g++`: `gyp ERR! stack Error: not found: make`. A compiler is therefore required to *build* the add-on, but not to *run* it, and the agent's bash tool executes model-authored commands inside this container — so the toolchain lives in a builder stage and only the finished tree is copied into the shipped image. The builder deliberately uses the same `${BUILD_FROM}` base as the runtime stage rather than a plain Debian image: the add-on builds for amd64 and aarch64, and a native module compiled against a different glibc or Node ABI than the one that loads it produces a terminal that attaches and never prompts. A cross-stage `require()` assertion turns that into a failed build instead.

- **New: `pi` on `PATH` — without it the new terminal could not do the thing people open a terminal for.** Upstream installs `@earendil-works/pi-coding-agent` only as a *transitive* dependency of pi-web, so npm never links its `pi` bin and the CLI ships inside the image with no entry on `PATH`. That did not matter while the add-on had no terminal. It matters now: the first thing tried in the new terminal was `pi --version`, and it was command-not-found, which would have made `pi install <skill>`, `pi config` and the TUI all unreachable. Both sibling packages have carried this launcher since their first release; this add-on had not. `rootfs/usr/local/bin/pi` resolves the nested `dist/cli.js` at run time across four candidate paths with a `find` fallback, and the Dockerfile asserts `pi --version` at build time so a future layout change fails the build instead of shipping a broken terminal.

- **Fix: two `sub_filter` rules were missing for JSON-escaped asset paths.** 0.9.0 emits `/manifest.webmanifest` and `/icons/*` twice — once as real `<link>` tags in the SSR HTML (already rewritten) and once JSON-escaped inside the RSC flight payload React hydrates from (not rewritten). `nginx.conf` had escaped-form rules for `\"/_next/` and `\"/favicon` but not for those two. The client shim's property patches would have caught them when React applied them, so nothing was visibly broken — but that left the byte layer and the runtime layer disagreeing about the same URL, and the shim is the half that stops working first if upstream changes how it sets link hrefs. Measured before: 3 escaped paths left un-prefixed. After: 0, with the only remaining un-prefixed occurrences being the shim's own predicate string literals, which must stay literal.

- **Fix: the `SUPERVISOR_TOKEN` guard in `pi-web/run` was dead code.** `[ -z "${SUPERVISOR_TOKEN}" ]` was written to handle a missing token, but bashio runs under `set -u`, so the bare expansion aborted the script *before* the guard could test it. The failure mode was "pi-web never starts and nginx 502s forever", reachable only outside Home Assistant — i.e. exactly when someone is running the image locally to debug something and least wants a misleading error. Now `${SUPERVISOR_TOKEN:-}`, and the warning it was always meant to print actually prints.

- **New regression test: `tests/shim-routes.mjs`.** The Ingress URL shim in `nginx.conf` is what stops pi-web's absolute paths (`/api/...`, `/_next/...`) escaping the iframe and landing on HA Core. A route it fails to match does not error — one panel in the UI just breaks permanently, which is expensive to trace back to the shim. The test extracts the shim straight out of `nginx.conf` (so it cannot drift from what is served) and asserts the prefixing behaviour of `fetch`, `EventSource` and `XMLHttpRequest` across the whole 0.9.0 route surface, including the new `/api/terminal/<id>/events` SSE stream, `/api/subagents/*`, `/api/sessions/search`, `/api/tools/settings`, `/api/push/*` and `/api/app-update` — plus the two negative cases that matter: an already-prefixed path must not be double-prefixed, and an absolute external URL must not be touched. **19/19 against 0.9.0, with no shim change needed.**

- **No `nginx.conf` change was required, and that was checked rather than assumed.** Two halves had to hold. The client-side shim matches on the `/api/` prefix rather than a route list, so new routes pass through it unchanged — verified by `tests/shim-routes.mjs`, 19/19. The byte-level `sub_filter` rules match on prefixes too, and every absolute path 0.9.0 actually emits in its SSR HTML is still covered: `href="/favicon.ico?<hash>"`, `href="/manifest.webmanifest"`, `href="/icons/…"`, and `href=`/`src="/_next/…"`. (0.9.0 moved from `/manifest.json` to `/manifest.webmanifest`; the rule matches `href="/manifest`, so it caught the rename for free.) Upstream's added and removed routes (`/api/agent/running/events` and `/api/auth/all-providers` are gone in 0.9.0) pass through it unchanged. Two upstream changes were checked and have no effect here, both read out of the built `middleware.js` rather than release notes: the trust guard's matcher widened from `"/api/:path*"` to `["/", "/api/:path*"]`, so the HTML entry point is host-checked too and returns a plain-text `403 Untrusted request` on failure — the sidecar already rewrites `Host` to `localhost` for the whole `location /`, so this is inert, but it is the first thing to suspect if a future `nginx.conf` change breaks Ingress entirely rather than partially; and `PI_WEB_PASSWORD` now enables built-in HTTP Basic Auth, which this add-on does not set because HA's own authentication already sits in front of Ingress.

- **Known limitation, unchanged: web push does not work under Ingress.** 0.9.0 added `/api/push/*` and a service worker, but the shim fakes `navigator.serviceWorker.register()` success (it has done since 0.10.4, to silence a console error) and a service worker cannot be scoped to an ingress prefix anyway. Chat, streaming and the terminal are unaffected. Not a regression — there was no push support before either.

- **New: the CJK path patch, which this add-on was the last of the three packages to be missing.** Upstream folds U+00A0, U+2000–200A, U+202F, U+205F and **U+3000** to an ASCII space on every read, write and edit, and builds the read fallback chain from the already-folded path. Two silent consequences: a write to `台灣　報告.txt` lands at `台灣 報告.txt` while the success message is built from the original path ("Successfully wrote 10 bytes" to a file that does not exist), and two files differing only by space type **cross-read** — you ask for one and get the other's contents, with no error. U+3000 IDEOGRAPHIC SPACE is ordinary in Traditional Chinese filenames, so for a zh-TW add-on this is data loss with a success message rather than an edge case. `patches/fix-unicode-space-paths.mjs` makes the folding a read-only fallback (a path pasted with a non-breaking space still resolves) and never rewrites a write. It asserts every hunk, so an upstream bump fails the build instead of quietly dropping the fix. Still unfixed upstream at 0.85.1 — the only change to those files since 0.83.0 was renaming a `signal` parameter to `context`.

### Verification

Built for amd64 with `podman build --format=docker` and exercised locally.
The add-on cannot boot fully outside Home Assistant — the *base image's* own
`base-addon-log-level` service requires the Supervisor API and exits 1, which
brings the container down — so the end-to-end checks were run against nginx +
pi-web started directly, using the real `rootfs/etc/nginx/nginx.conf`:

- `tests/shim-routes.mjs` — 19/19 across the full 0.9.0 route surface.
- Ingress body rewriting with a valid `X-Ingress-Path`: 24 `_next` + 2
  `favicon` + 2 `manifest` + 4 `icons` occurrences prefixed; the only
  un-prefixed absolute paths left are the shim's own predicate literals.
- Header whitelisting: `X-Ingress-Path: "; alert(1); //` collapses to
  `window.__INGRESS_PATH__=""`, so the injected literal cannot be shaped by a
  client.
- 0.9.0 routes through the sidecar: `/api/home`, `/api/tools/settings`,
  `/api/agent/running` all `200`.
- Browser terminal through the sidecar: session created, SSE round-tripped,
  login shell `/bin/bash`, `pi --version` → `0.85.1` inside it.
- CJK: the U+3000 file reads its own contents and both space variants coexist
  as distinct files.
- Runtime image carries no `gcc`, `g++`, `make`, `cc` or `ld`.

**Not verified on real Home Assistant.** Ingress behaviour was simulated by
setting `X-Ingress-Path` by hand; the Supervisor sidebar POST, the watchdog and
the actual HAOS ingress proxy have not been exercised.

## 0.13.2

- **Fix skills downloaded via the Add-skill flow being invisible in the pi-web UI.** Regression introduced in 0.13.0: the run-script rewrite that stripped out per-provider bashio blocks also deleted the v0.12.0 `~/.pi/agent/skills` → `/data/pi-agent/skills` symlink block. Because we set `HOME=/data/pi-agent/home` and `PI_CODING_AGENT_DIR=/data/pi-agent`, the `skills` CLI (used by the Add-skill modal) writes to `${HOME}/.pi/agent/skills/` while pi-web itself reads from `${PI_CODING_AGENT_DIR}/skills/` — so every `Add skill` succeeded at the CLI level but the skill never showed up in the modal or in `<available_skills>`. Restored the pinning block in `rootfs/etc/s6-overlay/s6-rc.d/pi-web/run`: creates `/data/pi-agent/skills/`, migrates any pre-existing content out of `~/.pi/agent/skills/` (both `/root` and `${HOME}` variants) into it, then replaces the CLI's target with a symlink so both code paths land on the same on-disk directory. Skills downloaded on 0.13.0 / 0.13.1 are auto-migrated on first boot of 0.13.2 — no manual `cp` required.

## 0.13.1

- **Fix 413 Request Entity Too Large on image uploads from tablet / browser.** `rootfs/etc/nginx/nginx.conf` was missing `client_max_body_size`, so the ingress sidecar nginx fell back to its 1 MB default and rejected every image / attachment above ~1 MB with an HTML 413 (which was easy to mistake for a HAOS-ingress limit because the sidecar's own `sub_filter '</head>' '<script>...'` runs on the error page and inserts the `__INGRESS_PATH__` shim into the response body). Added `client_max_body_size 100M;` inside the `http { }` block, matching the 100 MB total / 25 MB per-file caps already enforced in pi-web's `/api/files/[...path]/route.ts`. Direct proof: `POST http://127.0.0.1:30142/` with a 2 MB body now returns 200 (was 413). No other changes.

## 0.13.0

- **BREAKING: AI provider API keys moved out of the addon Configuration tab into the pi-web UI.** The seven `password?` fields (`api_key`, `minimax_api_key`, `openai_api_key`, `openrouter_api_key`, `anthropic_api_key`, `deepseek_api_key`, `groq_api_key`) are gone. pi-web now owns provider configuration end-to-end via its own Models panel. Rationale: two places (HA options + pi-web UI) were racing to write `/data/pi-agent/models.json`, and pi-web's UI is where users actually think about model selection. **Migration**: after upgrade, open pi-web and re-enter each key inside the Models panel. Old `/data/pi-agent/models.json` is left in place (env-var placeholders like `"$GLM_API_KEY"` will resolve to empty strings and every chat will 401 until keys are re-entered — this is the expected transition state). No auto-migration; hard cut.
- **Addon Configuration now holds container-level knobs**, matching the layout of n8n / other mature HA addons:
  - `log_level` — radio `error|warn|info|debug`, default `info`. Applied to bashio via `bashio::log.level` and exported as `LOG_LEVEL` for pi-web's pino logger.
  - `timezone` — IANA name (`Asia/Taipei`, `America/New_York`, …), default empty = UTC. Sets `/etc/localtime` + `/etc/timezone` + exports `TZ` so Node.js picks it up. Empty falls back to base-image UTC.
  - `reset_video_tools` — bool, default `false`. Enabling + restarting nukes `.video-tools-installed` sentinel + `venv/` + `playwright-cache/` so the next boot re-runs `video-tools-init` from scratch. **Auto-reverts to `false` via Supervisor API** after execution so users don't burn ~720MB of download on every subsequent boot.
  - `env_vars` — list of `{name, value}`, default `[]`. Advanced escape hatch for proxy config, provider base-URL overrides, Playwright download mirrors, etc. Names validated against `^[A-Za-z_][A-Za-z0-9_]*$` before `export` so a typo doesn't crash the `set -e` init script.
- **`rootfs/etc/s6-overlay/s6-rc.d/pi-web/run` rewrite**. Deleted: the 7 `XXX_API_KEY="$(bashio::config …)"` reads, the `norm()` helper, the `bashio::log.fatal "No provider key configured"` guard, all 7 `*_provider_json()` writer functions (~200 lines of hardcoded provider templates), the `models.json` seed block, the `maybe_add_provider` idempotent-merge loop, the `check_provider` / `check_anthropic` self-probes, and every `export *_API_KEY`. Added: log_level + timezone + reset_video_tools + env_vars handling around the existing sidebar-panel-enable and video-pipeline env exports. Net: ~200 lines removed, ~60 lines added; startup is faster (no cold `curl` probes to 7 upstream APIs) and no longer coupled to any provider API surface.
- **New `translations/en.yaml` + `translations/zh-tw.yaml`.** The 4 new options render with proper labels + long-form descriptions in both English and Traditional Chinese — no more raw `snake_case` in the Configuration tab.
- **DOCS.md + README.md + README_zh-TW.md updated.** Configuration tables now list the 4 container-level options. "First-run bootstrap" and "Per-provider startup self-check" sections deleted (obsolete — that logic now lives inside pi-web). "Troubleshooting" reworked: `No provider key configured` line removed, `Chat returns 401` line points users to the pi-web Models panel instead of the addon Configuration tab.

## 0.12.0

- **Install `git` + `openssh-client` in the image** so pi-web's Add-skill flow can clone repos. `npx skills add <github-url>` (used by the Skills modal's Search button, the `owner/repo` shorthand, and skills.sh entries pointing at a repo) shells out to `git clone` via `simple-git`. Missing `git` caused every repo-backed install to fail with `spawn git ENOENT`. `openssh-client` enables the CLI's SSH clone fallback for private repos (public repos over HTTPS work without it, but the CLI's auth-failure retry path uses `ssh -o BatchMode=yes`). `gh` intentionally omitted (20MB+, only used for a swallowed `gh auth token` fallback). Verified against `skills` CLI 1.5.21 source — only git/ssh/gh are shelled out to; tar extraction uses node-tar; no submodule / lfs paths.

## 0.11.0

- **Video-production pipeline support**. Adds every CLI the `pitch_video` workflow needs (TTS → Playwright capture → ffmpeg segments/xfade/burn → rclone Drive push) so users can run the full 8-step pipeline inside the addon without leaving Home Assistant. Split into two persistence tiers to keep image size flat across upgrades:
  - **Baked into image (~300MB)**: `python3` + `python3-venv`/`python3-pip`, `ffmpeg` (bundles `ffprobe` + `libass` + `libx264` + `aac`), `fonts-noto-cjk` + `fonts-noto-color-emoji` + `fontconfig` (subtitle burn under CJK/emoji scripts — nothing else covers 中/日/韓 in libass), Chromium runtime .so set (`libnss3` + `libatk-bridge2.0-0` + `libcups2` + `libxcomposite1` + `libxdamage1` + `libxrandr2` + `libgbm1` + `libpango-1.0-0` + `libcairo2` + `libasound2` + `libatspi2.0-0`), and `rclone` (current .deb from downloads.rclone.org because Debian bookworm's package is a year behind).
  - **Downloaded to `/data/pi-agent/` on first boot (~720MB)**: Python venv (`playwright`, `edge-tts`, `pyyaml`, `mutagen`) + Chromium browser binary (`PLAYWRIGHT_BROWSERS_PATH=/data/pi-agent/playwright-cache`). Handled by a new `video-tools-init` s6-overlay oneshot with a sentinel at `/data/pi-agent/.video-tools-installed` so subsequent boots exit in <100ms. Non-fatal: pi-web starts in parallel and chat stays functional even if the download fails.
- **Env inheritance for spawned shells**. The `pi-web/run` script now exports `PATH=/data/pi-agent/venv/bin:$PATH`, `PLAYWRIGHT_BROWSERS_PATH`, and `RCLONE_CONFIG` before `exec pi-web`, so every shell the pi coding agent spawns picks up the venv python + browser cache + rclone config without the user having to source anything. `/etc/profile.d/pi-agent.sh` mirrors the same three variables for interactive addon-Terminal shells / `docker exec` sessions.
- **`backup_exclude` refined**. `**/playwright-cache/**` + `**/venv/**` skipped (rebuildable in <5min); `**/projects/**/clips/**` + `**/projects/**/segments/**` skipped (large intermediate video); `rclone.conf` stays inside snapshots so Google Drive tokens survive a restore.
- **DOCS.md `Video pipeline` section**. Documents the first-run `rclone config` step, layout under `/data/pi-agent/projects/`, and how to retry if `video-tools-init` fails (clear the sentinel + restart the addon).

## 0.10.4

- Silence the last remaining console error from v0.10.3. Rejecting `navigator.serviceWorker.register` still tripped pi-web's own `.catch()` handler that emits `console.error("Failed to register the Pi Web service worker:", err)` — 1 red line in the console on every load. Fix: resolve with a minimal fake `ServiceWorkerRegistration`-shaped object (`{scope:"/",installing:null,waiting:null,active:null,update()→resolve,unregister()→resolve(true),add/removeEventListener}`) so pi-web's success `.then()` runs silently. No functional change — SW still isn't actually registered — but the console is now clean.

## 0.10.3

- Neutralize pi-web `0.8.4`'s `navigator.serviceWorker.register('/sw.js?v=0.8.4', {scope: '/'})` call. Under HA Ingress this fails two ways: (a) the script URL resolves against HA Core (`/sw.js` → 404 from HA), and (b) even if we prefixed the URL, the `{scope: '/'}` option asks the browser to have the SW control the entire HA origin — which crosses the ingress boundary and would either be rejected by the SW's `Service-Worker-Allowed` policy or, worse, briefly hijack HA Core requests. Fix: extend the `</head>` shim to replace `navigator.serviceWorker.register` with a function that returns `Promise.reject(new Error("ServiceWorker disabled under HA Ingress"))`. Pi-web doesn't need offline PWA support inside HA (it's a local-network tool), so silently disabling registration removes 2 red console errors on every page load without any functional loss. Kept the try/catch around the shim block in case a future browser removes `navigator.serviceWorker` entirely.

## 0.10.2

- Actually fix the `/manifest.webmanifest` + `/icons/*.png` 404s from v0.10.1. The v0.10.1 approach — extending the client-side shim's `T()` predicate — was the wrong layer: `<link>` tags baked into the SSR HTML by Next.js are parsed as attributes by the browser directly, never routed through `Element.setAttribute()`, so the shim wrapper never fires on them. Confirmed via a browser-side DOM audit that showed all 3 PWA links still resolving against HA Core origin after the v0.10.1 deploy. Fix: two additional nginx `sub_filter` rules that rewrite `href="/manifest'` → `href="$safe_ingress_path/manifest` and the same for `href="/icons/`, matching the existing `_next/` and `favicon` rewrite pattern. Byte-level rewrite happens on the wire before the browser sees the HTML — same layer that has always handled `_next/*` correctly. The v0.10.1 predicate extension is kept for defense in depth (any late-injected PWA links via JS would still route through the shim), but the byte-level rules are what actually close the 404s.

## 0.10.1

- Extend the `</head>` shim's `T()` predicate to match `/manifest*` and `/icons/*` paths. pi-web `0.8.4` added three new PWA-related `<link>` tags to the head — `<link rel="manifest" href="/manifest.webmanifest">`, `<link rel="icon" href="/icons/icon-192.png">`, `<link rel="apple-touch-icon" href="/icons/apple-touch-icon.png">` — that the setAttribute wrapper saw but the predicate treated as "not one of our upstream paths", so they resolved against HA Core origin instead of the ingress prefix. The three links then 404'd (HA Core has no `/manifest.webmanifest` or `/icons/*` routes) — visible as three red network entries on every page load. Adding two literal prefix branches (`/manifest` covers both `.webmanifest` and future `.json` fallback; `/icons/` covers the whole PWA icon tree) restores 100% prefixed asset loading without any additional shim complexity. **This alone did not fix the 404s** — see v0.10.2 for the actual fix.

## 0.10.0

- **Add three new BYOK providers**: Anthropic direct, DeepSeek direct, and Groq. The catalog is now 7 providers (GLM / MiniMax / OpenAI / OpenRouter / Anthropic / DeepSeek / Groq). Rationale per provider:
  - **Anthropic direct** uses the `anthropic` API mode instead of the `openai-completions` bridge, so pi-web sees first-class thinking blocks and `cache_control` markers — the OpenRouter → Anthropic route loses both. Seeds Opus 4.7 / Sonnet 4.6 / Haiku 4.5.
  - **DeepSeek direct** is cheaper than DeepSeek-via-OpenRouter and exposes the native `deepseek-reasoner` (R1) with thinking tokens; the OpenRouter route currently strips them.
  - **Groq** LPU-hosted (~500 tok/s) covers the "cheap fast draft" tier — Llama 3.3 70B + Kimi K2. Useful as a scratch model while the flagship reasoner is thinking.
- Extend the boot self-check to cover the three new providers. Anthropic needs a special code path (`x-api-key` + `anthropic-version` headers instead of `Authorization: Bearer`, and Haiku for the probe because Sonnet/Opus reject `max_tokens=1`); the other two reuse the standard OpenAI-compatible probe.
- **Add HA Supervisor watchdog** via `watchdog: http://[HOST]:[PORT:30142]/api/home` in `config.yaml`. Supervisor probes the nginx front once per interval; a hung pi-web (crashloop, deadlocked event loop, wedged DB write) now triggers auto-restart instead of leaving the UI stuck. `/api/home` was chosen because it's the only pi-web route that a fresh install answers `200` on without a session context.
- **Persist pi coding-agent worktrees** by redirecting `HOME=/data/pi-agent/home`. Before this, `pi-cwd-<date>/` directories landed on the ephemeral container rootfs and vanished on every image update — users on v0.7.x → v0.9.1 lost their in-flight work whenever a new tag shipped. `/data/pi-agent/` is the persistent per-addon mount already backed up by HA snapshots. `backup_exclude` now also skips `node_modules` and `.cache` under the worktree tree to keep snapshots small.
- **Pin pi-web to `0.8.4`** in the Dockerfile (was `@latest`). The ingress shim rewrites 40+ hardcoded `/api/*` routes and the `T()` predicate assumes today's `_next` chunk shape / RSC prefetch behavior — an upstream refactor to any of those would silently regress the shim without any local code change. New pi-web releases now require a manual bump-and-verify in this repo, gated by the QA loop that produced v0.9.1.
- **Drop the `extra_allowed_hosts` config option**. Since v0.6.0 the nginx front rewrites `Host: localhost` before proxying to pi-web, so pi-web's `isApiRequestAllowed()` guard is unconditionally satisfied and the option had zero effect. Keeping a no-op option in the schema misled users into thinking it was a knob they should configure. Removed from `config.yaml` options + schema, the run script, and DOCS.md.

## 0.9.1

- Close the last set of console 404s uncovered in v0.9.0 QA: `.woff2` fonts (4×), a CSS asset served as `text/plain 404`, and `favicon.ico?<hash>` all failing to load. Root cause: after hydration, `ReactDOM.preinit()` and `next/font`'s runtime inject fresh `<link href="/_next/…">` and `<link href="/favicon.ico?…">` elements straight into the DOM — the browser fetches those assets by walking the element tree, so none of the v0.7.x fetch / EventSource / XMLHttpRequest wrappers ever see the URL. Cached CSS was masking the visual impact, but the network tab was loud and it would have bitten anyone on a cold cache or an offline reload.
  - Extend the `</head>` shim with a fourth interception layer: `Element.prototype.setAttribute` is wrapped so `href=` / `src=` writes go through the same `S() → T() → P+` normalizer used by fetch, and `HTMLLinkElement.prototype.href` / `HTMLScriptElement.prototype.src` / `HTMLImageElement.prototype.src` property setters are re-defined to do the same. React's DOM writes go through either path depending on the injection strategy, so we cover both.
  - No changes to `T()` — favicon and `/_next/` prefixes already matched, the URLs just weren't reaching it. Keeping the predicate untouched means script-tag hardcoded paths, RSC prefetches, and history rewrites still behave identically to v0.9.0.

## 0.9.0

- Broaden the built-in provider set from GLM+MiniMax to **GLM + MiniMax + OpenAI + OpenRouter**, so the addon isn't stuck on providers that require topping up a Chinese-side account. Real-world driver: the shipped GLM key hit `code 1113 余额不足` (out of credits) and MiniMax `1008 insufficient_balance` on the QA account; OpenAI + OpenRouter both returned 200 with the same self-check curl, so having them as first-class options removes the "install → chat 500s → open .jsonl → discover it's a credit issue" trap for new users.
  - New add-on options `openai_api_key` (`password?`) and `openrouter_api_key` (`password?`), both optional.
  - `api_key` (GLM) is now **optional** too — a hard runtime check enforces "at least one of the four must be set", failing fast on boot with a fatal log line so misconfiguration is obvious rather than showing an empty model dropdown.
  - `models.json` first-boot seed picks whichever provider the user configured first from the priority list `GLM → OpenAI → OpenRouter → MiniMax`; any additional providers whose keys are set get merged in via `jq` on subsequent boots, mirroring the idempotent additive pattern used for MiniMax since v0.4.0. Deleting a provider from `models.json` will not resurrect it — user edits win.
  - OpenRouter seed ships a curated 4-model set: `anthropic/claude-sonnet-4`, `openai/gpt-4o`, `deepseek/deepseek-chat`, `meta-llama/llama-3.3-70b-instruct` (covers the four common quality/speed tiers). OpenAI seed ships `gpt-4o` + `gpt-4o-mini`.
- Extend the v0.8.0 startup self-check to run **once per configured provider** and log the outcome per line, so a mixed-provider install (e.g., GLM out of credits + OpenAI healthy) shows both states in the Logs tab. Also add a new `HTTP 402|429` branch that reads "auth OK but limited — out of credits / rate-limited" — GLM's `1113` returns HTTP 429, MiniMax's `1008` returns HTTP 402; both used to fall through to a generic "unexpected HTTP N" warning that misdiagnosed the failure as a code bug when it's actually a billing issue.

## 0.8.0

- Fix the three latent operational gaps found by the browser + backend QA round on v0.7.3 (chat plumbing was correct but three papercuts made the failure modes look opaque to a new user):
  - **Sidebar auto-enable.** `panel_title` / `panel_icon` / `panel_admin` in `config.yaml` only supply *defaults* for the Supervisor's `ingress_panel` state — the actual sidebar entry only sticks after "Show in sidebar" is toggled on, which flips `ingress_panel=true`. Users were installing the addon, expecting the "Pi Agent" sidebar item, not seeing it, and giving up. Fix: on every boot the `pi-web` service posts `{"ingress_panel": true}` to `http://supervisor/addons/self/options` using `$SUPERVISOR_TOKEN`, so a fresh install just shows up in the sidebar without hunting for the toggle. Requires `hassio_api: true` (already set since v0.7.0).
  - **Provider startup self-check.** A bad `api_key` produced a silent failure — pi-web booted fine, UI came up, but every Send returned `401 "身份验证失败。"` from GLM and the user had to open the session `.jsonl` to diagnose. Fix: the run script now curls GLM's `/chat/completions` with `max_tokens=1` before `exec pi-web`, and logs a bashio warning on 401/403/timeout so the failure is visible in the addon Logs tab immediately. Kept non-fatal on purpose — the UI must still boot so the user can open Configuration and fix the key.
  - **stderr → s6 log.** pi-web writes some diagnostics to stderr; the s6 log service only captured stdout, so anything that crashed the node process left no trace in the addon Logs tab. Fix: `exec 2>&1` at the top of the run script merges both streams.
- Also add `ingress_stream: true` to `config.yaml` — HA Supervisor otherwise applies default 60s buffering to the ingress connection, which times out the chat SSE stream mid-generation on long responses. With the flag the Supervisor holds the connection open for the full response and pi-web's EventSource stays connected past the first minute.

## 0.7.3

- Third and final piece of the Next.js RSC-prefetch escape saga. Even with v0.7.2's `S()` normalization, `router.push('/')` was still landing on HA Core (`GET https://<HA-host>/?_rsc=<token>` → 200 dashboard HTML → Next.js router did a hard `location.href` fallback into HA's `/dashboard-home/overview`, blanking the iframe). Root cause: Next.js's `fetchServerResponse()` constructs the RSC URL via `new URL(pathname, location.origin)` and calls `fetch(urlObject, ...)` — passing a **URL object**, not a string and not a `Request`. The shim's fetch wrapper only had branches for `typeof i === "string"` and `i.url` (Request), so URL objects fell through untouched.
- Fix adds an explicit `i instanceof URL` branch that reads `.href` through `S()` (same normalizer as before) and rewrites to the ingress-prefixed string form (`fetch` accepts either string or URL as its first arg, so a string here is fine). All three input shapes — string / URL / Request — are now normalized through the same `S() → T()` pipeline.

## 0.7.2

- Fix the follow-on regression uncovered while validating v0.7.1 in the browser: Next.js's App Router prefetch was still landing on HA Core (`GET https://<HA-host>/?_rsc=<token>` → 200 dashboard HTML) even though the shim's `T()` predicate contained an `_rsc=` branch. Root cause: Next.js constructs the RSC probe URL with `new URL(href, location.href)` and passes the resulting **absolute-URL string** to `fetch(...)`. The shim's guard was `u.charAt(0) === "/"` — an absolute URL starts with `h` (as in `https://...`), so `T()` returned `false` and the fetch skipped the prefix.
- Fix wraps every URL input (fetch string arg, `Request.url`, `EventSource` URL, `XMLHttpRequest.open` URL, `history.pushState/replaceState` URL) through a new `S(u)` helper that strips a leading `location.origin` before `T()` inspects it. Same-origin absolute URLs are now normalized to their path form and routed through the prefix; cross-origin absolute URLs (analytics, CDNs, external APIs — none of which pi-web actually calls today, but keeping this clean matters if upstream adds any) pass through untouched because after strip they still fail the `charAt(0) === "/"` check.
- Also tightens the `history.pushState/replaceState` wrapper to run the same normalization so `router.push('https://<HA-host>/foo')` (unlikely from upstream, but not impossible) still lands inside the ingress prefix.

## 0.7.1

- Emergency hotfix for v0.7.0's regression: every `/_next/static/**` asset returned `404` with `text/plain` MIME (browser then refuses to execute the JS chunks, the whole Pi Agent UI shows a blank iframe). Root cause was a typo in the `map` block that was supposed to whitelist-validate `X-Ingress-Path` — the source variable had been rewritten from `$http_x_ingress_path` to `$safe_ingress_path` by a stray `replace_all`, so the map became `map $safe_ingress_path $safe_ingress_path { ... }` (self-referential, never defined, always coerced to `""`). Every `sub_filter '…$safe_ingress_path/_next/…'` template then substituted with an empty prefix, leaving `href="/_next/…"` in the HTML — the browser resolved that against HA Core, got 404, and everything downstream cascaded. The XSS-hardening intent of v0.7.0 is preserved; the fix is just restoring `$http_x_ingress_path` as the map's source variable.

## 0.7.0

- Fix the follow-on "iframe goes blank after picking a project" bug uncovered by Playwright browser QA. Root cause: pi-web's Next.js Router calls `router.push('/')` after the project picker resolves, which under the hood does two things v0.6.0's shim did not handle — (1) fetches an RSC payload on the current pathname with `?_rsc=<token>` appended (for the root that's `/?_rsc=…`, which starts with `/?` not `/api/`, so the shim's `isTargetPath()` filter passed it through unchanged and the browser resolved it against HA Core at `https://<HA-host>/?_rsc=…`, getting the HA dashboard HTML back and crashing the Next.js client with `TypeError: Failed to fetch`), and (2) updates the URL bar via `history.pushState('/')` which then makes every subsequent `location.pathname`-relative fetch escape the ingress prefix.
- Fix extends the shim in two places: `isTargetPath()` now also matches any path containing `_rsc=` (Next.js RSC probe), and `history.pushState` / `history.replaceState` are wrapped so any push to a path not already under the ingress prefix gets the prefix prepended. Net effect: the iframe stays inside `/api/hassio_ingress/<token>/…` for the entire life of the session — project picker → chat → skills → plugins → models all just work.
- Harden the sub_filter injection against the `X-Ingress-Path` XSS vector flagged by the security audit (F-01). Introduce an nginx `map $http_x_ingress_path $safe_ingress_path` guard that only accepts values matching `^/api/hassio_ingress/[A-Za-z0-9_-]{16,128}$` — anything else is coerced to `""` before it can reach any `sub_filter` template or the shim's `window.__INGRESS_PATH__` literal. HA Supervisor's Ingress layer already emits well-formed tokens, so this is defense-in-depth against a hypothetical misconfigured upstream proxy letting the client shape the header (`X-Ingress-Path: "; alert(1); //`).

## 0.6.0

- Fix the follow-on `403 "Untrusted API request"` bug where the project picker, Skills, Plugins, Models, and File-index panels all failed to load even though `/api/models-config` + `/api/sessions` returned 200. Root cause: pi-web's `isApiRequestAllowed()` (upstream `lib/request-security.ts`) checks two things on **every** `/api/*` request — (1) the `Host` header must be a loopback name / IP literal / entry in `PI_WEB_ALLOWED_HOSTS`, and (2) if an `Origin` header is present it must exactly equal `${protocol}://${host}` of the request. Under HA Ingress the browser hits `https://<HA-host>:8123/api/hassio_ingress/<token>/...`, so the forwarded `Host` was `homeassistant.local` (or the user's LAN IP / duckdns hostname) and forwarded `Origin` was `https://homeassistant.local` — neither matched pi-web's rules, so every auth-gated route returned 403.
- Fix is **two `proxy_set_header` lines in nginx**: rewrite `Host` to `localhost` (which pi-web treats as trusted unconditionally via `isLoopbackHostname`) and set `Origin` to `""` (which nginx interprets as "drop the header", satisfying the "no Origin = pass" branch of the check). No user configuration required — `extra_allowed_hosts` remains available but is no longer needed for the common case.
- Why not just document `extra_allowed_hosts` instead? Users don't always know their HA hostname (`homeassistant.local`, LAN IP, `<duckdns>.duckdns.org`, Nabu Casa remote URL — all different) and would have to add each one. Host rewriting works transparently regardless of how the user reaches HA.

## 0.5.0

- Fix the "everything 404" bug users hit as soon as they tried to chat or open the Skills panel. pi-web's client-side JS calls **over 40 distinct `/api/*` routes** on absolute paths (`/api/sessions`, `/api/skills`, `/api/agent/*`, `/api/auth/*`, `/api/files/*`, `/api/git/*`, `/api/plugins`, `/api/models*`, `/api/worktrees`, `/api/cwd/*`, `/api/file-index`, `/api/project-trust`, ...) plus 9 `EventSource` streams for chat/agent-events. Under HA Ingress the browser resolved those against `<HA-host>/api/...` — hit HA Core — 404. v0.3.0's sub_filter only handled `/_next/*` and `/favicon*`, not `/api/*`.
- Fix is a **fetch / EventSource / XMLHttpRequest shim injected at `</head>`** by nginx sub_filter. Shim reads the ingress prefix from `window.__INGRESS_PATH__` (nginx substitutes `$http_x_ingress_path` at request time) and prepends it to any absolute path starting with `/api/`, `/_next/`, or `/favicon` — but explicitly skips paths already under `/api/hassio_ingress/` so we don't double-prefix the one existing ingress URL that leaks into the JS bundle.
- Chose the shim over rewriting the bundle because a naive `"/api/` → `"$prefix/api/` sub_filter would clobber that embedded `/api/hassio_ingress/AeZVR…/_next/…` string. Shim is future-proof: any new pi-web `/api/*` route added upstream Just Works, no nginx changes needed.

## 0.4.0

- Add **MiniMax M3** as a second built-in provider alongside GLM-4.6 — team members can pick either model from pi-web's Models dropdown. Uses `openai-completions` at `https://api.minimax.io/v1` with `thinkingFormat: "deepseek"` so the `<think>...</think>` inline reasoning blocks surface as pi thinking tokens.
- New add-on option `minimax_api_key` (`password?`, optional). When set, the bootstrap adds a `minimax` provider entry to `models.json` on next start. Absent key means the addon behaves identically to v0.3.0 (GLM only).
- Bootstrap is now **idempotent + additive**: existing `models.json` from v0.3.0 keeps user edits; the MiniMax provider is merged in via `jq` only if the `minimax` key is missing. User can delete it and it will not be re-added unless they clear the whole file.
- The MiniMax API key is resolved from `$MINIMAX_API_KEY` at request time, mirroring the GLM key handling — rotating the key via the Configuration tab takes effect on restart.

## 0.3.0

- Fix the v0.2.0 caveat: pi-web's pre-built Next.js bundle emits absolute paths (`/_next/…`, `/favicon.ico`) that a browser resolves against the HA Core origin rather than the dynamic Ingress prefix. Add an **nginx sub_filter wrapper** as a second s6-overlay longrun service that reads the per-request `X-Ingress-Path` header from Supervisor and rewrites HTML / CSS / JS / RSC-flight bodies so lazy-loaded chunks, fonts, and favicon all round-trip through Ingress.
- nginx listens on `:30142` and is the new `ingress_port`; pi-web keeps `:30141` internally as the sub_filter upstream (no external binding).
- Upstream `Accept-Encoding` is stripped so sub_filter can inspect uncompressed bodies; HA Supervisor's ingress layer re-compresses for the browser.

## 0.2.0

- Switch UI exposure from published TCP port to **HA Supervisor Ingress** so the add-on works on standard HAOS without any firewall carve-out — LAN reachable via the Home Assistant UI at `/hassio/ingress/woow_ha_pi_agent`
- Add sidebar panel (`panel_title: Pi Agent`, `panel_icon: mdi:robot`, `panel_admin: true`) — admins see it directly in the HA sidebar
- Remove `ports:` / `webui:` — pi-web now only binds inside the container; Ingress proxies to `:30141`
- Known caveat: pi-web's pre-built Next.js assets are served from absolute `/_next/...` paths. If assets 404 under the Ingress prefix a future patch will add a rewriting reverse proxy in front of pi-web.

## 0.1.0

Initial release.

- Single `pi-web` s6-overlay longrun service on port 30141
- Pre-wired GLM (`glm-4.6`) via `openai-completions` at `https://open.bigmodel.cn/api/paas/v4` with `thinkingFormat: "zai"`
- API key injected via `$GLM_API_KEY` env-interp in `models.json` — rotate without file edits
- `models.json` seeded once on first start; UI edits are preserved across restarts
- amd64 + aarch64 build from `ghcr.io/hassio-addons/debian-base:9.1.0`, published to GHCR by GitHub Actions
