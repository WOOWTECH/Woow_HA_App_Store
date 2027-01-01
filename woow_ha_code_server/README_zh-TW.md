# Woow Code Server（Home Assistant Add-on）

三代理版本：預裝 Pi、Claude Code、Codex；skills 與 MCP 共同設定及登入方式見 [THREE_AGENTS.md](THREE_AGENTS.md)。


[![HA add-on](https://img.shields.io/badge/Home%20Assistant-Add--on-41BDF5)](https://www.home-assistant.io/)
[![code-server](https://img.shields.io/badge/code--server-4.151.0-blueviolet)](https://github.com/coder/code-server)
[![pi-coding-agent](https://img.shields.io/badge/pi--coding--agent-1.7.0-blue)](https://www.npmjs.com/package/@earendil-works/pi-coding-agent)
[![ACP](https://img.shields.io/badge/ACP%20client-formulahendry.acp--client%400.2.0-green)](https://open-vsx.org/extension/formulahendry/acp-client)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

[English](README.md) · **繁體中文**

把 [`code-server`](https://github.com/coder/code-server)（瀏覽器版 VS Code）包成 Home Assistant Supervisor add-on，疊在 HA Community App Store 的 [Studio Code Server](https://github.com/hassio-addons/addon-vscode) 上——上游提供的一切（HA ingress、`ha` CLI、Home Assistant/YAML/MDI extension）完全保留。在上面加的是：[pi coding agent](https://github.com/earendil-works/pi)、[pi-acp](https://www.npmjs.com/package/pi-acp)、以及預先接好線的 [ACP Client](https://open-vsx.org/extension/formulahendry/acp-client) 聊天側欄。

這是 WOOWTECH 三個對齊的 code-server 部署之一——本 add-on、一份 [podman package](https://github.com/WOOWTECH/Woow_podman_code_server_package)、以及 [WOOW PaaS 雲端服務](https://github.com/WOOWTECH/Woow_k3s_code_server_package)（k3s 這一邊）——三者共用同一個 pi 版本與 pi 狀態目錄結構。詳見 [`PARITY_CONTRACT.md`](PARITY_CONTRACT.md)。

這裡的 pi 狀態**只屬於本 add-on**——不跟另一個獨立的 `Woow HA Pi Agent` add-on 共用，也不跟 podman/k3s 部署共用。

---

## 提供什麼

| | |
|---|---|
| **UI** | Home Assistant 側邊欄（ingress），第一次開機自動啟用 |
| **IDE** | code-server 4.151.0，疊在 `hassio-addons/vscode:8.0.0` 上——上游的 Spook 與 YAML extension、`ha` CLI、oh-my-zsh 全部保留 |
| **Agent** | pi 1.7.0，右側 ACP chat panel 直接可用；每個 terminal 的 PATH 上都有 `pi` |
| **Claude Code** | Claude Code 2.1.331：每個 terminal 都能直接 `claude`；ACP chat panel 多一個 **Claude Code** 代理（`claude-agent-acp` 0.114.0）；另有官方擴充。在終端機執行 `claude` 登入一次，或填選填的 `anthropic_api_key` 選項；狀態放在 `/data/pi-agent/claude` |
| **Workspace** | 可設定的 `config_path`（預設 `/share/projects`） |
| **持久化** | pi 狀態在本 add-on 自己的 `/data/pi-agent`；IDE 設定在 `/data/vscode`（兩者都由 Supervisor 管理，都會被備份） |
| **備援** | 萬一聊天 webview 打不開：一個永遠可用的 terminal `pi` 任務、以及一個選用的 HTTP Basic 驗證直連埠 |

## pi 接線的原理 —— 30 秒版

新增一個 s6-rc oneshot「`init-woow`」，在上游自己的 `init-code-server` **之前**執行（這是本 add-on 加的一條依賴邊，完全不改動任何上游檔案）。它從跟 podman package、k3s chart 相同的骨架初始化 `/data/pi-agent`，用冪等的 `jq` merge 把 ACP + workspace-trust 的必要 key 併入 `settings.json`，並把 `PI_*` 環境變數發布給之後啟動的每一個服務——包括 code-server 自己的 extension host 和每一個內建終端機（這點是直接對著跑起來的行程的 `/proc/<pid>/environ` 驗證過的，不是憑空宣稱）。0.1.27 起可用 `reset_code` 選項重置代理程式狀態：外掛在日誌印出一次性確認碼，填回選項並重新啟動後只重置一次（見 DOCS.md「Resetting the agent state」）。

```
init-woow（新）  →  init-code-server（上游）  →  code-server（上游、longrun）
     │
     ├─ pi-seed → /data/pi-agent（三個部署逐位元組相同的腳本）
     ├─ jq merge → /data/vscode/User/settings.json
     └─ /run/s6/container_environment/PI_* → code-server + extension host + 每個終端機都繼承得到
```

完整的 s6-rc 圖與「為什麼這個 settings 合併順序在 upstream 自己的預設邏輯面前是安全的」證明，見 [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)。

## 安裝

透過 WOOWTECH HA App Store，或直接加這個 repo：

1. HA → Settings → Add-ons → Add-on Store → ⋮ → Repositories → 加入 `https://github.com/WOOWTECH/Woow_ha_code_server_add_on`。
2. 安裝 **Woow Code Server**，啟動它。
3. 用 Home Assistant 的 HTTPS 網址，從側邊欄打開 Web UI；0.1.27 以前用區網的 HTTP 網址開，ACP 聊天畫面會載入不了；0.1.28 起可能可以載入，但還沒測過。
4. 開一個 terminal 跑 `pi login`——這個 add-on 的 pi 在你做這件事之前是沒有任何憑證的。

完整檢查清單：[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md)。

## ACP 聊天 webview

**請用 Home Assistant 的 HTTPS 網址開啟。** 如果改用 `http://` 網址開（例如區網的 `http://<HA-IP>`；較舊的主機可能是 `http://<HA-IP>:8123`），編輯器照樣會載入，ACP 側欄甚至會顯示代理已連線，但 0.1.27 以前聊天畫面會一直空白，也不會出現任何錯誤或提示。這是瀏覽器的安全限制，不是 add-on 故障。0.1.28 起新底層讓 webview 在 HTTP 頁面也能打開，但聊天側欄還沒這樣測過，所以請繼續用 HTTPS。

**怎麼確認：** 在空白的聊天畫面上打開瀏覽器的開發者工具（F12），切到 Console，輸入 `window.isSecureContext`。結果是 `false`，就是這個原因。

**怎麼辦**，照這個順序：

1. 改用 Home Assistant 的 HTTPS 網址（或 `localhost`）開啟，再從側邊欄重新打開這個 add-on。
2. 改在終端機裡用 `pi`。終端機不受影響（備援 F1）。
3. 使用選用的直連埠：設定 `direct_password`，並在前面放一個有受信任憑證的 tunnel（備援 F2）。

F1、F2 的步驟在 add-on 的「**說明文件**」分頁，「The ACP chat webview — status and fallback ladder」一節（[`DOCS.md`](DOCS.md#the-acp-chat-webview--status-and-fallback-ladder)）。

原因（0.1.27 以前）：聊天畫面是 VS Code 的 webview，而瀏覽器只在安全連線下讓 webview 載入（註冊它的 ServiceWorker）。安全連線指的是瀏覽器信任憑證的 HTTPS，或 `localhost`。`http://` 網址一律不算；自簽憑證就算在頁面上點過「繼續前往」也不算。

用 HTTPS 網址開 Home Assistant 時，這已經對著一台實際在跑的 Home Assistant 完整驗證過：ingress 的路徑前綴不會干擾 webview 的 ServiceWorker 註冊（code-server 用相對路徑產生每一個資源網址），而且一個內建的 webview（Markdown 預覽）透過真正的 ingress 網址渲染成功、ServiceWorker 也正確啟用。兩分鐘的手動驗證步驟見 [`tests/smoke-acp-webview.md`](tests/smoke-acp-webview.md)。

## 目錄結構

```
config.yaml / build.yaml         HA add-on 定義 + 各架構的 base image
Dockerfile                       在 hassio-addons/vscode 上疊 Node 22 + pi + pi-acp + ACP extension
rootfs/
  usr/local/bin/pi-code          HOME 轉向的 ACP 指令 wrapper（三個部署逐位元組相同）
  usr/local/bin/pi-seed          冪等的 pi 狀態初始化腳本（逐位元組相同）
  etc/profile.d/pi.sh            terminal pi 的環境變數設定（逐位元組相同）
  opt/acp-settings.json          settings.json 需要的 6 個 key
  opt/SHA256SUMS                 上面三個共用檔案的雜湊值
  etc/s6-overlay/scripts/init-woow           新 oneshot 的實際腳本
  etc/s6-overlay/s6-rc.d/init-woow/          type=oneshot，up 指向上面那支腳本
  etc/s6-overlay/s6-rc.d/init-code-server/dependencies.d/init-woow   依賴邊（上游服務、我們加的標記檔）
  etc/s6-overlay/s6-rc.d/init-user/dependencies.d/init-woow          依賴邊：packages／init_commands 等 init-woow 完成
  etc/s6-overlay/s6-rc.d/nginx-direct/       F2 備援 longrun（依 direct_password 自我開關）
  etc/s6-overlay/user-bundles.d/user/contents.d/{init-woow,nginx-direct}  s6 bundle 成員標記
docs/ARCHITECTURE.md             s6-rc 圖、settings 合併安全性證明、「為什麼不能加 nginx shim」
docs/DEPLOYMENT.md               安裝檢查清單、上架步驟
DOCS.md                          HA add-on 頁面文字（設定說明、首次使用、備援階梯）
tests/
  lib/parity.sh                  通用轉接器，跟 podman/k3s 兩個 repo 共用（PARITY_TARGET=ha）
  smoke-container.sh / smoke-acp.sh / smoke-pi-integration.sh   跟另外兩個 repo 相同的斷言
  smoke-addon.sh                 透過 Supervisor REST API 檢查 add-on 自己的狀態
  smoke-acp-webview.md           兩分鐘的手動瀏覽器驗收步驟
translations/{en,zh-Hant}.yaml   每個選項的 HA UI 文字
.github/workflows/build.yml      amd64 + aarch64 CI，push/release 推到 ghcr，含共用雜湊驗證閘門
```

## 驗收部署

```bash
# 對著一個跑起來的 container（要有辦法 exec 進去——見 tests/lib/parity.sh）：
SSHHA=/path/to/sshha.sh HA_ADDON_CONTAINER=app_woow_ha_code_server \
  PARITY_TARGET=ha bash tests/smoke-container.sh
PARITY_TARGET=ha bash tests/smoke-acp.sh
PARITY_TARGET=ha EXPECTED_PI_VERSION=1.7.0 bash tests/smoke-pi-integration.sh

# 對著 Supervisor 自己看到的 add-on 狀態：
HA_URL=https://your-ha-host HA_TOKEN=... bash tests/smoke-addon.sh
```

這三支跟容器內部相關的腳本，在開發過程中都對著一個真的建置出來的 image + 模擬的 Supervisor API 完整跑過一遍（不是憑感覺寫完就算）——實際驗證了什麼寫在 `CHANGELOG.md` 與 `docs/ARCHITECTURE.md` 裡。

## 安全

- 預設只靠 HA Supervisor ingress 這一關驗證——code-server 本身是 `--auth none`。
- `/config`、`/backup`、`/addons`、`/share`、`/ssl`、`/media` 以及其他所有 add-on 的設定都是 read-write 掛載。這個 add-on 本來就設計成對 HAOS 有很廣的存取權——把它當成對你的 Home Assistant 有 root shell 權限來看待。
- 選用的 F2 直連埠（1338）靠 `direct_password` 加一層 HTTP Basic 驗證，沒設就絕對不能對外開放這個埠。
- pi 唯一的憑證是 `/data/pi-agent/auth.json` 裡的 OAuth pair。任何拿到這個 add-on shell 的人都讀得到。
- 這個 HA add-on 上 **Codex 沙箱不能用**：在 HA Supervisor 下 bubblewrap 無法建立掛載，沙箱內的 Codex 指令（終端或 ACP 側欄）都會失敗，訊息是 `bwrap: Failed to make / slave: Permission denied`。經你核准或升權執行的指令可以跑（在沙箱外）。0.1.18 就是這樣（2026-12-03 在 0.1.18 與 0.1.19 實測），不是新版造成的。原因是 Supervisor 套用的 Docker 預設 AppArmor 政策禁止 mount；add-on 保留這個政策，不改 AppArmor、不要求 `privileged`。0.1.20 起，錯誤訊息前會多一行，指向 add-on 文件的「Codex sandbox」一節（[`DOCS.md`](DOCS.md#codex-sandbox)）。

完整內容見 [`DOCS.md`](DOCS.md#security)。

## 相關

- [`Woow_podman_code_server_package`](https://github.com/WOOWTECH/Woow_podman_code_server_package) — 同一套 pi/ACP 接線，包給 rootless Podman 用
- [`Woow_k3s_code_server_package`](https://github.com/WOOWTECH/Woow_k3s_code_server_package) — k3s 這一邊：WOOW PaaS 的 code-server 雲端服務（chart 與 image 層的唯讀鏡像，以同一顆 podman image 為底）
- [ACP Client (formulahendry)](https://open-vsx.org/extension/formulahendry/acp-client) — 渲染聊天面板的 VS Code extension
- [pi-acp](https://www.npmjs.com/package/pi-acp) — 社群做的 ACP JSON-RPC → pi `--mode rpc` bridge
- [Woow_ha_pi_agent_add_on](https://github.com/WOOWTECH/Woow_ha_pi_agent_add_on) — 另一個獨立的 HA add-on，包 pi-web；跟本 add-on 不共用任何狀態

## 授權

MIT

## Pi 經由 LiteLLM／OpenAI 相容閘道調用 GPT-6 工具

若 `models.json` 把 GPT-6 系列設為 `openai-completions`，帶推理的工具呼叫可能遺失參數。2026-11-10 實測同一閘道、GPT-6 Sol 與 GPT-6.1 Sol：Chat Completions 平行呼叫兩個工具時參數為空；Responses 保留完整參數。改用 Responses 後，Pi 0.99.1 對兩個模型各執行一次 HA 模板與 Context7 真實 MCP 呼叫，共 4 次成功、0 次重試。

[OpenAI 官方相容性說明](https://developers.openai.com/api/docs/guides/latest-model)要求 GPT-6.1 Sol 工具呼叫使用 Responses；GPT-6 Sol 在 Chat Completions 的工具呼叫僅支援 `reasoning_effort: none`。這裡保留推理能力，使用 Responses。

先確認自己的閘道確實支援 `/v1/responses`，再於 code-server 終端執行（替換供應商名稱）：

```sh
node /opt/woow-agent-tools/configure-pi-responses.mjs --provider my-gateway
node /opt/woow-agent-tools/configure-pi-responses.mjs --provider my-gateway --apply
```

第一行僅預覽。第二行只為該供應商的 GPT-6 模型加上 `api: "openai-responses"`，保留其餘模型、金鑰、網址與推理設定，並建立權限 0600 的原始設定備份。未知 API、壞 JSON、符號連結或偵測到同時修改時會中止。此工具不在啟動時自動執行，也不建立或複製供應商登入。

完成後開啟新的 Pi 工作階段，再驗證實際工具參數與結果。模型出現在選單、工具列出成功，均不足以代表對話驗收通過。本次真實重測發生在 PaaS QA；工具在三種映像的原始碼與回歸測試一致，未因此宣稱 HA／Podman 正式環境已換版。

## 50 專案與回歸實測

[qa/project-lab/README.md](qa/project-lab/README.md) 提供 50 個可執行功能原型、510 個功能案例、HTTP／UTF-8 回歸測試、下載 ZIP 驗證及可設定的瀏覽器／IDE 測試工具。這是可自行執行的原始碼驗收套件；不會自動啟動服務或變更模型登入。歷史三環境實測紀錄與未解決限制亦收錄其中。
