# 驗收範圍

最新狀態（2026-11-29）：原 HA 已執行 `0.1.7-rc.27`（網頁與商店圖示改成去背的泡泡頭盔，見下節；rc.26 把圖示換成泡泡頭盔，rc.25 帶入泡泡頭盔頭像與 458 句繁中），推播自 rc.23 起啟用，PR #31 已合併。真手機 FCM 的普通背景、自然模型完成與冷程序喚起已有分 App 來源的證據；詳細事件、離線測試進度及剩餘條件集中在 [rc.23 Android 推播驗收](android-fcm-rc23.md)。下列各日期段落保留當時版本的結果，不把其中「FCM 未驗」當作目前狀態。

本次為 HAOS 外掛。Odoo bot 身分隔離已由使用者取消；使用者其後提供兩個 Odoo MCP 私密端點，rc.10 以外掛層唯讀閘道隔離，這是選填整合而非 HA 外掛的啟動前置條件。PaaS chart 與平台發布亦不屬於本案。

既有 0.1.4 在 HA 隔離測試實例完成工具 36/36、真實模型對話／工具／瀏覽器、長輸出與 Supervisor 部分備份還原。這些證據屬於原測試映像，不自動延伸到此新包裝的候選。

截至 2026-11-21，原安裝已更新到 `0.1.7-rc.11`。rc.9 的固定映像、GitHub release、真實 HA 側欄、獨立 Cloudflare 網址、Published Apps、公司 Mailcow 收件匣驗證碼登入、Supervisor 局部備份還原、整台 HA 主機重啟及限定並行負載均已驗證。rc.10 已發布並安裝，資料與 bot 身分保持相同；啟用兩個 MCP 選項時抓到隔離子程序缺少 PATH 的啟動缺陷。rc.11 完成最小修正、完整映像與真端點候選驗證後，已發布並升級原安裝；兩個端點、重啟與 Supervisor 冷還原均已通過。

11/22 已補完 Claude 真實訂閱恢復、公開 CF 協定續接、隔離私有商店流程與原生 Android 部分實測；其後使用者完成 HA 內 Codex 裝置登入，rc.12 的 Codex 真實模型與重啟／冷還原亦已通過。當時通知點擊、問題選項、FCM、原生 QR／deep-link、行動網路切換及鎖定後自動回到原對話尚未完成；11/23 rc.14 補測後，通知點擊、問題選項與鎖定後回原對話已通過，deep-link 可用但 App 沒有確認畫面（見下節）；FCM、QR 相機掃描與行動網路切換仍未完成。GitHub／GHCR 公開範圍定案後也需對應分發驗收。Mailcow 真正投遞與一次性登入、選填 Odoo MCP 的 rc.11 安裝／重啟／還原已完成，不再列為未驗項。

單元測試、模擬 Supervisor、精簡入口映像均不得算成完整商用驗收。

## 2026-11-29 rc.27 網頁與商店圖示改成去背

owner 11-29：「favicon圖例都要去用去背的」。在 Podman 對話又補了「像網站上面的」，附了 Chrome 深色分頁列的截圖：白底圖示在那裡看起來是一個白方塊，旁邊 woowtech 網站的圖示則是去背的。

處理：
- **網頁 app 的圖示**：瀏覽器分頁、「關於」、設定頁、web manifest（Android 主畫面與開啟畫面）的 3 個檔，換成 Podman 線做好的去背版，逐位元相同，來源是 Woow_podman_woowtechbot `e2f38936`（PR #17）。畫的是 0019 的頭盔本身，沒有底：藍色 `#377FE6`、圓形、閒置、白五官，放大到約佔圖示的 90%，泡泡維持 25% 半透明。下載後 sha256 都和 Podman 公布的一致，SVG 裡只有圖形，沒有腳本或外部連結。
- **iPhone 主畫面圖示**：`apple-touch-icon.png` 不變，仍是白色方底。iOS 會把透明的地方填成黑色，去背反而會變成黑底。
- **圖示來源檔**：`woowtechbot-icon.svg` 和 `app-icon.svg` 仍是同一個檔。`src/tile-square.svg` 不變，iPhone 圖示是從它畫的。
- **HA 外掛商店的 `icon.png`、`logo.png`**：用 `branding/render-store-icons.sh` 從新的 SVG 重畫，同樣用 HA 主機映像裡的 Chrome。四角和邊緣都透明，頭盔置中。
- **三邊一致**：Podman 用同一組檔做了 0.1.7-rc.26-2（草稿 PR #17）。PaaS 原本照收的是白底那組，HA 已請它換成這組再建版。

`branding/test-branding.mjs` 和候選版瀏覽器驗收都改成鎖這組新雜湊。

建置與驗收：
- PR CI 通過。
- CI 建 app 層，產物 `07226912…`。
- HA 主機以 rc.26 為底疊出 rc.27，映像 `sha256:9748a39624820e09522168ebaef66ec356210b265d16dd9374e94cdbaab4427d`。
- 和 rc.26 比：
  - `dist-server`、`skills`、外掛檔都相同。
  - `dist` 裡改了 3 個圖示、`index.html` 和 manifest。
  - 另有 50 個前端程式檔因為帶著新的圖示網址而換了檔名。
- 隔離真 Chrome 驗收一次就通過：
  - 6 個圖示請求（含設定頁）都是新檔。
  - 頭像各項、14 個設定頁、3 個主要頁面、兩種串流都過。
  - 0 個網頁例外。

原 HA 升級：
- 升級前所有機器人閒置。
- 冷備份 `5a253e8f`。備份時公開檢查回 502 約 19 秒（10:40:12–10:40:26Z）。
- manifest 存成 `config.rc26-before-rc27.yaml.bak`，只改版本行。商店圖示舊檔存成 `icon.png.rc26.bak`、`logo.png.rc26.bak`。
- 升級在 10:41:18–10:41:25Z，只在 10:41:20 回一次 502。
- 升級後：
  - healthy，0 次重啟。
  - bot、session、資料雜湊、外掛選項和頭像欄位都沒變。
  - 推播仍通，模型閘道仍關，沒發任何事件。
- 公開網址：
  - 251 個前端資源和映像逐位元相同。
  - favicon（`?v=72a72a6a16cb`）、manifest 的 192／512 圖示都是去背新檔，iPhone 圖示照舊。
- Supervisor 送出的商店 `icon`、`logo` 和新檔相同。
- 已加到主畫面的捷徑，作業系統可能還留著白底舊圖，要重新加入才會換。

發布：owner 同意後，從 HA 主機推上 `ghcr.io/woowtech/amd64-woowtechbot:0.1.7-rc.27`，manifest `sha256:6d31d890f2a253687f3b32537174c2c6e87e408d11cdefad9da6368d94bffb1f`，config 就是上面驗收過、原 HA 正在跑的 `sha256:9748a396…`。推完立刻登出，HA 主機沒有留下登入。Podman 換到這個底層後，它的 brand.cjs 會發現底層已經是這組去背圖示，只檢查、不再替換。

見[證據](validation/installed-ha-rc27-20261129.json)。

## 2026-11-29 rc.26 網頁與商店圖示換成泡泡頭盔

owner 11-29：「瀏覽器的favicon的圖例還沒有換成泡泡頭盔，你去把相關類似的都檢查一遍後都去更換」。rc.25 換了頭像，但 app 圖示還是 PaaS 的藍底機器人。

檢查過的地方和處理：
- **網頁 app 的 4 個圖示**：瀏覽器分頁、「關於」、設定頁、web manifest（Android 主畫面與開啟畫面）、iPhone 主畫面。這 4 個檔換成 Podman 線做好的泡泡頭盔圖示，逐位元相同，來源是 Woow_podman_woowtechbot `22811f15`。三邊用同一組檔，PaaS 也照收。畫法就是 0019 的頭像：藍色 `#377FE6`、圓形、閒置、白五官，放在白色圓角底上；iPhone 那張是方角，iOS 會自己切圓角。下載後 4 個檔的 sha256 都和 Podman 公布的一致，SVG 裡沒有腳本或外部連結。
- **圖示來源檔**：`woowtechbot-icon.svg` 和 `app-icon.svg` 仍是同一個檔，`src/tile-square.svg` 換成同一個畫法的方角版。我照 Podman 產生器的畫法重新產生 SVG，和下載的 `app-icon.svg` 逐位元相同。
- **HA 外掛商店的 `icon.png`（128）和 `logo.png`（256）**：用 `branding/render-store-icons.sh` 從新的 SVG 重畫。建置主機上的無頭 Chrome 卡住，所以改用 HA 主機映像裡的 Chrome 畫。四角透明、白底圓角、頭盔置中。
- **不用換的**：
  - HA 側邊欄的 `mdi:robot-happy`：HA 只接受 Material Design Icons 的名稱。
  - 管理入口：只有配對 QR 圖，`#6183FC` 是品牌色，不是圖示。
  - `rail.html`：沒有引用圖示。
  - 動態 favicon（`brand.ts`）預設用的是 `index.html` 帶版本號的網址。
  - 通知用 bot 自己的圖。
  - Electron 圖示：HA 不會用到。

`branding/test-branding.mjs` 改成用 sha256 鎖住這組共用圖示；PaaS 的修補和改名腳本仍鎖 PaaS 原檔。候選版瀏覽器驗收另外要求頁面連結的每個圖示都必須是這 4 個檔之一。

建置與驗收：
- 本機 `scripts/check.sh` 和 PR CI 都通過。
- CI 建 app 層（產物 `8a7de0a5…`）。建出的 4 個圖示就是共用檔；`index.html`、manifest、「關於」和設定頁的腳本都改用新的 `?v=` 網址。
- HA 主機以 rc.25 為底疊出 rc.26，映像 `sha256:15726ba475b78537a8e3468324c82623b76ecc61a04ed1faacfea2688fa4c5f1`。`dist-server`、`skills` 和 rc.25 相同，只有前端 `dist` 換了。
- 隔離真 Chrome 驗收一次就通過：6 個圖示請求（含設定頁）都是泡泡頭盔檔；頭像各項、14 個設定頁、3 個主要頁面、兩種串流都過，0 個網頁例外。

