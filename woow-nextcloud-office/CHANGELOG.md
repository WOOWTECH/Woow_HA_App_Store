# Changelog

## 0.2.14

- 預設電話地區（`DEFAULT_PHONE_REGION`）改用與 PaaS 相同的規則：兩個英文字母，自動轉大寫，留空＝`TW`。其他值在記錄寫 warning 並改用 `TW`。
- 修正：值裡有單引號時，會弄壞啟動用的環境檔。現在寫入的是檢查後的值。
- 設定項目、型別、預設值與 Nextcloud 版本不變（35.0.1）。

## 0.2.13

- 啟動時不再把 Collabora 管理員密碼（`COLLABORA_ADMIN_PASS`）寫進 add-on 的記錄：Collabora 的設定工具 `coolconfig set` 會把舊值與新值印到標準輸出，0.2.12 以前每次啟動都在 docker 記錄留下一行明文密碼（`ENABLE_COLLABORA_ADMIN` 關閉時是沒人知道的隨機密碼）。現在設定密碼的那兩行不輸出，寫入失敗時照舊停止啟動 Collabora、記錄寫出錯誤。其他設定的輸出不變。
- 升級建議：曾開啟 `ENABLE_COLLABORA_ADMIN` 的安裝，舊記錄（Home Assistant 主機的系統記錄）可能還留著舊密碼，升級後請到設定頁換一組新的 `COLLABORA_ADMIN_PASS` 並重新啟動 add-on。
- 設定項目、預設值與 Nextcloud 版本不變（35.0.1）。

## 0.2.12

- 設定頁補上英文與繁體中文的名稱和說明（之前沒有翻譯檔，只顯示 `ADMIN_PASS` 這類原始名稱），說明照實寫出每個設定何時生效。
- 移除 12 個 add-on 從未使用的設定：`TZ`、`trusted_domains`、`trusted_proxies`、`SMTP_HOST`、`SMTP_SECURE`、`SMTP_PORT`、`SMTP_AUTH`、`SMTP_AUTHTYPE`、`SMTP_USER`、`SMTP_PASS`、`MAIL_FROM_ADDRESS`、`MAIL_DOMAIN`。它們之前填了也沒有作用。已存過這些值的安裝照常升級、啟動：Supervisor 會略過新版本不再宣告的設定，只在 Supervisor 日誌記一行警告。時區、寄信、信任網域都在 Nextcloud 自己的設定處理：時區依使用者的瀏覽器與「個人設定」，寄信在「管理設定 → 基本設定 → 電子郵件伺服器」，信任網域由 add-on 依「公開網址」自動設定（另需網域時用 `occ config:system:set trusted_domains`）。
- 新增「PHP 記憶體上限」`PHP_MEMORY_LIMIT`（512M／1G／2G）與「上傳大小上限」`PHP_UPLOAD_LIMIT`（512M～16G），同時套用到 php-fpm 與 `occ`，重新啟動 add-on 後生效。預設 1G、16G，就是之前版本一直在用的值（1024M＝1G），升級後不會改變。
- 「公開網址」`NEXTCLOUD_PUBLIC_URL` 與「Home Assistant 網址」`HA_PUBLIC_URL` 不再預設成 WOOWTECH 自己的網址（woowtech-nextcloud.woowtech.io／woowtech-ha.woowtech.io），新安裝不會再連到我們的網域。已經存過設定的安裝保留原本的值，不受影響。
- 「公開網址」改為選填：留空時自動使用 Home Assistant 主機的區網位址加 8000/tcp 的對外埠（例如 `http://192.168.1.10:18080`，從 Supervisor 讀取；讀不到時用 `http://homeassistant.local:18080`），只能在區網使用，啟動記錄會寫出實際使用的網址。要從外部連線，請在設定頁打開「顯示未使用的選填設定」後填入公開網址。
- Nextcloud 版本不變（35.0.1）。

## 0.2.11

