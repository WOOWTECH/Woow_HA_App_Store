# Changelog

## 0.1.28

- **code-server 4.139.1 → 4.151.0 (Code 1.151.0), for two security fixes.** The base moves from `hassio-addons/vscode` 7.2.0 to 8.0.0 (debian-base 9.6.0, bashio 0.20.0), which ships 4.151.0.
- **GHSA-gcvg-jpfh-4xm8 (high):** a crafted compressed request could run code through the Brotli decoder of code-server's bundled Node.js, before any login. code-server now bundles a fixed Node.js and refuses compressed request bodies. Here code-server is reached through Home Assistant, but it listens on port 1337 inside the add-on, where other add-ons can reach it without a login, so update.
- **GHSA-rxmr-m2mw-855x (high):** a crafted session cookie could make code-server use gigabytes of memory. This affects code-server's own password login only, which this add-on does not use (`--auth none`; the optional direct port uses its own password). It is fixed in the same version.
- argon2 moves from 0.44 to 0.45, and code-server sets the `Secure` flag of its session cookie from `X-Forwarded-Proto` or `Forwarded`. Both belong to code-server's password login, so nothing changes here.
- The masking of secrets in code-server's `debug` and `trace` log (0.1.26, 0.1.27) was checked again on 4.151.0 and still applies. New in 4.151.0: at `trace` with `VSCODE_TRACE_STORAGE` set (for example in `env_vars`), the IDE's settings database logs its statements and the items it writes; the add-on keeps the statements and item names and drops the values.
- **Action needed if `env_vars` had a `GITHUB_TOKEN`, `PASSWORD` or `HASHED_PASSWORD` while `log_level` was `trace` (0.1.21 to 0.1.27):** the IDE wrote these values to its log with its start arguments, and that line also went to the add-on log and the Home Assistant host's log. Revoke the token on GitHub and make a new one, change that password wherever else you use it (it does not log in to this add-on), and delete the older folders in `/data/vscode/logs`; for the host's log see step 4 under "Log level and secrets" in the Documentation. The start arguments now show `github-auth`, `password` and `hashed-password` as `<redacted>`.
- **From the new base:** Spook replaces the Home Assistant Config Helper. Config Helper, Material Design Icons Intellisense, Error Lens and Log File Highlighter are no longer included; install one yourself to keep it. For the Home Assistant suggestions, install Spook 6.2.1 or later in Home Assistant.
- The new base frees the IDE session of a browser that has been disconnected for 10 minutes. The add-on keeps the 3 hours of 0.1.27, because the chat sidebar runs in that session and often runs long tasks.
- From the new base: VS Code webviews also open on plain HTTP pages. The chat sidebar has not been tested that way yet; keep opening Home Assistant over HTTPS, as the Documentation says. Workspace Trust was already off in this add-on.
- Pi, Claude Code, Codex, the connectors, the options and the data layout are unchanged.

### 繁體中文

- **code-server 4.139.1 → 4.151.0（Code 1.151.0），修兩個安全問題。** 底層從 `hassio-addons/vscode` 7.2.0 換到 8.0.0（debian-base 9.6.0、bashio 0.20.0），它內含 4.151.0。
- **GHSA-gcvg-jpfh-4xm8（高）：** 特製的壓縮請求可以在登入前，經由 code-server 內附 Node.js 的 Brotli 解碼器執行程式。code-server 現在內附已修正的 Node.js，並拒收壓縮過的請求內容。這裡的 code-server 是經 Home Assistant 開啟，但它在外掛裡聽 1337 埠，其他外掛不用登入就連得到，所以請更新。
- **GHSA-rxmr-m2mw-855x（高）：** 特製的 session cookie 可以讓 code-server 吃掉好幾 GB 記憶體。這只影響 code-server 自己的密碼登入，本外掛沒有用（`--auth none`；選用的直連埠用自己的密碼）。同一版一起修好。
- argon2 從 0.44 升到 0.45，code-server 也改依 `X-Forwarded-Proto` 或 `Forwarded` 決定 session cookie 的 `Secure` 旗標。兩者都屬於 code-server 的密碼登入，這裡沒有變化。
- code-server 在 `debug`、`trace` 日誌裡遮掉機密的做法（0.1.26、0.1.27）已在 4.151.0 重新核對，照樣有效。4.151.0 新增：「日誌等級」是 `trace` 而且設了 `VSCODE_TRACE_STORAGE`（例如在 `env_vars`）時，IDE 的設定資料庫會記下指令和寫入的項目；本外掛只留指令和項目名稱，不留內容值。
- **`env_vars` 裡有 `GITHUB_TOKEN`、`PASSWORD` 或 `HASHED_PASSWORD`，又把「日誌等級」設成 `trace` 過（0.1.21 到 0.1.27）的人請處理：** IDE 會把這些值跟啟動參數一起寫進日誌，這行也會進外掛日誌和 Home Assistant 主機的日誌。請到 GitHub 撤銷 token、重新產生一個；在別處也用同一組密碼的話請改掉（這組密碼不是本外掛的登入密碼）；並刪除 `/data/vscode/logs` 裡較舊的資料夾。主機日誌請看說明文件「Log level and secrets」的第 4 步。現在啟動參數裡的 `github-auth`、`password`、`hashed-password` 都顯示成 `<redacted>`。
- **新底層帶來的變化：** Spook 取代 Home Assistant Config Helper。Config Helper、Material Design Icons Intellisense、Error Lens、Log File Highlighter 不再內附，要用請自己安裝，裝了會保留。要有 Home Assistant 的自動完成，請在 Home Assistant 安裝 Spook 6.2.1 以上。
- 新底層會在瀏覽器斷線 10 分鐘後釋放 IDE 的工作階段；本外掛維持 0.1.27 的 3 小時，因為聊天側欄在那個工作階段裡執行，常跑長任務。
- 新底層：VS Code 的 webview 在一般 HTTP 頁面也能打開。聊天側欄還沒用這種方式測過，請照說明文件繼續用 HTTPS 開 Home Assistant。本外掛原本就關閉了 Workspace Trust。
- Pi、Claude Code、Codex、連接器、選項與資料位置都沒有變。

