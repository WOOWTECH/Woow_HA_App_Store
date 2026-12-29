# Woow EMQX - Home Assistant Add-on

[EMQX](https://www.emqx.io/) 是一個開源的高效能 MQTT 訊息代理伺服器，
支援大規模 IoT 設備的事件串流處理。可作為 Mosquitto MQTT Add-on 的進階替代方案。

此 Add-on 為 WOOWTECH 基於 [hassio-addons/addon-emqx](https://github.com/hassio-addons/addon-emqx) 的 Fork 版本。

## 版本說明

- **Add-on 版本**：5.9.4（Home Assistant 顯示的版本）
- **EMQX Broker 版本**：5.8.9

EMQX 5.8.9 是最後一個 Apache-2.0 開源版本；EMQX 5.9 以後（含 6.x）改為
Business Source License 企業版，不允許內嵌出貨，因此本 Add-on 固定使用 5.8.x。
Add-on 版號 5.9.x 只代表 Add-on 本身的改版，不是 EMQX 5.9。

## 安裝說明

1. 安裝 **Woow EMQX** Add-on
2. 啟動 Add-on
3. 檢查記錄檔確認啟動成功
4. 開啟 Web UI
5. 使用預設帳號登入：使用者名稱 `admin`，密碼 `public`，**登入後立刻修改密碼**
6. **務必先設定 MQTT 驗證**：前往「Access Control」→「Authentication」

## 安全性提醒（請務必閱讀）

- **預設允許匿名 MQTT**：尚未建立任何驗證機制前，任何連得到連接埠 1883／8083／8084／8883
  的用戶端都能**不需帳密**連線、發佈與訂閱所有主題。本 Add-on 使用主機網路，
  這些連接埠直接開在 Home Assistant 主機上，同一個區網的任何裝置都連得到。
- **Dashboard 預設帳密 `admin` / `public`**：這是公開的預設值，第一次登入後請立刻修改
  （右上角使用者選單 →「修改密碼」，或「System」→「Users」）。Dashboard（18083）
  也直接開在主機上，區網內可直接存取 `http://<HA 主機 IP>:18083`。
- **ngrok 對外連線必須驗證**：`ngrok_enabled: true` 時，外掛把一個只聽本機的專用監聽埠
  （`127.0.0.1:11883`）經 ngrok 公開到網際網路，區網的 1883 不受影響。經 ngrok 連入的用戶端
  一定要用 MQTT 帳密登入：EMQX 還沒啟用驗證（下方步驟）前通道不會開通，記錄檔會說明原因。
  PROXY protocol 讓 EMQX 看到每個用戶端的真實來源位址，本機（`127.0.0.1`）的內建權限不會套到
  它們身上。詳見「ngrok TCP 通道」。

### 在 Dashboard 開啟 MQTT 驗證

1. 開啟 Web UI，前往 **Access Control** → **Authentication**
2. 點擊 **Create**，選擇 **Password-Based** → **Built-in Database**，完成建立
3. 在剛建立的驗證器中點 **Users**，新增 MQTT 使用者帳號與密碼
4. 確認驗證器狀態為啟用；之後沒有正確帳密的用戶端會被拒絕連線
5. 更新 Home Assistant MQTT 整合、Zigbee2MQTT 與其他設備的帳號密碼
6. （選用）在 **Access Control** → **Authorization** 設定主題存取權限（ACL）

建立的驗證器會套用到所有監聽埠，區網的 1883 從此也要帳密（第 5 步）。若只想讓 ngrok 連線驗證、
區網維持匿名（不建議），可在 `env_vars` 加 `EMQX_LISTENERS__TCP__DEFAULT__ENABLE_AUTHN`，值填 `false`
（其他監聽埠同理）；ngrok 的專用監聽埠不受這個設定影響。

## 首次登入

- **使用者名稱**: `admin`
- **密碼**: `public`（登入後請立刻修改）
- **請務必在設定 MQTT 用戶端之前，先設定驗證機制**

## 連線設定

本 Add-on 使用主機網路（host network），EMQX 直接在 Home Assistant 主機上監聽
1883 等連接埠（預設值；可用 `env_vars` 改，見「與 Mosquitto Add-on 同時運行」），**沒有** `a0d7b954-emqx` 或 `core-mosquitto` 這類 Add-on 主機名稱
（`a0d7b954-emqx` 是社群版 Add-on 的名稱，不適用於本 Add-on）。

### 連接埠

使用主機網路，所以 Add-on 頁面沒有「網路」區塊，不能在那裡改連接埠；下列預設值要改時用
`env_vars`（例如 `EMQX_LISTENERS__TCP__DEFAULT__BIND`，見「與 Mosquitto Add-on 同時運行」）。

| 連接埠 | 用途 |
|--------|------|
| 1883 | MQTT |
| 8883 | MQTT over SSL/TLS |
| 8083 | MQTT over WebSocket |
| 8084 | MQTT over 安全 WebSocket（WSS） |
| 18083 | EMQX Dashboard（Web UI；Home Assistant 側邊欄經 Ingress 開的也是它） |

開啟 ngrok 時，外掛另開只聽本機的 `127.0.0.1:11883`（Dashboard 的 Listeners 裡叫 `tcp:ngrok`）
給 ngrok 通道專用：區網連不到，也不能用 `env_vars` 改，見「ngrok TCP 通道」。

### Home Assistant MQTT 整合
- **Broker 主機**: `localhost`（或 `127.0.0.1`、`homeassistant`）
- **連接埠**: `1883`（MQTT）或 `8883`（MQTT over SSL/TLS）；listener 移過連接埠時用移過的那個

### 其他 Add-on（例如 Zigbee2MQTT）
- **Broker 主機**: `homeassistant`（或 `172.30.32.1`）——**不要**填 `localhost`，
  一般 Add-on 有自己的網路，`localhost` 指的是它自己
- **連接埠**: `1883`

### 外部設備連線
- **Broker 主機**: Home Assistant 主機的 IP 位址
- **連接埠**: `1883`（MQTT）或 `8883`（MQTT over SSL/TLS）

## 設定說明

大部分設定可透過 Web UI（EMQX Dashboard）完成。
進階設定可透過環境變數進行：

```yaml
env_vars:
  - name: EMQX_LISTENERS__TCP__DEFAULT__MAX_CONNECTIONS
    value: "100000"
```

僅接受以 `EMQX_` 開頭的環境變數。記錄檔只會印出變數名稱，不會印出值。

注意：
- **不要隨意設定 `EMQX_NODE__NAME`**。EMQX 的資料庫以節點名稱命名，改名後會開到空的資料庫
  （帳號、驗證、ACL、規則都會「消失」，舊資料仍留在磁碟上）。節點名稱已固定記錄在
  `/data/emqx/node.name`，不會因 Home Assistant 主機改名而改變。
- 若把 Dashboard 改成只監聽 127.0.0.1（`EMQX_DASHBOARD__LISTENERS__HTTP__BIND`），
  Supervisor 的 watchdog 將無法檢查 `/api/v5/status`，Add-on 會被判定異常而重啟。
完整環境變數參考：https://www.emqx.io/docs/en/v5.0/admin/cfg.html

## 與 Mosquitto Add-on 同時運行

Mosquitto Add-on 發布 1883、1884（WebSocket）、8883、8884。EMQX 預設使用 1883、8883、8083、8084，
所以要兩個同時跑，用 `env_vars` 把 EMQX 的 MQTT TCP listener 移到別的連接埠、並關掉它的 SSL listener：

```yaml
env_vars:
  - name: EMQX_LISTENERS__TCP__DEFAULT__BIND
    value: "1885"
  - name: EMQX_LISTENERS__SSL__DEFAULT__ENABLE
    value: "false"
```

- 不要用 1884：那是 Mosquitto 的 MQTT over WebSocket。
- 8083（WebSocket）、8084（WSS）、18083（Dashboard）不受影響，可照常使用。
- 這時 MQTT client 要連 EMQX 就用 1885；Home Assistant 的 MQTT 整合自動發現的是 Mosquitto
  （EMQX 不向 Supervisor 註冊 mqtt 服務）。
- `bind` 可以只寫連接埠（`1885`，與 EMQX 預設值同一種寫法），也可以寫 `0.0.0.0:1885`。
- 環境變數優先於 Dashboard 的設定：在 Dashboard 改這個 listener 的連接埠，重啟後會回到 `env_vars` 的值。
- ngrok 通道不受影響：它走自己的專用監聽埠（見下方）。

## ngrok TCP 通道（選用）

可透過你自己的 ngrok 帳號，把原生 MQTT 開成公開的 TCP 位址，公開網址會印在 Add-on Log：

```yaml
ngrok_enabled: true
ngrok_authtoken: "<你的 ngrok authtoken>"
ngrok_tcp_addr: ""
ngrok_proxy_protocol: true
```

- `ngrok_enabled`：設為 `true` 以啟用（預設 `false`）。通道轉發的是外掛另開、只聽本機的 EMQX 監聽埠 `127.0.0.1:11883`（Dashboard 的 Listeners 裡叫 `tcp:ngrok`），不是區網的 1883；用 `env_vars` 搬動 1883 也不影響通道
- `ngrok_authtoken`：ngrok 帳號的 authtoken（啟用 ngrok 時必填）
- `ngrok_tcp_addr`：可選，ngrok 保留的 TCP 位址（主機:埠）以取得固定的公開端點；留空則由 ngrok 自動指派臨時位址
- `ngrok_proxy_protocol`：對外 MQTT 傳遞真實來源位址（PROXY protocol），預設 `true`。開啟時 EMQX 看得到每個 ngrok 用戶端的真實來源位址（可依 IP 封鎖、辨識裝置）。ngrok 舊版（legacy）或免費帳號不允許 PROXY protocol，記錄檔會顯示 `ERR_NGROK_9014`：請升級 ngrok 付費方案。關閉時本外掛**不開通道**：沒有真實位址，經 ngrok 連入的用戶端在 EMQX 看來都是本機 `127.0.0.1`，會套用 EMQX 內建給本機的權限（所有主題）

經 ngrok 連入一定要驗證：
- 專用監聽埠拒絕沒有帳號的用戶端，帳密由 EMQX 的驗證器檢查。開啟 ngrok 前，先照「在 Dashboard 開啟 MQTT 驗證」建立驗證器並新增使用者。
- 開通道前，外掛從本機用「沒有帳號」與「隨機帳密」各試連一次這個監聽埠，兩次都被 EMQX 以帳密錯誤或未授權（MQTT 回應代碼 4、5）拒絕才啟動 ngrok；其他結果（連得進去、其他拒絕代碼、沒有回應或逾時）一律不開通道，記錄檔說明原因並每分鐘再檢查，設好驗證後不必重新啟動就會自動開通。
- 通道開著時每 30 秒再檢查一次；結果不符上述條件時（例如驗證被關掉或刪掉）在那次檢查就停止通道，所以最多約 30 秒。這些檢查會在 EMQX 的記錄裡留下登入失敗的紀錄（EMQX 會合併重複的這類記錄），屬正常。
- 已驗證的帳號在 EMQX 預設的授權規則下仍可訂閱大部分主題；要依帳號限制，請在 Access Control → Authorization 設定。

注意：
- 8083（MQTT over WebSocket）不在 ngrok 範圍內，請改用 Cloudflare Tunnel
- TCP 位址穩定性：ngrok 自動指派的 TCP 位址在每次重啟後都可能改變；
  若需要重啟後仍維持固定的端口，請在 ngrok 帳號中設定保留的 TCP address 並填入 `ngrok_tcp_addr`

## 在備份時匯出 PaaS 要還原的保留訊息

在 Add-on 設定填寫 `portable_retained`。每筆填入完整主題及已審查 payload 原始位元組的 SHA-256。請保留這份已審查的主題與摘要清單，PaaS 還原時會用它核對備份內容。

- 主題使用英數、底線、連字號和斜線分段，最多 200 字元。每次最多 128 個不同主題。
- 支援 QoS 1、無到期設定、無 MQTT 5 屬性的非空 payload。單筆上限 64 KiB，合計上限 1 MiB。
- 儲存設定後即可在 Home Assistant 建立包含 EMQX 的備份，不必先重新啟動 Add-on：備份時讀的是目前已儲存的清單。Supervisor 會呼叫 Add-on 核對並匯出這批訊息，備份流程結束後會清除匯出暫存。缺資料或摘要變動時，該次 EMQX 備份會回報失敗。
- 保留訊息存在 `/data` 的磁碟上，重新啟動或更新 Add-on 後仍在（5.9.6 起）。從 5.9.5 或更早的版本更新到 5.9.6 時，舊版只放在記憶體的保留訊息不會保留，更新後要等裝置重新發佈一次才能備份。
- 若在 `env_vars` 把 `EMQX_RETAINER__BACKEND__STORAGE_TYPE` 設成 `ram`：切換的那次重新啟動會保留現有訊息，之後再重新啟動就會清空，要等裝置重新發佈才能備份。從 `ram` 改回磁碟時，當下記憶體裡的訊息不會保留。
- 保持清單為空可繼續一般 Home Assistant 備份。停止中的 Add-on 無法擷取執行中 broker 的保留訊息。

還原到 PaaS 時，選取新的隔離 EMQX 服務。已核對的 payload 會寫入新帳號的主題下。原有 broker 認證、連線設定與節點資料保留在 Home Assistant 備份。

## 已知問題

- 預設設定下無法與 Mosquitto Add-on 同時運行（兩者都用 1883、8883）；用 `env_vars` 移開後可以，見「與 Mosquitto Add-on 同時運行」
- EMQX 預設使用連接埠 1883、8083、8084、8883，可能與其他 Add-on 衝突
- WebRTC 整合（AlexxIT）可能會在連接埠 8083 產生衝突

## 節點名稱與 Erlang cookie

- `/data/emqx/node.name`：EMQX 節點名稱。既有安裝升級時沿用資料庫原本的名稱
  （例如 `emqx@homeassistant.local`），新安裝為 `emqx@127.0.0.1`。
- `/data/emqx/node.cookie`：每台安裝第一次啟動時隨機產生的 Erlang cookie（權限 600）。
  請勿外流；它保護 EMQX 的 Erlang 分散式連線埠。
- 兩者都在 `/data`，會隨 Add-on 備份一起備份與還原。