- Collabora 管理主控台不再經由公開網址提供，nginx 也不再替任何請求帶入管理帳密：port 8000（公開網址，也是區網的對外埠）上的 `/collabora-admin/`、`/browser/dist/admin/` 與 `/browser/<版本>/admin/` 下的管理頁、管理用 websocket `/cool/adminws` 與 `/cool/getMetrics` 一律回 404（不論開頭有幾個斜線、是否以完整網址形式送出）。文件編輯（`/cool/…` websocket、`/browser/…` 編輯器檔案）、`/hosting/discovery`、`/hosting/capabilities` 與 Nextcloud「管理設定 → Office」裡的 Collabora 設定頁不受影響。
- 轉給 Collabora 的路徑（`/hosting/`、`/browser/`、`/cool/`）中，位址含 Collabora 十六進位編碼形式（`cool/0x…`）的請求一律回 404；add-on 固定關閉 Collabora 的 `hexify_embedded_urls`，文件編輯不會用到這種位址，Nextcloud 本身的位址（WebDAV、檔案）不受影響。
- `ENABLE_COLLABORA_ADMIN` 開始生效：開啟時 Collabora 自己的登入接受 `COLLABORA_ADMIN_USER`／`COLLABORA_ADMIN_PASS`；關閉時管理帳號設為空白（每次啟動也換成沒人知道的隨機密碼），並以 Collabora 的啟動參數覆寫設定檔，不論密碼、雜湊密碼或 PAM 都無法登入。寫入管理設定失敗時 Collabora 不啟動、記錄檔寫出錯誤（Nextcloud 照常運作），不再略過錯誤沿用先前的登入。管理主控台只能從 Home Assistant 主機連進 add-on 內部使用，做法見 DOCS.md。
- 建置 image 時不再下載任何簽章金鑰（0.2.11 原本建置失敗，是因為 Collabora 金鑰的下載網址 collaboraoffice.com 改為轉址到 www.collaboraonline.com，而該網址對建置回 HTTP 500）：Collabora 與 PostgreSQL 套件庫（PGDG）的簽章金鑰都改放在原始碼，`build/collaboraonline-release-keyring.gpg`（指紋 `7EB1 5308 18B7 6832 8448 3B7B D891 5E45 6E7C 440E`）與 `build/postgresql-ACCC4CF8.asc`（指紋 `B97B 0AFC AA1A 47F0 44F2 44A0 7FCC 7D46 ACCC 4CF8`），都與官方檔案逐位元組相同，建置時先核對固定的 SHA256 再交給 apt 使用。套件來源、簽章檢查與安裝的套件不變。
- 有設定公開網址（tunnel／反向代理）的安裝建議更新。
- Nextcloud 版本不變（35.0.1）。

## 0.2.10

- 開機後不久（Office 設定還在跑時）停止 add-on，不再要 7.5–11 秒、不再被強制結束（exit 137）。Office（richdocuments）的設定會執行 `occ` 指令，首次安裝時還有 `occ app:install richdocuments`（下載 app）；原本停止時只有外層的 script 結束，正在跑的 `occ` 留下來，PostgreSQL 預設的停止方式（smart shutdown）會等所有連線結束才關，整個停止就跟著等，超過 Supervisor 的 10 秒被 SIGKILL。現在停止時連同設定啟動的所有 process 一起結束（最多等 2 秒），被中斷的設定在下次啟動時重跑。
- PostgreSQL 改用 fast shutdown（SIGINT）停止：還連著的連線會被中斷、沒完成的交易回復，資料庫照樣寫完 checkpoint 正常關閉；不再因為某個留下來的連線（例如手動的 `docker exec … occ`）卡住停止。
- 實測（本機 docker，首次安裝、`occ app:install` 進行中停止）：0.2.9 8.3–9.9 秒；本版 1.35–1.57 秒，exit 0。下次啟動 richdocuments 照樣裝好、啟用，WOPI 設定正確。
- 一般停止、開著文件時停止（0.2.8）、開機期間停止（0.2.7）不變。Nextcloud 版本不變（35.0.1）。

## 0.2.9