## 0.1.27

- **New option: Reset confirmation code (`reset_code`).** The agent state can be reset again: the logins, sessions, skills and MCP settings of Pi, Claude Code and Codex, and the sign-ins of the built-in connectors. (1) Enter `NEW`, save and restart; nothing is deleted. (2) Copy the code from the lines starting with `reset_code:` in the Log tab. (3) Enter it in place of `NEW` and save. (4) Restart. (5) Clear the field and sign in again.
- **Once the code is saved, any restart runs the reset**, also one after a backup or an update. Save it only when you are ready.
- A code works once and for 24 hours. A used, expired or wrong code left in the option deletes nothing and does not stop the add-on.
- The workspace, IDE settings, extensions, SSH keys and Git settings stay. **Git worktrees that Agent Connect made are deleted, with any uncommitted work in them.** The log warns you before the reset when there are any. The Documentation, section "Resetting the agent state", lists what is deleted and kept.
- A reset that is cut off, for example by a power failure, is not repeated, so newer data is safe. The log and `/data/.woow-maintenance/last-reset` say what was removed and what was not.
- The old switch `reset_pi_state` stays disabled, and `acknowledge_reset_receipt` works as before. Nothing changes until you use the new option.
- A `LOG_LEVEL` entry with a text such as `trace` in `env_vars` no longer keeps the add-on from starting. It is skipped with a warning; numbers still work. Use the `log_level` option instead.
- At `log_level` `trace` the IDE no longer writes the client secret and code of an OAuth sign-in, for example to an MCP server, to its log. If you signed in that way at `trace` before, renew that sign-in and its client secret, and delete the old folders in `/data/vscode/logs`.

### 繁體中文

- **新選項「重置確認碼」（`reset_code`）。** 可以再次重置代理程式的狀態：Pi、Claude Code、Codex 的登入、對話、技能與 MCP 設定，以及內建連接器的登入。（1）填 `NEW`，儲存後重新啟動，這一步不會刪除任何資料。（2）到「日誌」分頁，從 `reset_code:` 開頭的訊息複製確認碼。（3）用確認碼取代 `NEW` 並儲存。（4）重新啟動。（5）清空欄位，重新登入。
- **確認碼一儲存，任何一次重新啟動都會執行重置**，包括備份或更新造成的重新啟動。準備好了再儲存。
- 每個碼只能用一次，24 小時內有效。用過、過期或填錯的碼留在選項裡，不會刪除資料，也不會讓外掛停下。
- 工作區、IDE 設定、擴充套件、SSH 金鑰與 Git 設定都會保留。**Agent Connect 自己建立的 Git worktree 會刪除，連同裡面還沒提交的內容。** 如果有這種 worktree，日誌會在重置前提醒。刪除與保留的完整清單在說明文件的「Resetting the agent state」。
- 重置中途被打斷（例如停電）不會自動重做，之後產生的新資料不會被刪。日誌與 `/data/.woow-maintenance/last-reset` 會寫明哪些已移除、哪些沒有。
- 舊開關 `reset_pi_state` 仍然停用，`acknowledge_reset_receipt` 的用法不變。沒有使用新選項時，一切照舊。
- 在 `env_vars` 填文字的 `LOG_LEVEL`（例如 `trace`）不再讓外掛無法啟動：會略過並留下警告，填數字仍然有效。請改用「日誌等級」選項。
- 「日誌等級」設成 `trace` 時，IDE 不再把 OAuth 登入（例如登入 MCP 伺服器）的 client secret 與授權碼寫進日誌。以前在 `trace` 下這樣登入過的人，請更新該登入與 client secret，並刪除 `/data/vscode/logs` 裡的舊資料夾。

