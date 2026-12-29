# Woow Hermes Agent — Home Assistant Add-on

**WOOWTECH 維護的 [Hermes Agent](https://github.com/NousResearch/hermes-agent) Home Assistant 附加元件**

儀表板與聊天終端機放進 HA 側邊欄，功能與區網 port 完全一致；OpenAI 相容 API 與 Webhook 開在區網 port，可由同一台 HA 上的 Cloudflared add-on 建立 HTTPS 對外網址。

## 升級至 0.1.24（Hermes 0.23.6）

這版只帶一個安全修正，功能、選項、port 都沒變：

- **套用上游 hermes-agent 1.0.1 的安全修正（Dashboard）。** 上游的修改原樣放在
  `patches/upstream-1.0.1-dashboard.diff`，建置時套到 Hermes 0.23.6；套用前後的檔案都核對
  SHA-256，對不上建置就失敗。Hermes 本身仍是 0.23.6。建議更新，不用另外設定或搬資料。

Agent Connect 插件仍建議 `v0.1.5-rc.6`（commit 見
[`vendor/paseo/PROVENANCE.json`](vendor/paseo/PROVENANCE.json)），Paseo runtime
`0.11.2-r5-fbfb05455059`，跟 0.1.23 相同。

## 升級至 0.1.23（Hermes 0.23.6）

這版只整理映像內容，功能、選項、port 都沒變：

- **網頁搜尋用的套件固定版本。** 0.1.22 起預設的網頁搜尋 ddgs 本來只固定了 ddgs 自己，
  它用來連網的 `primp` 是建置時才挑版本，重建一次就可能換掉（0.1.21 是 2.0.2，重建拿到 2.0.3）。
  現在 ddgs 9.16.0、primp 2.0.2 都照已發布 0.1.21 映像裡的版本固定，並核對安裝檔的雜湊；
  版本一變，建置和 CI 就會失敗。搜尋用的套件跟 0.1.21 完全相同。
- **映像裡不再留 uv 的下載暫存**（`/root/.cache/uv`，約 1.7 MB，沒有程式會用到）。
- **補充說明（0.1.22 起就是這樣）：每次備份會多等約 30–90 秒。** 備份時附加元件會先停下、
  備份完再啟動；0.1.22 加了健康檢查後，Supervisor 會等 Dashboard 真的起來才結束備份。

Agent Connect 插件仍建議 `v0.1.5-rc.6`（commit 見
[`vendor/paseo/PROVENANCE.json`](vendor/paseo/PROVENANCE.json)），Paseo runtime
`0.11.2-r5-fbfb05455059`，跟 0.1.22 相同。

## 升級至 0.1.22（Hermes 0.23.6）

此版建議的 Agent Connect 插件改為 `v0.1.5-rc.6`，Paseo runtime 改為
`0.11.2-r5-fbfb05455059`：Paseo 仍是 0.11.2，只把 `hono`、`@hono/node-server`
換成修好安全公告的版本。插件的完整 commit 只寫在
[`vendor/paseo/PROVENANCE.json`](vendor/paseo/PROVENANCE.json)。rc.5 與 rc.6 的四個主機檔位元組相同，
所以映像裡的主機介面、Hermes 核心、映像基底、選項、port 都沒變。附加元件不會自己更新插件；
更新既有插件時，rc.6 會在執行中的 r4 旁邊另裝 r5（r3／r2 保留），`/opt/data` 當下要有至少
1.5 GiB 可用，不夠時插件回報 `INSUFFICIENT_DISK`、舊服務照常、留在 rc.5。步驟見
[DOCS](DOCS.md#paseo-remote-plugin-ha-ingress)。

此版另外修了四件事：

- **既有會員升級後第一次啟動，會真的寫入 4 個預設值**（只寫還沒有值的：Webhook 開、
  埠 8644、網頁搜尋 ddgs、擷取 parallel）。這幾個值本來就該設好，但在 Hermes 0.23.6
  （0.1.17 起）一直沒寫進去；自己改過的值會保留。只在第一次啟動做一次，約 25 秒。
  舊的第 5 個預設值 `browser.backend: off` 拿掉了：Hermes 已經沒有這個設定，瀏覽器行為不變。
- **全新安裝後頭一分鐘內裝的插件不會再被關掉**（以前要再按一次 Enable）。
- **啟動比較慢的機器不會再被 HA 看門狗中途重啟**：映像加了健康檢查，Dashboard 回應前
  算「啟動中」，看門狗等它起來才開始檢查；真的卡住起不來，約 13 分鐘後仍會被重啟。
- **停止時的資料庫寫回掛鉤**每次都在 `logs/woow-state-checkpoint.log` 留一行結果。

## 升級至 0.1.21（Hermes 0.23.6）

停止附加元件時（包括每次冷備份前），新的停止掛鉤會把對話資料庫的預寫記錄
（`state.db-wal`）寫回 `state.db`，備份裡就只有單一資料庫檔。以前若有 Hermes 程序
沒有正常關閉，備份會帶著有內容的 `-wal`，PaaS 匯入會拒收（資料其實沒少）。掛鉤只在
沒有任何程序開著資料庫、這次執行期間 Hermes 沒有回報資料庫隔離、而且資料庫連同記錄
通過 `quick_check` 時才寫回；寫回前會先把三個檔複製到
`/addon_configs/<slug>/.woow-wal-rescue/routine/latest`（只留最後一份，不進備份）。
不符合條件就原封不動並在記錄說明原因；遇到隔離或檢查失敗時，複本改放
`.woow-wal-rescue/held`（會進備份，處理方式見
[DOCS](DOCS.md#state-db-stop-hook)）。絕不自行刪除 `-wal`／`-shm`。備份也不再包含
`cache/scratch`、`cache/plugin-catalog.json`、Agent Connect 的 `daemon.log` 與輪替日誌
（`*-daemon.log`），以及 Omnigent 插件的 uv 下載快取（`omnigent-plugin/uv/cache`，約 0.6 GB）。
選項、port、Hermes 核心、映像基底及內附 Agent Connect 主機檔（仍為 `v0.1.5-rc.5`）都沒變。

## 升級至 0.1.19（Hermes 0.23.6）

修正「從 HA 側欄裝得起來、卻停不掉也移除不了」Agent Connect：`paseo_ingress_url`
留空時，原生 Plugins 頁的 **Disable**／**Delete** 以前會回 `403 ORIGIN_DENIED`。
現在 nginx 的 Ingress 入口（只有 Supervisor 連得到）會在每個請求附上每次啟動重新
產生的證明 `X-Forwarded-Woow-Ingress-Proof`，主機介面核對證明、瀏覽器來源與 HA
轉送的位址一致後才放行，仍須先登入 Hermes。配對、啟動、設定、重載不受影響，從側欄
配對仍要填 `paseo_ingress_url`。Hermes 核心、映像基底、選項、port 都沒變，
0.1.18 升至此版應保留既有登入、對話、設定及配對資料。

內附的主機介面是已發布 Agent Connect `v0.1.5-rc.5`（commit
`862c154e49e3f43efbfc339aca8b348eb0c3d09e`）的原檔。Agent Connect
頁的「停止服務」按鈕屬於插件本身：沒填 `paseo_ingress_url` 的側欄（https 或純 http）要把插件更新到 rc.5（含同一個證明檢查）；
在那之前請用原生 Disable（會先停掉 daemon），或填好 `paseo_ingress_url`。說明見
[DOCS](DOCS.md#paseo-remote-plugin-ha-ingress)。

## 升級至 0.1.18（Hermes 0.23.6）

此版更新為已發布 Agent Connect `v0.1.5-rc.4` 的四個原始主機介面檔案，完整來源
`1636226611225372090017deb583e4c3c9607bc8`。修復 `--run-module` 轉送與 Dashboard
相依套件載入前的原生 PM bootstrap；Hermes 核心及映像基底仍為 0.23.6。
0.1.17 升至此版應保留既有 Dashboard 登入、對話、設定及配對資料。

附加元件只更新主機介面，不會自動替換插件或安裝其 runtime。既有 Agent Connect
更新到 rc.4 時，須先從已審核的候選來源準備 `0.11.2-r4-6ed7631fdc1b`，確認
退出碼 0 且 `installed === true` 後才停止舊服務；保留 r3/r2 回滾資料，原 checkout
採 `git merge --ff-only` 更新，不用 `plugins install --force`。完整順序見
[DOCS](DOCS.md#paseo-remote-plugin-ha-ingress)。

## 升級至 0.1.17（Hermes 0.23.6）

更新前先做 Home Assistant 附加元件冷備份，保留 0.1.16 映像版本。
新核心啟動時會更新儲存格式；回復時要一起還原升級前備份及舊版映像，
不要讓舊版直接開啟已升級的資料。更新後核對側欄及 LAN 登入、既有對話、
模型與 MCP 設定；`/api/health` 應回報 `ok: true`、`version: 0.23.6` 及
commit `a6d60eda2aa6d0bf59189a79647ca8e35600a141`。

0.23.6 強化登入工作階段與登出撤銷，舊 Dashboard cookie 會失效；側欄與 LAN
都須以原有帳號密碼重新登入，資料與插件配對身分仍保留。

保留原有插件 checkout 與配對身分，不要強制重裝。Agent Connect 的舊裝置
恢復、通知能力、裝置註冊及手機實收需在負責人指定的 HA 實機分別驗收。
原生 CI 的候選映像與升級資料檢查不代表手機已收到通知。完整步驟及測試
範圍見 [DOCS](DOCS.md#upgrading-to-add-on-0117--hermes-0236)。

官方 Hermes Mobile 使用 `hermes-mobile-app-connector`，與 Paseo/Smart 推播協定不同。
現行官方目錄對 0.23.6+ 標為預設，但是否安裝仍取決於實際下載的目錄、lazy-install
政策及先前停用／移除狀態。附加元件的 `9120` 已供 HA Ingress 使用，不能直接套用
上游 Webapp 的 `9120` 啟動命令。此次不新增登入身分、裝置權限、配對或監聽埠；
官方手機的路由、`deliver: push`、既有配對保存與手機實收驗收見
[DOCS](DOCS.md#official-hermes-mobile-notifications-0236-acceptance)。

## 安裝

在 **設定 → 附加元件 → 附加元件商店 → 右上角 ⋮ → 儲存庫** 加入：

```
https://github.com/WOOWTECH/Woow_HA_App_Store
```

再到商店找 **Woow Hermes Agent**，按 **安裝**。

---

## 目錄

- [簡介](#簡介)
- [系統需求](#系統需求)
- [安裝與首次設定](#安裝與首次設定)
- [入口與 port](#入口與-port)
- [設定選項](#設定選項)
- [Cloudflare Tunnel 對外](#cloudflare-tunnel-對外)
- [側邊欄與區網 port](#側邊欄與區網-port)
- [網頁與瀏覽器工具](#網頁與瀏覽器工具)
- [安全](#安全)
- [資料、備份與記憶體](#資料備份與記憶體)
- [與上游及 podman 版的差異](#與上游及-podman-版的差異)
- [內建元件](#內建元件)
- [架構](#架構)
- [常見問題](#常見問題)
- [致謝與授權](#致謝與授權)

---

## 簡介

[Hermes Agent](https://github.com/NousResearch/hermes-agent) 是 Nous Research 的自架 AI agent。它能用終端機、檔案、網頁搜尋與擷取、瀏覽器、程式執行、長期記憶、子 agent 等工具實際做事，並提供：

- **網頁儀表板**：Sessions、聊天、Files、Analytics、Models、Logs、排程（Cron）、Skills、Plugins、MCP、Channels、Webhooks、Profiles、Config、Keys、System、Kanban。
- **瀏覽器裡的聊天終端機**：透過 WebSocket 連到 agent 的 TUI。
- **排程**：一次性或週期性的 agent 任務。
- **MCP**：接 stdio 與 HTTP 的 MCP 伺服器，支援 OAuth。
- **Skills**：內建與自訂 skill，並可從 skill hub 安裝。
- **OpenAI 相容 API**：`/v1/chat/completions`、`/v1/responses`，支援串流。
- **Webhook**：外部服務（GitHub、GitLab 等）以 HMAC 簽章觸發 agent。
- **Agent Connect（Paseo）遠端對話**（0.1.11 起）：在 Plugins 安裝 `WOOWTECH/hermes-paseo-plugin`（建議 `v0.1.5-rc.6`，commit 見 `vendor/paseo/PROVENANCE.json`），啟用後開啟三種部署目標的配對導引；通常不需要重載，必要時可直接在 Dashboard 重載。首次使用會下載固定的 Paseo runtime `0.11.2-r5-fbfb05455059`（需要 1.5 GiB 可用空間），模型帳號仍在 Hermes 設定。完整步驟見 [DOCS](DOCS.md#paseo-remote-plugin-ha-ingress)。

本 add-on 直接以 Nous Research 官方 `nousresearch/hermes-agent:v0.23.6` 映像為基底；[Dockerfile](Dockerfile) 將來源固定至上游 index digest `sha256:0baca7f8fc79c3cac0b06d3537e8d2e98b5ee1283f2d7d73a763d42cabfa579b`。工具精簡與封裝流程承襲 [Woow_podman_hermes](https://github.com/WOOWTECH/Woow_podman_hermes) 的 `slim` 設計，再加入 Home Assistant add-on 與 HA Ingress 所需的轉接層。

---

## 系統需求

| 項目 | 需求 |
|---|---|
| 安裝方式 | Home Assistant OS 或 Supervised |
| CPU 架構 | **amd64（x86-64）**，不支援 ARM（樹莓派等） |
| 記憶體 | 至少 4 GB，建議 8 GB 以上。add-on 平常約 0.4–1.3 GB，使用瀏覽器工具時約 2 GB |
| 磁碟 | 可用空間至少 5 GB（映像解壓後約 3.3 GB，另加資料）；用 Agent Connect 時，安裝或更新插件當下 `/opt/data` 另需至少 1.5 GiB |
| 模型 | 任一 Hermes 支援的供應商：ChatGPT 帳號登入（`openai-codex`）、OpenRouter、MiniMax、OpenAI API 等 |

HA 無法限制單一 add-on 的記憶體。啟動時可用記憶體不足 4 GB，add-on 會在 log 中提醒。

---

## 安裝與首次設定

1. 依上方步驟加入商店並安裝（下載約 1 GB，視網路與主機效能約 5–15 分鐘）。
2. 在 add-on 的 **資訊** 頁打開：
   - **開機時啟動**
   - **Watchdog**（HA 不會自動幫你打開）
   - **在側邊欄顯示**
3. 按 **啟動**。第一次啟動會自動產生 **儀表板密碼**、**Gateway API 金鑰**、**Webhook 密鑰**，並寫回 **設定** 頁，點眼睛圖示即可查看。
4. 從側邊欄的 **Hermes** 開啟，帳號 `admin`（或你設定的 **儀表板帳號**），密碼為上一步的儀表板密碼。
5. 在儀表板設定模型：
   - **ChatGPT 帳號**：依 Hermes 的提示登入 `openai-codex`，再到 **Models** 頁或聊天右側的模型選單選擇 ChatGPT 帳號支援的模型（例如 `gpt-5.5`）。預設模型不是 ChatGPT 帳號可用的模型，不改會出現 400 錯誤。
   - **API 金鑰**：在儀表板的 **Keys** 頁填入，或填在 add-on 設定頁（見下節）。

---

## 入口與 port

| 入口 | 網址 | 驗證 | 經 HA Ingress |
|---|---|---|---|
| 儀表板 + 聊天終端機 | HA 側邊欄 **Hermes** | HA 登入，再登入 Hermes | 是 |
| 儀表板 + 聊天終端機 | `http://<HA IP>:9119` | Hermes 登入 | 否（區網直連） |
| OpenAI 相容 API | `http://<HA IP>:8642/v1` | `Authorization: Bearer <Gateway API 金鑰>` | 否 |
| Webhook 接收器 | `http://<HA IP>:8644/webhooks/<route>` | HMAC（Webhook 密鑰） | 否 |

- HA Ingress 走 add-on 內部的 `9120`，只允許 Supervisor 連線，不對外開放。
- 在 **網路** 分頁可以改 host port 或停用某個 port。停用 `9119` 後仍可從側邊欄使用；改了 port 要一併改 Cloudflare 規則。

---

## 設定選項

| 選項 | 說明 |
|---|---|
| 儀表板帳號（`dashboard_username`） | 登入帳號，預設 `admin`，區網 port 與側邊欄共用 |
| 儀表板密碼（`dashboard_password`） | 留空則首次啟動時自動產生並回存。建議保留自動產生的長隨機密碼 |
| Gateway API 金鑰（`api_server_key`） | `8642` API 的 Bearer 金鑰，留空則自動產生 |
| Webhook 密鑰（`webhook_secret`） | `8644` webhook 的 HMAC 密鑰，留空則自動產生 |
| 儀表板公開網址（`public_url`） | MCP OAuth 登入完成後導回的網址。留空則為 `http://<HA IP>:9119`，只在區網有效。**不要填 HA 側邊欄網址** |
| Paseo 的 HA 網址（`paseo_ingress_url`） | 從 HA 側邊欄使用 Paseo 時，填瀏覽器開啟 HA 的來源，例如 `https://ha.example.com`。只含協定、主機與選用 port，不含 Ingress 路徑；這是額外允許的來源，`public_url` 仍供區網與 OAuth 使用。更改 add-on 選項後需重啟一次。建議在安裝 Agent Connect 插件**之前**設好；目前只能填一個入口，從側欄配對只能用這個入口。0.1.19 起不填也能從 HA 側欄用原生 Disable／Delete 停用、移除插件；仍在 0.1.18 時沒設就安裝會「裝得上、拆不掉」，純 http 入口（含區網 `9119`）無法從介面移除插件，處理方法見 [DOCS](DOCS.md#agent-connect-cannot-remove)。 |
| MiniMax / OpenRouter API 金鑰、GitHub token | 只有在這裡修改時才寫入 Hermes，在儀表板 **Keys** 頁改的值不會在重啟時被覆蓋。0.1.20 起清空欄位並重新啟動，會移除從這裡寫入的金鑰；之後在儀表板改過的值會保留（記錄寫 `kept`），要在儀表板刪除 |
| 額外環境變數（`env_vars`） | 進階設定，傳給所有 Hermes 程序。`HERMES_HOME`、`PATH`、`SUPERVISOR_TOKEN` 等保留名稱會被略過 |

修改密碼、金鑰後需重新啟動 add-on。

---

## Cloudflare Tunnel 對外

儀表板本身**不建議公開**。對外建議只開 API 與 Webhook。

### 用 Cloudflared add-on（同一台 HA）

在 Cloudflare Zero Trust 的 tunnel **Public Hostnames**（遠端管理模式），或 Cloudflared add-on 的 `additional_hosts`（本地設定模式）新增：

```yaml
additional_hosts:
  - hostname: hermes-api.example.com
    service: http://homeassistant:8642
  - hostname: hermes-hook.example.com
    service: http://homeassistant:8644
```

### MCP OAuth 從外網登入

MCP 伺服器的 OAuth 登入完成後，瀏覽器會被導回 **儀表板公開網址**。要在外網完成 OAuth：

1. 在 API 的公開網址上，只開放回呼路徑：`^/api/mcp/oauth/callback/` → `http://homeassistant:9119`。
2. 把 **儀表板公開網址** 設為 `https://<API 公開網址>`，重啟 add-on。

### Cloudflare 的限制

- 單一請求 body 上限 100 MB，大檔請在區網上傳。
- 約 100–125 秒沒有回應就會回 524，長時間的 chat completion 請用 `stream: true`。
- 經 Cloudflare 開啟 HA 時，頁面會多出 Cloudflare 自己的 `/cdn-cgi/challenge-platform` 請求，屬正常現象。

---

## 側邊欄與區網 port

兩個入口是同一個 Hermes 程序，帳號、sessions、對話、skills、排程、MCP 與設定完全共用。側邊欄經過 add-on 內的轉接層：

- 在 HA ingress 的網址前綴下改寫網址。
- 把 Hermes 的 session cookie 改名。
- 還原被 HA 吞掉的 WebSocket 關閉碼。
- 重新整理時停在原頁。

兩條路徑已經在真實 HAOS 上實測，功能一致。刻意設計或平台造成的差異：

| 項目 | 說明 |
|---|---|
| 登入各自獨立 | 側邊欄與 `:9119` 各自登入、各自登出，互不影響（瀏覽器 cookie 不分 port，add-on 刻意分開） |
| 瀏覽器端偏好 | 主題、語言存在瀏覽器，側邊欄與 `:9119` 是不同網址，各自保存 |
| 剪貼簿 | `:9119` 是 HTTP，瀏覽器不開放剪貼簿 API（Ctrl+V 貼上無效，右鍵貼上可用）；經 HTTPS 的側邊欄可用 |
| 下載的 Content-Type | 經 HA ingress 時少了 `charset`，檔案內容完全相同 |
| Webhooks 頁顯示的網址 | 顯示 `http://localhost:8644/...`（上游行為）。外部請用 `http://<HA IP>:8644/webhooks/<route>` 或 Cloudflare 網址 |

---

## 網頁與瀏覽器工具

- **網頁搜尋**：DuckDuckGo（`ddgs`），不需金鑰。
- **網頁擷取**：Parallel，不需金鑰。
- **瀏覽器工具**：使用上游原生 `browser_exec` 與映像內附的 Chromium；自訂技能若呼叫舊 `agent-browser` 或 `browser_*` 工具，請改用 `browser_exec`。

這些預設值只在設定為空時寫入。在儀表板 **Config** 改用其他供應商後，重啟也不會被改回來。

---

## 安全

- **指令審核**：維持 Hermes 預設。
  - 聊天中：低風險指令直接執行；高風險指令（刪檔、安裝套件、`sudo`、下載後直接執行等）由 smart 審核判斷，必要時在聊天中跳出允許／拒絕。
  - 沒有人能審核的執行（排程、OpenAI API、Webhook）：危險指令一律**拒絕**。Hermes 0.23.6 原生處理這三種情境，add-on 不再套用舊的 approval override；CI 會在候選及發佈映像內驗證拒絕行為。
  - 可在儀表板 **Config** 的 `approvals.cron_mode`、`approvals.unattended_mode` 調整。
- **Supervisor token**：add-on 啟動後就從 agent 的環境中移除，agent 無法操作 HA Supervisor。
- **Webhook**：需正確的 HMAC 簽章（V2 含時間戳記，防重送）；上游預設 webhook 執行時不給 terminal 工具。
- **API**：需 Bearer 金鑰。CORS 允許所有來源（`API_SERVER_CORS_ORIGINS=*`），公開 API 時請妥善保管金鑰。
- **密碼**：請保留自動產生的長隨機密碼。Hermes 的登入次數限制以用戶端可偽造的標頭判斷來源，區網上可被繞過。
- **登出**：0.23.6 原生撤銷該次登入及其續期 token；更換帳號或密碼也會使既有登入失效。
- **備份**：add-on 的 HA 備份包含所有金鑰、模型登入與對話紀錄，請當作機密保管。

---

## 資料、備份與記憶體

| 路徑 | 內容 | 在 HA 備份中 |
|---|---|---|
| `/addon_configs/<slug>/`（容器內 `/opt/data`） | Hermes 的全部資料：config、sessions、skills、記憶、排程、kanban、MCP 設定、上傳的檔案 | 是，但排除可以自己補回的部分：`logs`、`lazy-packages`、`.cache`、`.npm`、uv 下載快取（`cache/uv`）、相依環境與指向它的狀態檔（`installs/*/environments`、`installs/*/facts.json`）、Agent Connect 插件的執行環境（`plugin-data/hermes-paseo/runtime`，約 540 MB，下次啟動插件時會自動重新安裝，需要網路；配對與設定仍在備份裡）；0.1.21 起另排除 Hermes 暫存（`cache/scratch`）、外掛目錄快取（`cache/plugin-catalog.json`）、Agent Connect 的 `daemon.log` 與輪替日誌（`*-daemon.log`）、Omnigent 插件的 uv 下載快取（`omnigent-plugin/uv/cache`；已安裝的 Omnigent 仍在備份裡）與停止掛鉤的例行資料庫複本（`.woow-wal-rescue/routine`） |
| add-on 私有 `/data` | 選項與自動產生的密鑰 | 是 |
| `/media` | HA 的 media 資料夾，agent 可讀寫 | 依 HA 備份設定 |

- 備份採 **cold** 模式：備份進行時 Hermes 會暫停，確保 SQLite 資料一致。
- 解除安裝時，HA 會詢問是否刪除 `/addon_configs/<slug>/`，請先備份。

---

## 與上游及 podman 版的差異

| 項目 | 上游 Hermes / podman 版 | 本 add-on |
|---|---|---|
| 入口 | 區網 port | 另加 HA 側邊欄（Ingress 轉接層） |
| 無人審核時的危險指令 | 0.23.6 原生依無人審核設定處理 | CI 驗證排程、API、Webhook 一律拒絕 |
| 網頁擷取 | 裝了 ddgs 後擷取會失敗 | 擷取改用 Parallel |
| 瀏覽器工具 | 0.23.6 原生 browser_exec 與內附 Chromium | 沿用上游並驗證服務帳號可執行，不再安裝 agent-browser |
| Swagger（`/docs`） | 在子路徑下網址錯誤 | 在側邊欄顯示正確的前綴 |
| Webhooks 頁 | 只設環境變數時顯示未啟用 | 自動寫入 `platforms.webhook` |
| 密鑰 | podman secrets | 首次啟動自動產生並寫回 add-on 設定 |
| Session 簽章密鑰 | 每次重啟重新產生，所有人被登出 | 固定保存，重啟後仍維持登入 |
| Postgres / Redis | podman 版附帶（實際未使用） | 移除 |
| 審核政策 | podman 版宣稱套用「免審核」政策，實際未生效 | 維持上游預設，移除無效的程式碼 |

---

## 內建元件

| 元件 | 版本 |
|---|---|
| Hermes Agent（`nousresearch/hermes-agent`，以 digest 固定） | v0.23.6（stable，2026-12-02 發布） |
| ddgs（DuckDuckGo 搜尋） | 9.16.0 |
| browser_exec / Chromium | 上游 0.23.6 內附及固定 |
| OfficeCLI | v1.0.135 |
| superpowers skills（`obra/superpowers`） | `b36e0829` |
| nginx + njs、tmux、jq | Debian 13 套件 |
| MCP OAuth state / issuer 驗證 | 上游原生處理，建置時驗證 |

---

## 架構

```
瀏覽器 ─ HA 側邊欄 ─ HA Core / Supervisor ingress ─┐
                                                   ▼
              ┌──────────── add-on 容器（s6-overlay）────────────┐
              │  nginx :9120  Ingress 轉接層                      │
              │   ├─ 網址前綴改寫、cookie 改名、shim 注入           │
              │   └─ WebSocket → ws_relay :9121（還原關閉碼）      │
              │                    ▼                              │
區網 :9119 ──▶ │  Hermes dashboard :9119（儀表板、聊天 PTY）         │
區網 :8642 ──▶ │  Hermes gateway  :8642（OpenAI API）              │
區網 :8644 ──▶ │                  :8644（Webhook）                 │
              │  woow-provision（首次設定、預設值）                  │
              └──────────────────────────────────────────────────┘
Cloudflared add-on ─▶ http://homeassistant:8642 / :8644
```

---

## 常見問題

**聊天出現 `HTTP 400 … model is not supported when using Codex with a ChatGPT account`**
預設模型不是 ChatGPT 帳號可用的模型。到 **Models** 頁或聊天右側的模型選單，改成 ChatGPT 帳號支援的模型（例如 `gpt-5.5`）。

**側邊欄要我再登入一次**
側邊欄與 `:9119` 的登入刻意分開，各自登入一次即可。

**快速打字或貼上長文字時少了字**
上游 Hermes 終端機的輸入問題，直連也一樣。一般打字速度不受影響。

**重新連線後輸入框多出一個 `l`**
上游問題。送出前刪掉即可。

**新增 MCP 伺服器後，聊天找不到它的工具**
在聊天中輸入 `/reload-mcp`，或開新的對話（上游問題）。

**Webhooks 頁顯示 `localhost:8644`**
上游只顯示本機網址。外部請用 `http://<HA IP>:8644/webhooks/<route>` 或 Cloudflare 網址。

**安裝或更新很久**
映像約 1 GB，解壓後約 3.3 GB，在 2 核的主機上解壓約需 10 分鐘。

**log 顯示可用記憶體不足**
Hermes 加上瀏覽器工具需要較多記憶體，建議主機至少 8 GB RAM。

---

## 致謝與授權

- [Hermes Agent](https://github.com/NousResearch/hermes-agent) 由 [Nous Research](https://nousresearch.com) 開發，以 MIT 授權釋出。本 add-on 的圖示與 logo 為 Hermes 官方 App 圖示。
- 內附的第三方工具依其各自的授權。
- Home Assistant 打包由 [WOOWTECH](https://github.com/WOOWTECH) 維護：[Woow_ha_hermes_add_on](https://github.com/WOOWTECH/Woow_ha_hermes_add_on)。