- `NEXTCLOUD_PUBLIC_URL` 用 http 時也能使用：原本不論 public URL 是 http 或 https，add-on 一律當成 https（Nextcloud 的 `overwriteprotocol`、轉給 Collabora 的 `X-Forwarded-Proto`、FastCGI 的 `HTTPS`、coolwsd 的 `ssl.termination`），經 http 登入會一直繞回登入頁，文件打不開（`Invalid WOPI proof`）。現在這幾處都跟著 public URL 的 scheme（不分大小寫）；http 以外（https 或無法辨識）照舊是 https。
- https 的行為與設定和 0.2.8 完全相同（`config.php`、nginx 設定、coolwsd 參數）。
- `overwriteprotocol` 每次開機都會寫入：public URL 在 http 與 https 之間切換後，重啟一次就生效，不需手動改 `config.php`。
- 注意：用 http 時，帳號密碼、session 與文件內容都以明文在網路上傳送；只建議在可信任的區網使用。對外請用 https（由外部 tunnel／反向代理終結 TLS）。
- Nextcloud 版本不變（35.0.1）。

## 0.2.8

- 開著文件時停止 add-on，最後的修改不再遺失，也不再被強制結束（exit 137）。Collabora（coolwsd）收到停止時會把還沒存的修改存回 Nextcloud 並解除鎖定，這要經過 nginx；原本 nginx 比 coolwsd 先停，存檔與解鎖連不上，coolwsd 一直重試到 Supervisor 10 秒期限被 SIGKILL。現在停止時 coolwsd 先停，nginx 與 Nextcloud（php-fpm、PostgreSQL、Redis）等它存完、結束後才停。
- 開機時 nginx 不再等 coolwsd 啟動（nginx 的設定不需要 coolwsd），coolwsd 改在 nginx 之後啟動。Office 的設定照舊等 coolwsd 與 nginx 都回應後才進行。
- 沒開文件時的一般停止、開機期間停止（coolwsd 還在啟動時直接 SIGKILL，0.2.7）不變。
- Nextcloud 版本不變（35.0.1）。

## 0.2.7

- 開機期間停止不再被強制結束（exit 137）。Collabora（coolwsd）還在啟動時收到停止，原本要約 5.6 秒才結束；現在還沒 ready（`/hosting/discovery` 沒回應）時直接 SIGKILL coolwsd 和它的子 process（這時不可能有開著的文件）。已經 ready 時照舊轉送 SIGTERM，開著的文件正常收尾。coolwsd 自己當掉時 s6 照樣重啟它。
- 每次停止的最後少等 2 秒：s6-overlay 收尾時（所有服務、包括 PostgreSQL 都已正常關閉之後）一定會等滿 `S6_KILL_GRACETIME`，預設 3 秒，現在改成 1 秒。
- `init-env` 不再改 `/share/nextcloud` 的擁有者，也不再建立它：原本每次開機都對寫死的 `/share/nextcloud` 遞迴 `chown www-data`，即使資料目錄（`NEXTCLOUD_DATADIR`）設在別處。資料目錄的擁有者仍由之後的開機步驟修正（只改擁有者不對的檔案）。PostgreSQL、Redis 目錄也改成只改擁有者不對的檔案，restore 後擁有者錯的檔案仍會修正。
- firstrunwizard、notify_push 已經停用時，開機不再執行兩次 `occ app:disable`（N2840 上約 3.5 秒）。還沒停用時照舊停用。
- Nextcloud 版本不變（35.0.1）。

## 0.2.6

- 一般開機的 `init-nextcloud-config` 縮短：N2840 實測每次開機約 3–3.5 分鐘 → 約 9 秒。原本每次開機都對 Nextcloud 程式目錄、`/data/nextcloud` 與資料目錄做遞迴 `chown`，image 裡的程式目錄因此每次都被整棵複製進容器（約 850 MB）；現在只改擁有者不是 `www-data:www-data` 的檔案，restore 後擁有者錯的檔案仍會修正。13 個 `occ config:system:set` 改成一次寫入 `config.php`，寫入的值和之前相同。
- 開機初期停止被強制結束（exit 137）的時間窗從約 3 分鐘縮到約 10 秒，但還沒消失：在這約 9 秒內停止，加上 Collabora 啟動中收到停止要約 5.7 秒才結束，仍會超過 Supervisor 的 10 秒期限。
- 首次安裝期間停止仍會 137（已知行為）：`maintenance:install` 本身要 1 分鐘以上。下次啟動會丟掉未完成的安裝並重新安裝（0.2.4）。N2840 上首次安裝的這段從約 5 分鐘縮到約 1.2 分鐘。
- Nextcloud 版本不變（35.0.1）。