## 0.1.26

- **Action needed if you have ever set `log_level` to `trace` or `debug`:** change the passwords and keys that were set at the time. These are the direct access password, the Anthropic API key, any secret in `env_vars`, and the passwords of the MySQL (MariaDB) and MQTT (Mosquitto) services if you use them. Also change any secret you typed or displayed in the add-on's terminal while `trace` was set (0.1.21 to 0.1.25), or typed in a command while `debug` was set. Up to 0.1.25 these were written to the add-on log, to `/data/vscode/logs`, or to both.
- **Updating does not remove the old lines.** Set `log_level` back to `info`, restart the add-on, open the IDE once, and delete the older folders in `/data/vscode/logs`. Old add-on log lines can also remain in the Home Assistant host's log. See "Log level and secrets" in the Documentation.
- The add-on's startup scripts no longer write options or Supervisor responses to the log at any `log_level`. They now log `info` at most.
- code-server no longer writes the values of environment variables to the log at `debug` and `trace`, only their names. Before, each new terminal logged the Anthropic API key, the `env_vars` values and the add-on's Supervisor token. Its terminal process now logs `info` at most, so what you type and see in a terminal stays out of the logs.
- All `log_level` values stay available, and code-server still gets the level you choose. `debug` and `trace` remain detailed, and at `trace` the IDE still logs its OAuth sign-in requests, for example to an MCP server. Read such a log before you share it.
- The `timezone` option now works: code-server, its terminals, Pi, Claude Code, Codex and the connectors use the time zone you set. Before, they always used the Home Assistant system time zone. If you filled in this option earlier, times in the IDE change to that zone after the update.
- An empty `timezone` still follows the Home Assistant system time zone. An invalid name only logs a warning. A `TZ` entry in `env_vars` takes priority.

### 繁體中文

- **曾把「日誌等級」設成 `trace` 或 `debug` 的人請處理：** 更換當時填過的密碼和金鑰，包括直連密碼、Anthropic API key、`env_vars` 裡的機密值；有使用 MySQL（MariaDB）或 MQTT（Mosquitto）服務的，也請更換它們的密碼。如果設成 `trace` 時（0.1.21 到 0.1.25）曾在外掛的終端機輸入或顯示過機密，或設成 `debug` 時在指令裡打過機密，也請一併更換。0.1.25 以前，這些內容會寫進外掛日誌、`/data/vscode/logs`，或兩邊都有。
- **更新不會清掉舊內容。** 請把「日誌等級」改回 `info`、重新啟動外掛、打開一次 IDE，再刪除 `/data/vscode/logs` 裡較舊的資料夾。外掛日誌的舊內容也可能還留在 Home Assistant 主機的日誌裡。詳見說明文件的「Log level and secrets」。
- 不論「日誌等級」設成什麼，外掛的開機腳本都不再把選項或 Supervisor 的回應寫進日誌，最多只記到 `info`。
- code-server 在 `debug` 和 `trace` 不再把環境變數的值寫進日誌，只記名稱。以前每次開終端機，都會記下 Anthropic API key、`env_vars` 的值和外掛的 Supervisor token。負責終端機的程序現在最多只記到 `info`，你在終端機輸入和看到的內容不會進日誌。
- 所有等級選項都保留，code-server 仍會套用你選的等級。`debug` 和 `trace` 的內容仍然很詳細；設成 `trace` 時，IDE 仍會記下 OAuth 登入的請求內容，例如登入 MCP 伺服器時。這種日誌外傳前請先看過。
- 「時區」選項現在有效：code-server、終端機、Pi、Claude Code、Codex 和連接器都會使用你設定的時區。以前一律使用 Home Assistant 的系統時區。如果你先前填過這個選項，更新後 IDE 裡的時間會變成該時區。
- 「時區」留空時，仍跟 Home Assistant 系統時區相同。名稱無效時只留下警告。`env_vars` 裡的 `TZ` 優先。

## 0.1.25

