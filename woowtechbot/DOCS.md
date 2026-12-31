# woowtechbot 使用說明

woowtechbot 基於 OpenMausBot 開源專案，把 AI 團隊、Claude Code／Codex／OpenAI 相容模型、瀏覽器與文件工具包成一個 Home Assistant 外掛。資料都存在這台 Home Assistant 上。

## 第一次使用

1. 安裝後直接按「啟動」。所有欄位都是選填（0.1.9 起），什麼都不填也能啟動並從側邊欄使用。
2. 從側邊欄開啟 woowtechbot。第一次會進入管理員配對頁：外掛先用你目前的 Home Assistant 登入向 HA 確認是管理員，再產生一次性的瀏覽器配對碼。沒填首位管理員 email 時，用這個配對碼登入的 HA 管理員就是 woowtechbot 管理員。
3. 進入 woowtechbot 後，在畫面上用你自己的 Claude 或 ChatGPT 帳號登入。登入在官方網站完成，外掛看不到密碼。
4. 要讓手機 App 連線，填 **手機可連線的服務網址**（`public_url`）：這台外掛的區網、VPN 或 HTTPS 獨立入口，例如經 Cloudflare Tunnel 轉到 8080/tcp 的網址。不能用 Home Assistant 側邊欄（Ingress）的臨時網址。

## 設定

每個欄位的說明也顯示在「設定」分頁。打開「顯示未使用的選填設定」才看得到沒有預設值的選填欄位。

### 基本

- **Home Assistant 網址**（`ingress_origin`，選填）：你開啟 Home Assistant 的完整來源網址，不含路徑與結尾斜線，例如 `https://ha.example.com`。留空時自動判斷：使用瀏覽器目前開啟的 HA 網址，管理員身分向同一台 HA 的內部位址確認。只有 HA 自己設了 SSL 憑證直接加密、前面有會改寫主機名稱的反向代理，或要用「發布網站的獨立網址」時才需要填。格式不對時改用自動判斷。
- **手機可連線的服務網址**（`public_url`，選填）：見上方第 4 步。沒填時瀏覽器照樣可用，手機 App 配對會提示先填。使用 HTTPS 時會啟用「發布網站」（bot 發表的靜態頁面）。
- **首位管理員 email**（`first_admin_email`，選填）：只在還沒有管理員時建立第一位管理員，之後請在 woowtechbot 裡管理成員。填信箱不會自動寄信。沒填時，從 HA 配對頁用一次性配對碼登入的 HA 管理員就是管理員。

### 開關打開但欄位沒填或填錯

Android 推播、公司登入信代寄（含 Cloudflare Access）、模型輸出上限閘道、Odoo MCP 私密網址、發布網站的獨立網址等功能，開關打開或填了一部分、但必要欄位沒填或格式不對時，外掛照樣啟動，只是那一項先不啟用：日誌寫一行 `settings: <欄位> is off: …`，HA 側邊欄的配對頁會顯示「XX 未啟用：缺少／格式不對 …」。日誌與頁面都不會出現權杖、密碼或私密網址的內容。補好設定後重新啟動外掛即可。

### 伺服器（與 PaaS、Podman 版相同的設定）

- **伺服器名稱**（`server_name`，選填）：手機 App 與登入頁顯示的名稱，最多 64 字；同時用 PaaS、Podman 或多台 Home Assistant 時，用它分辨是哪一台。留空時是 `woowtechbot`。
- **同時任務數**（`turns_max_running`，選填，1–64）：同時執行的對話回合上限。留空時由 OpenMausBot 依主機記憶體自動決定（auto）；PaaS 預設 5、Podman 預設 3。記憶體較小的主機可以調低。
- **時區**（`timezone`，選填）：伺服器的時區（IANA 名稱），影響排程與時間顯示，例如 `Asia/Taipei`、`Asia/Tokyo`、`Asia/Shanghai`、`Asia/Hong_Kong`、`America/New_York`、`America/Los_Angeles`、`Europe/London`、`UTC`。留空時跟隨 Home Assistant 的系統時區；格式不對時會忽略並寫入日誌。

這三項改了之後要重新啟動外掛才生效。不合法的值不會讓外掛停止，只會略過並在日誌寫一行 `settings:` 開頭的警告。

### 模型

- 模型帳號與金鑰都在 woowtechbot 的應用設定裡設定，不填在外掛選項。
- **OpenAI 相容模型輸出上限**（`llm_gw_max_tokens`，預設 32000）：直接連模型與選用閘道都會使用，避免長回覆在 4096 tokens 被截斷。
- **啟用模型輸出上限閘道**（`llm_gw_enabled`）與 **模型服務網址**（`llm_gw_upstream`）：只有模型服務需要請求正規化時才用。啟用後在應用的模型設定改用 `http://127.0.0.1:8092/v1`。

