# rc.13 Android 附件四項追蹤（2026-11-23）

本篇接續 [原生附件驗收](rc13-android-attachment-acceptance.md)，專測上一輪留下的四項：原生 CSV 上傳、Excel 直接點附件開啟、手機 ZIP 解壓、清楚照片辨識。HA 外掛維持 **0.1.7-rc.13**（config digest `sha256:fac87f596cfcd981bbc462c7cc34d82af04c08c916e799b239396d57cb09aa48`），平板上的原生 App 維持 Google Play 版 `com.openmausbot.companion` 2.0.0；本輪沒有更換映像、App 或配對。實機操作透過使用者授權的 Mika，模型是真正的 Claude Haiku（`claude-haiku-5-5`），沒有 mock。

[機器可讀證據](validation/installed-ha-rc13-attachments-r4-20261123.json)記錄 HA 交付、平板操作、HA 端交叉核對、上游修正測試與清理。實機測試時間為台北時間 10:44–11:22，清楚照片補測為 12:30–12:57。

## 結果

| 項目 | 結果 | 證據 |
| --- | --- | --- |
| Excel 直接點附件開啟 | **通過** | 點 `r4-ledger.xlsx` 附件卡後出現 Android「開啟方式」，選項為「編輯器」（`org.billthefarmer.editor`）與「試算表」（Google Sheets）。選試算表並按「僅限一次」，預設開啟方式未變更。工作表 Ledger 的 A1:D5、F1:F2 逐格相符，包括事先沒有告知的隨機測試碼。上一輪看到文字編輯器並被要求「所有檔案存取權」，與選擇器中的「編輯器」行為一致，不是 App 的開啟關聯錯誤。 |
| 手機 ZIP 解壓 | **通過** | 從附件卡長按 → 分享 → Save on device，存到本輪專用資料夾。Files by Google 內建「解壓縮」可用，會解到 `r4-bundle/r4-bundle-300096c9/` 子資料夾（Files 不能選目的地，原 ZIP 保留）。README 52 bytes、CSV 164 bytes，SHA-256 與 HA 原檔相同，CSV 三列隨機碼盲核對相符。Files 沒有內建 CSV 檢視器，CSV 內容改用唯讀指令讀出。 |
| 原生 CSV 上傳 | **仍未通過，已定位原因** | 已安裝的 2.0.0 從系統選檔器（`com.google.android.documentsui`）選 `r4-input.csv`，顯示 `r4-input.csv isn't a supported attachment. Try an image, PDF, text, Word, Excel, PowerPoint, audio, video or archive file.`。同資料夾內容完全相同（同一個 SHA-256）的 `r4-input.txt` 則被接受：HA 收到 164 bytes、雜湊相同，模型讀出 3 列，逐列 110／178／42，總和 330。這證明是 App 依檔案類型拒收，不是內容或伺服器的問題。修正已送上游，見下節。App 更新前，CSV 可以改成 .txt 或壓成 ZIP 再上傳。 |
| 清楚照片辨識 | **通過（補測）** | 第一次（11:09–11:17）兩個鏡頭的畫面都有人物，依隱私規則沒有附加、沒有送出，DCIM／Pictures 也沒有新檔案。使用者把平板立好後，只用後鏡頭補測：先看取景、確認沒有人才按快門。HA 收到一張新的 3072×1728 JPEG（835,705 bytes），平均亮度 145.9（上一輪暗圖為 22.2），不是任何測試素材。模型列出 4 個主要物件與顏色，並讀出包裝與書封上的文字，與 Mika 送出前自己的描述一致。 |

## CSV 修正（上游 PR）

