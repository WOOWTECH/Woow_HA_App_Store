# 原生 Android 推播契約 v1（候選，尚未發版）

正式 HA 仍是 rc.28；它支援原生配對及聊天 Bearer，但 `/api/woowtech/android-push/device` 只接受 Cookie。本候選新增獨立 Bearer 端點，沒有改動現有 Cookie 路徑，也沒有要求 App 使用 WebView、瀏覽器配對或把 access token 轉成 Cookie。不能只按版本字串推斷支援，App 必須讀取能力欄位。

## 配對、身分與能力

App 解析 HTTPS `/pair#code=...` QR 或手動碼，顯示原生確認畫面；取消不呼叫兌換。確認後對同一個 HTTPS 服務呼叫 `POST /api/auth/pair`，JSON 為 `{ "code": "一次性配對碼", "label": "裝置顯示名稱" }`。不傳 `cookie: true`。回傳的 `token` 與 `session` 必須保存在 App 安全儲存，不寫入 log 或跨對話訊息。

以 `Authorization: Bearer <access-token>` 讀取 `GET /api/auth/session`。原生流程必須確認 `kind=session`、`via=bearer`、scopes 包含 `client`，並記錄 `id`、`environmentId` 與以下能力欄位：

```json
{
  "woowtechAndroidPush": {
    "devicePath": "/api/woowtech/android-push/device",
    "auth": "cookie",
    "acceptsCookieOnly": true,
    "payloadVersion": "1",
    "nativeDevicePath": "/api/woowtech/android-push/native-device",
    "nativeAuth": "bearer",
    "nativeContractVersion": 1,
    "enabled": true,
    "ready": true
  }
}
```

`enabled`、`ready` 是實際設定狀態，範例中的 true 不是目前正式服務保證。缺少 native 欄位代表不支援。`ready=false` 時不能宣稱原生推播可用；也不能退回瀏覽器配對。

## 原生端點

`GET`、`PUT`、`DELETE /api/woowtech/android-push/native-device` 均要求：

| Header | 值 |
| --- | --- |
| `Authorization` | `Bearer <配對回傳的 access token>` |
| `X-Woowtech-Session-Id` | `/api/auth/session` 的 `id` |
| `X-Woowtech-Environment-Id` | 同一連線固定保存的 `environmentId` |
| `Content-Type` | PUT 必須是 `application/json` |

不得夾帶 Cookie、Origin 或 Sec-Fetch-Site。只接受明確 Bearer session，拒絕 browser-only session、stream ticket、無 session 的 loopback 及缺少 client scope 的憑證。保留 TLS 憑證驗證；不要把上述 headers 轉送到其他 origin。

`environmentId` 用於確認連線所屬伺服器；不能遇到 mismatch 就靜默改綁。`serviceId` 是 App 為此服務連線保存的小寫 UUID，與伺服器環境、登入 session 及 FCM token 是不同欄位。後端以已驗證的 session 決定裝置擁有者，不接受 body 指定 sessionId、environmentId 或 botId。

PUT 註冊或更新 FCM token，body 嚴格限定：

```json
{
  "v": 1,
  "platform": "fcm",
  "serviceId": "11111111-1111-4111-8111-111111111111",
  "token": "FCM_DEVICE_TOKEN_PLACEHOLDER"
}
```

這裡的 `token` 是 FCM 裝置 token，絕不是 access token。限制為 20–4096 個可列印、非空白 ASCII 字元，整個 body 不超過 8192 bytes。相同 session 與 serviceId 更新 token，保留 registrationId 並提高 relay revision；相同 token 重試不提高 revision。

成功回應 HTTP 200，欄位為 `v:1`、`serviceId`、`registrationId`、`state:"registered"`、`registered:true`。不回傳 FCM token。GET 回傳相同狀態格式，沒有裝置時為 `serviceId:null`、`registrationId:null`、`state:"absent"`、`registered:false`。尚待 relay 確認時可能回 `state:"pending"`、`registered:false`，不能當作已完成。

