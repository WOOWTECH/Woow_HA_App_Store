# rc.13 獨立發布網址實機驗收（2026-11-22）

原 woowtech HA 的 **0.1.7-rc.13** 已啟用獨立發布網址，module、相對 JSON 與草稿保存已在真正 CF 與 HA 側邊欄通過。此次沿用原映像，config digest 仍為 `sha256:fac87f596cfcd981bbc462c7cc34d82af04c08c916e799b239396d57cb09aa48`。這次結果補上先前只有完整映像／隔離 Chromium 的證據；沒有重建 HA 映像。

[機器可讀證據](validation/installed-ha-rc13-published-origin-20261122.json)保存實際版本、HTTP、瀏覽器、外掛重啟與清理結果。所有網路請求都接實際安裝版，測試內容為本輪專用的合成網站；沒有攔截或替換伺服器回應。

## 路由與設定

使用者核准後，Security Access 67 由一組月繳升為三組月繳。平台原 controller 在既有工作區 owner 身分下執行原有角色、配額與扣款檢查；首期 TWD 600 已付款、退款 0。路由用量為 2／3。

| 用途 | 對外網址 | add-on 網路入口 |
|---|---|---|
| bot 管理與原生 App | `https://bot.example.com` | `http://local-woowtechbot:8080` |
| 已公開的發布網站 | `https://apps.example.com` | `http://local-woowtechbot:8081` |

HA 選項只新增 `published_url: https://apps.example.com`，其餘選項保留。CF Web GUI 1.1.3 的真正 HA Ingress 顯示新方案、兩條路由、單一 connector、review ready、無 binding conflict。發布入口的 `/` 刻意為 404，只提供公開作品；GUI 的根路徑探測因此顯示 `undetermined / 404`，專用 `/woowtechbot-published-healthz` 實際為 200。

## 實際結果

| 情境 | 結果 |
|---|---|
| 真實 Claude Haiku 呼叫內建 `publish_app` | exit 0、零工具錯誤，回傳獨立發布網址 |
| HTML、傳統 script、兩層 module import、相對 JSON | 全部 HTTP 200；瀏覽器讀到 JSON 42，計算結果 42 |
| HA 側邊欄原 Ingress `/published/…` | 真實 302 到新來源、作品在原 iframe 正常執行 |
| 舊 bot CF `/published/…` | 302；path 與含 `%20` 的 query 原樣保留 |
| HA Ingress query | 值與順序保留；HA 會把 `%20` 正規化成 `+` |
| 發布 iframe 讀取 HA parent 的 localStorage | 瀏覽器拒絕，`SecurityError` |
| bot／HA 管理入口收到發布來源或 `Origin: null` | 無 Origin 健康基線 200；兩個指定 Origin 均為 403 |
| 管理站儲存與 Cookie canary | 新瀏覽器 context 內先建立合成 canary，發布頁均讀不到 |
| 瀏覽器程序關閉、再用同一暫存 profile 啟動 | 編輯後的 localStorage 草稿保留；測後刪除暫存 profile |
| 真正 Supervisor 外掛重啟 | Docker 啟動時間改變；site ID、網址、HTML bytes、module、JSON、計算及原頁草稿均保留 |
| 發布入口的管理 API／私有發布 API／寫入 | API 404、POST／PUT 405、HEAD 200 且無 body；無 Set-Cookie 或 credentials CORS |
| 發布入口 WebSocket | 直接安裝版拒絕為 404；Cloudflared 把拒絕握手轉為 502，均未升級為 WebSocket |

外掛重啟驗證循環約 13 秒完成，包含等待背景工作及健康檢查；這不是精確中斷時間或零中斷承諾。localStorage 草稿屬於該瀏覽器來源的資料，並非 Supervisor 備份內的伺服器資料。

## 驗收與清理方式

[`test-installed-published-origin-live.py`](../scripts/test-installed-published-origin-live.py)接受實際 `publish_app` 回傳的合成作品 URL，透過隱藏輸入取得 HA 管理員帳密，真正登入、開啟側邊欄並驗證 iframe、來源隔離與瀏覽器保存。HA 登入只留在記憶體，測後撤銷；輸出遮蔽 Ingress token。合成網站使用既有 [browser fixture](../scripts/fixtures/publication-browser.cjs) 的 selector 與資產契約，管理站探測改為實際 bot origin。

```sh
# 三個來源由呼叫者指定；腳本不內建主機名稱，未設定會停止
export HA_ORIGIN=https://ha.example.com APPS_ORIGIN=https://apps.example.com BOT_ORIGIN=https://bot.example.com
python3 scripts/test-installed-published-origin-live.py \
  --url '實際工具回傳的合成網站網址' \
  --expected-version 0.1.7-rc.13 \
  --output /private/new-published-origin-result.json
```

本輪兩次 HA 測試登入均已撤銷。專用網站、臨時 bot 與原始測試資料夾已刪除，原 bot 1、session 2、既有作品集合、應用設定及資料格式雜湊均與測前一致；三個 CF add-on 的選項、版本及執行狀態保留。新路由與 `published_url` 正式留用，測試網址不作示範站保留。

首次驗收腳本曾把 HA query 的等價編碼當成失敗，已改為比較解碼後的有序參數，另保留 bot CF 的逐字轉址檢查。暫存 project 在重啟後消失時，上游契約會清空 published-app 的 bot 身分；清理改用本輪記錄的精確 app ID，並核對 title、工具回傳 URL 及原有 ID 集合，未依空身分刪除其他作品。

本輪未測原生 Android。其後使用者重新提供 MCP，已補上 HA 原生連線選擇、聊天、背景返回，以及 Android Chrome 發布頁的 module／JSON／計算與草稿 reload／新分頁保存，見[手機實機續測](rc13-android-mika-live-acceptance.md)。QR／通知點擊／行動網路，以及 rc.13 整機重啟與完整災難還原仍未測。GitHub／GHCR 保持私有，仍不標成完整商用驗收。