## 0.2.5

- 停止 add-on 時不再被強制結束（exit 137）。Office（richdocuments）的設定原本是 s6 開機步驟，會等 Collabora 並執行十多個 `occ` 指令；在較慢的機器上這段沒跑完前停止，s6 會等到 Supervisor 的 10 秒期限被 SIGKILL，PostgreSQL、Redis 沒有正常關閉。現在這段設定在背景執行，nginx 起來後開機流程就完成，停止通常約 4 秒內正常結束；Collabora 還在啟動時停止會接近 10 秒期限（實測 9.3 秒）。
- Office 的行為不變：首次安裝會裝好 richdocuments，routes 修補與 WOPI 設定照舊。設定完成時 log 會印 `richdocuments configuration done`。
- 開機初期（`init-nextcloud-config` 那段；較慢的機器上每次開機約 3 分鐘，首次安裝更久）停止仍可能等到期限被強制結束（exit 137）。首次安裝被中斷時，下次啟動會丟掉未完成的安裝並重裝（0.2.4）。
- Nextcloud 版本不變（35.0.1）。

## 0.2.4

- 第一次啟動的安裝若中途被中斷（例：Supervisor 的 watchdog 在安裝期間重啟 add-on、斷電），下次啟動會丟掉未完成的安裝（`config.php` 與資料庫 `nextcloud`）並重新安裝；之前會一直停在「Nextcloud upgrade failed」，port 8000／8090 都不會開。只在 `config.php` 讀得懂且沒有 `installed` 時才這樣做，已安裝完成的資料不受影響。
- Nextcloud 版本不變（35.0.1）。

## 0.2.3

- Nextcloud 35.0.1（大版本 35）；建置時驗證官方 SHA256 與發行簽章。
- **升級順序**：必須先在 34.0.4（0.2.2） 上完成升級並確認正常，才能更新到本版；不可跨大版本。更新前請備份本 add-on 與 `/share/nextcloud`。
- richdocuments 會在升級後自動更新到與 Nextcloud 35 相容的版本。

## 0.2.2

- Nextcloud 34.0.4（大版本 34）；建置時驗證官方 SHA256 與發行簽章。
- **升級順序**：必須先在 33.0.9（0.2.1） 上完成升級並確認正常，才能更新到本版；不可跨大版本。更新前請備份本 add-on 與 `/share/nextcloud`。
- richdocuments 會在升級後自動更新到與 Nextcloud 34 相容的版本。

## 0.2.1

- 執行環境改為 Debian trixie＋PHP 8.4（Nextcloud 34／35 需要 PHP ≥ 8.3）；PostgreSQL 維持 16。
- Nextcloud 33.0.9；建置時驗證官方 SHA256 與發行簽章。
- 改為預建映像 `ghcr.io/woowtech/woow-ha-nextcloud-office-amd64`，Home Assistant 只下載不在裝置上建置；目前僅 amd64。
- richdocuments（Office）安裝在持久的 `custom_apps`，一般開機不再重新下載，只在升級後不相容時更新；舊安裝自動遷移。
- 升級失敗或降版時停止開機流程，不再繼續改設定；不再於開機時重設既有管理員密碼。
- **升級順序**：Nextcloud 不允許跨大版本。請先更新到本版（33.0.9），之後依序更新 34、35。更新前請備份本 add-on 與 `/share/nextcloud`。

## 未發布：升級保護

- Nextcloud 升級失敗時保留非零狀態並停止初始化，不再繼續改設定。
- 既有安裝重啟／升級時不再自動重設管理員密碼；`ADMIN_PASS` 僅用於首次安裝。
- 新增隔離臨時檔案系統的 shell 流程測試；尚未建置新映像或完成 HAOS 升級驗收。
- CODE apt來源移除`trusted=yes`，改用已核對官方簽章的固定checksum keyring與signed-by；封裝runtime候選及下一步見RUNTIME-PLAN.md。

## 0.1.0

- Initial experimental Debian-based all-in-one Nextcloud Office add-on skeleton.