### 登入信（選填）

`signin_relay_url`、`signin_relay_token` 可以接公司的登入信代寄服務；代寄網址另受 Cloudflare Access 保護時，再成對填 `signin_access_client_id`、`signin_access_client_secret`。沒有設定寄信時仍可用配對碼登入，外掛不會改用上游的帳號服務寄信。

### 發布網站（選填）

**發布網站的獨立網址**（`published_url`）：與 woowtechbot、Home Assistant 不同主機名稱的 HTTPS 網址，轉送到外掛的 8081/tcp。發布的網站只能讀取，不提供登入或管理 API。

### Android 推播（選填）

`android_push_enabled`、`android_push_relay_url`、`android_push_credential`：Android 直裝版的離線推播，預設關閉，需要這個安裝專屬的中繼與權杖。一般連線中的通知不需要它。

### Odoo MCP（選填）

`apporo_odoo_mcp_url`、`woow_prod_odoo_mcp_url`：只接受專用的 HTTPS `/private_…/mcp` 網址。外掛在本機建立唯讀閘道，bot 拿不到原始網址，寫入與未列入允許清單的方法會在送出前被拒絕。

## 連接埠

| 連接埠 | 預設對外埠 | 用途 |
| --- | --- | --- |
| 8080/tcp | 18799 | 手機 App／瀏覽器的 HTTP 入口，請在可信區網或 VPN 使用，或經 Cloudflare Tunnel 等 HTTPS 入口轉送 |
| 8081/tcp | 關閉 | 發布網站的唯讀入口，搭配 `published_url` 使用 |

Home Assistant 側邊欄經 Ingress 連到外掛，不需要開對外埠。

## 資料與備份

`/data` 保存應用資料、對話與模型登入狀態。Supervisor 使用冷備份（備份時外掛會先停止），備份的內容就是整個 `/data` 加上外掛選項；外掛沒有掛載其他資料夾。備份內含登入憑證與外掛選項裡的秘密，請妥善保護。還原時 Supervisor 會把外掛連同備份當時的版本與資料一起放回；請使用對應的版本，不要用舊映像直接開新資料。

### 從 0.1.13 更新到 0.1.14

核心仍是 OpenMausBot 0.1.219，資料不會轉換，不用重新設定。0.1.14 修正客人對話（Bot API、LINE）的兩件事：機器人用「OpenAI 相容」這類聊天引擎時，正常的回覆不再被換成「目前無法回覆」，模型的思考內容也不會再被當成答案送給客人；客人的對話不再進機器人的記憶。更新後請檢查一次那支機器人的記憶，把舊版寫進去、來源是 `LINE · …` 的行和不該給客人知道的內容刪掉。

### 從 0.1.12 更新到 0.1.13

核心仍是 OpenMausBot 0.1.219，資料不會轉換，不用重新設定。0.1.13 是安全修正：機器人使用 Codex 時，客人的對話（Bot API、LINE）以前會啟動你在 Codex 設定檔裡加的外接工具，現在不會了，也不帶你的 Codex 鉤子、個人技能和記憶；你自己的對話不變。有用 Codex 當引擎、又開了 Bot API 或 LINE 的請更新。

### 從 0.1.11 更新到 0.1.12

核心仍是 OpenMausBot 0.1.219，資料不會轉換；已連線的 LINE 帳號不用重新設定。0.1.12 修正 LINE 頻道的一個安全問題（客人的訊息可能讓機器人停在等你核准的卡上，占住同時對話的名額），有連接 LINE 的請更新。更新後機器人不會替 LINE 的客人上網搜尋或讀寫檔案。

### 從 0.1.10 更新到 0.1.11

核心仍是 OpenMausBot 0.1.219，資料不會轉換；已連線的 LINE 帳號不用重新設定。更新後請在 LINE 卡片按一次「重新檢查」，推播的每月／每日計數就會改用你所在的時區。

### 從 0.1.9 更新到 0.1.10

核心仍是 OpenMausBot 0.1.219，資料不會轉換，原本的設定都不用改。0.1.10 新增 LINE 頻道（見下方「讓機器人回答 LINE 官方帳號的客人」）；沒有連接 LINE 的機器人，行為和 0.1.9 相同。

### 從 0.1.8 更新到 0.1.9

核心仍是 OpenMausBot 0.1.219，資料不會轉換。0.1.9 起所有選項都是選填：原本填好的值照舊有效；沒填或填錯的選項不會再讓外掛停止：開關類的設定（例如 Android 推播、模型輸出上限閘道）會關掉那一項，並在日誌與 HA 配對頁寫明原因；Home Assistant 網址填錯改用自動判斷，手機可連線的服務網址填錯當作沒填。仍建議更新前建立備份。