原 HA 升級：
- 冷備份 `f5f8609e`，備份時公開檢查回 502 約 14 秒（08:40:57–08:41:08Z）。
- manifest 存成 `config.rc25-before-rc26.yaml.bak`，只改版本行。商店圖示舊檔存成 `icon.png.rc25.bak`、`logo.png.rc25.bak`。
- 升級在 08:41:42–08:41:49Z，只在 08:41:44 回一次 502。
- 升級後 healthy、0 次重啟。bot、session、資料雜湊、外掛選項和頭像欄位都沒變，推播仍通，沒發任何事件。
- 公開網址：
  - 251 個前端資源和映像逐位元相同。
  - 瀏覽器分頁的 favicon、iPhone 圖示和 manifest 的 192／512 圖示都是泡泡頭盔。
  - 舊的不帶版本號網址也已回傳新圖。
- Supervisor 送出的商店 `icon`、`logo` 和新檔相同。
- 已加到主畫面的捷徑，作業系統可能還留著舊圖，要重新加入才會換。

發布：owner 同意後，從 HA 主機推上 `ghcr.io/woowtech/amd64-woowtechbot:0.1.7-rc.26`，manifest `sha256:db5a71e1a3e175dca72c1c3df097ac566cdbfead5d11302e448da1962baed734`，config 就是上面驗收過、原 HA 正在跑的 `sha256:15726ba4…`。推完立刻登出，HA 主機沒有留下登入。Podman 換到這個底層後，它的 brand.cjs 會發現底層已經是這 4 個檔，只檢查、不再替換。

### 清掉測試留下的機器人限制（同日）

Podman 線轉達 owner 的要求：清掉測試時留在機器人上的限制。Podman 的機器人因為測試時設的工具白名單，叫不到新加的 MCP 工具。HA 唯讀查了原 HA：
- 幕僚長 woowtechbot 全是預設值，沒有限制。
- 沒有測試用的模型供應商（`openaiCompat` 是空的），`llm_gw_enabled` 關閉。
- 登入名單只有 1 位管理員，沒有測試信箱。
- 新機器人預設值是空的，安全底線關閉，沒有暫停或扣住的機器人。
- 兩個 HA 測試機器人（`android-qa-ha-20261126`、`HA R7 通知測試`）建立時帶了限制，至今都還在：
  - 工具白名單只有 `native:*`（R7 另有 `mcp:ogb:*`）。
  - `composio`、`helperModel`、瀏覽器關閉，`computer: off`。
  - `mcpServers: []`，意思是不能用任何 MCP 伺服器。
- 我第一次要改時被自動模式擋下，owner 選了「清掉限制、保留機器人」。

在所有機器人閒置時，經本機管理介面把兩個測試機器人改成和幕僚長一樣：
- 不設工具白名單。
- `composio`、`helperModel`、瀏覽器打開，`computer` 為自動。
- `mcpServers` 不設，也就是可用所有已啟用的 MCP 伺服器。

名字、顏色、模型都沒改；android-qa 的「先詢問再執行」也照舊。前後值都記在證據檔裡。

見[證據](validation/installed-ha-rc26-20261129.json)。

## 2026-11-29 rc.25 泡泡頭盔頭像與 458 句繁中

owner 11/28 決定所有機器人頭像改成泡泡頭盔，11/29 定案四項：第 12 色叫珍珠白、預設外框一律圓形、沒存表情一律閒置、珍珠白的線色用銀色。iOS 和 Android 都照同一份規格做好，也都確認圖會裁在 64×64 框內。owner 對 HA 說「直接做」，Podman 也建議只寫一份修補，所以這份共用修補由 HA 寫：`patches/0019-bubble-helmet-avatar.patch`（SHA256 `2666de0a7cb5c93a64b1f1abadafaa3ec2e8e3a069cda1c1685c074e06d63290`），接在 0018 後面。PaaS 原檔收進修補序列，不另寫一份；Podman 換底層後就跟著有。owner 也同意 Podman 審好的 458 句繁中翻譯和頭像同一版發，做成第二份 `patches/0020-zh-tw-translations.patch`（SHA256 `87129d6322acdc3952168b3be475f56a26a4cbbf471e13cc3942ee6ff07813df`）。翻譯草稿的 sha256 是 `cd82f00229c96b30a19333b264029d65f1d27ea28588b4bf9839ba6b6373999f`。

0019 的內容：
- 正式版的每個機器人都畫成泡泡頭盔，畫在 64 單位的框內，超出的部分裁掉。
- 網站原有的 10 種身體依序成為頭盔外框：圓角方、雲朵、圓形、寬圓角、蛋形、水滴、盾牌、六角形、菱形、星形。路徑與參考元件、Android PR #73 逐字相同。
- 10 種表情。五官依選擇畫白或深色 `#111111`；預設在相對亮度高於 0.4 時用深色，所以只有黃、銀、珍珠白是深色五官，橘和青改成白五官。
- chrome 的資料值不變，但畫成珍珠白 `#E6E8EC`，泡泡邊和臉外小符號用銀 `#A8ADB4`。網站名稱也改成「珍珠白」，色票加上銀邊。
- 新機器人、按「重設」、缺外框、認不得的外框（含舊節慶代號）都畫成圓形，已存的外框照舊。
- 沒存表情時，對話、房間標題、@提及和通話都顯示閒置。依機器人當下狀態換臉的對應、眨眼（畫成兩條短橫線）和旋轉（整顆泡泡）都照舊。
- 房間也用這 12 色畫，不用 identity 漸層。上傳的圖片照舊。
- 開發與測試版仍是上游的吉祥物。

0020 的內容：
- 補上 zh-tw 缺的 458 個鍵，既有翻譯不動，每個鍵的來源雜湊都有記錄。
- `remote.serverPairing.sameWifiOnly` 保留英文原文的 `{app}`。建置時的改名步驟會把它換成 MausBot，所以最後顯示的字和草稿相同。

驗證：
- 兩份修補依 PaaS 的修補序列（上游 b832de78 加 0001–0018）逐一 `git apply`，都乾淨套上，結果和開發用的原始碼逐檔相同。HA 的 `prepare-source.py`（含 HA 自己的兩份修補）也套得上，所有標記都在。
- 單元測試：新增泡泡頭盔元件與規則的測試，也更新了編輯器、重設和新機器人的測試。另外挑了會畫頭像或有改動的 165 個測試檔（1,117 項）跑；失敗的項目在未改的基準（上游加 0001–0018）上全部一樣失敗，沒有新增失敗。這些既有失敗是 4 項斷言（MausBotWelcome 名稱、server.reports.off 德文、i18n 的 {app} 名稱、activePackComplete）、SidebarProfileMenu 的更新標籤 3 項，還有這台機器載入時遇到 `node:sqlite` 打包錯誤的檔案。整套測試在這台機器上 50 分鐘內跑不完，所以沒有跑全套。
- 型別檢查（前端與伺服器）和 oxlint 都通過。
- 照映像建置的方式跑改名步驟後，458 句和草稿 0 處不同，來源雜湊全部是最新的。CI 建出的 zh-tw 語系檔裡，458 句也都逐字在。
- PR CI 通過。app 層由 CI 建置，產物 sha256 為 `02ddabcf…`。HA 主機以 rc.24 為底疊出 rc.25，映像 `sha256:a47e0da86ed2ded26c102c025419fb32cbbaea0460151476d65f5a797f2b5010`，共 47 層。`dist`、`dist-server`、`skills` 與 CI 產物逐檔相同，3 個外掛檔與提交相同。

隔離瀏覽器驗收在 HA 主機上跑：全新資料、沒有外網、真 Chrome。
- 經模擬的 Supervisor Ingress 配對登入。14 個設定頁、3 個主要頁面和兩種瀏覽器串流都通過。
- 頭像編輯有 10 種外框、10 種表情，沒有節慶選項。新機器人是圓形，圖裁在 64×64 框內。
- 黑白五官會變，選表情會換臉。珍珠白畫成 `#E6E8EC` 加銀邊 `#A8ADB4`，名稱是 Pearl white。
- 星形、表情、五官和顏色在重開後都還在。舊的 pumpkin 畫成圓形，資料不改。
- 0 個網頁例外，也沒有請求脫離 Ingress。

這個環境的限制和測試工具的修正：
- HA 主機的 Supervisor 網段 172.30.32.0/23 已經被占用，所以 app 用 `--network none`。模擬 Supervisor 和驅動共用它的網路，並在 lo 加上 172.30.32.2。
- 驅動 Chrome 的除錯埠改成 9333，避免 app 自動連到 9222。
- 測試工具修了三處，見 `scripts/test-candidate-browser.mjs`：頁框重新載入時改用新的執行環境；清掉 Chrome 回報失效的執行環境；用 API 建的機器人或改的外框 15 秒內沒出現在畫面上，就重新載入。
- 同一份工具在 rc.24 上也一樣要重新載入才看得到，所以這不是 rc.25 帶進來的問題。

原 HA 升級：
- 冷備份 `e15107e5`。備份期間外掛停止，公開健康檢查在 23:18:04–23:18:21Z 回 502，約 19 秒。
- 本機 manifest 存成 `config.rc24-before-rc25.yaml.bak`，只改版本那一行。
- 升級在 23:19:01–23:19:09Z，公開檢查只在 23:19:05、23:19:07 兩次回 502，約 4 秒。
- 升級後容器 healthy，0 次重啟，沒有 OOM，映像就是上面的候選版。
- 3 個 bot、4 個 session、發布應用、資料檔雜湊、本外掛和三個 Cloudflare 外掛的選項都和升級前相同。bot 的頭像欄位沒有被改寫。
- 公開入口的 251 個前端資源和映像逐位元相同。
- 推播：client session 仍有效，裝置註冊相符，推播開啟，佇列 0；relay 健康，綁定有效。這輪沒有發事件，也沒有發模型請求。

三個 bot 的樣子由資料和程式決定：
- woowtechbot：chrome，沒存外框，所以是珍珠白圓形，深色五官，銀邊。
- android-qa：紫色，圓角方，白五官。
- R7：藍色，圓角方，白五官。
- 三個都沒存表情，靜止時是閒置；忙碌或有通知時照舊依狀態換臉。

原 HA 的真瀏覽器畫面這輪沒看：要先用暫時的配對 session 登入，這一步被自動模式擋下，我沒有繞過。

