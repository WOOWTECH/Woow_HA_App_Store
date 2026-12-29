# woowtechbot for Home Assistant

基於 OpenMausBot 開源專案，將 AI 團隊、Claude Code／Codex／OpenAI 相容模型、瀏覽器與文件工具封裝為獨立的 HAOS add-on。

## 安裝

在 Home Assistant：**設定 → 應用程式（Add-ons）→ 應用程式商店 → 右上角 ⋮ → 儲存庫**，加入

```
https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on
```

再到商店找到 **woowtechbot** 安裝。同一個清單支援兩種 CPU，Home Assistant 會依主機自動下載對應的映像（`ghcr.io/woowtech/{arch}-woowtechbot`），不必自己挑：

| 主機 CPU | 例子 | 映像 | 建議 |
| --- | --- | --- | --- |
| amd64（x86-64） | 迷你電腦、NUC、虛擬機 | `amd64-woowtechbot` | 4 GB 記憶體以上，磁碟約 10 GB 可用 |
| aarch64（arm64） | Raspberry Pi 4／5 | `aarch64-woowtechbot` | **8 GB 記憶體的 Pi**，磁碟約 10 GB 可用；4 GB 能跑，但同機其他外掛一多 swap 會很吃緊 |

兩種映像的功能相同（AI 團隊、瀏覽器、PDF／Word／Excel／PowerPoint／影片等文件與資料工具）。安裝後從 HA 側邊欄開啟 woowtechbot，依[配對說明](docs/pairing-options.md)完成瀏覽器配對，再在畫面上用你自己的 Claude 或 ChatGPT 帳號登入；登入由你本人在官方網站完成，外掛不會看到密碼。備份會包含登入憑證，請妥善保護。

仍要知道的限制：aarch64 的完整映像在 Pi 上實測約佔 9 GB；沒有文件工具層的精簡版目前只作為測試標籤，不在商店提供。實測範圍與未驗證項目見 [`docs/aarch64.md`](docs/aarch64.md)。

## 驗收紀錄與歷史

