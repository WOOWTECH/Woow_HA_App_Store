# Changelog

本檔案記錄 **Woow Headscale VPN** add-on 的版本變更。

## 0.1.10 (2026-12-31)

- 伺服器 URL（`server_url`）的預設值改成空白：留空時用 `http://<這台的主機名稱>.local:28080`（主機名稱取自 Supervisor）。以前寫死 `http://homeassistant.local:28080`，主機改名後（例如品牌機的 `simon`）裝置就連不到這個名稱。官方機的主機名稱是 `homeassistant`，結果和以前相同。
- 主機名稱只在 Headscale 建立資料庫之前決定，之後記在 data 的 `.woow_server_url` 固定使用：主機之後改名，已登入的裝置不必重新登入。要換網址請在設定頁填完整網址（所有裝置要重新登入，與以前相同）。除了 `http://homeassistant.local:28080` 與設定頁填的值，任何網址都要先寫進記錄檔才會使用：寫不進去時寫 warning、這次用 `http://homeassistant.local:28080`（沒有記錄檔、已有資料庫時下次也是它），所以裝置登入用的網址之後不會變。檔案刪不掉時也只寫 warning，不停機。
- 舊的預設值 `http://homeassistant.local:28080` 視同留空。已有資料庫（0.1.9 以前就裝好）的 add-on 更新後沿用 `http://homeassistant.local:28080`，不論主機名稱是什麼；設定頁填了其他值的照用。
- 欄位型別從 `url` 改成選填文字（`str?`），因為 Supervisor 的 `url?` 不收空字串；填了值時去掉前後空白後使用，啟動會用同樣的規則檢查（要有 `scheme://` 與主機），不合格就停下並說明。已存的值不受影響。
- 讀不到合格的主機名稱時：之前已經記下主機名稱的網址（還沒有資料庫）就用記下的；否則這次暫用 `http://homeassistant.local:28080`，只寫一行 warning，不會停下。add-on 自己不經 bashio 讀 `/info`，不會寫 ERROR 行；Supervisor 的 `/info` 本身失敗時，base image 開機時的 banner 仍可能寫 ERROR。暫用的值不寫進記錄檔（舊的記錄檔一併刪掉），只留暫用標記 `.woow_server_url_fallback`；有資料庫時標記優先於記錄檔。之後的啟動讀得到主機名稱、而且資料庫裡還沒有任何裝置時，改用主機名稱並記下；已經有裝置登入（它們用的是暫用的值）就固定用 `http://homeassistant.local:28080`；還是讀不到或數不出裝置數就繼續暫用。0.1.9 以前的安裝沒有這個標記，所以仍照上面沿用舊網址。
- 記錄檔內容不是合格的網址（例如損壞）、已有資料庫時：寫 warning，依序改用上次產生的 Headscale 設定裡的 `server_url`（沒開 ngrok 時那就是裝置正在用的值）、目前主機名稱的網址（損壞的記錄只可能是 0.1.10 用主機名稱決定的，大多數機器沒改過名）、`http://homeassistant.local:28080`，並記下。
- 設定頁填了網址、之後又清空：全新安裝在 Headscale 建立資料庫之前，即使設定頁填了值也會先記下主機名稱的網址，清空後就用它；0.1.9 以前就裝好的仍用 `http://homeassistant.local:28080`。記不下來時（寫不進去只寫一行 warning，或讀不到主機名稱）填的值照常使用，但之後清空會用 `http://homeassistant.local:28080`。與改成其他網址一樣，清空後所有已登入的裝置要重新登入。

## 0.1.9 (2026-12-27)

- ngrok 固定網域（`ngrok_domain`）改用與 PaaS 相同的網域規則：至少兩段、每段 1–63 個英數或 `-`、總長不超過 253、最後一段不能全是數字。照收前面的 `https://`、`http://` 與結尾的 `/`。
- 開了 ngrok 的 `http` 模式時，不合格的值會在啟動時停下並在記錄寫出原因；沒用到這個值時只寫 warning。以前不合格的值會讓 Headscale 等 120 秒後停下，現在直接說明原因。ngrok 付費方案的萬用字元網域或帶埠的寫法（例如 `:443`）也不收。
- MagicDNS 網域（`magic_dns_base_domain`）改用與 PaaS、Podman 相同的規則：只收英文字母、數字、`-` 與 `.`，至少兩段，每段 1–63 字、不以 `-` 開頭或結尾，總長最多 253，最後一段不能全是數字，結尾不加 `.`，大小寫不分；也不能等於 `server_url` 的主機名稱或是它的上層網域。剛改成不合格的值（或第一次啟動）會停下並說明原因；更新前就在用的值即使不合格，也只寫 warning、照舊使用，避免所有裝置改名。ngrok 網址落在 MagicDNS 網域底下時也會停下（原本只擋完全相同）。
- 設定項目、型別與預設值不變。

