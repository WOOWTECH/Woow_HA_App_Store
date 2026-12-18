# rc.14 實機驗收：文件讀取、升級重啟與平板補測（2026-11-23）

rc.14 把 PaaS 已上線的 `document_read`（修補 0011–0013）帶進 HA 外掛，見 [PR #21](https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on/pull/21)（merge `44315f755c505a1bd7cd73977b6e542204c2351f`）。本篇記錄它在原 woowtech HA 的升級、整機重啟、真模型文件讀取，以及同日在平板補測的原生 App 項目。

- 映像：`ghcr.io/woowtech/amd64-woowtechbot:0.1.7-rc.14`。OCI index `sha256:cebe1d555dadacd6f4877aae7c5fb651060f52af62be8b3b74874d3faa4c0e25`，amd64 manifest `sha256:03f5eaab55124808007542a45fe9b56f7b7cd6d4c94698c821cb0063d4f36af2`，config digest `sha256:1e364ccf4e6d2513f146a2a371ab9d20ff27d50b13df303f96e0bd897afd13fd`。HA 實際執行的容器就是這個 config digest。
- 模型：這個 HA 的 Claude 帳號，所有 Claude Code 模型都走「額外用量」，而額度已經用完，Claude 回合會被拒絕。因此測試 bot 都用 Codex `gpt-6.2-sol`。使用者也已自行把 MausBot 換成 Codex。實機測試沒有用 mock。
- 平板：Pixel Tablet／Android 16，Google Play 版 MausBot 2.0.0。透過使用者授權的 Mika 操作；Mika 做不到的兩項由使用者動手。

[機器可讀證據](validation/installed-ha-rc14-20261123.json)。時間都是台北時間。

## 結果

| 項目 | 結果 | 證據 |
| --- | --- | --- |
| rc.13 → rc.14 升級 | **通過** | 升級前建立只含本外掛的 partial backup `55fd4308`（`woowtechbot-before-rc14-3271401c`，76,318,720 bytes）。公開網址每 2 秒探測一次：只有 16:36:12～16:36:16 三次回 502，16:36:18 起回 200，停機約 6 秒。bot／session／已發布 App 的 ID、`config.json` 與 `data-format.json` 雜湊、本外掛與三個 CF 外掛的選項雜湊，升級前後都相同。容器 healthy、沒有 OOM、重啟次數 0。 |
| 整台 HA 主機重啟 | **通過** | 使用者同意的時段，16:37:32 下指令重啟。公開網址從 16:37:35 開始不通：先回 502，16:38:13～16:39:29 回 530（Cloudflare 連不到通道），再回 502，16:41:18 恢復 200，共約 3 分 43 秒。之後到 16:57 探測結束的 16 分鐘內，沒有再失敗過。外掛由 boot auto 自行啟動，上述 ID、雜湊與選項都和重啟前相同。 |
| `document_read` 真模型讀 PDF／XLSX／CSV | **通過** | 16:51 起，一個只開 `native:*` 與 `mcp:agents:document_read` 的 Codex bot，在同一個對話依序收到三則附件訊息（合成檔，經 `/api/files` 上傳，提示要求用 `document_read`、不要用 shell）。三次模型都呼叫 `document_read` 成功，回覆含未事先告知的隨機標記與正確數值：PDF 17／29／493（36 秒）、XLSX 13／19／247（16 秒）、CSV 23／31／713（12 秒）。 |
| 原生 App 回答選項卡片 | **通過** | 18:55 讓測試 bot 用 `ask_user` 問「R6 選項測試二：請選一種水果」。App 卡片顯示蘋果、香蕉、葡萄，另自動附「其他」。Mika 點「葡萄」後要再按「提交答案」才送出，送出後卡片變成 Q／A 紀錄、不能再點。HA 紀錄這張卡由 `Pixel Tablet` 工作階段回答，bot 在 18:57:04 回覆 `R6-ANSWER2: 葡萄`，回合成功。 |
| 點通知開啟對話 | **通過**（使用者動手） | 19:31 測試 bot 回覆隨機標記 `R6-TAP2-80E5C5`，MausBot 在背景。使用者從通知列點這則通知，App 開到該 bot 的對話，畫面上看得到標記。HA 端該 bot 的未讀旗標在 19:38 查詢時為 false，表示對話確實被打開過。 |
| 鎖定後回到原對話 | **通過**（使用者動手） | 停在上一項打開的對話，按電源鍵鎖定，5 秒後解鎖，畫面仍是同一個對話。 |
| 配對邀請連結（deep link） | **可用，但 App 沒有確認畫面** | HA 產生的 `openmausbot://pair` 連結被 App 接受並兌換成功，見下節。App 2.0.0 沒有顯示確認畫面就直接配對，還多建了一筆同名連線。這是 App 的行為，HA 與 PaaS 用同一套伺服器程式產生連結，兩邊會一樣。 |

通知送達本身在 rc.13 時（16:03）也測過：bot 回覆後，系統通知列出現在 `bot_messages` 類別。

## 配對邀請連結

為了測試，從容器本機 API 產生一個專用邀請：只給 `client` 權限，邀請 10 分鐘有效，兌換出的工作階段 60 秒就到期（避免誤配對後留下可用的權杖）。連結格式為 `openmausbot://pair?address=https://bot.example.com&token=…&name=local-woowtechbot`，只有 address、token、name 三個欄位。

1. 19:00，Mika 用 Android 的 ACTION_VIEW 把連結送給執行中的 App。App 回到首頁、關掉原本開著的對話，**沒有出現確認畫面**。
2. HA 在 19:00:53 建立新的 `Pixel Tablet` 工作階段（client，19:01:53 到期），表示 App 已經自動兌換。上游公開的 1.5.0 文件寫的是「掃描後先填入確認畫面，使用者確認前不送出任何請求」；已安裝的 2.0.0 原始碼沒有公開，這條路徑的行為不同。
3. 60 秒到期後，App 顯示「此裝置已取消配對／此連線已在你的電腦上移除。請重新配對，才能繼續在此查看聊天。」Mika 沒有按「重新配對」，按「使用另一部電腦」，App 切回原本那筆連線（原工作階段 19:02:13 再次上線）。
4. 這時「設定 › 電腦」有三筆：兩筆 local-woowtechbot，加上 woowtechbot（paas-bot.example.com）。多出來的是失效的那筆。Mika 長按未使用中的那筆，確認視窗寫「要從這支手機移除 local-woowtechbot 嗎？／在這支手機上忘記它及其已儲存的聊天。」，按「移除」後清單恢復成兩筆。

實務上：已經配對過同一台伺服器的手機，不要再打開它的配對連結，否則會多一筆同名連線。若已經多出來，長按未使用中的那筆移除即可。Mika 的工具只允許送一次連結，所以沒有再測冷啟動時的行為。

## 文件讀取的設定注意

Codex bot 若要限縮工具，`toolScope` 一定要保留 `native:*`，否則 bot 無法啟動，會出現 `codex: native tool selection is not supported by this engine`。前兩次嘗試（16:42、16:46）就是只開 `mcp:agents:document_read` 而失敗。

那兩次失敗觸發了 OpenMausBot 內建的事件通報：系統自動在使用者的 MausBot 對話貼出事件報告，MausBot 用 `app_settings` 唯讀查了兩次設定（`find`、`get`）後回覆，沒有改任何設定。這兩則留在使用者的對話裡，沒有刪除。它們引用的兩個 625 bytes 合成 PDF 也因此還在附件區，沒有被回收。

## 已知限制

- 本機測試 `agents-bridge.test.ts` 有一項排序斷言失敗：搜尋「extract PDF text from an attachment」時排第一的是 `extract`。PaaS 已上線的同一份原始碼也一樣失敗。模型的提示會直接指名 `document_read`，不影響讀檔。
- HA 上的 Claude 帳號額外用量用完時，Claude bot 會被拒絕。這是帳號計費狀態，不是外掛的問題。
- 官方 App 2.0.0 從選檔器選 `.csv` 會說不支援，上游修正 milind-soni/OpenMausBot#7084 仍在等待。CSV 改成 `.txt` 或壓成 ZIP 可以上傳。
- Mika 在自己的虛擬畫面操作，那個畫面沒有通知列，也沒有鎖定畫面，所以點通知和鎖定測試只能由人動手。MausBot 開在使用者的主畫面時，Mika 也不能在自己的畫面打開它。

## 清理

- HA：三個測試 bot 與素材目錄已刪除。測試對話引用的 5 個附件，刪除後只剩 2 個還在附件區，就是上節事件報告引用的 PDF；附件一律交給應用自己回收，沒有直接刪檔。測試邀請已兌換並到期，沒有未使用的邀請。19:41 最後快照：`config.json`、`data-format.json` 雜湊與升級前相同，工作階段同樣是那 3 個，bot 只剩 MausBot，沒有已發布 App；本外掛與三個 CF 外掛的選項都沒變。容器 healthy、沒有 OOM、重啟次數 0。
- 平板：重複的連線已移除，App 已切回 paas-bot.example.com 並顯示已連線，清單恢復成 local-woowtechbot（已儲存）與 woowtechbot（已連線）兩筆。

## 仍未完成

用相機掃 QR、FCM 遠端推播、行動網路切換尚未實測；CSV 要等上游 App 更新。GitHub／GHCR 仍為 private，公開分發範圍待產品決定。