- PR：[milind-soni/OpenMausBot#7084](https://github.com/milind-soni/OpenMausBot/pull/7084)，草稿，base 為 `android-release/v1.5.0`，head 為 `3c61eb0cd98bae79900f8537d1b2c65deca27b37`。公開的 Android 原始碼只到 1.5.0，Play 版 2.0.0 的原始碼沒有公開，所以這個修正無法直接套到已安裝的 App，要等上游發版。
- 修正內容：把 Android 文件提供者回報的 `text/comma-separated-values` 正規化成 `text/csv`，涵蓋選檔、分享、附件檢查與 HTTP 上傳。HTML、執行檔與其他不支援的格式仍會拒絕。
- 外部建置機的驗證結果：
  - 獨立 core（Gradle 8.14.3 容器）：原版跑兩項新測試都失敗，候選 79 項全過。
  - App 單元測試（Android SDK 37、Gradle wrapper 9.5.0）：針對性 18/18；完整 **970/970**，0 跳過。
  - 用上游原設定跑完整 core，606 項中 605 項通過。唯一失敗的 `ConnectionTest.zonedIpv6UsesScopedAddressOnTheRealOkHttpConnectPath` 在未修改的原版同樣失敗，原因是建置容器只有 `lo` 的 IPv6，與本修正無關。
  - `:app:assemblePreview` 成功，另裝版 APK 39,151,036 bytes，SHA-256 `8cf8b1f77330c2eadbda35f81b751a48e4267ba7f5a24f748c31afee73a707d6`；沒有安裝到平板。
- 上游 CI 狀態為 `action_required`，要等維護者核准才會執行，不能算 CI 通過。

## 清楚照片補測（12:30–12:57）

補測使用另一組 R5 測試 bot，規則改成只用後鏡頭，而且按快門前先看取景：畫面有人、太暗或模糊就不按。

1. 12:31：取景三次都幾乎全黑（平板背面貼著平面），沒有按快門。
2. 12:37：第一張照片失焦，按了重拍；重拍後取景又全黑，取消。沒有附加或送出照片。
3. 12:53：使用者把平板立起來、背面鏡頭朝向有光線的牆邊後，取景清楚，拍一次就通過：
   - 平板 App 內「＋ → Take photo」開啟 Google 相機，沒有出現權限視窗；照片附到草稿後送出一次。
   - HA 收到 `Photo.jpg`，835,705 bytes，3072×1728 JPEG，SHA-256 `6d865bb0477c391efe02c888b106732468ca5d7f2f3ccf5af2fa43cdd4acf877`。Pillow 實測平均亮度 145.89、標準差 57.17、低於 32 的暗部只占 4.1%。
   - 模型回覆列出 4 個主要物件（玩具、工程車、童書、彈跳床）與白牆背景，讀出包裝與書封上的文字，看不清楚的小物件明確說不列入；與 Mika 送出前的描述（白牆、玩具、橘色車、藍色物件、彈跳床）一致。

第 3 次的 Mika 任務整體標成 failed，原因只有最後一步：把 App 切回 paas-bot.example.com 時，這台伺服器剛好在重新部署（見「觀察」），連不上。拍照、上傳與模型辨識都有 HA 端的獨立證據，所以只把這一項判定為通過，沒有把整個任務改判成功。

## 清理

- 平板：核對本輪 5 個檔案的名稱、大小與 SHA-256 後，刪除專用資料夾；未送的草稿已清；App 已切回測試前選用的連線；沒有新增配對。相機補測沒有存進相簿的新照片。
- HA：R4、R5 兩組測試 bot 與帶 `.owner` 標記的素材目錄都已刪除，追蹤的附件副本（R4 5 個、R5 1 個）全部由應用 GC 回收。兩次測後快照都是 bot 1、session 3、app 0；外掛版本、設定雜湊、映像與三個 CF 外掛都與測前相同，外掛 healthy、沒有 OOM、RestartCount 為 0。

## 觀察

- 平板的已保存連線中原本有兩個都顯示「woowtechbot」，其中一個是已被伺服器取消配對的 PaaS 服務（old-paas-bot.example.com），測試時曾被誤點。經使用者同意後已刪除，只影響平板本機的紀錄；現在清單剩 HA 的 local-woowtechbot 與 paas-bot.example.com。
- Mika 遠端解鎖原本為 `attempt_blocked`。依渥屋助理原始碼，只有在手機上重新輸入 PIN／密碼才會解除，手動解開螢幕或切換開關都不會。使用者在提供 MCP 的渥屋助理（io.woowtech.agent 0.1.37-woow.11）重設後，12:37 讀到 `attempt_blocked=false`。
- 12:57 前後 paas-bot.example.com 回 502：這個網址目前由 PaaS 上的 woowtechbot 服務提供，該服務正在換新版映像（另一條工作線的發版），舊 pod 已停、新 pod 還在下載映像。與本輪測試無關，本輪沒有變更它。

四項中三項已通過；本輪仍未標成完整商用驗收，原因是已安裝 2.0.0 的 CSV 拒收要等上游 App 更新。

## 11/26 上游與實機狀態更新

- 上游維護者於 11/23 **關閉但未合併** [CSV 修正 PR #7084](https://github.com/milind-soni/OpenMausBot/pull/7084)：Android 1.5.0 分支已不維護，現行手機 App 原始碼不在該 repo；維護者表示會將同一個 `text/comma-separated-values` → `text/csv` 修正帶入現行 App。上文「草稿」與 CI 待核准描述是當時狀態，不能當成現在有可合併的修正。
- 11/26 唯讀查到原 HA 已是 `0.1.7-rc.20`，外掛 started／healthy、零 OOM 與重啟。這次只核對執行狀態，沒有在 rc.20 重跑附件流程。
- 平板的 Mika 狀態仍為鎖定；兩次解鎖呼叫回 `unsupported_keyguard`，喚醒後狀態不變，已停止重試。因此尚未重讀平板目前安裝的 App 版號，也沒有宣稱官方 App 已修好或重新驗收 CSV。Android Debug Bridge 此時沒有連線裝置。
- 在官方 App 發布修正並由手機實際選 `.csv` 送到 HA、核對附件雜湊與模型讀取前，原生 CSV 仍列未通過。既有 `.txt`／ZIP 繞過方法維持可用，但不算原生 CSV 完成。