發布：
- HA 主機的本機 registry：`127.0.0.1:55000/woowtechbot-full-verify-amd64:0.1.7-rc.25`，digest `sha256:ef65d0d63952692b3a422c14ab5562f2271c0a279919102a2fe363b41b6e152e`。
- GHCR：owner 同意後，已從 HA 主機推上 `ghcr.io/woowtech/amd64-woowtechbot:0.1.7-rc.25`，manifest digest `sha256:4f94cf2e68875c434e4861f638c904bd825c8bf01255fce9134a61e41fed6131`。權杖只經標準輸入登入，推完立刻登出，HA 主機沒有留下登入。
- 兩份 digest 不同只是層的壓縮不同，config（映像 ID）都是 `sha256:a47e0da8…`。Podman 可以用這個 digest 換底層。rc.24 沒有另外推。見[候選證據](validation/candidate-ha-rc25-20261129.json)與[實機證據](validation/installed-ha-rc25-20261129.json)。

## 2026-11-27 rc.24 伺服器名稱與 PaaS 一致

三邊功能比對時發現，HA 外掛沒設定 `OMB_SERVER_NAME`，應用程式就用容器主機名當伺服器名稱：登入頁標題顯示「連線至 local-woowtechbot」，手機配對時收到的伺服器名稱也是它；PaaS 則設為 woowtechbot。依使用者決定，rc.24 預設 woowtechbot。安裝環境自己傳入名稱時沿用：Podman 版用 `WTB_SERVER_NAME` 傳入 woowtechbot-openclaw，不受影響。環境 ID、登入 session 和推播註冊都不依賴這個名稱。

rc.24 以 rc.23 映像為底，只覆蓋 `/opt/omb-addon/launcher.cjs` 與新增的 `server-name.cjs`，並寫入版本標籤。rc.23 的 41 層原樣沿用，所以應用層與 rc.23 相同；映像 `sha256:53b28e25963f41c9882df31cd05155084585fa0bd5ba867ed8f8db55b886506f` 內的 43 個外掛檔案與 PR 提交逐位元相同。`scripts/check.sh`（含新的 `addon/test-server-name.cjs`）在本機與 PR CI 通過。在全新資料、無網路的隔離容器中試跑：預設名稱為 woowtechbot；傳入 `OMB_SERVER_NAME=woowtechbot-openclaw` 時保留原值；兩次都健康、零錯誤。工具層與 rc.23 相同，所以沒有重跑完整 36 項工具檢查。

原 HA 升級前做了只含本外掛的冷備份 `2e6fdb0d`（74.42 MB）。備份期間外掛停止，公開健康檢查在 14:45:35–14:45:52Z 回 502，約 20 秒。本機 manifest 先存成 `config.rc23-before-rc24.yaml.bak`，只改版本那一行。升級本身只在 14:46:46Z 出現一次 502，約 4–6 秒。升級後容器 healthy、零重啟；3 個 bot、4 個 session、發布應用、資料檔雜湊、本外掛和三個 Cloudflare 外掛的選項都與升級前相同。公開環境資訊的名稱變成 woowtechbot，環境 ID 不變；真 Chromium 在桌機與手機、中英文都看到「連線至 woowtechbot」，按鈕和欄位不變，零網頁錯誤。owner API 的設定與 32 個引擎快照和升級前完全相同，Claude、Codex、ChatGPT 仍可用。原手機的 client session、裝置註冊 rev1 和 relay 綁定都仍有效，佇列為 0；這輪沒有發送事件，也沒有發模型請求。已配對手機的 App 是否改顯示新名稱，這輪沒有測。

rc.24 目前只放在 HA 主機的本機 registry：`127.0.0.1:55000/woowtechbot-full-verify-amd64:0.1.7-rc.24`，digest `sha256:132759570bc387413a38b16156d68570109f49320f306640ff13a217ee02c546`。GHCR 仍只有到 rc.23。見[機器證據](validation/installed-ha-rc24-20261127.json)。

## 2026-11-26 rc.22 頭像表情、五官與通用外形

PaaS PR #780（內部 Git 伺服器上的合併請求，連結不公開）已合併至 main（`e120fcabd2375f9f7041a3e4a51c702a48e15432`）；其中的 `0017-neutral-avatar-controls.patch`（SHA256 `b63bba9e4771b35ed432f3b6acca40c1ee69af32beb13c82ebbc5ad1b995fbe9`）逐位元帶入 HA。HA 舊 0008 的測試檔與 PaaS 版本不同，已對齊 PaaS 0008 後，在既有 0016 之後套入 0017；正式應用以通用機器人外形顯示十種輪廓、十種表情與黑白五官，兩種編輯器隱藏節慶款式並停用自動節慶裝扮。既存節慶 body ID 只在畫面顯示預設輪廓，資料不改；上傳圖片仍用原路徑。

本機完整來源準備及封裝檢查通過；外部建置機來源共 8,689 個檔案與本機雜湊相同。完整候選映像 `sha256:10ef3f1fd69f55359dcdfa6d60e3818cd2d4bdab8da684a09b66c5ed47f8d4fc` 的工具檢查 36／36、應用健康與非授權入口拒絕通過。真 Chromium 經模擬 Supervisor 配對登入，驗證 10 種輪廓、10 種表情、黑白五官、重開後保留選項、舊節慶 ID 畫面回退；14 個設定頁、3 個主要頁、兩種瀏覽器串流皆通過，無網頁例外或錯誤 Ingress 路徑。這是候選映像測試，尚非原 HA 實機或原生手機重測。HA 的 Ingress 原始碼轉換讓部分 Vitest 在 Node 環境缺少瀏覽器 `location`，改用 DOM 環境又碰到既有 `node:sqlite` 客戶端打包限制；不把這些測試記為通過。PaaS 原始修補自身的 143 項相關測試、TypeScript、oxlint、正式 Vite build 和真 Chrome 驗收由 PaaS 完成；原 HA 升級及舊資料保留另行記錄。

原 HA 已從 rc.21 升級 rc.22，升級前冷備份 `81dab70d` 完成。已安裝容器的 config digest 與 GHCR 固定映像相符，健康狀態正常、無 OOM 或重啟。升級前後 2 個 bot、3 個 session、應用資料檔雜湊、bot 頭像欄位、外掛選項及三個 Cloudflare 外掛均相同；舊幕僚長仍叫 woowtechbot。真正 CF 網址的前端 App 與頭像 JS 資源雜湊和執行中容器逐位元一致。公開健康探測在切換時短暫出現一次 502，隨後恢復 200。這輪沒有重新操作原生手機、真 HA 側邊欄、真模型或已上傳的照片；完整範圍見[實機證據](validation/installed-ha-rc22-20261126.json)。

其後在同一原安裝 rc.22 補做 Podman 對齊實測。原有兩個 Codex bot 各在自己的主對話收到並精確回覆一次性識別字；另建短暫測試 bot，真 Codex `gpt-6.2-sol` 完成 20 段、1,881 字長回覆。公開 CF 網址用真 Chromium 配對後，簡易與進階頭像編輯器各自點選並驗證十種通用輪廓／十種表情、黑白五官、重載保存；舊 `pumpkin` ID 顯示通用款而不改寫資料，PNG 上傳後重載仍能讀取。原安裝的 Supervisor 同版局部冷備份 `6d223b02` 與還原工作均完成、零錯誤；測試標記恢復，兩個原 bot 的指定 profile 欄位、三個 session、兩個主對話的當次 API 訊息頁、設定與資料格式雜湊一致；其中一個主對話仍有更早的訊息頁，這輪未逐頁比對整份對話。還原後兩個原 bot 再各自真回覆。另單獨執行 Supervisor 重啟，確認容器啟動時間改變、相同 profile／session／當次訊息頁及設定保留，兩個原 bot 重啟後也再次真回覆，公開健康檢查 200。測試 bot／配對／瀏覽器 session 與標記已清理。證據見[原 bot 回覆](validation/ha-existing-bots-rc22-20261126.json)、[長回覆](validation/ha-codex-long-rc22-20261126.json)、[公開頭像操作](validation/ha-avatar-live-rc22-20261126.json)、[冷還原](validation/ha-supervisor-restore-rc22-20261126.json)、[還原後回覆](validation/ha-existing-bots-after-restore-rc22-20261126.json)及[單獨重啟](validation/ha-supervisor-restart-rc22-20261126.json)。這些是網頁與服務端測試，不宣稱原生手機 rc.22 已重測；兩邊差異與待補項見[HA／Podman 對齊表](podman-ha-parity-20261126.md)。

## 2026-11-26 rc.21 圖示快取與舊幕僚長改名

原 HA 已升級 rc.21。四個圖檔保持與 PaaS 逐位元相同；分頁、Apple touch icon、manifest 的 PNG、About／Settings 的 SVG 及 manifest 本身改用內容雜湊作為網址版本，並修正 Ingress 對帶 query／fragment 的圖示路徑處理。本機與 CI 檢查通過，完整映像工具 36/36；真 Chromium 經模擬 Supervisor 配對登入、14 個設定頁、三個主要頁面、兩種瀏覽器串流 URL 及圖示實際內容均通過，沒有網頁例外或脫離 Ingress 的回應。這是候選映像瀏覽器實測，不是實體手機或真 HA 側邊欄重測。

原 HA 升級前冷備份 `e9225294` 完成。公開探測的備份中斷約 19 秒、更新中斷約 4 秒；升級後容器 healthy、無 OOM／重啟。2 個 bot、3 個登入 session、設定檔雜湊、外掛選項及三個 CF 外掛保持相同。從真正 CF 網址下載的四個圖示與 manifest，網址版本和內容雜湊均相符。Claude／Codex API 顯示已登入可用；Hermes 未安裝、0 個可用模型，遠端公告開關仍關閉。本輪沒有新增真模型對話、手機測試、整機重啟或備份還原。

依使用者另行要求，在升級前透過 owner API 把原幕僚長 MausBot 改為 woowtechbot；前後完整 bot 欄位比對只有 `name` 改變，另一個 bot、登入 session 與發布應用不變，升級後再次確認改名保留。此為既存實例的資料改名，映像不會覆蓋使用者自訂 bot 名稱。證據見 [installed-ha-rc21-20261126.json](validation/installed-ha-rc21-20261126.json)。

## 2026-11-25 rc.20 正式版不顯示上游廣告