## 0.1.8 (2026-12-25)

- 修正：記錄等級選 `warn` 時 add-on 起不來（`FATAL: Unknown log_level: warn`）。現在 `warn` 正常生效，Headscale 用 `warn`。
- 修正：記錄等級 `trace` 會把機密寫進記錄：add-on 啟動程序（bashio）會印出整份設定（含 ngrok Authtoken），Headscale 本身的 trace 會在裝置用 pre-auth key 登入時把 key 原文寫進記錄。記錄等級改成與 PaaS、Podman 相同的 `debug`、`info`、`warn`、`error`；設定頁仍列出 `trace`，只是讓已存 `trace` 的設定升級後照常啟動（Supervisor 遇到已存的值不在選項裡會拒絕啟動），實際以 `debug` 執行、寫 warning，並把設定頁改成 `debug`。
- IPv4／IPv6 網段改成只在第一次啟動時使用，與 PaaS、Podman 相同：Headscale 建立資料庫後，在設定頁修改不會套用，啟動時改回原值並寫 warning。已安裝的 add-on 升級後沿用目前實際使用的網段。
- IPv4／IPv6 網段加上與 PaaS 相同的格式檢查：IPv4 要在 `100.64.0.0/10` 之內、最多 `/24`；IPv6 要在 `fd7a:115c:a1e0::/48` 之內、最多 `/120`；IPv4 各段不能有前導 0（`100.100.00.0/16` 不收，與 PaaS 相同）。只在第一次啟動（Headscale 建立資料庫之前）檢查：格式不對會停下並在記錄寫出正確寫法（例如 `100.100.1.5/16` → `100.100.0.0/16`、`100.64.0.0/26` → 最多 `/24`）。設定頁的型別維持文字，已安裝的 add-on 即使用的是不合這個格式、但 Headscale 接受的網段（例如 `/26`），升級後照常啟動、沿用原網段。
- 產生設定後刪除暫存的 `/tmp/options.json`。

## 0.1.7 (2026-12-16)

- 繁中設定頁將「MagicDNS 尾綴」改稱「MagicDNS 網域」，並同步更新相關說明和使用文件。預設值 `ts.local` 和 DNS 行為不變。

## 0.1.6 (2026-12-15)

- 繁中設定頁的四個欄位名稱與 Podman 和 PaaS 對齊，原有設定、預設值及連線方式都不變。
  - 「Log 等級」改為「記錄等級」。
  - 「啟用 ngrok 對外入口」改為「對外 VPN 登入網址（ngrok）」，仍是開關。
  - 「ngrok authtoken」改為「ngrok Authtoken」，啟用 ngrok 時仍須填寫。
  - 「ngrok 固定網域」改為「ngrok 網域（選填）」，僅 HTTP 模式會使用這個欄位。

## 0.1.5 (2026-12-09)

- 新增三個設定，與 PaaS 的「VPN 控制台（Headscale）」、Podman 套件相同（名稱、選項與寫進 Headscale 設定的值都一樣），重新啟動 add-on 後生效：
  - **MagicDNS**（`magic_dns`，預設開啟）：關閉後裝置只能用 `100.x` 位址互連。
  - **DNS 伺服器**（`dns_nameservers`）：`cloudflare`（預設）、`google`、`quad9`，各寫入兩組 IPv4 與兩組 IPv6。注意：0.1.4 以前固定推給裝置的是 1.1.1.1 與 8.8.8.8，升級後預設改成 Cloudflare 一組（1.1.1.1、1.0.0.1 與 IPv6）；要用 Google 請選 `google`。
  - **裝置登入有效期**（`node_expiry`）：`0`（預設，永不過期，與之前相同）、`90d`、`180d`、`365d`。只影響之後新登入或重新登入的裝置。
- 設定頁補上這三個欄位的英文、繁體中文說明；DOCS 的設定表同步更新。
- CI 在建好的映像裡用 tempio 產生各種選項組合的 Headscale 設定，並以 `headscale configtest` 驗證。

## 0.1.4 (2026-11-23)

- 修復停止 add-on 時一律等 10 秒後被強制結束（exit 137）的問題。未啟用 ngrok（預設）時，ngrok 服務啟動後就自行結束，s6 一直等它變成執行中，啟動程序永遠沒完成，停止時也無法正常收尾，Headscale 的 SQLite 每次都被強制中斷。現在 ngrok 停用時服務保持閒置，啟動能完成，停止會正常結束各服務。啟用 ngrok 時行為不變。
- 新增 s6 服務測試：檢查啟動能完成、停止不被強制結束，並在 CI 建置前執行。

## 0.1.3 (2026-11-11)

- 修復 Headplane ACL 頁在伺服器端渲染時載入僅供瀏覽器使用的編輯器，造成頁面偶發 HTTP 500。從固定的 Headplane 0.7.1 原始提交重建介面，編輯器等瀏覽器載入後再啟用；管理入口及既有資料路徑維持不變。
- 升級驗證新增經 HA Ingress 登入後連續讀取 ACL 頁五次的檢查。

