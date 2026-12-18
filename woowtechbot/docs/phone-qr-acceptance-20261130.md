# HA 手機 QR 相容性修正與 2026-11-30 實測

此修正尚未發布映像或部署；現行 HA 仍是 `0.1.7-rc.27`。修正從主線
`1fbfe4b` 分出，完整機器可讀證據見
[validation/ha-phone-qr-20261130.json](validation/ha-phone-qr-20261130.json)。

## 問題與修正

HA 管理入口原本把上游的 `inviteUrl` 畫成 QR。今天從 HA、PaaS 真實後端
核對，該格式是 `openmausbot://pair?address=…&token=…&name=…`。

手機端 `WOOWTECH/woowtech_mika_smart_app` 的 `ea52da8`，
`app/src/main/java/com/wangzan101/mika/woowbot/BotPairingQr.kt` 接受：

- 與選定服務同源的 `https://…/pair#code=…`。
- 僅含 `address`、`code` 的 `openmausbot://pair`，並轉為網頁配對網址。

它不接受目前 HA 的 `token`、`name` 邀請格式。這是不同協定，不是顯示相同
圖案即可相容。手機端這一項是原始碼核對，沒有宣稱執行 Kotlin 或相機測試。

本次讓 HA 手機頁 QR 使用已設定的 `public_url` 與同一次短碼，保留
「開啟 App」的原始 invite，以及既有手動配對欄位。不增加額外配對，不送交
第三方 QR 服務，不把 HA Ingress URL 放進手機 QR。瀏覽器配對不變。
手機新版掃描器的網頁格式要求 HTTPS；HTTP 區網入口不能宣稱掃描器相容。

## 已執行

| 層次 | 實際結果 | 範圍 |
|---|---|---|
| 包裝檢查 | 297 Node、8 Python、18 分發自我檢查通過 | 固定上游 source；不是全部上游測試 |
| 隔離真應用與 Chromium | 12 個檢查通過，無 runtime exception、OOM | rc.27 成品只掛載修正的 portal；HA 身分／Supervisor 傳輸為 fixture |
| QR 解碼 | Chromium 將畫面上的 SVG 畫到 PNG，OpenCV 解碼後雜湊與 HTTPS 短碼連結一致 | 不是實體手機鏡頭 |
| 配對取消 | 重新產碼舊碼被拒絕；取消手機碼後回 401；既有瀏覽器登入仍有效 | 真 app 後端 |
| 舊 App 連結 | 可見按鈕仍指向原始 invite | 未啟動原生 App |
| 配對頁排版 | 320、360、1440 像素無橫向溢出 | HA 專用配對頁 |
| HA／PaaS 公開登入 | 真瀏覽器配對表單、碼不可重用、登出後拒絕存取 | 每站自己的短效測試 session，已清理 |
| HA／PaaS 權杖 | 真實等待至少 61 秒；到期碼／token、登出舊 token、管理員撤銷均拒絕 | 伺服器存取 token；不是 FCM token |
| HA／PaaS 六個設定頁 | 手機與裝置、AI、Vault、匯入匯出、成員、外觀的頁名與內容符合 | 真 Chromium DOM 操作；未改設定或驗全部按鈕 |
| HA／PaaS 主畫面縮放 | 隔離 Chrome 158 真實產生畫面與截圖，1440→390→320→1440 均無溢出 | 已排除本機 Chromium 停幀造成的 mirror 假象 |
| HA／PaaS CSV | 上傳 201、同 uploadId 重試同檔、下載位元組一致、未授權拒絕、刪除後 404 | 合成繁中/BOM/逗號/引號/跨行 CSV；不是手機選檔或分享 |

隔離容器使用 `--network none`，只在自己的 network namespace 設定
Supervisor loopback alias。沒有在 HA 建置映像、加入正式網路、掛載正式資料，
也沒有在測試中連線 Odoo 或呼叫模型。測試容器、暫時資料及 QR 圖均已移除。

可在有 Docker 與該成品的環境重跑：

```sh
EXPECTED_IMAGE_ID=sha256:9748a39624820e09522168ebaef66ec356210b265d16dd9374e94cdbaab4427d \
  bash scripts/test-candidate-pairing-loopback.sh \
  sha256:9748a39624820e09522168ebaef66ec356210b265d16dd9374e94cdbaab4427d \
  /private/qr-evidence
```

若從另一個容器操作宿主 Docker，`PAIRING_HOST_ROOT`、`PAIRING_HOST_OUT`
可指向 daemon 實際看見的 repo 與輸出路徑；它們只改 bind source。
原本外部 builder 的 `test-candidate-pairing.sh` 也已更新 QR 解碼預期值。

## 尚未完成

- 發布含修正的新映像、安裝後的真 HA Ingress 驗收。
- 實體手機鏡頭掃描外部螢幕、取消前不兌換、確認後成功配對。
- Android CSV 選取／預覽／分享、Wi-Fi／行動網路切換。
- FCM token 更新、登出解除推播、移除／重裝綁定的生命週期。
- 三版所有頁面、按鈕與設定保存逐項對齊；六個設定頁開啟不等於全部操作驗收。
- 客戶乾淨安裝、發佈通道、升級回滾與維運驗收。

本機沒有 ADB 裝置；Podman 站可透過公開 HTTPS 到達，但本主機 SSH 金鑰
未被 Podman 主機接受。上述缺口不以舊版本的手機結果或別站通過結果代替。
