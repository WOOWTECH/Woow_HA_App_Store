# 手機手動配對欄位：真 HA 整合驗收

rc.12 已在原 HA 安裝。2026-11-22 的獨立補驗完全不替換回應，直接核對實際載入的 app.js、style.css、index.html SHA-256，並通過真剪貼簿、取消舊碼、畫面碼兌換、輪詢清空及三種手機尺寸；完整結果見 [rc.12 安裝驗收](rc12-cf-live-acceptance.md)。該次沒有重等自然 TTL，也不代表原生 App 操作已通過。以下保留候選 overlay 的原始歷史範圍。

2026-11-22，候選 `069cbbe00a5e93c5d993074662167cf2f324c73b` 的三個前端檔案，在 Chromium 153.0.8010.12 連接真實 woowtech HA、原 `local_woowtechbot 0.1.7-rc.11` 後端完成驗收。[PR #7](https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on/pull/7) 已合併為 `be23daf8ced2acdf69260ad9859ad8427e504f7f`，[合併後 CI](https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on/actions/runs/44976437576) 成功。

## 實際測試範圍

Playwright 只在自己的瀏覽器替換 `index.html`、`app.js`、`style.css`，沿用實際回應的 CSP 與驗證限制。HA 登入、管理員查驗、產碼、取消、兌換與 session API 全部使用真後端，沒有 API 替身。實機容器及映像沒有修改；此證據是候選前端的整合驗收，不能當作新版映像已安裝。

pending 依 HA user ID 與配對種類分開。先以原管理員完成唯讀檢查，再建立 UUID 命名、隨機密碼的臨時 HA admin，確保新碼不覆寫既有使用者的 pending。credentials、碼及 session 只存在記憶體，沒有錄影、帶碼截圖或輸出憑證。

| 項目 | 真實結果 |
| --- | --- |
| 無待用碼 | 欄位清空、複製停用、QR 隱藏；真 HA auth／status／pending 均正常 |
| 產生手機碼 | 唯讀地址與正規化 12 字元碼符合後端；QR／invite 屬同一組配對 |
| 複製 | 兩個按鈕各寫入真正 clipboard，逐值相等；沒有用 stub 代替 clipboard |
| 取消 | 欄位、QR、連結及期限全部清空；後端 pending 不存在，舊碼兌換回 401 |
| 已使用 | 畫面上的 12 字元碼成功兌換；正常輪詢後清空，已登入 session 保持有效 |
| 自然到期 | 獨立專項真實等待 599.823 秒；欄位／QR／連結清除、複製停用、後端 pending 消失、舊碼回 401 |
| 手機尺寸 | 有效碼狀態下，320／360／390 px 無水平溢出，欄位與按鈕可見，按鈕至少 44 px |
| 清理 | 自建 pending、app session、HA user、兩個 HA 登入及 clipboard 全清；原 HA user ID 保留 |

active 與 expiry 各記錄一個登入階段 HA frontend 來源的例外，根因未判定；未記錄到候選 `app.js` 來源的例外。上述行為檢查與清理仍全部通過，沒有宣稱整個 HA frontend 零錯誤。

active 測試沒有等待自然到期；後續獨立 expiry 專項只產一組碼，依真實時鐘等待，沒有取消、兌換、重產、改時間或 API 替身。20 個等待片段皆 ≤30 秒，到期預定為 `02:47:02.206 UTC`，前端於 `02:47:03.728 UTC` 確認「已到期」。舊碼拒絕與隔離清理均通過；沒有重跑已過的 cancel/use 套件。原生 App、相機 QR 與新版映像部署不屬於這個瀏覽器測試。完整資料見 [唯讀證據](validation/pairing-manual-readonly-20261122.json)、[active 證據](validation/pairing-manual-active-20261122.json)及[自然到期證據](validation/pairing-manual-expiry-20261122.json)。

## 重現方式

使用具有 Playwright 的隔離 Python 環境，在已獲授權的 HA 測試窗口執行：

```sh
export HA_ORIGIN=https://ha.example.com   # 受測 HA 的來源；腳本不內建主機名稱，未設定會停止
HA_UI_TEST_CHROMIUM=/path/to/chromium python3 scripts/test_pr7_phone_manual_active_live.py
HA_UI_TEST_CHROMIUM=/path/to/chromium python3 scripts/test_pr7_phone_manual_expiry_live.py
```

未指定執行檔時使用 Playwright 自己的 Chromium。HA 帳密由互動隱藏輸入提供，不放在命令列或證據中。runner 會建立自己的臨時管理員，結束後撤銷自己的登入與配對、刪除自己的使用者；結果在忽略的 `.test-pr7-ui/active-result.json` 與 `expiry-result.json`。active 的 `complete:false` 保留當次未等到期的範圍；限定測試成功指標分別為 `active_checks_passed:true`／`expiry_checks_passed:true` 與所有 cleanup 檢查為 true。expiry 的 `complete:true` 只指該專項完成，不代表原生與部署驗收全部完成。

三檔替換 helper 固定檢查 PR7 的 SHA-256，避免把之後不同版本的前端誤報成此候選；更新產品後應另建對應版本的驗收，不直接改舊證據。這個來源檢查與 Python 語法檢查只是 runner 檢查，不當成 HA 實測。