使用者要 PaaS、HA、Podman 三邊一起拿掉 MausBot 名字和上游廣告；名字與圖示 rc.19 已換，rc.20 帶入 PaaS 修補 0016（PR #776，逐位元相同）。正式建置不再顯示 Teams 方案、Grok Bot、MausBot Cloud 的彈窗與卡片、Product Hunt、Boat／ModelGo、GitHub 星星、更新消息詢問與公告頁；`OMB_DISABLE_ANNOUNCEMENTS=1` 原本擋不到這些內建在前端的廣告。PaaS 附的 `promotions.test.ts` 在 HA 修補後的原始碼上 4 項全過；同組另有 7 項失敗，rc.19 也一樣，是 HA 入口轉換在測試環境的既有限制。建置機上用全新安裝、真 Chromium 比對：rc.19 帳號選單有「Announcements」，公告頁列出團隊方案、ModelGo、Grok 搬家與 Boat 送 50 美元額度；rc.20 已沒有這一項。原 HA 升級時公開檢查只有 19:57:55、19:57:57 兩次 502（約 4 秒），升級前冷備份 `252d0197`；bot、登入裝置、設定雜湊與外掛選項不變，實機前端就是 rc.20，Codex 真模型回覆正常。MausBot Cloud 設定頁、指到 MausBot 手機 App／Relay／帳號的字，以及帳號選單的說明連結照 PaaS 保留。見[證據](validation/installed-ha-rc20-20261125.json)。

## 2026-11-25 rc.19 換上 PaaS 的 woowtechbot 圖示與名稱

使用者要求 HA 版參考 PaaS，把 MausBot 相關圖示全部換掉。rc.19 帶入 PaaS 正式站的同一套改名修補（0006、rebrand.sh、四個圖示，逐位元相同）。網頁分頁、加到主畫面、關於視窗與設定頁的圖示，從 OpenMausBot 黑底游標換成 woowtechbot 藍色機器人；所有語言的產品名稱改為 woowtechbot，指向 MausBot 手機 App 的句子保留 App 名稱。HA 商店與外掛頁另有同一圖示的 icon.png／logo.png，側邊欄改 `mdi:robot-happy`。用同一份上游原始碼和 PaaS 比對，語言檔與圖示完全相同，其餘差異只在 HA 的 Ingress 路徑與登入轉寄。原 HA 升級時，每 2 秒一次的公開檢查只有 19:18:35、19:18:37 兩次 502（約 4 秒）；升級前冷備份 `751bad0c`（備份時外掛另停約 11 秒）。bot、登入裝置、設定雜湊與外掛選項和升級前相同，Codex 真模型回覆正常。見[證據](validation/installed-ha-rc19-20261125.json)與[品牌記錄](branding.md)。

## 2026-11-25 rc.18 移除 Hermes

rc.15–rc.17 曾內建 Hermes Agent。使用者原本以為 Hermes 是連接外部時才啟用，決定不內建，rc.18 因此退回 rc.14 的內容（準備好的原始碼逐位元相同）。原 HA 升級停機約 7 秒，bot、登入裝置、設定雜湊與外掛選項和加入 Hermes 前相同，Codex 真模型回覆正常。Hermes 的程式、設定、登入、快取與測試資料都已刪除；含 Hermes 的三份備份、HA 測試 registry 與 GHCR 上的 rc.15–rc.17 映像、v0.1.7-rc.17 release 也已刪除。MausBot 引擎清單裡上游原本的 Hermes 選項仍在，顯示未安裝。見[證據](validation/installed-ha-rc18-20261125.json)。

## 2026-11-23 rc.14 文件讀取、升級重啟與平板補測

rc.14 已在原 HA 安裝：升級停機約 6 秒，整台主機重啟約 3 分 43 秒後自動恢復，bot／session、設定雜湊與外掛選項都和升級前相同。真模型（Codex `gpt-6.2-sol`）經 `document_read` 讀 PDF、XLSX、CSV 都通過。平板上，原生 App 回答選項卡片、點通知開到正確對話、鎖定後回原對話都通過；配對邀請連結可兌換，但 App 2.0.0 沒有確認畫面並多建一筆同名連線，已移除。尚缺 QR 相機掃描、FCM 與行動網路切換。見 [rc.14 實機驗收](rc14-live-acceptance-20261123.md)。

## 2026-11-22～23 rc.13 原生附件格式與上傳

八種合成附件已由原生 App 下載／分享保存到本機，大小與未先公開的 SHA-512 全相符。PDF、DOCX、XLSX、PNG、WAV、MP4、ZIP 另經真正 Android DocumentsUI 上傳，HA 新副本雜湊與真模型讀取結果通過；Excel 以既有 Sheets 配合單檔選擇可讀實際儲存格，但直接點附件的開啟關聯仍未釐清。CSV 原生選檔提示不支援，未送出，不能以 HA HTTP 上傳成功代替；模型加工後的 CSV 原生保存／開啟與真相機暗圖上傳／Pillow 處理通過；明亮物件／文字實拍尚未驗收，範圍見[本輪附件驗收](rc13-android-attachment-acceptance.md)與[機器證據](validation/installed-ha-rc13-attachments-20261122.json)。不回填成其他手機功能或完整商用驗收通過。

## 2026-11-22 rc.13 Android MCP 續測

使用者重新提供 Mika 後，原生 App 已從既存連線切到真 HA，未知回覆讀回、原生 UI 真收發、Settings 背景返回及 HA 通知未讀轉已讀均有實機與伺服器交叉證據。Android Chrome 的發布頁 module／相對 JSON、計算、草稿 reload／新分頁保存通過；這不是原生 App 內嵌網頁或 Android 系統通知點擊的證據。完整範圍與未驗項見[rc.13 Android 實機續測](rc13-android-mika-live-acceptance.md)，不回填為先前 rc.11／rc.12 的重測。

## 2026-11-22 rc.12 Codex 真實登入、重啟與冷還原

原安裝維持 rc.12 同一映像。使用者完成官方裝置登入後，Codex CLI 0.170.0 使用 `gpt-6-luna` 的四階段真實回覆通過；另以應用中的專用 bot 驗證重啟前、Supervisor 重啟後及 partial cold restore 後回覆精確 nonce。沒有複製其他主機的憑證，也沒有用登入狀態取代模型驗收。

新備份 `9dbdbf9d` 含新登入，73,072,640 bytes；建立／還原工作均 done、零 errors。刻意改動的 marker 恢復，原 bot 1、session 2、應用及外掛設定、三個 CF 通道 options 保留，最後 healthy、auto、Ingress、零 OOM／RestartCount。自己的測試資源已清理，新備份與既有回復點保留。

驗收腳本首次用了 Codex 不支援的空原生工具選擇，並讀錯 task thread／成功狀態；修正後實跑通過，失敗沒有刪除或改判。獨立審查後另加完整訊息頁守線，還原後真正執行。92 組冷備份／還原監測有 9 次 bot 502，不稱無中斷。Mika 解鎖實際回 `attempt_blocked`，其最近模型任務另報額度不足，本輪沒有新增原生 App 通過項。詳見 [Codex 實機結果與限制](rc12-codex-live-acceptance.md)及[機器證據](validation/installed-ha-codex-rc12-20261122.json)。

## 2026-11-22 rc.12 真 HA／CF Web GUI／PaaS

原安裝已升級至 `0.1.7-rc.12`，來源 `511eaf8ecaff0605cc92d1416b87424fd19bde60`，實機 config digest `sha256:9cb3bbde125c24bbd504c8505fd85f29935bb1c5a4374c7f0bf4af9bcf3cd00e`。外部完整映像工具 36／36，原外掛升級前備份 `00bd8131` 保留；沒有在 HA 建置。真 CF Web GUI 1.1.3 由 HA 側邊欄回讀 PaaS Security Access 67，claimed、單一 connector、running、service_ready=true、公開 probe 200。公開路由不啟用 CF Access 登入，所以 access_ready=false 符合設定。

實際模型產製並發布專用計算網頁後，匿名 CF 瀏覽器及真正 HA 側邊欄均完成 241.00／240.00／0.30 三組計算，兩個網頁零 JS 例外；GET／HEAD 有 no-transform、HTML SHA-256 完全相同、無 challenge script、opaque sandbox 保留。安裝版配對頁三個真網路檔案雜湊相符，真剪貼簿、取消／拒絕舊碼、兌換／清空與三種手機寬度通過。

升級監測 HA 119／119 次為 200；bot 有兩次 502，更新後健康、零 OOM／RestartCount。原設定、資料格式、bot／session 及三個 CF 通道設定均保留；專用網頁、bot、目錄、pending、臨時 HA admin／登入與 clipboard 均清理。兩次測試工具誤判及配對測試的 HA frontend 例外原樣列出，不宣稱整個 HA frontend 零例外。本輪沒有重做 rc.12 還原或原生手機。

見 [完整範圍與失敗紀錄](rc12-cf-live-acceptance.md)及[機器可讀證據](validation/installed-ha-rc12-cf-20261122.json)。以下各節仍是原版本的歷史結果，不回填成 rc.12 重測。

## 2026-11-22 30 輪真實商用情境

在原 rc.11 完成 5 個測試對話的 30 輪真實 Claude Haiku，涵蓋報價／Office／PDF／OCR／資料庫／影音／HTML／附件／問題卡，另外 3 輪修正型別、字型與固定文字。首次輸出契約 28／30，修正後功能產物均有獨立證據；CF 公開頁仍有一個瀏覽器例外，新 `no-transform` 候選只通過本機真 HTTP 回歸，尚未部署。52 組 HA／bot 健康採樣全為 200，沒有 OOM／重啟，自己的測試資源均清理。詳見 [30 輪結果、問題與邊界](commercial30-acceptance.md)及[機器證據](validation/commercial30-ha-20261122.json)。此輪 API 回答問題卡不算原生手機通知點選，也不取代其他未完成驗收。

## 2026-11-22 通知與手機手動配對補驗

PR #6 及 [PR #7](https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on/pull/7) 已依使用者新授權合併，PR7 merge `be23daf8ced2acdf69260ad9859ad8427e504f7f` 的 CI 成功。候選前端與真 HA 後端的產碼、clipboard、取消舊碼、已用清除及 320／360／390 px 均通過；自然到期專項另實等 599.823 秒，確認清空與舊碼 401。隔離 HA 使用者、登入、配對與剪貼簿全清。此為瀏覽器內靜態檔替換，並非候選映像部署。見[配對頁實測](pairing-ui-live-acceptance.md)。

Pixel Tablet 的通知權限及 App「保持連線」已開啟，背景 77 秒後真實模型回覆出現獨立的 finished 通知。自然鎖定期間產生的另一回覆，在解鎖後、開 App 前也取得系統通知，原對話讀回精確 nonce，沒有重複回覆；不能據通知 `when` 推定精確 OS 投遞延遲。Mika 無法展開通知列，點擊未測；後續問題卡已由真實模型建立，手機操作因 `unlock_failed / attempt_blocked` 停止，未繞過或重試。見[通知設定與證據](android-notifications.md)。