DELETE 使用 `?serviceId=<原本保存的 UUID>`，不帶 body，也不帶其他 query。成功 HTTP 200／absent；只能撤銷自己的 session 註冊。其他 session 即使使用相同 serviceId 或 FCM token，也無法讀取、刪除對方註冊。serviceId 綁定期間改成另一 UUID 會拒絕。

## 登出、失效及拒絕情況

App 登出呼叫 `POST /api/auth/logout`，後端 session revoke hook 清除可發送狀態、刪除待送通知並持久保存撤銷待辦，直到 relay 確認。管理員撤銷、session 過期同樣處理；relay 離線期間不能回報遠端撤銷已確認。App 可先 DELETE，再 logout，但 DELETE 失敗不應阻止安全登出。

FCM token 更新使用同一 serviceId 重送 PUT。access token 過期／撤銷後重新配對會建立不同 session；這個 patch 沒有新增 access-token refresh API，也不把重新配對當作 FCM 更新。重新安裝與多裝置的實機生命週期須另驗。

| HTTP | 拒絕條件／代碼 |
| --- | --- |
| 400 | `invalid_request`：欄位、JSON、query 或 DELETE body 不符 |
| 401 | token 無效／過期／已撤銷、browser-only token 冒用 Bearer；處理中被撤銷為 `session_expired` |
| 403 | `android_push_forbidden`：授權模式、瀏覽器 headers 或 client scope 不符；全域閘道亦可先拒絕 |
| 409 | `session_changed`、`environment_changed`、`service_alias_conflict` |
| 405 | 已通過全域 scope 閘道，但此路徑不支援該 method |
| 413／415 | body 過大／不是 JSON |
| 429 | `rate_limited`，`Retry-After: 60`；每 session 每分鐘至多 60 次裝置請求 |
| 503 | `push_not_ready` 或 `relay_unavailable`；可以保留 pending／撤銷待辦 |

回應不應快取。讀取通知仍受原本 bot 可見範圍、通知開關及送出前 audience 重檢限制；新增原生端點不授予發送任意推播或管理其他 session 的權限。

## 聊天與取消的驗收方式

rc.28 原映像已實測 Bearer：GET `/api/bots?messages=0` → 200；POST `/api/bots/{id}/messages`（`text`、`threadId`）→ 202；GET `/api/threads/{threadId}/messages?limit=100` 取得回覆。`/api/events?screens=off&frames=thread` 為 SSE，事件包括 hello、bot、message、message.patch、runtime、notify；以 Last-Event-ID 可重播。串流不是單一 bot 專用，App 要按 bot／thread 選擇呈現；hello.resumed=false 時重新載入所需狀態。

真手機取消驗收須三方同時成立：App 在掃描確認後按取消，兌換 POST 次數為 0；App 連線集合未增加；HA 在碼仍有效期間確認原 invitation 仍 pending、session ID 集合完全未變。只輸出時間、布林、數量、狀態碼，身分比對在記憶體完成，不記錄有效碼、QR、session ID 或 token。若期間有其他操作或碼過期，該輪不作零兌換證據。隔離測試只驗證後端比對方法，不能代替相機與原生取消 UI。

## 已完成與未完成

隔離測試包含 9 個原生路由案例、4 個原 Cookie 路由案例、7 個 outbox／token／audience 案例，以及 Cookie、Bearer 各一個完整伺服器 fake-engine → fake-relay → logout 流程，共 22 個測試。TypeScript 全伺服器型別檢查及 server bundle 建置通過。既有 add-on 檢查通過 297 個 Node、8 個 Python、18 個分發自測。

另以已發布 rc.28 映像、只讀掛載重建的 server index，在 network-none 暫存環境完成 23 項 API／聊天／SSE／原生端點檢查。這不是已發布的新映像。證據見 [JSON](validation/native-push-candidate-20261130.json)。

仍未完成：新版本映像發布與正式 HA 更新、PaaS／Podman 採用同一 patch、Android／iOS 原生真機配對、真 FCM 收送與切網／重裝驗收。此 FCM 端點也不代表 iOS APNs 契約已完成。