- Set an optional Git author name and email for the terminal and Pi in Configuration.
  Both default to empty. Clear either field and restart to return to the existing Git
  settings for that field. Personal and repository Git files stay unchanged.

## 0.1.24

- The Codex sandbox hint (since 0.1.20) no longer depends on bubblewrap's exact wording. The add-on runs a small bubblewrap test before each sandboxed Codex command; the hint now appears when that test fails with "Permission denied", whatever bubblewrap's message says around it. Before, a reworded bubblewrap message would have silently turned the hint off. The test reads the message in the C locale, so a translated system language does not hide it.
- `bwrap --help` and `bwrap --version`, which Codex runs to check bubblewrap's options, no longer run that test or print the hint.
- When the system language (`LC_ALL`) names a locale that is not installed, the test adds no warning line of its own to the command's error output.
- The Documentation, section "Codex sandbox", now states only what was verified: the Codex versions checked (0.167.0 and 0.172.0), and that Podman and Kubernetes have not been re-probed on them.
- The hint text, bubblewrap's own error, the command's output and exit code, Pi, Claude Code, Codex, your Codex sandbox and approval settings, extensions, options, the base image and the data layout are unchanged. The podman and PaaS code-server packages get the same change (PARITY_CONTRACT §2.4 shared file).

### 繁體中文

- Codex 沙箱提示（0.1.20 起）不再依賴 bubblewrap 錯誤訊息的確切文字。每次 Codex 要在沙箱裡執行指令前，外掛會先跑一個很小的 bubblewrap 測試；現在只要這個測試失敗、訊息裡有「Permission denied」，就會顯示提示，不管 bubblewrap 前後怎麼寫。以前 bubblewrap 一改字，提示就會悄悄失效。測試一律用 C locale 讀訊息，系統語言設成中文也不會讓提示消失。
- Codex 用來檢查 bubblewrap 選項的 `bwrap --help`、`bwrap --version` 不再跑這個測試，也不會印提示。
- 系統語言（`LC_ALL`）指定的 locale 沒有安裝時，這個測試不會在指令的錯誤輸出多加自己的警告行。
- 文件「Codex sandbox」一節改成只寫實際驗證過的內容：驗證過的 Codex 版本（0.167.0、0.172.0），以及 Podman、Kubernetes 在這兩個版本上還沒重新實測。
- 提示文字、bubblewrap 自己的錯誤、指令輸出與結束碼、Pi、Claude Code、Codex、你的 Codex 沙箱與核准設定、擴充套件、選項、base image 與資料目錄結構都不變。podman 與 PaaS 的 code-server 套件做同樣的修改（PARITY_CONTRACT §2.4 共用檔）。

## 0.1.23

- **New option: Acknowledge reset receipt (`acknowledge_reset_receipt`).** It lets an install where every start stops on a reset receipt left by 0.1.21 (`/data/.woow-reset-pi-state`) start again, without uninstalling. (1) In the add-on log, copy the receipt id from the stop line, for example `2026-12-12T01:02:03Z` in `reset_pi_state: receipt /data/.woow-reset-pi-state is present (receipt id 2026-12-12T01:02:03Z); …`. (2) In the Configuration tab, make sure **Reset pi state (unavailable)** is off. (3) Paste the id into **Acknowledge reset receipt**, exactly as shown. (4) Save. (5) Start the add-on. (6) After it has started, clear the option and save. The Documentation has the same steps under "Recovering from a stopped start".
- **What acknowledging does.** One thing only: the receipt keeps its content and gets a new name in the same folder, `/data/.woow-reset-pi-state.acknowledged-<id>` (the same file, renamed; never copied or deleted), and the start goes on. This happens only when `reset_pi_state` is off, the receipt is a regular file of at most 64 bytes that holds an id in the format 0.1.21 writes (with or without one newline at the end), and the option is exactly that id. Nothing is deleted, no option is changed, and the Supervisor is not contacted. It does not bring back what the 0.1.21 reset removed. Only the first reset check of a start uses the option; the two later checks still only look for a receipt.
- **Everything else still stops the start, as in 0.1.22, and the option cannot release it:** a receipt whose content is not a receipt id (an empty or larger file, other text, control characters), a receipt that is a symbolic link, a folder or another kind of file, a failed lookup, and a file that already has the new name. The receipt is left as it is. An error while renaming (for example an I/O error) stops the start too; nothing is deleted, and the receipt is then under its old name, its new name, or both, as the stop line says.
- **The stop line now says what it found.** For a receipt in 0.1.21's format it shows the receipt id; when the option does not match, it shows the correct id. An id is shown only after that format check, never the receipt's raw content. Every stop line still points to the Documentation section "Recovering from a stopped start".
- **A leftover option is reported.** When the option is set and there is no receipt, the add-on starts normally and logs one warning asking you to clear it.
- Covered by synthetic tests (including I/O errors injected while renaming) and by this add-on's CI on the built amd64 image under the WOOW App Store upgrade test's mock Supervisor: an acknowledged receipt on pre-seeded data (the receipt kept under its new name, the other files in `/data/pi-agent` and `/data/claude` unchanged, the add-on healthy), a wrong id and a receipt that is a symbolic link (both still stop), and an install stuck on the receipt the released 0.1.21 left, acknowledged with its id. Not verified on a real Home Assistant or Supervisor, or on the aarch64 image at runtime.
- Pi, Claude Code, Codex, extensions, the base image and the data layout are unchanged. The option list gains `acknowledge_reset_receipt`.

