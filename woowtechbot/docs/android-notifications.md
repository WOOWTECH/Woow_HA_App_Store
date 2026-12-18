# Android 原生通知

使用官方 MausBot Android App 配對 HA 外掛後，Android 通知權限與 App 的「保持連線」是兩個不同設定。通知設定不需要填入電子郵件或 Mailcow 憑證。

## 開啟通知

1. 在 MausBot 的通知設定按「啟用通知」，允許這個 App 發出通知。
2. 若權限仍未生效，按「開啟通知設定」，在 Android 的 MausBot 專屬頁開啟所有通知，再回到 App。不要修改其他 App 或全系統的勿擾設定。
3. 需要 App 在背景繼續收到提醒時，再使用 MausBot 的「保持連線」。App 說明此模式會增加耗電；它維持與 HA 服務的連線，不是設定 Mailcow 或登入另一個雲端帳號。

配對的 HA 服務網址仍須能從裝置目前的網路連到。HA Ingress 是網頁入口；原生 App 使用獨立的服務網址。

## 兩種通知路徑

| 狀態 | 通知來源 | rc.11 的範圍 |
| --- | --- | --- |
| App 開啟或最近剛進背景 | App 從服務的事件連線收到通知，交給 Android 顯示 | 可在既有 HA 入口實測，不需上游帳號 |
| 「保持連線」開啟，App 的背景連線仍存活 | 同一條事件連線產生本機通知 | 已觀察背景回覆通知；鎖定事件另有通知與原對話讀回證據，點擊通知仍未驗 |
| App 連線已結束或背景服務被系統移除 | FCM 遠端推播 | rc.11 標準啟動未配置這條路徑，不能宣稱 App 完全關閉後仍會提醒 |

固定上游將手機 push 預設關閉；HA launcher 也明確停用上游 control plane。真正 FCM 投遞還需要相符的 App build、裝置註冊、installation credential 與可發送的 relay。只開 Android 通知權限或 `OMB_PHONE_PUSH` 不能代替這些條件；`OMB_PHONE_RELAY` 則是另一種連線傳輸，與通知推播不同。

## 實測紀錄

2026-11-22，Pixel Tablet／Android 16 上的 Play MausBot 2.0.0 原本 `POST_NOTIFICATIONS` 未授予、「保持連線」關閉。本輪透過 Android 的 MausBot 專屬設定頁，實際將通知權限改為 granted，總開關為開啟。當時尚未顯示具名 channel；這不等於已證明沒有 channel。

| 情境 | 實際觀察 |
| --- | --- |
| 保持連線關閉 | 自有 bot 的真實回覆完成、HA 產生未讀 `done`；開 App 前兩次查詢均無系統通知，手動進原對話能讀到精確回覆。時間未精確落在上游所述 25 秒 grace 內，不判定 grace 功能失效。 |
| 保持連線開啟 | Android Settings 在前景 77 秒，已有「MausBot 正在保持連線」常駐通知。隨後真實模型完成回覆，另出現自己 bot 的 finished 通知，body 與預期 nonce 相同。 |
| 返回原對話 | HA 的同一個 `done` 從未讀變成已讀；主線沒有呼叫標記已讀 API。這與系統通知是否收起分開核對。 |
| 自然鎖定 | 主線先確認 `device_locked:true` 再發模型回合，完成後仍確認鎖定。解鎖後、開 App 前取得對應回覆的系統通知；回到原對話可讀精確 nonce，等待 10 秒只有一則回覆，回覆通知與摘要消失、連線常駐通知仍在。 |
| 點擊通知 | Mika 無法展開通知列，交回人工操作；主線取消自己的待處理任務，沒有代答或改用後端呼叫冒充點擊。此項未驗。 |

鎖定事件的通知 `when` 早於解鎖，但沒有獨立取得 OS `postTime`，也未直接觀察鎖屏通知畫面。它證明「鎖定期間產生的事件，在開 App 前有通知」，不能擴大成精確鎖屏投遞延遲或所有省電狀態都可靠。上述是持續連線的本機通知，不是 FCM 遠端推播。

後續問題通知測試已由真實 Claude 回合產生 `question` 待答卡；手機端接著遇到 Mika `unlock_failed`、`attempt_blocked:true`，主線立即停止重試並請使用者手動解鎖。問題 channel、選項回覆與通知點擊仍不能算通過。這不是 HA 或模型帳號登入失效的證據。

11/23 rc.14 補測：Mika 在原生 App 回答選項卡片，HA 紀錄由平板回答、bot 照答案回覆；使用者從通知列點 bot 回覆的通知，App 開到該對話並看得到隨機標記；鎖定 5 秒再解鎖，仍停在同一個對話。問題 channel 本身仍未單獨核對。見 [rc.14 實機驗收](rc14-live-acceptance-20261123.md)。

自己的待答回合、臨時 bot 與通知紀錄已清理，原本 1 個 bot、2 個配對 session 保留。App 安裝、通知權限與「保持連線」留給使用者；手機鎖定中，清理後畫面沒有重驗。HA 容器保持同一個 rc.11，健康正常、零重啟與 OOM。

實際數據見 [通知證據](validation/android-notifications-20261122.json)，其他原生結果見 [原生手機驗收](native-mobile-acceptance.md)。固定上游依據為 `v0.1.169` 的 [phone-push.md](https://github.com/milind-soni/OpenMausBot/blob/v0.1.169/docs/phone-push.md)、[phone-push.ts](https://github.com/milind-soni/OpenMausBot/blob/v0.1.169/server/phone-push.ts)，HA 的固定設定見 [launcher.cjs](../addon/launcher.cjs)。