前一版 **`0.1.7-rc.21`** 沿用 PaaS 的 woowtechbot 圖示與名稱（rc.19）及移除上游廣告的修補（rc.20），補上所有網頁圖示與 manifest 的內容版本，避免瀏覽器／Cloudflare 繼續使用舊圖，並修正帶版本圖示的 HA Ingress 路徑。原 HA 的舊幕僚長也依使用者要求改成 woowtechbot。11/26 實機升級的公開探測約 4 秒中斷；升級前冷備份 `e9225294` 保留，bot／session、設定雜湊及三個 Cloudflare 外掛不變。完整映像工具 36/36、真 Chromium 14 個設定頁與 Ingress 圖示、實際公開網址圖示雜湊均通過。見 [rc.21 驗收](docs/acceptance.md#2026-11-26-rc21-圖示快取與舊幕僚長改名)與[品牌記錄](docs/branding.md)。rc.15–rc.17 曾內建 Hermes 引擎，依使用者決定已移除，那幾版也已刪除；目前仍未安裝 Hermes。

目前原 HA 已升級 **`0.1.7-rc.27`**：瀏覽器分頁、Android 主畫面、「關於」、設定和外掛商店的圖示改成去背的泡泡頭盔（iPhone 主畫面圖示維持白底，因為 iOS 會把透明處填黑），網頁圖示和 Podman、PaaS 用同一組檔，映像已推上 GHCR（`0.1.7-rc.27`），見 [rc.27 驗收](docs/acceptance.md#2026-11-29-rc27-網頁與商店圖示改成去背)。rc.26 把這些圖示換成泡泡頭盔，映像已推上 GHCR（`0.1.7-rc.26`）。rc.25 把機器人頭像改成 owner 定案的泡泡頭盔，和 iOS、Android 畫法相同；另補 458 句 owner 同意的繁中翻譯。這兩份共用修補（0019、0020）由這裡寫，PaaS 原檔採用；映像已推上 GHCR（`0.1.7-rc.25`），Podman 可換底層。見 [rc.25 驗收](docs/acceptance.md#2026-11-29-rc25-泡泡頭盔頭像與-458-句繁中)。rc.24 起伺服器名稱是 woowtechbot，與 PaaS 相同。rc.23 起 Android 推播已在此安裝啟用，[PR #31](https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on/pull/31) 已合併。POCO 的真 FCM 收件、通知本文導頁、真模型自然完成與冷程序喚起已有手機、HA 與 relay 交叉證據；各 App 版本／來源的結果分開記錄，見 [rc.23 推播驗收及剩餘條件](docs/android-fcm-rc23.md)。新安裝的推播選項仍預設關閉，需自己的 installation identity 與 HTTPS relay。

rc.22 帶入 PaaS 共用 0017 頭像修補：十種通用輪廓與表情、黑白五官恢復作用，移除節慶選項與自動節慶裝扮；既存節慶資料僅顯示預設機器人，已上傳照片維持原路徑。完整候選映像工具 36／36、真 Chromium 頭像及頁面驗收、PR CI、正式入口資源雜湊均通過。升級前冷備份 `81dab70d` 保留，當時原有 2 個 bot、3 個 session、設定雜湊和其他外掛選項不變。見 [rc.22 驗收](docs/acceptance.md#2026-11-26-rc22-頭像表情五官與通用外形)與[實機證據](docs/validation/installed-ha-rc22-20261126.json)。

rc.14 帶入 PaaS 已上線的 `document_read`：bot 可直接讀附件訊息裡的 PDF 文字、XLSX 第一個工作表，以及 CSV／TSV／TXT／MD／JSON 文字，不需要 shell。當時在原 woowtech HA 升級停機約 6 秒；整台主機重啟約 3 分 43 秒後自動恢復。bot／session、設定雜湊與外掛選項都和升級前相同，升級前冷備份 `55fd4308` 保留。真模型（Codex）讀 PDF、XLSX、CSV 都通過。見 [rc.14 實機驗收](docs/rc14-live-acceptance-20261123.md)。

rc.13 時，真正 CF 網址與 HA 側邊欄的配對、Cookie 登入／登出及拒絕回應均已確認 `no-store`，原 bot／session、模型登入、應用設定與三個 CF 通道保留；升級後 Claude／Codex 的 CLI 與應用真回覆通過，升級前冷備份 `75fe94ff` 保留。見 [rc.13 實機驗收與限制](docs/rc13-parity-live-acceptance.md)。

rc.13 的選填 `published_url` 已在原 woowtech HA 啟用：獨立唯讀 8081 路由經真正 CF 與 HA 側邊欄，module、相對 JSON、草稿、瀏覽器程序重啟及外掛重啟保存均通過。使用者核准 Security Access 三組月繳後，新發布網址 `https://apps.example.com` 與原 bot 管理站分開；臨時網站與 bot 已清理。見[獨立發布網址實機驗收](docs/rc13-published-origin-live-acceptance.md)；配置與回復步驟見[獨立發布網址](docs/published-origin.md)。rc.12 的 CF 發布頁與手機手動欄位屬先前實機基線，見 [rc.12 驗收](docs/rc12-cf-live-acceptance.md)。

PaaS 已驗證的 Published Apps、安全文件附件下載、OpenAI 相容模型輸出上限、隱私與受管更新行為已帶入 HA 外掛。先前版本的真實 HA 側邊欄、獨立 Cloudflare 網址、公司 Mailcow 收件匣驗證碼登入、Supervisor 局部還原、HA 主機重啟、受限並行負載，以及選填 Odoo MCP 唯讀查詢／攔截／還原均有實機證據。11/22 也完成 rc.11 的 Claude 真實訂閱重啟與冷還原、CF 斷線事件補送、隔離私有商店 rc.10→rc.11→還原，以及私有 GHCR 完整 OCI 下載，見[後續補驗](docs/validation/independent-ha-acceptance-20261122.json)；不把舊版結果冒充 rc.12 重測。

11/22 透過使用者提供的 Mika，在 **Pixel Tablet／Android 16** 安裝官方 MausBot **2.0.0**，完成原生地址＋碼配對、真實聊天、背景返回、附件上傳／開啟、自然鎖定後登入保存及原對話讀回、短暫 Wi-Fi 中斷後收發。MCP 內建解鎖成功，也觀察到首次回傳 `unsupported_keyguard` 的情況。貼上配對連結未通過；[PR #7](https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on/pull/7) 的 HA 手動欄位已隨 rc.12 部署並在 Chromium 驗證，尚未由原生手機重測新欄位。詳細限制與證據見[原生 Android 驗收](docs/native-mobile-acceptance.md)。

同日補測已開啟 Android 通知與「保持連線」，確認背景 77 秒後的真實回覆系統通知，以及鎖定期間產生的回覆在開 App 前可見通知、返回原對話讀回且未重複。通知點擊尚受 Mika 操作能力限制；後續問題通知的手機選項實測遇到 `unlock_failed / attempt_blocked`，已停止解鎖重試，等待正常手動解鎖。詳見[通知設定與實測](docs/android-notifications.md)。

手機手動欄位在候選靜態檔＋真 HA 後端通過產碼、真 clipboard、取消、兌換、約 600 秒自然到期及手機尺寸驗收，見[配對頁實測](docs/pairing-ui-live-acceptance.md)。rc.12 安裝後再以真實網路取得的三個前端檔案 SHA-256 核對，產碼、剪貼簿、取消／舊碼拒絕、兌換／清空及 320／360／390 px 通過；這次沒有重等 TTL 或操作原生手機。

同日使用者在 HA 內完成 Codex 官方裝置登入後，`gpt-6-luna` 的 CLI 四階段、應用重啟前／後及 Supervisor 冷還原後真回覆均通過，新備份 `9dbdbf9d` 保留，原 bot／session／設定不變。見 [rc.12 Codex 實機驗收](docs/rc12-codex-live-acceptance.md)。

11/22 使用者重新提供 Mika MCP 後，rc.13 原生 App 已實際切到既存 HA 連線，讀回專用未知回覆，並從原生 UI 完成一次真實聊天；Settings 背景返回後讀到新回覆，無須手動選回對話、重配對或手動重連。Android Chrome 的獨立發布頁 module／JSON、金額計算、草稿 reload 與新分頁保存亦通過。這輪裝置已解鎖，不需要呼叫 unlock；詳見[rc.13 Android 實機續測](docs/rc13-android-mika-live-acceptance.md)。

11/22～23 另專測原生附件：八格式下載到裝置的大小及盲 SHA-512 全相符；PDF、DOCX、XLSX、PNG、WAV、MP4、ZIP 經真正 Android 選檔器上傳，再由 HA 保存副本與真模型處理交叉核對。模型加工後的 CSV 亦由原生附件卡保存、開啟並精確核對 192 bytes 雜湊。11/23 追蹤：XLSX 附件卡直接以試算表開啟、手機 Files 解壓 ZIP，以及後鏡頭明亮實拍經真模型辨識物件與印刷文字，均已通過。**已知限制：當時的官方 Android App 2.0.0 從選檔器選 `.csv` 會顯示不支援。** 這是 App 依檔案類型拒收，HA 伺服器本身接受 CSV；內容相同的 `.txt`，或把 CSV 壓成 ZIP，都能正常上傳並由模型讀取。[上游 PR #7084](https://github.com/milind-soni/OpenMausBot/pull/7084) 已關閉、未合併；維護者表示會把修正帶入現行手機 App。仍要等官方更新及原生手機重測才能驗收 CSV。詳見[附件驗收表](docs/rc13-android-attachment-acceptance.md)與[11/23 追蹤](docs/rc13-android-attachment-followup-20261123.md)。

11/23 在 rc.14 補測平板：原生 App 回答 bot 的選項卡片、點通知開到正確對話、鎖定再解鎖後仍停在原對話，三項都通過；後兩項因為 Mika 的畫面沒有通知列與鎖定畫面，由使用者動手。HA 產生的配對邀請連結可以用，但 App 2.0.0 沒有顯示確認畫面就直接配對，還多建一筆同名連線；已配對過的手機不要再開同一台伺服器的配對連結。詳見 [rc.14 實機驗收](docs/rc14-live-acceptance-20261123.md)。

仍未標成完整商用驗收：相機實掃 QR 與可用行動網路切換尚未通過；FCM 已有分版本真機證據，詳見 [rc.23 驗收](docs/android-fcm-rc23.md)。POCO 偵測到一張 SIM，但尚未建立可用行動數據，不能寫成沒有 SIM 或沒有硬體。早先 Mika 解鎖／模型額度與舊來源診斷的失敗保留為歷史紀錄。GitHub／GHCR 分發範圍與多架構產物不由這輪推播測試判定。

同日以 rc.11 完成 5 個隔離測試對話的 30 輪真實 Claude Haiku 商用情境，另加 3 輪修正；首次輸出契約 28／30，修正後全部功能產物可驗。找到數值型別、固定樣板及 Excel PDF 字型問題，亦發現 CF 公開頁的一個 JS 例外。該 HTML `no-transform` 修正其後已隨 rc.12 部署，獨立補驗確認 CF 沒有注入 challenge script，兩個入口皆零網頁例外。見 [30 輪原始驗收](docs/commercial30-acceptance.md)、[rc.12 補驗](docs/rc12-cf-live-acceptance.md)及[交付規則](docs/commercial-delivery-checklist.md)；各輪測試資源均已清理。

本外掛不依賴 PaaS chart 或 Odoo 平台。一般 MCP 設定能力由 OpenMausBot 提供；不預設任何端點。rc.11 可選填 Apporo 與 woow_prod 的專用 MCP 私密網址，外掛只把兩個 `127.0.0.1` 唯讀入口交給 OpenMausBot，原始網址留在不同 Linux 身分的閘道程序，寫入工具與未列入允許清單的方法會在對外連線前拒絕。

## 設定

所有選項都是選填（0.1.9 起），什麼都不填也能啟動。`ingress_origin` 可填 HA 的完整 origin，例如 `https://ha.example.com`，不含路徑或結尾斜線；留空時自動使用瀏覽器目前的 HA 網址，並向同一台 HA 的內部位址確認管理員身分。首次從 HA 側邊欄開啟會進入管理員配對頁，取得應用登入狀態後則直接開啟 woowtechbot。`public_url` 是手機 App 可連線的獨立入口，不能填 HA Ingress 的臨時路徑。HTTP 入口限可信區網或 VPN。

`public_url` 使用 HTTPS 時，rc.9 會啟用 Published Apps：bot 可用原生 `publish_app` 發表靜態頁面，成品及索引保存在 `/data/.woowtechbot-hosting`，可由獨立網址的 `/published/…` 開啟，也可經 HA Ingress 相同路徑顯示；冷備份會一併保存。發表 API 只聽 `127.0.0.1`，每次啟動產生強隨機權杖，外部入口只代理已公開的成品。狀態與檔案採序列化、原子寫入及孤兒回收；公開內容只接受 GET／HEAD；預設同網址模式以不含 `allow-same-origin` 的 CSP sandbox 隔離，rc.13 選填獨立發布網址時才允許作品自己的來源，兩種模式都不能沿用 woowtechbot 登入 session。沒有獨立網址或只使用 HTTP 時不啟用發表，避免產生不安全或無法分享的成品網址。PDF、Word、Excel、PowerPoint、文字及壓縮附件可由對話安全下載；HTML、可執行檔與未知格式仍拒絕。

獨立網址可透過 Cloudflared Web GUI 的 PaaS 連結功能建立；已驗證 `1.1.3` 的裝置授權、服務選擇、路由預覽及連結。詳見 [HA 與 PaaS 對外連線](docs/ha-paas-access.md)。

`first_admin_email` 是選填的首次初始化信箱，只在尚無管理員時套用一次。後續請在 woowtechbot 管理帳號；改 HA 欄位、重啟或還原不會覆蓋已管理的清單。管理頁提供瀏覽器配對碼、複製連結、重產／取消及手機 QR，不必 SSH 或重啟才能取碼。取碼前會使用目前 HA 登入的短效權杖向 HA Core 驗證管理員身分。詳見[登入與配對](docs/pairing-options.md)。

填入 email 不代表已啟用寄信。`signin_relay_url` 和密碼欄位 `signin_relay_token` 可接公司 Mailcow 代寄服務，採用既有登入信契約；網址須為 HTTPS 並以 `/api/woowtechbot/signin-mail` 結尾。若該精確路徑另受 Cloudflare Access Service Auth 保護，可成對填入 `signin_access_client_id`／`signin_access_client_secret`；只填一項、未完整設定 relay、含 CR/LF 或超出合理長度都會在啟動時拒絕。格式接受 Cloudflare 新舊可用的 header-safe credential，不限定 64 位十六進位。

Cloudflare 兩個 header 與 `Authorization: Bearer <signin_relay_token>` 分開；Service Auth 只通過邊界，Odoo 專用權杖仍由 origin 驗證，兩者不可互換。client 不跟隨 redirect，避免把任一憑證送到登入頁或其他 origin；只有 JSON 的 `ok: true` 才算成功，登入 HTML 或假成功回應均拒絕。寄件名稱、地址和內容由公司代寄端固定，HA 不保存公司的 SMTP 密碼。秘密會隨 HA 選項與備份保存，請保護備份；它們不會出現在應用設定 API，也不注入 bot 的子程序環境變數。woowtech HA 已核發專用 relay 權杖，實際呼叫不需 Cloudflare Access Service Auth。除公司端 `sent` 外，真實收件匣已收到八碼驗證碼，公開入口完成管理員 session、登出及同碼重用 401 拒絕；因此 Mailcow 投遞與單次登入均已端到端驗收。未配置寄信時仍會提供配對，不會改用上游帳號服務代寄。

模型帳號由使用者在應用中設定。`llm_gw_max_tokens` 會直接套用到 OpenAI 相容驅動（Chat Completions 與 Responses fallback），預設 32000；仍需請求正規化時可另開啟 `llm_gw_enabled`、填寫 `llm_gw_upstream` origin，並在應用的模型設定選用 `http://127.0.0.1:8092/v1`。金鑰在應用中設定，不填在閘道網址。

`/data` 保存應用資料與登入狀態。Supervisor 採冷備份；還原和降版仍須依版本的實測範圍操作。原 rc.9 安裝已建立只含此外掛的 partial backup，刻意改動測試標記後還原，資料、bot、管理員與 relay 設定均精確保留；其後整台 HA 主機重啟，外掛由 boot auto 自行恢復。rc.11 另建立含兩個 MCP 選項的 partial backup，清空選項並修改標記後實際還原；標記、資料格式、bot 身分、兩個隔離閘道與唯讀查詢均恢復。重啟後受限並行文件／資料／OCR／SSE 負載亦通過。rc.12 再完成包含新 Codex 登入的 partial cold restore。獨立網址由 CF Web GUI 的 PaaS 連結提供；Claude、Codex 各自的真實訂閱恢復已有證據，原生手機剩餘項目與商店分發仍待完成，詳見 [驗收範圍](docs/acceptance.md)及[分發狀態](docs/distribution.md)。

## 外部建置

只在外部 Docker 建置環境執行。不要在使用中的 HA 主機上建置；需預留至少 12 GiB 記憶體及 30 GiB 建置空間。

1. `python3 scripts/prepare-source.py --repo /path/to/OpenMausBot` 從固定 commit 匯出 OSS，排除 `enterprise/`，保留 LICENSE、NOTICE，套用品牌與 Ingress 修改。
2. 將已鎖定的工具素材放入 `toolchain/vendor/`，其內容必須與 `toolchain/locks/SHA256SUMS` 完全一致。素材不放進 Git；目前尚未提供可公開下載的素材發行檔。
3. `bash scripts/build.sh` 在外部 Docker 依序建立 OSS、完整工具鏈與外掛映像。此腳本不推送映像或發布商店。
4. `bash scripts/verify-image.sh woowtechbot-candidate:0.1.7-rc.33` 在隔離容器執行完整工具、相容性與啟動檢查；不連模型、郵件或 MCP。建置前及映像驗證會檢查 HA manifest、source lock 與兩個映像版本標籤一致。

`scripts/test-candidate-browser.sh IMAGE OUTPUT_DIR` 和 `scripts/test-candidate-lifecycle.sh IMAGE OUTPUT_DIR` 補驗頁面／瀏覽器串流及資料重啟／冷還原，需先設定 `EXPECTED_IMAGE_ID` 為已記錄的完整 image id。只在外部 builder 執行，使用全新合成資料並自行清除；前者使用模擬 Supervisor 傳輸，兩者均不代表 HA 實機驗收。

其他獨立驗收入口：`test-candidate-upgrade.sh` 以指定的舊版映像檢查資料升級與備份回復（本輪為 rc.8→rc.9）；`test-candidate-load.sh` 檢查並行工具、串流、記憶體及產物；`test-candidate-model.sh` 只接已授權的測試模型金鑰 stdin，會產生真實模型費用；`test-candidate-signin.sh` 使用本機 HTTPS 郵件替身檢查驗證碼與 TLS，完全不實寄。各腳本均需固定映像 ID，證據會標明測試範圍。

Chromium 使用 `OMB_BROWSER_SANDBOX=0` 配合容器隔離；應用仍以非 root 的 maus 執行。此設定沒有改動 HA 主機的保護模式或其他服務。

`source.lock.json` 記錄上游 commit、基底映像 digest、CLI 版本。`bash scripts/check.sh /path/to/unmodified-oss-source` 執行封裝與代理測試；不等於 HA 實機驗收。

上游來源為 [OpenMausBot](https://github.com/milind-soni/OpenMausBot)。程式碼使用 Apache-2.0；保留上游 NOTICE 與各元件授權。本專案不表示上游背書。品牌修改範圍及仍需處理的素材見 [品牌記錄](docs/branding.md)。


## 2026-12-02 檔案製作候選

共用修補 0023 新增 `generate_file`：模型可用文字、表格、投影片和 ZIP
項目資料，製作並直接附上 PDF、Word DOCX、PowerPoint PPTX、MP4、HTML、ZIP、
XLSX、CSV、PNG、SVG。MP4 是無聲文字卡影片；精緻排版、外部圖片與其他影片
處理仍需原有獲授權的工作區工具。這不會替模型開啟任意 shell、程式碼或路徑。
成功回執只在真正附件已保存並發到目前對話後產生；不建立虛構 sandbox 連結。

伺服器每次最多兩個產檔工作、每回合沿用十個附件名額，輸入 256 KiB、輸出
32 MiB，逾時或取消會終止子程序。HTML／SVG 以隔離下載交付，不執行於應用來源。
工具鏈已提供文件、試算表、圖片、字型與 FFmpeg；這次補的是模型可呼叫的工具
和附件交付，不把「套件已安裝」當成完整功能已上線。

此提交為可審查候選，沒有更新正式服務。`file-generation-smoke.py` 產檔並重新
讀取十格式；共用 `file-delivery-smoke.mjs` 使用隔離的假模型驗證真實工具清單、
產檔／附檔、保存與下載雜湊。`FILE_DELIVERY_CREATE=1` 測內建產檔，預設測既有
`attach_file`。來源與 Docker 檢查不可替代真正 Podman 或正式站的驗收。

## 2026-12-03 進階檔案製作

rc.31 的共用修補 0031／0032 擴充上述工具，可直接要求：

- 「把這個對話的插圖放進 Word、PDF 和簡報，加上角色表格、統計圖、品牌色及標誌。」
- 「用這張圖片和影片做三個場景，加中文字幕、中文旁白及這份配樂，影片只取第 1 秒到第 3 秒。」
- 「把這個對話已附上的 PDF、圖片、影片和試算表收進 ZIP，保留原檔名。」

素材必須是目前對話可存取的附件；工具不會以任意網址或模型自行寫出的路徑取檔。
影片最多 10 個場景、總長 30 秒，旁白可用離線通用語音或既有音訊附件，配樂為
使用者提供的音訊。這是有界影片製作工具，沒有完整時間軸剪輯器或聲音複製功能。

附件可依格式預覽：PDF／Word／PowerPoint 顯示文字，ZIP 顯示內容清單；圖片、
音訊、影片及原有試算表／網頁使用各自的預覽方式。Office 預覽不保證版面還原。
文字、Markdown、CSV／TSV、JSON、HTML、SVG 可用「編輯副本」另存到對話，
不覆寫原附件、不啟動新的模型回合；尚不提供 Word／PowerPoint 的所見即所得編輯。
圖片預覽下載也保留附件原名，包括中文名稱。

`FILE_DELIVERY_CREATE=1 FILE_DELIVERY_RICH=1` 啟用封裝內的進階驗收案例。
部署狀態與每個正式環境的驗收以各自紀錄為準，不能由同一來源或套件安裝推定。