### 繁體中文

- **新選項「確認重置收據」（`acknowledge_reset_receipt`）。**如果每次啟動都因為 0.1.21 留下的重置收據（`/data/.woow-reset-pi-state`）而停下，可以用這個選項讓外掛重新啟動，不必解除安裝。（1）在外掛日誌的停止訊息裡複製收據編號，例如 `reset_pi_state: receipt /data/.woow-reset-pi-state is present (receipt id 2026-12-12T01:02:03Z); …` 裡的 `2026-12-12T01:02:03Z`。（2）到「設定」確認「重置 pi 狀態（停用）」是關的。（3）把編號照原樣貼到「確認重置收據」。（4）儲存。（5）啟動外掛。（6）外掛順利啟動後，清空這個選項並儲存。說明文件的「Recovering from a stopped start」有同樣的步驟。
- **確認收據會做什麼。**只做一件事：收據內容不變，在同一個資料夾改名為 `/data/.woow-reset-pi-state.acknowledged-<編號>`（同一個檔案改名，不複製也不刪除），然後繼續啟動。只有在「重置 pi 狀態」關著、收據是不超過 64 位元組的一般檔案、內容是 0.1.21 寫入格式的編號（結尾可以有一個換行），而且選項值和這個編號完全相同時才會進行。不刪除任何資料、不修改任何選項、不連絡 Supervisor，也不會找回 0.1.21 重置刪掉的東西。只有每次啟動的第一次重置檢查會使用這個選項；之後的兩次檢查仍然只找收據。
- **其他情況一律照 0.1.22 停下，這個選項也無法放行：**收據內容不是收據編號（空檔、較大的檔案、其他文字、控制字元）、收據是符號連結、資料夾或其他類型的檔案、查詢失敗，以及新檔名已經有檔案。收據都原樣保留。改名時發生錯誤（例如 I/O 錯誤）也會停下；不會刪除任何資料，收據這時可能在原檔名、新檔名或兩者之下，停止訊息會說明。
- **停止訊息會說明找到什麼。**收據是 0.1.21 格式時，會顯示收據編號；選項值不符時，會顯示正確的編號。只有通過格式檢查才會顯示編號，絕不顯示收據的原始內容。每則停止訊息仍會指向說明文件的「Recovering from a stopped start」。
- **會提醒清空殘留的選項。**選項有值但沒有收據時，外掛照常啟動，並記錄一則警告，請你清空它。
- 以合成測試（包括在改名時注入 I/O 錯誤）以及本外掛 CI 在建好的 amd64 映像、WOOW App Store 升級測試的模擬 Supervisor 下檢查：在預先放好資料的環境確認收據（收據改名保留、`/data/pi-agent` 與 `/data/claude` 的其他檔案不變、外掛正常運作）、編號不符與收據是符號連結（兩者都仍停下），以及卡在已發布 0.1.21 所留收據的安裝，用該收據的編號確認。沒有在真的 Home Assistant 或 Supervisor 上驗證，也沒有實際執行 aarch64 映像。
- Pi、Claude Code、Codex、擴充套件、base image 與資料目錄結構都不變。選項清單新增 `acknowledge_reset_receipt`。

## 0.1.22

