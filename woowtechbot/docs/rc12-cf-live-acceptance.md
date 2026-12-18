# rc.12：真 HA、CF Web GUI 與 PaaS Security Access（2026-11-22）

原 `local_woowtechbot` 已由 rc.11 升到 **0.1.7-rc.12**。沿用 CF Web GUI **1.1.3** 與 PaaS Security Access **67** 的真實連線，公開網址及真正 HA 側邊欄對照通過。本輪完成先前「no-transform 尚未部署」的缺口；仍未宣稱全部原生手機、Codex 或公開分發驗收完成。

[機器可讀證據](validation/installed-ha-rc12-cf-20261122.json)保存安裝、模型發布、兩入口瀏覽器、配對、首次失敗及清理結果。原始憑證、HA token、配對碼與 private state 不入 Git。

## 發布與升級

- [封裝 PR #10](https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on/pull/10)，merge `511eaf8ecaff0605cc92d1416b87424fd19bde60`，push／PR／main CI 均成功。
- [私有預發行 rc.12](https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on/releases/tag/v0.1.7-rc.12)，未更改 GitHub／GHCR visibility、未覆寫 rc.11。
- OCI index：`sha256:5848781c4e8bddc282dccc391cfbe74baa92d58ed0ba6a22cb7533c3fd669e5f`。
- linux/amd64 manifest：`sha256:06a1758c4b4e195f4ee51b9a90ea8368dbb319e59482c8f6cea2c87277e9c16d`。
- 實機 config digest：`sha256:9cb3bbde125c24bbd504c8505fd85f29935bb1c5a4374c7f0bf4af9bcf3cd00e`。

外部 KubeVirt builder 沿用已鎖定 OSS／工具基底；20 層 RootFS 前綴與 rc.11 完全一致，新增檔案另比 SHA-256。沒有在 HA 建置。完整映像工具 **36／36**、55 Python imports、OSS edition、Claude Code 2.1.327／Codex 0.170.0、兩個合成隔離閘道啟動、未配對／偽造 Ingress 拒絕通過。候選 Published Apps 的真正程序與 HTTP 測試另涵蓋重啟保存、token 輪替、Office MIME 與公開／模擬 Ingress；這些不冒充後續真 CF 測試。

Supervisor 冷備份 **00bd8131**（72,519,680 bytes）只含此外掛，job `df624ca0a52144f9b4738b0e2903c4a0` 完成、零 errors。升級前確認原 bot idle，按精確 digest 拉映像、核對 config digest，再透過原安裝的 local metadata 更新至 rc.12。Supervisor update 請求有 job ID，但稍後查詢未再保留該 job；成功依據是實際版本、執行映像與健康，不捏造 job 完成紀錄。

119 組更新監測中 HA **119／119 為 200**；bot **117 次 200、2 次 502**，因此不稱無中斷升級。更新後 healthy、boot auto、Ingress 開啟、RestartCount 0、無 OOM。原設定、資料格式與 CF options 雜湊全部相同，原 bot／session 身分保留。rc.11 舊映像、manifest 及既有回復備份保留；本輪未實際降回 rc.11。

## 真實 CF Web GUI／PaaS 連線

登入真正 HA，進入既有 `a456737e_cloudflared` 側邊欄，直接呼叫該 GUI 的 bootstrap、Security Access 67 review 及 connection status／外部 probe。這些是既有授權連線的唯讀請求，沒有替換回應或新建服務。

| 項目 | 實際結果 |
|---|---|
| GUI 版本 | 1.1.3，GitHub 最新已發行亦為 v1.1.3 |
| 綁定 | workspace 3／Security Access 67、claimed |
| 訂閱 | in_progress |
| connector／通道 | 1／running、無 binding conflict |
| 路由 | `bot.example.com` → `http://local-woowtechbot:8080` |
| 可用性 | review ready、service_ready=true、issues 空、外部 probe 200 |
| Access 模式 | public=true、protected=false、access_ready=false；採應用配對登入 |
| 設定保存 | 三個既有 CF add-on options SHA-256 均不變 |

`access_ready` 並非整體服務可用性；本例刻意沒有 CF Access 登入保護，應看 `service_ready`。不為了把 Access 狀態改成 true 而增加攔住 App bearer 的互動登入頁。

## 真實模型與兩種入口

在自己的 UUID 暫存目錄與專用 bot 中，以真實 Claude Haiku 5.5 製作純本機報價計算器，確實呼叫 `publish_app` 發布新的專用頁面，模型 exit 0、零工具錯誤。URL 使用工具實際回傳值，沒有猜測。另一個程序直接讀取來源 HTML 計算 SHA-256，不以模型自稱完成作證。

| 檢查 | CF 獨立網址 | 真 HA 側邊欄 Ingress |
|---|---|---|
| GET／HEAD | 200／200 | 200／200 |
| Cache-Control | no-store, no-transform | no-store, no-transform |
| HTML 與來源 SHA-256 | 完全相同 | 完全相同 |
| challenge script | 不存在 | 不存在 |
| CSP | 保留 opaque sandbox、不含 allow-same-origin | 同左 |
| 真正按鈕與輸入 | 241.00 → 240.00 → 0.30 | 同左 |
| 網頁 JS 例外 | 0 | 0 |

CF 瀏覽器不帶 session。HA 入口先完成真實管理員登入、點真正側邊欄，再於該 iframe 載入同一份頁面；沒有使用模擬 Supervisor 或本地檔案替換。本輪檢查這份發布頁與配對功能，不重跑所有應用設定頁、附件、WebSocket 或 30 輪對話。

## 安裝版手機手動配對欄位

以 UUID 臨時 HA admin 隔離 pending，讀取真正 Supervisor WebSocket 版本 **rc.12／started**，實際載入 app.js、style.css、index.html 的回應 SHA-256 均與來源相同。沒有 overlay、route fulfill 或 API 替身。

產碼地址／12 字元碼／QR／invite 一致，兩個複製按鈕各以真正 clipboard 逐值核對。取消後欄位清空、pending 消失、舊碼 401；第二組畫面碼實際兌換 200，正常輪詢清空已用欄位且 session 保持有效。320／360／390 px 無水平溢出、欄位可見、按鈕至少 44 px。該次有一個 HA frontend 登入階段例外，未記錄到配對頁例外；不宣稱整個 HA frontend 零錯誤。599.823 秒自然到期屬先前候選專項，本次沒有重等或回填成安裝版 TTL 已驗。

## 首次失敗與測試工具修正

1. 第一次 CF GUI 導覽用了不適用的 URL，逾時後已撤銷自己的 HA 登入；改點真正側邊欄後通過。
2. 原先誤把 `access_ready=false` 視為斷線；補讀 `service_ready` 與 public route 契約後核實服務正常，沒有改 CF 規則掩蓋結果。
3. 安裝版版本查詢用 HA REST proxy 得到 401；改用已登入 HA 的 `supervisor/api` WebSocket，取得真實版本、slug、state。首次失敗保留，沒有冒稱第一次通過。
4. 新頁面曾在 Playwright `service_workers=block` context 產生 navigator.serviceWorker 例外。相同 HTML 在預設 context 零例外、block context 可重現一次；已查安裝的 Playwright init script 確會讀此屬性。修正測試 context，未放寬 runtime CSP。與 rc.11 原有 CF challenge script 例外分別記錄。
5. 配對驗收關閉瀏覽器時有 `Response.finished / Target closed` task 警告；當時資產雜湊及清理均已有結果。輸出保留該限制，未把警告記為商品錯誤已修。

程式審查後將 expected-version 改為必填、要求 state=started，並拒絕 Python -O 跳過 assertions。實機那次已明確傳 rc.12 且觀測到 started；這些後續守線不冒充額外實機執行。

## 清理與剩餘範圍

專用 Published App 刪後為 404；自己的 bot、目錄、待用 pairing、測試 app session、臨時 HA admin／登入及 clipboard 均清理。原 bot 1、原 session 2 保留，其他公開頁保留，三個 CF 通道仍 started。所有實機原始敏感資料僅在忽略的 private 目錄，提交的證據以白名單去除秘密。

本輪 CF 補驗沒有重做 Mailcow 收件匣、Odoo、整台主機重啟、rc.12 Supervisor 還原、長時併發容量或原生手機。其後使用者在 HA 內完成 Codex 裝置登入，rc.12 真實模型、重啟及冷還原已另行通過，見 [Codex 補驗](rc12-codex-live-acceptance.md)。原生 QR／deep-link、通知點選／問題卡、行動網路與公開 repo／GHCR 分發仍分開驗收；本工作 session 的登入不替代 HA 外掛登入。