## 2026-11-22 原生 Android 實機

由使用者授權的 Mika 操作 Pixel Tablet／Android 16，官方 Google Play MausBot 2.0.0（20000）連到原 rc.11 的獨立 CF 入口。網址＋12 字元碼配對、真實 Claude Haiku 聊天、58.15 秒背景返回、28 bytes 附件上傳與原生開啟均通過；HA API／實際檔案 SHA-256 獨立對照。

Mika 內建解鎖可用，但有 `unsupported_keyguard` 後需喚醒／重試的情況。自然鎖定期間產生原對話回覆，解鎖後登入仍在，手動選回原對話即讀到回覆並可再收發；沒有證明自動返回原對話或背景全程連線。短暫 Wi-Fi 關閉兩秒後重新啟用，系統連通性恢復 `VALIDATED`，App 直接開回原對話且再收發成功。未讀取 SSID，不能宣稱已比對同一個 AP；平板沒有行動網路，不能算 Wi-Fi→行動網路切換。

貼上 invite 未能啟用連線按鈕；已用同一配對的地址與碼完成實機連線，新增 HA 手動欄位在 [PR #7](https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on/pull/7)，不改本輪 runtime。此第一輪的 QR 相機、deep-link、通知及候選部署均未驗；通知後續另有上節的部分實機結果。安裝與配對留給使用者，測試資源依證據檔逐項清理。詳見 [Android 實機證據](validation/native-android-acceptance-20261122.json)及[範圍與限制](native-mobile-acceptance.md)。

## 2026-11-22 後續獨立補驗

這輪不改 rc.11 runtime。私有 GHCR 的 30 個映像層已完整下載至全新 OCI 目錄，約 2.7 GB，所有大小及 SHA-256 符合，config digest 與實機一致；仍未更改或驗收公開匿名分發。公開 CF SSE 在關閉連線期間經可信 loopback 建立、改名、刪除專用 bot，重連後真正補回 4 筆事件；8 項游標／順序／邊界檢查通過。專用 session 撤銷、pairing 與 bot 清理均由公開拒絕及 loopback 雙重確認。此段補驗當時尚未操作原生裝置；後續實機結果見上節。

在 woowtech HA 加入臨時私有測試 Git 商店，Supervisor 明確回 `build=false`，以既有完整映像安裝獨立 `ca3d5966_woowtechbot`（rc.10、manual、無對外 port、無帳號／MCP／relay）。建立 marker 與冷備份 `4d733918` 後更新同一商店至 rc.11，健康及 marker 均保留。刻意改 marker，再經 Supervisor restore job `734a7f0c448e474ca38979754bf40eab` 還原，工作完成且零 errors，版本／映像回 rc.10、marker 回到備份值。這是實際 Supervisor 流程，使用內網 Git 與現有本機 registry；公開 GitHub／GHCR 存取、任意跨版本相容與原安裝不同 ID 搬遷不在本次通過範圍。

臨時商店、外掛、備份與 HTTP 容器均移除；四個既有回復點全保留。原 `local_woowtechbot` 仍是 rc.11、healthy、auto、Ingress 啟用、零 OOM／RestartCount，容器自 11/22 07:16 台北起未變。唯讀 Codex quota 查詢確認週額度 0%，回報重置 11/28 12:41:58 台北；5 小時視窗未知，沒有重跑模型。完整結果見 [獨立補驗證據](validation/independent-ha-acceptance-20261122.json)。

## 2026-11-22 rc.11 訂閱恢復與公開手機協定

在原 `local_woowtechbot` 完成真實 Claude 訂閱的四個 CLI 階段：重啟前／後、還原前／後皆回覆精確隨機 nonce，沒有工具行為。Supervisor 確實重啟並冷還原此外掛，容器識別均有改變；兩個 after 階段再建立專用臨時 bot，透過應用 Claude Haiku 完成真實對話，測後刪除自己的 bot，唯一既有 bot 身分保持相同。這次沒有從其他主機複製登入資料，也沒有刻意登出。備份 `9baeecbc` 與還原 job `beac3145ec6b424c981be12609fdc212` 的對應已保留。

Codex 的 ChatGPT 登入狀態 exit 0，真實模型請求卻回 `usage_limit_reached`、exit 1，沒有認證失效證據。因此 Codex 的模型可用性及重啟／還原驗收保持未完成，未重複呼叫耗盡額度的帳號。

從主機外跨 `https://bot.example.com` 執行原生配對協定：65 秒閒置收到 4 次心跳，主動斷線 45 秒且零請求，之後同一 bearer／session 恢復；header／query 游標續接、錯誤 stream 需快照、登出後 session 與 SSE 都拒絕，共 11 個檢查通過。測試 session 已確認撤銷。這是 `PASS_PROTOCOL_ONLY`；該次協定測試當時未發現可控制的真機，不代表後續原生驗收；本段不回填 App 掃碼、鎖屏／喚醒或網路切換結果。

驗收 helper 首次因同步子程序阻塞與過期 HTTP 連線而在清理時失敗，留下自己的臨時 bot；已逐一核對名稱後清除，改非同步子程序與短連線後實跑通過。此為驗收工具修正，沒有改動 rc.11 映像。最終健康、boot auto、bot 1、測試 bot 0、受管 MCP 2，無 OOM。

[機器可讀證據](validation/remaining-ha-acceptance-20261122.json)、[模型恢復方法](engine-auth-recovery.md)、[手機測試界線](native-mobile-acceptance.md)及[分發草稿](distribution.md)均分別記錄。repo／GHCR 仍是 private；本機商店草稿只有 10 個設定、說明與授權檔，使用同一完整預建映像，尚未建立遠端倉庫或改公開。單元／fixture 測試只驗證這些驗收程式，不能替代上述實機結果。

## 2026-11-21 rc.9 原安裝商用驗收

`0.1.7-rc.9` 已由外部 builder 建置並發布 GitHub release；HA 實際運行的 image config digest 為 `sha256:79e815ba8b0f7048b22f311976987678e0262da0eaf9c9dca089bc531bdd9c3f`，OCI index digest 為 `sha256:d3593d386beb3c23b7afa0a0a8a30d3322a330bc55d777db23d50a3cb705a72e`。原 `local_woowtechbot` 已升到 rc.9，側邊欄、boot auto、外部 `https://bot.example.com` 都啟用；公開健康端點回 200。

真實 HA 帳號登入後，側邊欄管理頁完成管理員身分核對、瀏覽器與手機配對 payload、QR／deep link、重產與取消、舊碼拒絕、剪貼簿、真實表單登入與 session 撤銷。另建立真實 `system-users` 暫時帳號，確認普通使用者看不到外掛側邊欄且在 Ingress 前即被拒絕；測試 session 與帳號均已刪除。手機部分只驗協定與 QR，沒有把瀏覽器模擬當成原生 App 已通過。Published Apps 經 HA Ingress 及獨立 CF 網址驗證 HTML／Office MIME、CSP opaque sandbox、GET／HEAD 邊界、外掛重啟保存及刪除後 404；測試內容已清除。

HA 已設定專用公司端權杖，不搬用 SMTP 密碼。真實 email start 回 200，woow_prod 代寄紀錄結果為 `sent`，證明 HA → 公開 Odoo relay → Odoo → Mailcow SMTP 已接受。真實收件匣其後收到八碼驗證碼；公開入口 verify 回 200 並簽發 admin session，session 查詢回 200，登出回 200，同一驗證碼再次使用回 401。這完成真正投遞與一次性登入驗收，驗證碼本身未寫入證據檔。

Supervisor 建立只含此外掛的 70,737,920-byte partial backup `86c770ab`。備份後刻意改動測試標記，再還原；還原後 SHA-256 精確回到備份值，資料格式、bot 身分、管理員與 relay 設定及外部健康均不變，測試標記已刪。其後整台 HA 主機實際重啟：woowtechbot 由 Supervisor 自動啟動，重啟前 33 個 running 外掛最後全部自行回到 started，沒有人工補啟動；rc.9 維持 healthy、零 OOM、零容器重啟。

重啟後在原安裝同時跑 DOCX→PDF、Pandas／DuckDB、繁中 OCR、4 條 SSE 與 275 次應用健康請求，35.6 秒全數通過。外掛記憶體峰值 771,437,363 bytes，主機最低可用記憶體 6,925,164,544 bytes；HA 與公開網址全程 200，測試 session 與暫存檔都已清除。這是受限工作量，不宣稱最大容量或長時間壓力測試。

完整機器可讀結果見 [rc.9 原安裝驗收證據](validation/installed-ha-rc9-20261121.json)。目前 GitHub repo 與 GHCR package 都是 private；是否公開需另行明確決定。

## 2026-11-21 rc.10／rc.11 Odoo MCP 唯讀實機驗收

rc.10 新增兩個選填 HA password 欄位，分別接受 Apporo 與 woow_prod 的固定 HTTPS 私密 MCP 路徑。原始私密網址只進入以獨立 Linux 身分 `woow-mcp` 執行的閘道程序；OpenMausBot 設定只保存 `127.0.0.1:8093`／`8094`，未配置時受管項目會停用，清空設定時會移除。若名稱遭使用者自建項目占用，候選會 fail closed，不覆寫未知設定。

兩個使用者提供的真實端點均完成 initialize、session、tools/list、唯讀 health 與公司資料查詢。上游各自公開 41 個工具，且 health 自述允許寫入、直接寫入與未知方法，因此不能直接交給 bot；rc.10 本機閘道只發布 20 個明列的讀取／診斷工具。對兩個真實端點的驗證結果皆為：工具數 20、危險工具不可見、寫入工具在本機拒絕、唯讀查詢成功、日誌無私密網址。直接端點測試後已從應用設定移除，未執行任何 Odoo 寫入。

完整原始碼檢查為既有 Node 106／106、前端 8／8、Python 10／10，加上新設定／同步／Supervisor 23／23 及唯讀閘道 1／1，零失敗、零 skip；secret 掃描與 `git diff --check` 亦通過。這些是候選證據，不取代外部 builder 映像驗證、GitHub 發布、真實 HA 安裝／重啟／設定保存及兩端點安裝後重測。

rc.10 後續已發布並升級原 `local_woowtechbot`。升級前建立只含 rc.9 外掛的 partial backup `50b5853e`；升級後 image config digest 為 `sha256:83b5a35fc272aac1808ec64cd9a5cfb2a9815c18eb07d84ad9c91988a6f817fc`，資料格式、應用設定與 bot 身分雜湊均未變，側欄及獨立網址維持可用。填入兩端點後，閘道程序尚未對外連線即因最小化環境沒有 PATH 而無法找到 `/usr/local/bin/node`；容器 exit 1、無 OOM，日誌沒有私密網址。清空兩欄後 rc.10 恢復 healthy、boot auto、外部健康 200。

rc.11 只把隔離閘道的啟動命令改為 `process.execPath`，不把 PATH 或其他父程序環境帶回子程序。映像正反對照證明：`env -i ... node` exit 127，而 `/usr/local/bin/node` exit 0；回歸測試在子程序環境仍無 PATH 時斷言絕對執行路徑。固定上游隔離 worktree 的完整來源檢查為 release input 5／5、設定／同步／Supervisor 23／23、唯讀閘道 1／1、既有 Node 106／106、前端 8／8、Python 10／10，零失敗、零 skip。

rc.11 已由外部 builder 建置並以不可變 digest 發布，原 `local_woowtechbot` 從 rc.10 升級後為 healthy、boot auto、Ingress 開啟且外部健康 200；image config digest 為 `sha256:0fd5f99c1365b47a2047a9908b8eda6ca4bfa2fe27bd690595b7b09a1b33916f`。升級前後資料格式與唯一 bot 身分雜湊完全相同，既有 Mailcow relay 設定保留。兩個真端點在原安裝及 Supervisor 重啟後均完成 initialize、session、精確 20 工具、health 與 `res.company` 唯讀查詢；寫入工具與未知方法均由 loopback 閘道以 `-32601` 擋下，未執行 Odoo 寫入。

兩個閘道皆以 `woow-mcp` 執行；`maus` 無法讀取其程序環境或 root-only `/data/options.json`。OpenMausBot 只保存 `127.0.0.1:8093`／`8094`，應用設定與 500 行外掛日誌均無私密上游網址。Supervisor partial backup `72a10219` 建立後，刻意改動標記並清空兩個 MCP 欄位；兩個程序與受管項目確實降為零。還原 job `b05c053bd35348d1b217d9b3e9b68acb` 完成後，原標記 SHA-256、兩個 options、兩個程序、受管項目及兩端點唯讀查詢全部恢復，測試標記已從 live data 清除。完整機器可讀結果見 [rc.11 原安裝驗收證據](validation/installed-ha-rc11-20261121.json)。

## 2026-11-21 rc.9 PaaS 功能對齊候選

rc.9 把 PaaS 已驗證的自架 Published Apps、安全附件類型、OpenAI 相容模型輸出上限、停用瀏覽器分析／上游診斷、受管更新提示、About 開源歸屬及中性圖示帶入 HA add-on。Published Apps 使用只聽 loopback 的非 root relay；API 權杖每次啟動重生且只存記憶體，外部與 HA Ingress 只代理 `/published/` 成品。資料位於 `/data/.woowtechbot-hosting`，已納入冷備份內容。狀態變更採序列化與原子落盤，檔案原子替換並回收不再引用的 blob；公開內容只接受 GET／HEAD。HTML／SVG 等可執行內容帶 CSP sandbox 且不開 `allow-same-origin`，因此不能承接 woowtechbot 登入權限或同網域管理 API。

外部 KubeVirt builder 從固定 OpenMausBot `v0.1.169`／`b832de78…` 重建完整 OSS 映像，確認沒有 `enterprise/`。完成上述安全加固後的最終候選 image id 是 `sha256:d3593d386beb3c23b7afa0a0a8a30d3322a330bc55d777db23d50a3cb705a72e`，大小 2,701,754,889 bytes。實際結果如下：

- 工具 36／36、55 個 Python import、Claude Code 2.1.327、Codex 0.170.0、OSS edition 與入口拒絕守線全部通過。
- 直接在固定上游建置層執行 9 個受影響 Vitest 檔，9／9 檔、189／189 tests 通過；涵蓋 OpenAI Chat／Responses、附件、分析關閉、受管更新、診斷停用、About 歸屬及中性圖示。
- 真實 Chromium 經模擬 Supervisor 完成 HA 管理入口、一次性配對、14 個設定頁、3 個主頁及兩種 browser WebSocket；零前端例外、零越出 Ingress 路徑。另有配對專項 11 項及本機 QR 解碼通過，但沒有拿原生手機 App 冒充通過。
- 真實 Published Apps relay 由公開入口與 HA Ingress 開啟 HTML、DOCX、XLSX、PPTX，Office MIME、CSP opaque-origin 隔離、GET／HEAD 方法邊界、重啟保存、權杖輪替及私有 API 邊界皆通過；另以四組並行發佈／更新／刪除驗證不丟狀態，錯誤大小 blob 會重傳，更新與刪除後不留孤兒檔。
- 同資料重啟與冷封存還原保留 bot、thread、room、訊息、設定、配對 session、附件及 Published App；rc.8→rc.9 升級保留相同資料與既有管理員，再以升級前封存回復 rc.8 也通過，所有停止 exit 0、無 OOM。
- 4 CPU／8 GiB 下並行 DOCX→PDF、Pandas／DuckDB、繁中 OCR、4 條 SSE 與 280 次健康請求通過；p95 4.11 ms、峰值 464,309,452 bytes，停止再啟動後 6 份成品保留。
- 真實應用對本機 HTTPS 郵件替身完成四階段協定回歸，三組憑證分離、轉址／HTML／假成功拒絕、單次驗證碼、重啟 session、待用碼失效及 TLS 失敗不洩漏均通過；這仍不是 Mailcow 實寄。

本輪沒有變更 woowtech HA，現行 rc.8 與回復點都保留。rc.9 尚須發布固定映像、在真實 HA 升級後重做側欄及獨立 CF 網址、原生手機、真實 Claude Code／Codex 登入與模型、Supervisor 還原／主機重啟，以及 Mailcow 指定收件匣投遞。機器可讀結果與證據雜湊見 [rc.9 候選驗收](validation/candidate-rc9-20261121.json)。

## 2026-11-21 PaaS CF 連結與獨立網址

CF Web GUI 已核對並更新到最新已發佈版 `1.1.3`。透過真實 HA 側邊欄中的 PaaS 頁籤取得授權、選擇工作區／服務、預覽並確認公開路由，連到 Security Access 67。獨立網址為 `https://bot.example.com`；PaaS 回讀為 claimed、單一 connector、running、無衝突。兩個既有 CF 通道設定雜湊保持相同，升級備份保留，全程使用預建映像。

原 `0.1.7-rc.8` 保留相同 runtime，更新 `public_url` 後，HA Ingress 與獨立網址各自完成 14 個設定頁及 3 個主頁、一次性配對、SSE、PNG、2.38 MB CSV、音訊 Range、兩種 URL 寫法的 browser WebSocket、重新整理與 session 撤銷。這兩種 WebSocket 均為 browser，不是 USB／scrcpy。兩個入口的真實 Haiku 紅圖辨識分別在 4.43 秒、2.35 秒完成，SSE 收到模型回覆，零工具錯誤。

測試程式修正了新瀏覽器 HA「保持登入」步驟，以及公開入口配對頁導覽；原失敗與 HA-only 對照證據保留。Ingress 的完整頁面通過紀錄與公開入口的後續獨立通過紀錄分開計算，沒有把失敗的整輪測試標成通過。測後金鑰、合成 bot／附件及測試 session 已清除，原 bot 仍一個、woowtechbot healthy，四個相關外掛皆 started 且無 OOM，四個備份均存在。詳細結果見 [PaaS CF 真實驗收證據](validation/paas-cf-access-20261121.json)。

Mailcow 未實寄。staging web 的精確 TCP/587 egress 已備 PR #583，CA 沿既有 #581／#582 協作線；尚需 Mailcow 管理端放行、staging 專用 SMTP、受控收件者與 HA 專用寄信／邊界授權。這些不由 CF 通道連線成功推論為已完成。

## 2026-11-21 rc.8 原安裝與寄信修正

Runtime 來源為 `66ac22badbd1d420ad946734d15840fb9dc3a220`，外部 builder 的完整映像 config digest 為 `sha256:a1f25c704193417e09b063c9a6a6d513f48c15463c9cd5c65f4cba8ad4bc2806`。更新前另存備份 `eb309484`，前兩份回復點與舊版映像保留；沒有在 HA 建置。更新後持久設定檔雜湊、HA 選項及原 bot 身分均保持一致，側欄與自動啟動開啟。

在原 `local_woowtechbot` 上，從既有 Cloudflare HA 網址實際登入：17 頁導覽、一次性配對、SSE、PNG／2.38MB CSV 附件、音訊 Range、兩種 URL 寫法的瀏覽器 WebSocket、重新整理與撤銷皆過。這兩種 WebSocket 都是瀏覽器畫面，不是 USB／scrcpy。真實 Haiku 模型圖片回覆耗時 4.54 秒、SSE 到達、零工具錯誤；測試金鑰與 bot／附件／登入均清理。

Supervisor 已提供成對的 Service Auth 選填欄位，secret 欄位使用密碼輸入。完整 rc.8 另在外部 builder 以真實應用連本機 HTTPS 郵件替身，驗證三組獨立憑證標頭、不跟隨轉址、拒絕 HTML／假成功回應、白名單與限流、單次代碼、重啟 session 保存與待用碼失效，以及不可信 CA／主機名錯誤不送憑證。四階段皆過，沒有 Mailcow 實寄，也未實測 CF Service Auth policy。

收尾時原 bot 數量為一、模型測試金鑰不存在、外掛 healthy、無 OOM，所有原先執行中的其他外掛均為 started。該次驗收尚未建立獨立 bot hostname；後續 PaaS CF 連結驗收見本頁新增紀錄。精確版本、結果及限制見 [rc.8 原安裝證據](validation/installed-ha-rc8-20261121.json)。

## 2026-11-21 原安裝升級、主機重啟與實機負載

原 `local_woowtechbot` 已由 0.1.4 升到 0.1.7-rc.7，開啟 HA 側欄與自動啟動。來源 runtime eb8b24f、manifest 2aca7a5；完整映像 config digest 為 `89a43b54a43e9bb2855cc05566fe14fb24e29b280a59b615918d48037c50e52c`。更新前建立冷備份 `940611ad`，原 `da2b5cf1` 與舊版映像保留；原 bot 與身分資料保持一致。

原安裝經實際 HA 帳密登入，在既有 Cloudflare HA 網址完成配對、17 頁導覽、SSE、PNG、CSV、影音 Range、browser WebSocket 與刷新、撤銷。真正 HA 主機重啟後，boot ID 改變、外掛自動啟動，合成 bot、聊天室訊息、附件內容與既有配對 session 均保留。兩套原本執行中的 OpenDesign 開機時遇到 Paseo 初始化錯誤，以 Supervisor start 恢復相同版本；最後所有原先執行中的外掛皆恢復，無 OOM。

完整 `/api/config` 雜湊比對未通過：在觀察主機恢復期間另執行過 provider 設定／清除，這項測量受干擾，保留失敗紀錄並不宣稱設定完整保存已通過。原安裝沒有真實 Claude／Codex 登入檔；不以合成憑證冒充帳號登入恢復。

重啟後從實際 CF HA 側欄傳送合成紅圖，真實 Haiku 在 5.75 秒回答 red，且回覆經 SSE 到達。隨後文件轉 PDF、pandas／DuckDB 資料處理、OCR 與四條 SSE 並行約 38.6 秒全部通過；272 次應用健康請求成功、38 次 HA Core 探針全部 200，Core 最慢 49.31ms、主機最低可用 RAM 約 6.39GiB，無 OOM 或其他外掛狀態回歸。這是限定工作量，不能當成最大容量或長時間負載測試。

本輪測試 bot、聊天室、附件、臨時檔與自己的登入都已清理，限額模型 key 已移除。精確結果及測量限制見 [原安裝驗收證據](validation/installed-ha-upgrade-20261121.json)。

## 2026-11-21 完整 rc.7 在真實 HA 與 Cloudflare 的驗收

使用外部預建的完整 rc.7，在 woowtech HA 安裝獨立的 `local_woowtechbot_full_verify_1120`，限制 1 CPU／2 GiB、不開 LAN port。Runtime 來源為 `eb8b24ffefebbd7c4084c642ade737606392768d`，HA image id 為 `sha256:89a43b54a43e9bb2855cc05566fe14fb24e29b280a59b615918d48037c50e52c`。builder 的 OCI index 與 HA Docker 的顯示方式不同；已驗證 runtime config 與 52 個未壓縮層全部相同。

真實 Supervisor 發現可選 email／relay 欄位預設值寫成 `null` 會使啟動驗證失敗。移除三個可選預設值後，實際重新安裝並成功啟動；schema 維持選填，runtime 映像未變，不需要 SMTP 才能配對。

從 `https://ha.example.com` 登入實際 HA，再點真正側邊欄：

- 管理頁產生一次性碼、表單配對、iframe 刷新保存登入、登出撤銷通過。
- 14 個設定頁及自動化／團隊圖／已發布應用共 17 頁載入成功。這是導覽與內容驗證，不代表頁內所有業務動作皆測過。
- SSE、PNG 上下載、2,380,010 bytes CSV 經訊息附件下載、WAV 完整下載與 HTTP 206 分段內容一致。
- 瀏覽器畫面 WebSocket 以相對字串及絕對 URL 物件建立皆收到真實畫面；這是同一類瀏覽器串流，不代表 USB／scrcpy。
- 使用既有的限額測試金鑰，從瀏覽器送合成紅圖，真實 Haiku 模型在 3.57 秒回覆 red，且回覆經 SSE 到達；無工具錯誤。最終測試零 JavaScript 例外、零應用請求跳出 Ingress。

同一實機完整工具 36／36 通過；48.41 秒期間 24 次 HA Core 探針皆 HTTP 200，最慢 40.09 ms，主機可用 RAM 最低約 7.64 GiB，沒有 OOM。原 0.1.4 容器及啟動時間不變；這不是最大負載基準。

透過真實 Supervisor 重啟，再建立只含此測試外掛的 partial backup；備份後刻意修改合成設定及刪除檔案，再還原。Bot、對話串、聊天室訊息、設定、附件、檔案與配對 session 皆逐項讀回。Claude／Codex 檔案是合成憑證，不能當真實登入恢復。

測後移除模型測試金鑰、撤銷本輪 HA／應用登入、刪除測試外掛、合成備份與傳輸檔。原 0.1.4 及回復備份 `da2b5cf1` 保留；因此本紀錄不表示原外掛已升級或目前已開側邊欄。完整證據、早期測試腳本失敗與修正限制見 [full-ha-rc7-20261121.json](validation/full-ha-rc7-20261121.json)。

公司 Mailcow 後端另已到 staging `.22`；HA 的 Node 請求實測被 Cloudflare Access 302 導向登入頁，尚未完成機器授權與實寄。未搬用正式 SMTP 密碼或改動 Access 規則。此條是選用公司寄信整合的限制，不是 HA 配對的前置條件。

## 2026-11-20 外部完整映像驗證

使用固定上游 commit 與完整鎖定素材，在隔離 Docker VM 重建 `0.1.7-rc.1`，未在 HA 主機建置。映像識別為 `sha256:8ec97c8c53e4a795612f23f35590c613b62da363827bb9e19900bcc43d5f2702`，amd64 manifest 為 `sha256:39feb78b8c74a547bc8138a9bdb790c05b484af9364f32e0884cab60ca7ddf8b`。

`scripts/verify-image.sh` 在 2 CPU／4 GiB、無外部網路、全新資料目錄的容器通過：

- 完整工具 36/36，含實際文件、PDF、OCR、圖片、影音和資料處理。
- 繁中字型、Word 目錄更新、三份並行轉 PDF，以及 Polars 相容模式實算。
- 應用健康檢查、OSS edition、未配對 API 403、非 Supervisor 來源的 Ingress 403。
- Claude Code 2.1.327、Codex 0.170.0 可執行；本次未登入模型帳號。

此紀錄不包含真實 HA Ingress、原生手機、SMTP 實寄、模型呼叫、備份還原或 HA 主機重啟，也不是正式發行核准。

## 2026-11-20 真實 HA 側邊欄

在專用 HA 測試機經真實帳密登入，Supervisor 安裝隔離的 `0.1.6-test` 精簡入口映像，點擊真正的側邊欄連結後完成配對、未配對 API 拒絕、SSE、附件上下載內容相同、iframe 刷新保留登入及登出撤銷。HA 測試登入的 refresh token 也已撤銷。機器可讀結果見 [本次結果](validation/ha-ingress-20261120.json)。

當時實機中 `launcher.cjs` 與 `ingress-path.cjs` 的 SHA-256 與當時驗收提交一致；不自動延伸到後續修改。當時尚未測完整映像的多頁及兩類 WebSocket；本次未測原生手機或 HA 主機重啟，也未連模型或 MCP。

## 2026-11-20 完整候選 rc.3 補驗

完整映像 `0.1.7-rc.3` 的識別為 `sha256:7c985342bb82c3dd14fa2922168de70dd20a2c7f0b965ad083ec73f1574e5067`。本次沿用 rc.2 的完整應用／工具層，重建並替換前端，未重裝工具鏈；固定 Node 基底與本機 build tag 的 digest 相同。`prepare-source.py` 另補上帶 `--platform` 的 Node 建置層固定 digest，避免後續 clean build 跟隨浮動 tag。映像未發布，HA 現行 0.1.4 與回復備份未變更。

以實際完整應用與 Chromium 158、全新合成資料及模擬 Supervisor 傳輸進行：

- 14 個設定頁，加自動化、團隊圖、已發布應用，共 17 頁導覽／內容載入通過；不是每個業務操作均已驗證。
- 瀏覽器畫面串流的相對字串與絕對 URL 物件兩種 WebSocket 建構方式都連線並收到 2,257 bytes 的實際畫面；它們是同一個瀏覽器串流端點，不能算兩種裝置串流均通過。
- 沒有未捕捉的瀏覽器例外、應用請求未跳出 Ingress 子路徑，沒有 OOM；測試容器、網路及臨時配對資料清理成功。
- rc.1 的串流實際關閉碼 4503／`need=container`，由 rc.2 明確啟用容器瀏覽器模式修復。rc.2 又發現兩次 `/app-icon.svg` 越出 Ingress 並回 404；rc.3 以明確路徑 helper 修復並重新驗證。

資料生命週期使用同一個 rc.3 映像、無網路實例，經真實 API 建立 bot、對話串、聊天室與一則文字訊息、設定、PNG 附件、文字檔及配對 session。停止再啟動後逐項讀回；再停止、冷封存、還原到另一個 root 擁有的資料目錄並開新容器，逐項內容與附件雜湊一致，資料擁有者修復成功。Claude／Codex 檔案是明確標示的合成憑證，只驗證檔案保存，不代表真實登入恢復。

機器可讀證據與精確來源雜湊見 [candidate-rc3-20261120.json](validation/candidate-rc3-20261120.json)。重現命令：

```sh
export EXPECTED_IMAGE_ID=sha256:7c985342bb82c3dd14fa2922168de70dd20a2c7f0b965ad083ec73f1574e5067
bash scripts/test-candidate-browser.sh woowtechbot-candidate:0.1.7-rc.3 /path/to/browser-evidence
bash scripts/test-candidate-lifecycle.sh woowtechbot-candidate:0.1.7-rc.3 /path/to/lifecycle-evidence
```

尚缺的外部條件與未驗範圍：

- 完整映像的實際 HA 安裝／更新、Supervisor 完整備份還原與主機重啟／負載。該測試機可用空間不足，不強裝、不刪既有資料；需要容量足夠且獲授權的完整 HA 測試環境與重啟窗口。
- 原生手機 App 掃碼、閒置重連，以及實體 USB 手機／scrcpy 畫面串流。builder 沒有授權連接的實體手機；此輪 `/api/usb-phones` 回 404，沒有以替身畫面冒充通過。
- 真實 Claude／Codex 帳號登入恢復、完整功能在新候選的端到端比對、HA 商店與固定版本映像發布。
- 首次 email 初始化與配對管理頁已加入 rc.4 候選，見下方新增驗收。Mailcow 實寄仍需要專用寄信接法、受控收件者及原授權流程；配對成功不代表已完成寄信。

本輪不涉及 Odoo bot 隔離或 MCP 整合；這兩者不作為上述驗收的前置條件。

## 2026-11-20 配對候選 rc.4

完整候選映像為 `sha256:6362741b47f22acc0540671ed0844eb70289478df2a05e5322629a993e2e65d8`。以 rc.3 的完整工具／應用層重建外掛入口，新增一次性 email 初始化、HA 管理員專用配對頁、瀏覽器連結及本機手機 QR。未發布映像，未更新 woowtech HA 現行 0.1.4。

來源檢查為 Node 106／106、前端 runtime 8／8、Python patch 10／10，沒有 skip。這些包含 mock，僅作程式回歸證據。審查另發現本機配對 API 回應中斷或過大時會留下未完成的 Promise；用實際 HTTP 重現失敗後補上中斷處理與五秒期限，回歸通過。

在外部 builder 的完整映像中，使用真實 Chromium 與 OpenMausBot、模擬 Supervisor／HA 授權及全新資料，驗證：

- 生成／重產碼、舊碼拒絕、真實配對表單登入、取消待用碼不登出已登入裝置。
- 手機 QR 本機渲染後，以 OpenCV 解碼，內容與原生 App invite 的 SHA-256 一致。未實際開啟手機 App。
- 非管理員替身被拒且前端清除配對資料；尚未配置 SMTP 時 email API 回 503，沒有寄信或轉往上游帳號服務。
- 本機字型載入、320／360 像素設定畫面沒有橫向溢出、零未捕捉瀏覽器例外及零 OOM。
- 真實應用讀取首次 email；應用內修改管理員後改 HA 選項並重建容器，仍保留應用內清單；清空管理員後冷封存／還原到另一資料目錄，也不重新建立管理員。合成資料及臨時容器均已清除。

另在真實 HA Core 2026.10.1 登入瀏覽器，確認同源 iframe 可取得 HA Auth 的目前 access token，後端 `auth/current_user` 驗證管理員成功；撤銷本次 refresh token 後，同一 access token 被拒絕。此步僅驗身分鏈，不等同配對頁在真實 Supervisor 中的驗收。

隨後在該測試機安裝獨立 `0.1.7-pairing-test` 精簡映像，完成真正 HA 側邊欄的 13 項檢查：未配對時自動進管理頁、實際 Core 授權、首次信箱狀態、沒有獨立網址時拒絕手機碼、錯誤權杖與偽造使用者標頭被拒、未配對 API 保護、缺 SMTP 明確拒絕、實際剪貼簿複製碼／連結、重產舊碼失效、真實表單登入、取消待用碼不登出、登出回管理頁，以及測試 App／HA session 撤銷。剪貼簿測試已在該臨時瀏覽器授予讀寫權限，測後清空。

實機的 8 個入口／配對程式檔案雜湊與完整 rc.4 映像及本次來源一致。前兩次測試因 Playwright 等待工具使用 `unsafe-eval` 被 CSP 擋下，改成 DOM 斷言後第三次通過；應用 CSP 沒有放寬。這是精簡映像的真實 HA 配對驗收，仍非完整工具映像安裝驗收。測試實例、臨時 registry 與傳輸檔清理結果記在同份 JSON。

![真實 HA 中的管理設定頁；精簡隔離驗收，未配置寄信](validation/pairing-rc4-settings.png)

重現完整候選驗證（只在外部 Docker builder 執行）：

```sh
export EXPECTED_IMAGE_ID=sha256:6362741b47f22acc0540671ed0844eb70289478df2a05e5322629a993e2e65d8
bash scripts/test-candidate-pairing.sh woowtechbot-candidate:0.1.7-rc.4 /path/to/pairing-evidence
bash scripts/test-candidate-email-seed.sh woowtechbot-candidate:0.1.7-rc.4 /path/to/seed-evidence
```

精確來源及執行結果見 [candidate-rc4-20261120.json](validation/candidate-rc4-20261120.json)。完整 HA 安裝／更新、原生手機、真實模型登入恢復、Supervisor 完整還原、主機重啟／負載及 Mailcow 實寄仍須個別驗收。

## 2026-11-20 完整候選 rc.6 接續驗證

新增公司登入信代寄接法，並修正建置版本不一致。先前 rc.4 的 HA image label 與 source lock 仍是 rc.3，已由 rc.5／rc.6 修正；建置及映像驗證現在要求 HA manifest、source lock、HA／OCI image label 一致。來源準備另重現 `git apply` 在 Git 子目錄內默默跳過補丁的問題，已限制 Git 尋找父目錄並確認新 server 檔案確實產生，CI 也測試套用後的 transport。

rc.6 已在外部 builder 的完整映像執行以下實際驗證，機器可讀結果見 [candidate-rc6-20261120.json](validation/candidate-rc6-20261120.json)：

- **升級／回復：**以 0.1.4 真實 API 建立 bot、對話、聊天室訊息、附件、配對 session 和管理員，再用同一資料啟動 rc.6。各筆資料、附件內容及原管理員均保留，HA 的新初始化信箱沒有覆蓋既有帳號；候選寫入後，使用升級前冷封存還原到另一個 root 擁有的資料目錄，再以 0.1.4 啟動，比對成功。三次停止均 exit 0、無 OOM。這是容器升級與冷封存，不是 Supervisor 升級／還原。
- **真實模型：**rc.6 經內附閘道與只在記憶體持有測試金鑰的代理，呼叫既有 LiteLLM Claude Haiku 辨識合成紅色圖片。重啟後沿用原 bot、模型設定與原配對 session 再次辨識，兩次皆正確；兩個圖片請求皆有 `max_tokens=32000`、streaming 與上游 200。這不是 Claude Code／Codex 訂閱帳號登入恢復。
- **有限並行負載：**4 CPU／8 GiB、無外網容器，同時執行 DOCX→PDF→文字、Pandas／DuckDB 聚合、繁中 OCR 和四條 SSE。六個產物內容驗證成功，35 秒期間 280 次健康請求，p95 4.07 ms、最大 22.48 ms；18 次容器記憶體取樣的峰值約 417 MiB，無 OOM。停止／啟動後產物雜湊一致。這是指定工作負載，沒有推算多個 Claude／Codex 長任務的容量，也未測正式 HA 的其他服務影響。
- **登入信整合：**真實應用接本機 HTTPS 郵件替身，檢查請求格式、允許清單、管理員 email 登入、單次代碼、重送限流、登入 session 重啟保存及待用碼重啟失效；錯誤 token、429／503、轉址、不可信 CA 與主機名不符皆拒絕或回報失敗，錯誤 TLS 不送出憑證。四階段均通過；沒有 Mailcow 實寄。

來源回歸為 9 個新 mail settings、106 個既有 Node、8 個前端 runtime、5 個版本檢查及 10 個 patch Python 測試；另外有 4 個本機 HTTP transport 與 20 個上游 relay／bot environment 測試，全數通過且無 skip。測試替身仍明確標示，不能替代實寄或實機驗收。

正式 woowtech HA 只做唯讀檢查：0.1.4 仍運作，回復備份 `da2b5cf1` 存在；與 builder 的舊映像雖然 image ID 不同，RootFS layers 及整份入口／server 檔案雜湊一致。主機有約 656.8 GiB 可用磁碟，但既定正式主機變更／重啟窗口仍須遵守；沒有因此自行升級或重啟。所有本次隔離容器、測試資料、暫時登入／代碼與網路均清理。

剩餘項目：完整映像在 HA／Supervisor 安裝、升級及完整還原；原生手機 App；真實 Claude／Codex 登入恢復；主機重啟與其他服務共存負載；固定映像／HA 商店發布。實寄另缺綁定本台 HA 的代寄權杖與主機登記、受控收件者及實寄授權；現有 PaaS token 綁定另一個服務，不能直接挪用。公司 sender 仍由代寄端固定為 woowtech Odoo prod 的身分，未讀取或複製正式 SMTP 密碼。

最後封裝補入 rc.6 的 CHANGES 文件，封裝映像為 `sha256:8403d63d8604c3a5a02471ce97a4207e1c03654202002a0e199a2ab291ad92b0`；上述功能測試映像為 `sha256:f38648a0ce880ae7273075f8f8f3549dd78c5aae266806e84fc75d732d4ab84f`。兩者的入口、server 與前端完整檔案清單雜湊一致，只新增文件層；版本檢查通過，尚未推送 registry。

## 2026-11-20 HA 專用公司代寄 rc.7

`0.1.7-rc.7` 完整映像為 `sha256:62e09672e3699ca71835b7723f513d99eb78a99a742de4dbdd5ce6e902f4e2ec`，沿用 rc.6 的應用與完整工具層，在外部 builder 重建外掛層。HA 設定現可接受獨立 `wtbha1` 權杖，不需借用 PaaS 服務身分。公司端實作在獨立平台分支 `feat/woowtechbot-ha-mail-20261120`，提交 `998344e1c48bdded04eda5b94fbce63f1936cd05`；正式後端尚未部署。

完整應用接到真實隔離 Odoo／PostgreSQL，再以 STARTTLS 與合成帳密連本地 SMTP 收信端，五階段通過：未列入管理員清單者拒絕、固定 woowtech 寄件身分及登記主機正確、收到的八碼代碼只能登入一次、SMTP 拒收正確回報、重啟後 session 保存、後端撤銷權杖後不能再寄。記錄新增 `sent=1 / failed=1 / pending=0`。這是實際 HTTPS、ORM、SMTP 與 TLS 協定串接，收信端不對外轉寄，因此 **不是 Mailcow 真正送達信箱的驗收**。

HA 設定驗證 11 項通過；既有來源回歸通過。公司端 70 項純函式、61 項 ORM／HTTP 測試全過（ORM／HTTP 測試的 send_email 另有替身，與上述 SMTP 串接分開記錄）。簽發、撤銷與錯誤 ID／DB 防護也在真實隔離 Odoo shell 驗證。映像內設定、啟動器、Supervisor 與 CHANGES 雜湊和來源一致；測試容器、私鑰、郵件、代碼與 session 已清除。

精確結果見 [candidate-rc7-company-mail-20261120.json](validation/candidate-rc7-company-mail-20261120.json)。公司端仍需完成既有人工合併／發布，再登記本台 HA、交付專用權杖並使用指定受控收件匣做 Mailcow 實寄。HA 不持有公司 SMTP 密碼；PaaS chart／服務上架不是此 HA 接法的前置條件。完整 HA 安裝、手機、Supervisor 還原與主機重啟等未測項仍維持原狀，現行正式外掛仍為 0.1.4。