- **Updating from 0.1.21: check for a reset receipt first.** 0.1.21 leaves a receipt (`/data/.woow-reset-pi-state`) when a reset ran but it could not turn **Reset pi state (one-shot)** (`reset_pi_state`) off. This version stops every start while a receipt exists, also with the option off, and cannot clear it. So, while still on 0.1.21: (1) In the Configuration tab, make sure **Reset pi state (one-shot)** is off; if it is on, turn it off and save. Do this first: anything that restarts the add-on, a backup included, runs 0.1.21's reset if the option is on and there is no receipt. (2) Open the add-on, open a terminal and run `ls -ld /data/.woow-reset-pi-state`. `No such file or directory` means there is no receipt, and you can update. (3) If it lists a file (a line that starts with `-`), restart the add-on once (still 0.1.21): with the option off, 0.1.21 removes only the receipt and no other data. Run the command again, and update only once it says `No such file or directory`. If the file is still listed, do not update and do not delete it; open an issue on this add-on's GitHub repository. (4) If it prints anything else, for example `Permission denied` or `Input/output error`, or lists a link or a directory (a line that starts with `l` or `d`), do not update yet; open an issue there as well. This check works at every `log_level`. The log alone is not enough: at `notice` and above 0.1.21 hides its "removed the receipt" line, it prints nothing when there is no receipt, and it prints that line even if removing the file failed. These steps follow 0.1.21's code and were checked on synthetic files only, not on a real Home Assistant or in a built 0.1.21 image. The Documentation has the same steps under "Before updating from 0.1.21".
- **Already updated, and every start stops with `reset_pi_state: receipt /data/.woow-reset-pi-state is present`?** Do not uninstall to get past it: uninstalling deletes all of `/data`. A stopped start leaves the files in `/data/pi-agent` and `/data/claude` as they are and keeps the receipt (seen on a built image with a few known files, see below; not on a real install). `init_commands` cannot help, because they do not run when the start stops. This version cannot clear the receipt. A later version is planned that lets you confirm the receipt in the add-on's options; please wait for it. Per the Supervisor's source, a stopped add-on can be updated without uninstalling it (not tried on a real Home Assistant). If the Supervisor's watchdog restarts the add-on after such a stop, each restart is expected to stop at the first check again (not verified). The stop message now points to the Documentation section "Recovering from a stopped start", which also describes uninstalling and installing again as the last resort.
- **`reset_pi_state` no longer resets anything.** A yes/no option cannot tell one reset request from the next, or show that an earlier reset was interrupted, so this version turns the automatic reset off. When the option is on, or a receipt from an earlier reset (`/data/.woow-reset-pi-state`) exists, startup stops for review. The reset deletes nothing, keeps the receipt as it is and no longer saves the add-on's options.
- **What a stopped start does, as seen on a built image.** On the amd64 image CI built in a stacked test pull request (#42) from the add-on files of this pull request (#41) at an earlier commit (the later commits change only documentation, option descriptions, comments, one of them in the startup script, and the wording of two of the reset helper's stop messages, which now end with a pointer to the Documentation; `docs/ARCHITECTURE.md` names the commits and the test runs), run on fresh data under the WOOW App Store upgrade test's mock Supervisor, a receipt present, the option on, and a failed receipt lookup (ENOTDIR, induced through the helper's `WOOW_RESET_RECEIPT` path override, set to a path whose parent is a regular file) each stopped the start at the first check: the startup script exited 1 and s6 reported that it could not start it; code-server, `init-user` (which runs `packages` and `init_commands`) and `woow-connectors` did not start; `nginx-direct`, `init-mysql` and `init-mosquitto` started and were then stopped; and the add-on's container stopped (exit 1, about 3 s after it started). Nothing that startup writes after the first check was written, and the receipt was left unchanged. A repeat run on the same image content (nothing the image is built from had changed, and every layer of the image came from the first run's build cache, so it is not an independent rebuild) started with `/data/pi-agent` and `/data/claude` pre-seeded with known files (12 entries, files and directories): a start stopped at the first check by a receipt, or by the option on, left every seeded entry unchanged (file contents by sha256, and size, mode, owner, inode and mtime, listed before the start and after the container stopped). Not verified: the real Supervisor (whether its watchdog restarts a stopped add-on, and what the Home Assistant UI shows), a real Home Assistant, the aarch64 image at runtime, a receipt that first appears at the last check (tested only on synthetic files), other failed lookups and receipt forms (EIO, EACCES, a symlink or a directory as the receipt; tested only on synthetic files), bashio's real options cache during a start, other data of a real install (the pre-seeded run used a few known files, not what a real install holds), a seeded entry deleted and re-created with identical metadata during the start (the listings before and after would not show it), an upgrade on 0.1.21 data with a receipt in place (the stop check is the same, but this was not run), and the image the release builds after the merge (built from the merged tree, which may also contain other pull requests merged before this one, such as #40; #37, already merged into this branch, renames only a translation file, which is not part of the image).
- **Startup looks for a receipt once more, as the last step of its own startup script.** A receipt that appears before that last check, or a failed lookup, makes the script exit with an error, and code-server then does not start (seen on a built image for the first check, above). This detects, it does not lock: files seeded before the last check stay, and a receipt created after it is found only by the next start. The `reset_pi_state` option comes from bashio's cache, filled by the first option read of the start (per bashio v0.19.0's source; not inspected in a built image), so turning it on while the add-on starts is not noticed by that start.
- **`packages` and `init_commands` now run after the add-on's own startup steps** (reset checks, pi-state seeding), and do not run at all when a reset check stops the start (above). They now also see the environment those steps publish, including `PI_*`, `CLAUDE_CONFIG_DIR`, `CODEX_HOME`, `DISABLE_AUTOUPDATER`, your `env_vars`, and `ANTHROPIC_API_KEY` when `anthropic_api_key` is set (the same values code-server's terminals already get). A command that used to prepare something before the add-on's startup steps now runs after them.
- **The Configuration tab now shows the option names and descriptions in Traditional Chinese.** The Traditional Chinese translation file is now named `translations/zh-Hant.yaml` (it was `zh-tw.yaml`). Home Assistant looks up an add-on's translations by its own language codes, and its code for Traditional Chinese is `zh-Hant`, so with the old name Traditional Chinese users saw the English text. The content is the same, plus this version's `reset_pi_state` text. Not checked on a real Home Assistant.
- Pi, Claude Code, Codex, extensions, the option list, the base image and the data layout are unchanged.

