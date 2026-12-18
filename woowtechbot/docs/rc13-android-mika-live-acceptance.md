# rc.13 Android 原生與發布頁實機續測（2026-11-22）

使用者重新提供 Mika MCP 後，已在原 woowtech HA 的 **0.1.7-rc.13** 完成原生 App 連線、真實聊天、背景返回，以及 Android Chrome 的發布頁 module／JSON／草稿保存。這輪使用實際安裝版與 CF 網址，沒有替換伺服器回應，也沒有重建或重啟 HA。

[機器可讀證據](validation/installed-ha-rc13-android-20261122.json)區分手機回報與 HA 獨立核對。映像 config digest 為 `sha256:fac87f596cfcd981bbc462c7cc34d82af04c08c916e799b239396d57cb09aa48`；程式 merge 為 `a56e29b6d17d6074844ac2924e895882e7b7eaf7`，本輪由證據基線 `b2f321411703e4a04f2b5e5b39b44b93bff7d3e6` 續測。

## 連線與證據來源

MCP initialize／tools/list 成功，伺服器回報 `mika / woowtech agent / 0.1.37-woow.11`，協定 `2025-11-25`，共 10 支工具。裝置即時狀態為 interactive、user_unlocked、ready，沒有鎖定；本輪不需要呼叫 unlock。先前的解鎖失敗與模型額度不足紀錄保留為歷史結果，不再當作本輪阻礙。

手機起初選擇舊 `paas-bot.example.com`；Mika 從已保存連線切到 `local-woowtechbot`，實際讀取 Connection 的 Address 為 `bot.example.com`、Connected。沒有新增配對或更改連線設定。本日先前已確認裝置為 Pixel Tablet／Android 16、官方 MausBot 2.0.0；這輪只重新確認 package，未重新查硬體、OS 或 App 版號。

手機操作與畫面讀值來自實體裝置的 Mika task answer。主線另外建立兩個專用 bot、呼叫真實 Claude Haiku、查驗 HA 訊息歷史與通知狀態，並比較手機讀回的未知測試字串。字串未放入相關手機讀取指令，因此不把 task goal 的回音計為畫面證據。私密端點、bearer、裝置連線資訊及原始訊息不隨本文件發布。

## 原生 App 結果

| 項目 | 實際結果與範圍 |
| --- | --- |
| HA 連線選擇 | `com.openmausbot.companion` 使用既存 HA 連線，Address 與 Connected 均由手機面板讀取。 |
| 原生訊息讀回 | 專用 HA bot 的未知回覆字串與伺服器完全相同，排除讀到舊沙盒。 |
| 背景返回 | 透過支援的 launchApp 開啟 `com.android.settings`，回報時間至 HA 啟動新模型回合相隔 79.31 秒；返回後讀到第二個未知回覆，沒有手動選回對話、重配對或手動重連。未連續觀察背景程序，不能宣稱全程保持 socket。 |
| 從原生 UI 傳訊 | Mika 在 App 輸入一次指定訊息；HA 完整歷史確認 user 1 則、精確模型回覆 1 則、工具事件 0。伺服器時間差 1,385 ms，不是手機端端到端延遲。 |
| HA 通知已讀 | 開啟原對話後，同一則專用 HA 通知從未讀變已讀，主線未呼叫已讀 API。這不是 Android 系統通知投遞、通知點擊或 FCM 的證據。 |

最初要求 Android Home 的 task 轉為 `hand_to_user`；Mika 明確不支援此操作，主線取消該自有 task，之後另用 Settings 背景路徑完成。沒有用回答工具偽稱使用者已操作，也未將 Home 路徑記成通過。

## Android Chrome 發布頁結果

另一個專用 bot 用真實 `publish_app` 發布合成頁，model exit 0、工具錯誤 0，一次發布；一次 ToolSearch 僅用於 Claude 的工具定義查詢。所有頁面經 `https://apps.example.com`，package 為 `com.android.chrome`。

| 項目 | 實際結果 |
| --- | --- |
| ES module／相對 JSON | module import 與 fetch 分別顯示兩個不同的未知字串，均與主線預置值相同。 |
| 頁面互動 | 數量 2 × 單價 120.5 = `241.00`；再輸入 3 × 0.1 = `0.30`。 |
| 草稿與重新整理 | 在 UI 編輯、儲存專用草稿後，點 Chrome 重新載入，內容精確保留，頁面載入次數為 2。 |
| 新分頁再開 | 使用新 Chrome 分頁開同一實際發布網址，沒有重填草稿；內容精確保留，載入次數為 3，module 與 JSON 仍成功。 |

這是 Android Chrome 的結果，不能稱為原生 MausBot 內嵌網頁、原生 QR 或 deep-link 成功。發布頁只用本輪合成資料；未讀取私人文件。

## 清理與回復

手機已清空並儲存本輪專用草稿、關閉兩個專用分頁，其他分頁保留。還原原連線時，先選中的同名舊紀錄顯示「此裝置已取消配對」；沒有重配對，而是選另一個既存連線。之後另做唯讀核對，實際 Address 為原 `paas-bot.example.com`、Connected，面板已關閉。這是遇到舊配對警告後恢復，不能記為首次選取零錯誤；最終未重新取得保存連線總數，因此不宣稱逐筆比對了三筆紀錄。

兩個專用 bot、專用發布網站與資料夾已刪除。測前／後精確 ID 集合確認原 bot 1、session 2、published app 0 保留；應用設定與資料格式雜湊、映像 digest、外掛選項及三個 CF 1.1.3 的選項／版本／運作狀態完全相同。最終 healthy、boot auto、無 OOM，RestartCount 0。續測登記表的 11 個 task 中 10 個 done、Home 路徑 1 個 cancelled；較早的連線 pilot 亦已 done，沒有取消其他人的 task。

頁面草稿只由 UI 儲存成空字串，未清除整個來源或 Chrome 儲存；專用載入計數可能仍留在該來源的 localStorage。沒有把清理說成清空所有手機資料，也未動既有模型登入、備份或原 bot 對話。

## 尚未涵蓋

本輪沒有驗證 Android Home／Power、系統通知點擊與問題選項、相機 QR／deep-link、FCM、Wi-Fi／行動網路切換、鎖定後自動回到原對話或長時間背景程序存活。也沒有重做 rc.13 整機重啟、完整災難還原或公開商店／GHCR 分發。先前版本的已完成項目仍依各自版本與證據保留，GitHub／GHCR 維持私有 experimental。
