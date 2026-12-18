# 原生手機閒置重連驗收

2026-11-22 使用者提供 Mika MCP 後，已取得實體 Android 裝置並完成下列原生驗收。這台設備是 **Pixel Tablet／Android 16（SDK 36）**，不是手機模擬器；裝置操作與畫面由使用者授權的 Mika 回報，另從 HA API 與實際附件檔案獨立核對。本機 ADB 先前沒有設備的結果，不再代表目前沒有可操作裝置。

## 最新續測狀態

11/22～23 原生附件專項另有[格式與上傳驗收](rc13-android-attachment-acceptance.md)：八格式本機下載大小／盲 SHA-512 全相符；PDF、DOCX、XLSX、PNG、WAV、MP4、ZIP 經 DocumentsUI → HA → 真模型驗證。ZIP 內 CSV 的模型加工結果亦完成原生附件卡保存／開啟；Google Camera 真快門暗圖上傳與 Pillow 尺寸／亮度核對通過。CSV 原生選檔拒絕及明亮物件／文字實拍的限制另列，後端 HTTP 測試不計為手機選檔通過。

同日使用者重新提供 MCP 後，裝置已解鎖、ready。在 **rc.13** 真實安裝版，Mika 已從既存連線選到 `bot.example.com`，讀回 HA 專用未知回覆，原生 UI 傳訊得到一則精確模型回覆；Settings 背景路徑返回後無須手動選回對話、重配對或手動重連。Android Chrome 的獨立發布頁也完成 module、相對 JSON、計算及草稿 reload／新分頁保存。見[rc.13 Android 續測與證據](rc13-android-mika-live-acceptance.md)。

稍早 rc.12 的 `mika_unlock_device` 曾回 `credential_configured=true`、`attempt_blocked=true`、仍鎖定；另有 Mika 自身模型額度不足。這些歷史失敗沒有改判，與 HA 內已完成的 [Codex 登入恢復](rc12-codex-live-acceptance.md)亦不同。本輪未呼叫 unlock，也未重做下列 rc.11 的附件、自然鎖定或 Wi-Fi 中斷測試。

## 實體 Android 基礎驗收