### 繁體中文

- **從 0.1.21 更新前，先檢查有沒有重置收據。**0.1.21 在重置已執行、但關不掉「Reset pi state (one-shot)」／「重置 pi 狀態（一次性）」（`reset_pi_state`）時，會留下收據（`/data/.woow-reset-pi-state`）。這個版本只要收據還在，每次啟動都會停下，選項關掉也一樣，而且沒辦法清掉它。所以請在還是 0.1.21 的時候：（1）到「設定」確認這個選項是關的；開著就關掉並儲存。這一步要先做：任何會重啟外掛的動作（包括做備份），在選項開著、又沒有收據時，都會執行 0.1.21 的重置。（2）打開外掛，開終端機，執行 `ls -ld /data/.woow-reset-pi-state`。看到 `No such file or directory` 就是沒有收據，可以更新。（3）如果列出一個檔案（以 `-` 開頭的一行），重啟外掛一次（還是 0.1.21）：選項關著時，0.1.21 只刪收據，不刪其他資料。再跑一次同一行，看到 `No such file or directory` 才更新。如果還是列出那個檔案，不要更新，也不要刪它，請到這個外掛的 GitHub repo 開 issue。（4）如果出現其他結果，例如 `Permission denied`、`Input/output error`，或列出的是連結或目錄（以 `l` 或 `d` 開頭），先不要更新，同樣請開 issue。這個檢查不受「日誌等級」影響。只看日誌不夠：等級設在 `notice` 以上時，0.1.21 不會顯示「removed the receipt」那行；沒有收據時它什麼都不印；刪除失敗時它也照印那行。這些步驟依 0.1.21 的程式寫成，只在合成檔案上確認過，沒有在真的 Home Assistant 或建好的 0.1.21 映像裡試過。說明文件的「Before updating from 0.1.21」有同樣的步驟。
- **已經更新，而且每次啟動都停在 `reset_pi_state: receipt /data/.woow-reset-pi-state is present`？**不要為了這個解除安裝：解除安裝會刪掉整個 `/data`。停下的啟動不會改 `/data/pi-agent` 與 `/data/claude` 裡的檔案，收據也原樣保留（在建好的映像上用幾個已知檔案看到的，見下；不是在真實安裝上）。`init_commands` 也幫不上忙，因為停下時它們不會執行。這個版本沒辦法清掉收據。之後的版本預計讓你在外掛選項裡確認收據，請先等那一版。依 Supervisor 的原始碼，外掛停著也能更新，不必解除安裝（沒有在真的 Home Assistant 上試過）。如果 Supervisor 的 watchdog 在這種停止後重新啟動外掛，預期每次都會在第一次檢查就停下（未驗證）。停止訊息現在會指向說明文件的「Recovering from a stopped start」，那一節也說明最後手段：解除安裝再重新安裝。
- **「重置 pi 狀態」不再重置任何東西。**是／否選項分不出這一次和下一次的重置要求，也看不出先前的重置有沒有中斷，所以這個版本關掉自動重置。選項開著，或存在先前重置留下的收據（`/data/.woow-reset-pi-state`）時，啟動會停下來等待檢查；重置不刪除任何資料、收據原樣保留，也不再儲存外掛的選項。
- **停止的啟動實際上會怎樣（在建好的映像上看到的）：**CI 在疊在這個 PR（#41）上的測試 PR（#42）裡，用這個 PR 較早一個提交的外掛檔案建好 amd64 映像（之後的提交只改文件、選項說明、註解（其中一段在啟動腳本裡），以及重置 helper 兩則停止訊息的文字（結尾多一句指向說明文件）；提交編號與測試執行列在 `docs/ARCHITECTURE.md`），以全新的資料在 WOOW App Store 升級測試的模擬 Supervisor 下執行：收據存在、選項開著、收據查詢失敗（ENOTDIR：透過 helper 的 `WOOW_RESET_RECEIPT` 路徑覆寫，把收據路徑設在上層是一般檔案的位置造成）三種情況，啟動都在第一次檢查就停下。啟動腳本以 1 結束，s6 回報無法啟動它；code-server、`init-user`（執行 `packages` 與 `init_commands` 的服務）和 `woow-connectors` 都沒有啟動；`nginx-direct`、`init-mysql`、`init-mosquitto` 有啟動，隨後被停止；外掛的容器停止（結束碼 1，啟動後約 3 秒）。第一次檢查之後才會寫入的東西都沒有寫入，收據保持原樣。之後又在內容相同的映像上重跑一次（建置映像用的檔案都沒有改變，映像的每一層都直接取自第一次執行的建置快取，所以不是獨立的重新建置），先在 `/data/pi-agent` 與 `/data/claude` 放好已知的檔案（共 12 項，含檔案與目錄）：收據存在、或選項開著時，啟動都在第一次檢查停下，放好的每一項都沒有改變（檔案內容的 sha256，以及大小、權限、擁有者、inode、mtime；啟動前與容器停止後各列一次）。未驗證：真的 Supervisor（watchdog 會不會重新啟動停止的外掛、Home Assistant 介面顯示什麼）、真的 Home Assistant、aarch64 映像實際執行、到最後一次檢查才出現的收據（只在合成檔案上測過）、其他查詢失敗或收據形式（EIO、EACCES、收據是符號連結或目錄；只在合成檔案上測過）、啟動途中 bashio 實際的選項快取、真實安裝裡的其他資料（預先放資料的那次執行只用了幾個已知檔案，不是真實安裝的內容）、啟動途中被刪掉又以完全相同的中繼資料重建的項目（前後兩次列表看不出來）、在 0.1.21 的資料上、收據還在時升級（停止的檢查相同，但沒有實際跑過），以及合併後發布流程另外建的映像（從合併後的檔案樹建置，可能也包含先合併的其他 PR，例如 #40；#37 已合併進這個分支，只改了一個翻譯檔的檔名，翻譯檔不在映像裡）。
- **啟動腳本的最後一步再找一次收據：**在這次最後檢查之前出現的收據，或查詢失敗，會讓啟動腳本以錯誤結束，code-server 因此不會啟動（第一次檢查的情況已在建好的映像上看到，見上）。這是偵測，不是鎖：最後檢查之前已寫入的初始化檔案會保留，最後檢查之後才建立的收據只有下一次啟動會發現。`reset_pi_state` 選項讀的是 bashio 的快取（這次啟動第一次讀選項時就填好；依 bashio v0.19.0 原始碼，未檢查建好的映像），所以啟動途中才打開這個選項，這次啟動不會發現。
- **`packages` 與 `init_commands` 現在在外掛自己的啟動步驟（重置檢查、pi 狀態初始化）之後才執行；**重置檢查停止啟動時，它們完全不會執行（見上）。它們現在也看得到這些步驟發布的環境變數，包括 `PI_*`、`CLAUDE_CONFIG_DIR`、`CODEX_HOME`、`DISABLE_AUTOUPDATER`、你設定的 `env_vars`，以及設定了 `anthropic_api_key` 時的 `ANTHROPIC_API_KEY`（code-server 的終端機本來就拿得到同樣的值）。以前在外掛啟動步驟之前先準備東西的命令，現在會在那些步驟之後才執行。
- **「設定」頁現在會用繁體中文顯示選項名稱與說明。**繁體中文翻譯檔改名為 `translations/zh-Hant.yaml`（原本是 `zh-tw.yaml`）。Home Assistant 依它自己的語系代碼找外掛的翻譯檔，繁體中文的代碼是 `zh-Hant`，所以原本的檔名讓繁體中文使用者看到的是英文。內容不變，另外加上這個版本的 `reset_pi_state` 說明。沒有在真的 Home Assistant 上確認。
- Pi、Claude Code、Codex、擴充套件、選項清單、base image 與資料目錄結構都不變。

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
