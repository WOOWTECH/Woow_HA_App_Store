# rc.28 發布與實測

2026-11-30：HA 手機配對 QR 修正已封裝、發布到 GHCR，並經 Supervisor 更新原 HA。手機 QR 使用設定的公開 HTTPS `/pair#code=…`；「開啟 App」保留既有 invitation，手動輸入使用同一個單次碼。

## 映像與安裝

- 版本：`0.1.7-rc.28`，amd64、experimental。
- GHCR：`ghcr.io/woowtech/amd64-woowtechbot:0.1.7-rc.28`。
- manifest：`sha256:07acf41da71759b6243f9bd356da72794f3d179330fdb0416efde1c50dcddb26`。
- config／實際執行映像：`sha256:447bffad2b5014ba0adab4dd9d37bcd1536b04efbfb07f45f5b43e086bf61b2d`。
- 發布後重新取得 manifest 與 config 並驗 SHA-256，版本標籤與來源一致。
- `scripts/Dockerfile.pairing-qr-release` 固定 rc.27 manifest，只新增 pairing portal 與 CHANGES 兩層。應用與工具鏈沿用 rc.27；沒有在 HA 編譯工具鏈。
- 原 HA 使用既有內網 registry 更新路徑，config digest 與 GHCR 相同；內網 manifest digest 為 `sha256:9e77bba16364b1841f83c667d46c2c6260f48d8fd9fc7bd412695e4b73cb33d6`。兩個 registry 的 manifest 表示不同，不能直接視為同一個 manifest。
- 更新前完成 Supervisor cold partial backup `c2d5c736`，job `7cde212034e24c86a0a89ccc11ae1df7` done、零 errors。
- 更新後 healthy、零 OOM、RestartCount=0；原 3 個 bot、5 個配對 session、已發布 app、config／data-format 雜湊、add-on options 雜湊一致。

## 已完成的回歸

1. 來源檢查、release/distribution 檢查、Node／Python 測試通過。
2. 直接執行 rc.28 映像，沒有掛載替代 portal。真 Chrome 158、真應用、隔離網路與合成 Supervisor：12 項配對、320/360 排版、取消／重新產生、非管理員拒絕檢查通過。OpenCV 解碼畫面 QR，與 HTTPS 配對連結 SHA-256 一致。
3. 合成資料從 rc.27 升級 rc.28，既有管理員、設定、bot／thread／群組訊息、附件、檔案與 session 保留；新版設定可寫入。
4. 使用升級前冷存檔，還原到獨立目錄後執行 rc.27；原資料與管理員恢復，三次容器停止 exit=0、OOM=false，測試資料已刪除。這是應用容器的升級／回復演練，未在正式 HA 執行降版。
5. 真 HA 登入、真 Supervisor WebSocket 版本、真 Ingress 側邊欄：17 項檢查通過，包括前端檔案雜湊、HTTPS 配對網址、實際剪貼簿、取消清除與拒絕舊碼、手動碼兌換、使用後輪詢清除但保留 session。320／360／390 寬度均無橫向溢出，按鈕至少 44px。測試用獨立 HA 管理員、登入、配對、session 與剪貼簿全部清理，既有 HA 使用者保留。
6. 更新後真公開 HTTPS：CSV 上傳／下載 8 項通過，涵蓋 UTF-8 BOM、中文、逗號、引號與跨行，重試不產生另一份檔案，未登入拒絕，刪除後 404。Access token 生命週期 7 項通過，涵蓋登出、管理員撤銷、取消配對及實際等待約 61 秒後過期拒絕；這不代表手機的 FCM token 已驗收。

舊映像的 57 個 rootfs 層完整保留；新映像只有上述兩個新增層，Env／Entrypoint／Cmd／User／WorkingDir／Healthcheck 一致。所有正式測試結束後，再次確認原資料與設定基線一致。

配對測試曾遇到測試程式在登入頁跳轉前讀取舊 execution context；已改為等待新文件載入，再執行唯讀檢查，隨後全數通過。

## 尚待協作的項目

- 真手機鏡頭掃描、取消不兌換、確認後配對；CSV 原生選檔／預覽／分享。
- Wi-Fi／行動網路切換、FCM token 更新、登出解除推播與移除重裝。伺服器 access token 測試不代替 FCM 驗收。
- 三版全部設定與按鈕；Podman SSH 入口仍需補齊。
- 客戶帳號的私有分發權限、乾淨 HA 商店安裝／更新通道、local ID 遷移。未改變倉庫或套件的公開範圍。

`prepare-store-distribution.py` 現在從實際 CHANGES 產生商店 changelog，避免新版本仍宣稱舊 Odoo 閘道修正。商店草稿不是已發布的客戶商店。

機器可讀結果見 [rc.28 證據](validation/ha-rc28-20261130.json)。