官方 [Google Play](https://play.google.com/store/apps/details?id=com.openmausbot.companion) 安裝的 `com.openmausbot.companion` 為 **2.0.0（20000）**，系統 installer 為 `com.android.vending`。使用原 `local_woowtechbot 0.1.7-rc.11` 與獨立 CF 入口；原容器未重啟、既有 bot 未變更。

| 項目 | 實際結果 |
| --- | --- |
| Mika 遠端解鎖 | 內建 `mika_unlock_device` 成功回 `unlocked`、`device_locked: false`、`ready: true`。也觀察到 `unsupported_keyguard`，在喚醒及稍後重試後成功；尚不能保證每次首次呼叫成功。沒有讀取、猜測或更改裝置密碼。 |
| 原生配對 | HTTPS 伺服器地址＋12 字元碼成功，HA 新增一個 `client` session。沒有 email、上游雲端登入或瀏覽器替代。 |
| 貼上配對連結 | 未通過：文字填入後「連線」仍未啟用，沒有明確錯誤。根因未確認；不把備用地址／碼成功計為此路徑成功。 |
| 真實聊天 | 原生 App 傳送一次指定識別字，Claude Haiku 回覆精確相同內容；HA 記錄間隔 5,856 ms，裝置端觀測窗口 19 秒。返回列表再開同一對話後仍可見。 |
| 背景返回 | 開啟 Android Settings，實測背景 58.15 秒，再返回原生 App；不需重配對，舊訊息仍在，新訊息再獲精確回覆。沒有監測背景全程連線，不能宣稱全程不中斷。 |
| 附件上傳／開啟 | 由平板 Downloads 選本次 28 bytes UTF-8 檔上傳，HA 檔案 SHA-256 符合預期，收到精確回覆；從原生訊息卡開啟 Android 一次性文字檢視，內容正確。未使用私人文件或整個儲存空間權限。 |
| 自然鎖定後恢復 | 沒有改動鎖屏設定，觀察到實際 keyguard 鎖定；在第一次嘗試解鎖前，鎖定觀察區間為 212.219 秒。HA 在鎖定期間向原測試對話產生指定回覆。解鎖返回後不需重配對或手動重連；手動切回原對話後，首次觀察即能讀到回覆，不需整理。再次從 App 傳訊，1,241 ms 收到精確回覆。 |
| 短暫 Wi-Fi 中斷 | 先用延遲 marker 證明背景命令能跨工具呼叫存活，再設恢復守衛與退出 trap。實際讀到 Wi-Fi 關閉，等待兩秒後重新啟用；最終 Wi-Fi 開啟且系統連通性 `VALIDATED`。原生 App 無須重配對、手動重連或整理，直接顯示原測試對話，968 ms 收到精確回覆。自有守衛／marker／紀錄已清理。 |

鎖定測試最初的 CLI 指令額外建立另一條測試對話；該次結果排除，之後明確指定原對話重做。App 先開到另一條測試對話，所以本輪不能證明解鎖後會自動回到原對話；也沒有分辨訊息在背景同步或開啟對話時取得。Mika 沒有可用的 Home／Power 操作，因此背景測試改開 Android Settings，鎖定測試等待原設定自然生效，沒有變更裝置安全設定。

Wi-Fi 守衛啟用命令雖回 0，但立即狀態讀值仍為 0；實際恢復依據是後續啟用及最終系統連通性，不以守衛 exit 0 宣稱網路恢復。沒有讀取 SSID，因此未獨立比對前後是否同一個網路。這台平板沒有偵測到行動網路功能，本輪不能驗證 Wi-Fi／行動網路切換。

上表第一輪未授予通知權限，其原始紀錄保持不變；詳見 [Android 實機證據](validation/native-android-acceptance-20261122.json)。同日通知補測見下節。相機掃描 QR 與 deep-link 啟動仍未驗證。

## 同日通知與配對頁補驗

Android 的 MausBot 專屬通知權限已開啟。再開「保持連線」後，背景 77 秒仍有常駐連線通知；真實模型回覆另外產生 finished 通知，文字符合預期。主線查驗同一 HA 通知由未讀變成已讀，沒有代呼叫已讀 API。

自然鎖定期間產生另一則模型回覆，解鎖後、開 App 前取得對應系統通知；原對話顯示精確回覆，等待 10 秒只有一則，回覆通知與摘要已移除、常駐通知仍在。通知的 `when` 早於解鎖，但 OS `postTime` 與鎖屏畫面未直接取得，不據此宣稱精確鎖屏投遞延遲。

點擊通知因 Mika 無法展開通知列仍未驗。問題通知已在 HA 建立真實待答卡；其後 Mika 解鎖回 `unlock_failed` 且 `attempt_blocked:true`，已停止自動重試，手機端選項仍待正常手動解鎖後驗證。未建立上游帳號或啟用 FCM。詳見[通知指南](android-notifications.md)與[獨立通知證據](validation/android-notifications-20261122.json)。

HA 配對頁手動欄位 [PR #7](https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on/pull/7) 已合併，以 UUID 臨時 HA 管理員完成真後端產碼／clipboard／取消／兌換與三個手機 viewport；產品檔僅替換在測試 Chromium 內，沒有變更實機映像。方法與限制見[配對頁真 HA 整合](pairing-ui-live-acceptance.md)，不能稱新版映像或原生掃碼已部署通過。

以下保留本日稍早的協定測試：當時本機 `adb devices` 與 REA `list_adb_devices` 都是空清單（REA 證據 `ev_918901348f6e963a9355f45cf00567b44b161a08a18dbc0c9e9dbb31a53ef1af`），當時尚無原生裝置結果。這些協定測試的 `nativeMobileAcceptance: NOT_TESTED` 不回填或改稱實機測試。

本文件與程式處理手機 session／SSE。受測環境為 `local_woowtechbot 0.1.7-rc.11`，已跨公開 Cloudflare（CF）入口完成真實 HA 的 protocol/server-side 驗收。Claude／Codex 登入及恢復結果見[模型驗收](engine-auth-recovery.md)。

## 固定上游契約

來源是唯讀的 OpenMausBot 上游複本（固定上游，不含本機修改），commit `b832de78c43c8d76e92d6f50fb1a8d33be364480`。

| 來源 | 可驗證的契約 |
| --- | --- |
| `server/index.ts:12588`、`packages/phone-protocol/src/pairing-code.ts` | 原生 `POST /api/pair` 接受 `credential`、`deviceName`、`pairRequestId`；回傳 bearer `token`、`device`、`serverName`。使用單次 `omb_pair_` credential，不能使用 cookie-only 瀏覽器登入邀請或既有使用者 token。 |
| `server/index.ts:12674`、`server/request-auth.ts:651` | `GET /api/auth/session` 提供 session id、label、scopes、期限、`via` 與 `environmentId`；原生路徑應為 `kind: session`、`via: bearer`。 |
| `server/index.ts:14581`、`server/sse-fanout.ts:46` | `/api/events` 的第一個 data frame 是 `hello`，含 `cursor` 與 `resumed`。預設 15 秒送無 event id 的 `ping`；comment keepalive 不能代替可見心跳證據。 |
| `server/index.ts:14603`、`server/host/sse-replay.ts` | `Last-Event-ID` 優先於 `?since=`。游標含每次啟動更換的 stream id；無效／其他啟動的游標回 `resumed: false`，由客戶端重新取快照。buffer 受 500 frames／8,000,000 chars 限制，且授權範圍可能影響 resume。 |
| `src/lib/live-events.ts` | Web 共用客戶端以 40 秒判斷過時，重試 500 ms 至 10 秒；focus／online／visibility 喚回時恢復。這份 repo 沒有手機 App 的 Kotlin／Swift 主程式，不能由 Web 行為推定原生背景生命週期已通過。 |
| `server/index.ts:12701`、`server/request-auth.ts:688` | logout 只撤銷目前 bearer 的 session；舊 token 再查 session／SSE 必須回 401 與上游的 expired-or-revoked 拒絕。 |

## 公開 HA 協定實測結果與執行方式

程式為 [scripts/test-phone-reconnect-live.mjs](../scripts/test-phone-reconnect-live.mjs)，需 Node.js 22+，不需安裝套件。2026-11-22 驗收執行者在主工作樹整合後，實際跨公開 CF 入口執行，結果為 **`PASS_PROTOCOL_ONLY`**、`evidenceClass: protocol/server-side`、`mode: live`。機器可讀來源保存於[公開 CF 協定證據](validation/remaining-ha-acceptance-20261122.json)的 `phone_protocol`，只保留脫敏結果。

| 項目 | 真實公開 HA 執行結果 |
| --- | --- |
| 公開端點與身分 | 健康檢查、匿名 session／SSE 拒絕、手機配對 wire 契約均通過；TLS 憑證驗證與預期 HA `environmentId` 比對為 true。 |
| 已連線閒置 | 實際觀察 **65,005 ms（65.005 秒）**，收到 **4 個 ping**，最大 ping 間隔 15,001 ms，之後主動關閉客戶端 socket。 |
| 斷線期間 | 實際 **45,020 ms（45.020 秒）**，期間發出請求數為 0。 |
| session 保存 | 斷線後 session id、bearer credential 與 scopes 均相同，HA identity 再次比對通過。 |
| header resume | `Last-Event-ID` 續接回 `resumed: true`，並優先於刻意衝突的 query 游標；重連後收到 1 個 ping。 |
| query resume | 僅用 `?since=` 續接回 `resumed: true`，重連後收到 1 個 ping。 |
| 其他 stream id 的游標 | 回 `resumed: false` 並收到 1 個 ping，符合要求重新取快照的 server 契約；未驗客戶端快照載入。 |
| session 撤銷 | `cleanup.status: CONFIRMED_REVOKED`；logout 已確認，舊 bearer 對 session 與 SSE 皆被拒，`recoveryRetained: false`。 |

本次結果的 **`nativeMobileAcceptance` 仍為 `NOT_TESTED`**。65 秒與 4 個 ping 證明公開 CF 路徑上的串流持續可用；45 秒斷線、resume 與撤銷證明 server 契約成立。執行者是 Node.js 協定程式，沒有原生 App／實體手機的鎖屏、背景暫停、OS 回收連線、secure storage、喚醒或 Wi-Fi／行動網路切換證據，不能延伸為手機生命週期通過。所有受測串流的 `sequencedEvents` 都是 0，也不能宣稱已驗證離線訊息補送或 exactly-once。

live 模式固定連到 `https://bot.example.com`，驗證 TLS 憑證、不跟隨 redirect，也不接受其他 origin、路徑、URL 帳密或任意 header。驗收執行者必須從已授權的 HA 本機／可信管道獨立取得 `environmentId`，避免只憑公開健康頁宣稱連到指定 HA。該值僅在記憶體比對，不輸出。此程式不驗證外掛版本；rc.11 的安裝證據由驗收執行者維護。

驗收執行者準備一個**專供本次測試、尚未使用的手機 credential**，以及尚不存在的 recovery 檔案路徑。程式自行產生 `ha-phone-reconnect-<UUID>` label 與交換 attempt id，只建立及撤銷自己的 session。不能傳入既有帳號 session；不需要 HA 登入密碼、MCP 私密網址或模型憑證。

JSON 輸入格式如下；尖括號為需替換的佔位符。輸入檔應放在權限 0700 的私人目錄並設為 0600，勿放進 repo 或 CI artifacts。

```json
{
  "mode": "live",
  "expectedEnvironmentId": "<從可信HA獨立取得的environmentId>",
  "pairingCredential": "omb_pair_<43個base64url字元>",
  "recoveryFile": "/absolute/private/phone-recovery.json"
}
```

用 stdin 執行，secret 不進 argv；也接受已設定好的 `PHONE_RECONNECT_INPUT_JSON` 環境變數。不讀取其他登入快取、dotenv、遠端憑證或裝置內容。live 模式不內建任何主機名稱：必須先設定 `BOT_ORIGIN`（受測 bot 的公開 https 來源，不含路徑、查詢或帳密），live 只會連這一個來源；未設定時程式以 `INPUT_BOT_ORIGIN_REQUIRED` 停止並在 stderr 說明。

```sh
BOT_ORIGIN=https://bot.example.com node scripts/test-phone-reconnect-live.mjs < /absolute/private/phone-input.json > /absolute/evidence/phone-protocol.json
```

預設觀察已連線閒置 65 秒（至少兩個 ping），主動 destroy 客戶端 socket 後，保持 45 秒完全不送請求，再用同一 bearer 檢查 session 與重連。live 模式 `idleMs` 最低 45000、`disconnectedMs` 最低 40000，liveness 固定 40000 ms；兩個閒置值上限一小時。`requestTimeoutMs` 預設 15000、範圍 1000–60000。每 30 秒 stderr 只輸出固定 stage 的 JSON 進度；stdout 只有一個脫敏 JSON 結果。

驗證範圍為：

1. 公開健康端點可達，匿名 session 與 SSE 被拒。
2. 真正的 `/api/pair` 回應與 native bearer session 契約成立，且 `environmentId` 與可信 HA 觀察相同。
3. 已連線閒置期間持續收到有效 ping；斷線期間不送請求；之後 session id、label、scopes 與原 bearer 身分相同且未過期。
4. 使用保留的游標以 `Last-Event-ID` 重連，明確收到 `hello.resumed: true` 與 ping；刻意衝突的 query 游標確認 header 優先。另確認 query-only resume，以及其他 stream id 回 `resumed: false`。
5. finally 撤銷專用 session，舊 bearer 對 session 與 SSE 都收到上游精確的撤銷拒絕，才算清理成功。

程式不修改 bot、對話、模型設定、HA／CF／帳號或 Odoo。SSE 設定 `screens=off`；其他推送內容只在記憶體解析協定必要欄位，輸出只保留計數、時間及布林結果。回應 body、錯誤訊息、token、credential、session／environment id、伺服器名稱均不寫入結果。

## 結果判讀與清理

| 結果 | 意義 |
| --- | --- |
| `PASS_PROTOCOL_ONLY` | 指定公開 HTTPS 與 HA identity 比對、上述協定步驟及清理均有直接證據。只代表 protocol/server-side。 |
| `PASS_SYNTHETIC_ONLY` | 僅 loopback 合成 fixture 通過；不能算 HA、原生 App、實機或真訂閱驗收。 |
| `PASS_CLEANUP_ONLY` | 只完成 recovery 的 session 撤銷，不表示重連已通過。 |
| `FAIL`／exit 1 | 任一步驟失敗、證據不足或清理無法證明；有固定 `failure.stage`、`failure.code`，未跑的 check 保持 `NOT_RUN`。 |

每份結果皆含 `nativeMobileAcceptance: NOT_TESTED`。僅建立連線、看到 hello、comment、HTTP 200、session 名稱相同或 logout 200 都不構成通過。沒有操控 bot 產生離線事件，因此 **離線訊息實際補送、exactly-once、客戶端快照載入、原生 secure storage、App 鎖屏／喚醒與網路切換仍未證明**。`resumed: true` 僅證明 server 接受游標續接；全域 sequence 可能因權限過濾跳號，不能拿來推定訊息完整性。此處的 session 保存只涵蓋本次閒置與斷線，不涵蓋伺服器重啟或冷還原。

發送配對前，程式以 exclusive-create 建立 0600 recovery JSON；取得本次 token 後以 0600 暫存檔及 rename 更新。該檔**含本次測試用 secret**，不可輸出、貼上或當一般驗收 artifact 上傳。自動清理確認後刪除它；來源輸入檔仍由驗收執行者自行刪除。SIGINT／SIGTERM 會進入 finally 清理；SIGKILL、主機斷電與斷網無法保證即時撤銷。

若結果為 `cleanup.status: UNCONFIRMED_PARENT_ACTION_REQUIRED` 或 `RECOVERY_REMOVE_FAILED`，保留 recovery，修復可達性後用同一程式只做撤銷：

```sh
BOT_ORIGIN=https://bot.example.com node scripts/test-phone-reconnect-live.mjs < /absolute/private/phone-recovery.json > /absolute/evidence/phone-cleanup.json
```

cleanup 會檢查 recovery 檔非 symlink、0600、目前 uid 擁有、單一 hard link，並核對本次 label／attempt／credential。只有目前 bearer session 的 label 精確等於本次隨機 label 且為 bearer，才會登出；不呼叫列出所有 session 或任意 session DELETE。如果配對回應遺失，會以相同 attempt 重取後立即撤銷，不將該失敗改判為重連通過。

2026-11-22 的 session／清理靜態審查未發現需修正、會影響既有 session 的程式問題：run 模式拒絕輸入既有 `sessionToken`，不帶 cookie、不使用瀏覽器登入替換流程，也不送 `replacesToken`；只用本次配對所得 bearer，核對隨機測試 label 後呼叫當前 session 的 logout。撤銷須再驗舊 bearer 的 session 與 SSE 拒絕，不能只憑 logout 200。本輪沒有修改腳本；中斷、斷網與交換 replay 過期的清理限制仍依下段處理。

上游交換 replay window 只有 60 秒；若配對回應遺失、沒有 token，且 replay 已過期，程式必須回報未清理。此時驗收執行者需透過已授權的可信 HA 管道，依結果中的完整 `testLabel` 精確尋找／撤銷該測試 session，確認不存在，才能結案；不得批量刪除或撤銷其他 session。若 recovery JSON 因突然中斷損壞也採此流程。對 `RECOVERY_REMOVE_FAILED`，先確認舊 token 已撤銷，再由驗收執行者刪除本次 recovery／可能殘留的 `.pending-*`，不刪其他檔案。

## 本機合成自測

```sh
node --test scripts/test-phone-reconnect-live.test.mjs
node --check scripts/test-phone-reconnect-live.mjs
git diff --check
```

fixture 使用獨立的 loopback HTTP server 與純合成 session，無法連公開 HA。覆蓋正常重連、錯誤端點／identity、匿名繞過、非 bearer、過期／漂移 session、缺 hello／ping、壞 cursor／JSON、提前關閉、resume 不成立、header 被忽略、假 logout、撤銷後 SSE 仍可讀、gateway 拒絕不能代替撤銷證據、配對／logout 回應遺失、獨立 recovery、取消清理及 argv／輸入脫敏。測試結果僅驗證驗收程式本身，不能抵銷上方實機缺口。

2026-11-22 既有本機結果：Node `v22.23.4`，合成自測 **29／29 通過、0 failure、0 skip**；語法與新增檔案 whitespace 檢查通過。合成測試已納入 CI；真實公開 HA 協定結果另列於上方，不以 fixture 冒充實機。

## 受控 missed-event replay：父代理編排契約

新增 [scripts/test-phone-event-replay.mjs](../scripts/test-phone-event-replay.mjs) 與獨立的 [合成測試](../scripts/test-phone-event-replay.test.mjs)。這是另一個 probe，不重跑已通過的 idle／空事件 resume。父代理已於 11/22 在原 rc.11 的公開 CF 網址執行 live replay；worker 只負責收訊程式與合成測試。

固定上游的 `server/index.ts:4503` 與 `server/host/bot-frames.ts` 會將建立／改名轉成 `kind: bot`，刪除轉成 `kind: bot.deleted`；`broadcast` 對這些 frame 寫入 SSE `id` 與 payload `seq` 並保留 replay。最小方案只需一個全新 bot，不需 room、訊息、turn、routine 或模型呼叫。`server/routes/bots-create.ts` 接受自訂新 `id` 時會使用 `seedMessages: false`；這點很重要，因為一般建立流程的 setup greeting 可能由 `setup-suggestions.ts` 觸發模型側工作。

父代理先產生全新 `ha-phone-replay-<UUID>` 作為 marker、bot ID 與專用 session label，透過可信 HA loopback 配置本次專用 admin bearer。`server/bot-visibility.ts` 會按目前可見性過濾 member replay；在同一離線窗口已刪掉的 bot 可能不再可見，所以此方案在發出控制指令前就要求 admin scope。不能沿用既有使用者 session。token 與 HA identity 從 stdin 或 `PHONE_EVENT_REPLAY_INPUT_JSON` 提供，不放 argv，不複製其他主機憑證。

stdin 使用逐行 JSON（NDJSON），第一行 config 範例如下，尖括號需由父代理替換，勿將真實輸入保存成一般證據檔：

```json
{"mode":"live","sessionToken":"omb_sess_<43個base64url字元>","expectedEnvironmentId":"<可信HA獨立取得的值>","marker":"ha-phone-replay-<UUID>"}
```

父代理以 Node child process 的 pipe 保持 stdin 開啟，讀取 stdout 每一行。receiver 只 GET `/api/auth/session` 與 `/api/events?screens=off&frames=thread`，live origin 固定為上述公開 HTTPS。它核對專用 label／admin／HA identity，讀初始 hello 游標，destroy 串流並等到本地 close 後，才輸出以下控制訊息；實際訊息會包含完整的 `create` 與 `rename` body：

```json
{"type":"control","protocol":"woowtechbot.phone-event-replay.control.v1","phase":"disconnected","marker":"ha-phone-replay-<UUID>","botId":"ha-phone-replay-<UUID>"}
```

父代理收到此訊息後，才透過既有授權的 HA 可信 loopback 依序操作：

1. `POST /api/bots`，body 使用 control 的 `create`：`id` 等於 marker、名稱為 `<marker>-created`、`useDefaults: false`，settings 為 `helperModel: false`、`computer: off`、`approvalMode: ask`、`mcpServers: []`、`browser: false`、`composio: false`。需確認 HTTP 201 與回傳 ID／名稱精確相符；衝突時停止，不改既有 bot。必要時可指定已核准的 modelSelection 作為靜態設定，不送模型請求。
2. 僅對剛建立的同一 ID `PATCH /api/bots/<marker>`，body 使用 control 的 `rename`，只有 `name: <marker>-renamed`；確認回應相符。
3. 核對仍是本次 ID／marker，再 `DELETE /api/bots/<marker>`，並從可信 HA 查詢確認該 ID 不存在。不觸碰其他 ID，不列出／記錄原 bot 內容。
4. 向同一 receiver stdin 送一行以下 ack；這是父代理的控制操作聲明，實際漏接事件仍須由 receiver 驗證。

```json
{"type":"mutations_complete","protocol":"woowtechbot.phone-event-replay.control.v1","marker":"ha-phone-replay-<UUID>","created":true,"renamed":true,"deleted":true,"botAbsentConfirmed":true,"noModelRequested":true}
```

若任一操作失敗，不可送成功 ack；父代理應中止 receiver，並在自己的 finally 檢查／刪除本次 bot、撤銷本次專用 session，保留脫敏失敗結果。receiver 不建立資源、不寫 HA、不呼叫 logout 或任意 session DELETE；所有結果固定列 `sessionCleanup: PARENT_REQUIRED`，父代理須另證明撤銷。控制等待預設 120 秒、SSE 等待 40 秒、單次 HTTP 15 秒，可用 `controlTimeoutMs`、`eventTimeoutMs`、`requestTimeoutMs` 設定，上限均為 300 秒。不要在交換期間重啟服務、切換 audience 或改 CF；buffer 遺失時應失敗，不降級為空 resume 通過。

receiver 使用保存的 `Last-Event-ID` 重連後，必須取得 `resumed: true`，且真正重播自己 marker 的 created、renamed、deleted。每一個自己的事件都須具備有效 event id、payload seq 相同、同一 stream id、`savedSeq < eventSeq <= reconnectHelloSeq`、觀察到的 ID 唯一且順序正確，最後再取得 ping 作為本次串流的 drain 證據。建立流程可能合法產生數個相同 created 名稱、不同 event id 的 `bot` frame，故接受這些連續同狀態 frame；不接受同 event id 重複。這些條件可排除只有 hello、錯 bot ID、錯 marker、漏事件或重連後才出現的 live 事件。

上游沒有 bot ID 的 server-side SSE filter，wire 上仍會收到共用事件。receiver 的選取式 JSON parser 只解碼 routing kind／ID；只有自己的 ID 才解碼 name、busy、seq。其他 bot 的名稱、訊息、憑證與巢狀內容只掃過 JSON 結構，立即捨棄，不保存／輸出內容。結果只列自己的 transition、event id、seq、隨機 marker 與檢查布林，沒有完整 frame、token、session／environment id 或遠端原始錯誤。

stdout 為 control 加最後 `type: result` 的 NDJSON；`result` 固定 **`protocol_only`**，另由 `status: PASS|FAIL` 判定、失敗時 exit 1。合成 fixture 明列 `mode: synthetic`、`evidenceClass: synthetic/protocol-fixture`；只有父代理真正執行公開 HA 才是 live 證據。`nativeMobileAcceptance` 一律 **`NOT_TESTED`**。即使受控 replay 通過，也只證明這個有限窗口內自己的事件補送；不代表原生 App 顯示／儲存、手機生命週期、無界 exactly-once 或獨立模型用量稽核已通過。

本次新 probe 的本機合成自測 **35／35 通過、0 failure、0 skip**，含 stdin NDJSON 編排、受控事件、非 admin 提前拒絕、錯 marker、遺失／重複／錯序事件、超出重連邊界的 live 事件、私密內容捨棄與取消／逾時；語法及 whitespace 檢查通過。未重跑既有 idle 測試，未連 HA、呼叫真模型、commit 或 push。

### 2026-11-22 公開 HA 執行結果

真正關閉串流後，父代理經原 HA loopback 建立、改名、刪除本次 UUID bot，未發送 turn。斷線窗口 2,151 ms；保存游標 80，重連 hello 邊界 85，收到自己的事件 81、82（建立）、83（改名）、85（刪除）。四筆均在保存游標之後、重連邊界之內，ID 唯一且順序正確，最後收到 ping。序號 84 不屬於本 probe 的觀察範圍，不把全域跳號當成漏訊息。

結果為 `status: PASS`／`result: protocol_only`。8 項 replay 檢查通過；公開 logout 後舊 token 的 session 與 SSE 都回 401，可信 loopback 再確認測試 bot、session、pairing 已移除，原本 1 個 bot 身分保持一致。這證明此有限斷線窗口的 server-side 事件補送，沒有證明手機鎖屏／切網路、原生 App 畫面或離線聊天訊息顯示。脫敏完整結果在 [獨立補驗證據](validation/independent-ha-acceptance-20261122.json)。