## 0.1.2 (2026-11-11)

- Headplane 複製的裝置配對指令現在使用對裝置可達的 Headscale 網址；啟用 ngrok 時會帶入實際 tunnel URL，不再顯示容器內的 `127.0.0.1:8080`。

## 0.1.1 (2026-11-11)

- 與 PaaS 對齊 Headscale v0.29.4、Headplane v0.7.1；維持既有 HA Ingress、資料路徑與備份方式。
- 補上 Headplane 選歸屬者、產生單次 pre-auth key，以及 Woow Tailscale 0.1.5+ 在 HA 設定頁貼 key 的 GUI 配對說明。
- 更新繁體中文設定說明：補齊 ngrok 欄位，移除已不存在的 `headplane_enabled` 舊欄位。

## 0.1.0 (2026-08-07)

初版釋出（Supervisor 本地 build，`amd64` / `aarch64`）。

### Added

- **Headscale v0.29.3**（官方 .deb 安裝）— 自架 Tailscale control plane：公共 DERP（`controlplane.tailscale.com/derpmap/default`）、SQLite（WAL）、ACL policy file 模式、MagicDNS（`magic_dns_base_domain` 可設定）、`logtail` 停用。
- **Headplane v0.7.0**（自 `ghcr.io/tale/headplane:0.7.0` 移植）管理介面：**HA Ingress 唯一入口**（sidebar「Headscale VPN」，nginx shim + 自動登入，免貼 API key）；GUI 不開任何 host port（ingress-only 安全模型）。同容器 `proc` 整合（SIGHUP 熱 reload 設定）。
- **選配 ngrok tunnel service**：`ngrok_authtoken` 填入即用；`http`（HTTPS tunnel，`ngrok_domain` 可固定網域）與 `tcp`（raw passthrough，測試用）兩模式；public URL 自動注入 `server_url`，最終 login-server URL 於 log 大字輸出。
- Port 佈局：`8080/tcp → 28080`（control plane，唯一需曝露）；`9090/tcp`（metrics）與 `50443/tcp`（gRPC remote CLI）預設停用；`3000` 為 ingress-only、不進 ports。
- 儲存映射：`addon_config → /etc/headscale`（設定 + `dns_records.json` 熱更新 DNS 紀錄）、`data → /var/lib/headscale`（noise key、SQLite、API key、cookie secret 全收於此 → **HA backup 還原＝整組 VPN 復活**）。
- 啟動自動化（s6-overlay）：tempio render 設定檔、`server_url` hostname ≠ `magic_dns_base_domain` 啟動檢查（含子網域）、`create_default_user` 自動建 `default` 使用者（idempotent）、自動產 Headplane API key（效期 3650 天）與 cookie secret。
- 選項集合：`server_url`、`log_level`、`ipv4_prefix`、`ipv6_prefix`、`magic_dns_base_domain`、`create_default_user`、`ngrok_enabled`、`ngrok_authtoken`、`ngrok_mode`、`ngrok_domain`。
- 安全：nginx ingress shim 以 `allow 172.30.32.2; deny all;` 鎖定來源，`/_ha_key` 只能經 HA Ingress proxy 到達；apparmor profile 涵蓋 headscale/headplane/nginx/ngrok/nodejs。
- 文件：DOCS.md（zh-TW）含架構圖、port 分層、兩條曝露路徑教學（Woow_ha_nginxpm 反代 / 內建 ngrok）、裝置註冊流程、Cloudflare Tunnel 不可用說明、備份還原、troubleshooting。

### Known limitations

- Control plane（28080）不能走 HA Ingress 或 Cloudflare Tunnel（TS2021 `Upgrade` header 會被剥除）；曝露請走反代（Upgrade passthrough）或 ngrok。
- 無 OIDC 選項（規劃於後續版本接 OpenClaw）。
- ⚠️ **維護注意**：ingress shim 的 sed / sub_filter 重寫規則與 Headplane 0.7.0 build 產物**版本綁定**——任何 Headplane 版本 bump 必須連同 ingress 介面整組回歸驗收（逐頁 Machines / Users / DNS / ACL / Settings，確認 client-side 換頁不逃出 ingress 路徑、assets 無 404、無 double-prefix）。

### Credits

- 服務組裝版型：[AlessioBazzanella/homeassistant-headscale-addon](https://github.com/AlessioBazzanella/homeassistant-headscale-addon)（MIT）
- Ingress shim 與自動登入：[yuriy1337/headscale-ha](https://github.com/yuriy1337/headscale-ha)
- 設定基準與曝露實測：[WOOWTECH/Woow_vpn_headscale_package](https://github.com/WOOWTECH/Woow_vpn_headscale_package)（podman 分支 / docs）