### 從 0.1.7 更新到 0.1.8（OpenMausBot 0.1.219）

上游 0.1.219 沿用 0.1.207 的資料格式，這次更新不會轉換資料，也不會印出資料格式說明。仍建議更新前建立備份：退回 0.1.7 還沒有在實機驗證過，還原更新前的備份是最可靠的退路。

### 更新到以 OpenMausBot 0.1.207 為基礎的版本：沒有退回的路

這個版本第一次啟動時，會把 `/data/.openmausbot` 轉成新的資料格式，外掛日誌會在啟動前先印出說明（英文與繁體中文各一行，只在資料來自舊版時印）。以 OpenMausBot 0.1.169 為基礎的舊版外掛讀不了新格式，會直接拒絕啟動，所以更新之後，只重新安裝舊版是退不回去的：唯一的退路是更新前做的備份。

更新前請先建立完整備份：更新時選擇「更新前先備份」，或到「設定 → 系統 → 備份」手動建立。需要退回時還原那份備份，外掛會回到舊版和舊資料；更新之後新增的對話與檔案不會在還原後保留。

## 系統需求

- amd64（x86-64）：建議 4 GB 記憶體以上，磁碟約 10 GB 可用。
- aarch64（Raspberry Pi 4／5 等）：建議 8 GB 記憶體的 Pi，磁碟約 10 GB 可用；4 GB 能跑，但同機其他外掛一多會吃緊。

Home Assistant 會依主機 CPU 自動下載對應的映像，不必自己挑。

## 授權

程式碼使用 Apache-2.0，保留上游 OpenMausBot（https://github.com/milind-soni/OpenMausBot）的 LICENSE 與 NOTICE；本專案不代表上游背書。

不是開源軟體的部分不在這個授權範圍內：Claude 引擎使用 Anthropic 的 Claude Code 與 Claude Agent SDK，依 Anthropic 的條款使用。Grok Build 引擎需要 Cursor 的專有 SDK（`@cursor/sdk`），映像不收錄，所以介面裡的 Grok Build 會顯示無法使用。

## 讓機器人回答 LINE 官方帳號的客人

0.1.10 起，每個機器人可以連接一個 LINE 官方帳號，客人在 LINE 傳來的文字由這個機器人回答。

1. 先確認 `public_url` 已填一個 LINE 連得到的 **https** 網址（例如 Cloudflare Tunnel），而且 `/hooks/` 路徑能從網際網路連入。
2. 在 [LINE Official Account Manager](https://manager.line.biz/) 開啟帳號 →「設定」→「Messaging API」，啟用後複製 **Channel ID** 與 **Channel secret**。
3. 在 woowtechbot 點機器人頭像 → 齒輪 →「連線」，在 **LINE** 卡片貼上兩個值，按「連線」。
4. 按卡片上的「開啟 LINE 的回應設定」，把「Webhook」打開、「自動回應訊息」關閉，再回卡片按「重新檢查」。看到「LINE 連得到這個機器人」就完成了。

要知道的事：

- 客人的訊息和 Bot API 的呼叫一樣處理：機器人根據自己的指示和記憶回答，不會上網搜尋，讀不到你的檔案，也不能使用你的應用程式或執行指令；需要你核准的動作在 LINE 對話裡一律自動拒絕（0.1.12 起）。指示與記憶裡的內容，每位客人都問得到。
- 只回一對一的文字訊息；群組不回。這一版沒有轉真人客服。
- 回答超過約一分鐘時，預設請客人再傳一次；可在卡片改成用推播補送（計入 LINE 帳號每月訊息則數）。
- 一個 LINE 帳號只能接一個機器人，也只有一個 Webhook 網址。帳號原本已接到別的服務（例如 Odoo 的 LINE 模組）時，卡片會顯示目前送到哪個主機，按「改由這個機器人接」才會改接；中斷連線時可以把 Webhook 還回去。
- 推播上限：每個帳號每月 200 則（可在卡片上改）、每位客人每天 20 則；月和日照連線者的時區計算，一次推播算 1 則。
- 你在客人的對話裡輸入的內容不會傳到 LINE，但機器人讀得到，之後可能會告訴那位客人。
- **Home Assistant 的外掛備份含有 LINE 的 Channel secret**（備份是整個 `/data`，加密檔和金鑰都在裡面），請妥善保管。還原或搬到另一台主機前，先在舊的那台中斷連線，不要讓兩台同時接同一個帳號。
