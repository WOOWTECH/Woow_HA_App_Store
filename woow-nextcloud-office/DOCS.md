# Woow Nextcloud Office Documentation

Public Nextcloud URL remains the sync/WebDAV/mobile URL. Home Assistant sidebar uses an iframe wrapper and preserves the HA headbar.

Collabora is proxied same-origin under the Nextcloud public host:

- `/hosting/*`
- `/browser/*`, except the admin console pages
- `/cool/*`, except the admin websocket `/cool/adminws` and `/cool/getMetrics` (see "Collabora 管理主控台" below)
- none of them for an address that contains Collabora's hex-encoded form `cool/0x…`, which document editing here does not use

Backups are cold backups because PostgreSQL, Redis, and Nextcloud data are persisted under `/data` and `/share`.

## 設定

每個設定的名稱與說明都在 add-on 的「設定」分頁（英文、繁體中文）。常用的幾項：

- **公開網址**（`NEXTCLOUD_PUBLIC_URL`）：使用者、手機／桌面用戶端與 WebDAV 連線的網址，例如 `https://cloud.example.com`，由 Cloudflare Tunnel 或反向代理轉送到 add-on 的 8000/tcp。選填，新安裝沒有預設值，要打開「顯示未使用的選填設定」才看得到。留空時自動使用 Home Assistant 主機的區網位址加 8000/tcp 的對外埠（例如 `http://192.168.1.10:18080`），只能在區網使用；實際使用的網址會寫在啟動記錄。
- **Home Assistant 網址**（`HA_PUBLIC_URL`）：你開啟 Home Assistant 的網址。填了側邊欄才能把 Nextcloud 嵌在頁面中，否則顯示「在新分頁開啟」的連結。
- **PHP 記憶體上限**（`PHP_MEMORY_LIMIT`，512M／1G／2G，預設 1G）與 **上傳大小上限**（`PHP_UPLOAD_LIMIT`，512M～16G，預設 16G）：php-fpm 與 `occ` 都適用，重新啟動 add-on 後生效。

時區、寄信與信任網域不在 add-on 設定裡（0.2.12 起移除了從未生效的 `TZ`、`trusted_domains`、`trusted_proxies`、`SMTP_*`、`MAIL_*`），請在 Nextcloud 自己的設定處理：

- **時區**：Nextcloud 依各使用者的瀏覽器與「個人設定」顯示時間。
- **寄信（SMTP）**：Nextcloud「管理設定 → 基本設定 → 電子郵件伺服器」。
- **信任網域**：add-on 每次啟動依「公開網址」自動設定（另含 localhost、127.0.0.1、homeassistant）；另需其他網域時，用 Nextcloud 的 `occ config:system:set trusted_domains <編號> --value=<網域>` 新增。

## 升級保護（未發布）

- `occ upgrade` 失敗時，初始化會立即失敗；不要把容器重新啟動視為修復完成，也不要直接換回舊映像配新資料庫。
- `ADMIN_PASS` 僅設定首次安裝的帳號密碼。既有帳號的密碼在重啟／升級時不自動重設；要修改請使用 Nextcloud 正式密碼管理流程。
- 升級前須確認備份同時涵蓋資料庫、`/data` 的設定／自訂Apps、實際 `/share/nextcloud` 檔案、必要金鑰與版本資訊。不要假設單一DB dump或任意HA備份選項已涵蓋全部；需在隔離儲存實際還原驗證。
- `test/test-upgrade-guard.py` 只驗證真實shell控制流程，外部服務使用stub且路徑改到臨時資料夾；它不是完整映像或HAOS/Supervisor測試。

## Collabora 管理主控台

- 公開網址（port 8000，也是區網的對外埠）不提供 Collabora 管理主控台：`/collabora-admin/`、`/browser/dist/admin/` 與 `/browser/<版本>/admin/` 下的管理頁、管理用 websocket `/cool/adminws` 與 `/cool/getMetrics` 一律回 404（不論開頭有幾個斜線、是否以完整網址形式送出），nginx 也不會替任何請求帶入帳密。文件編輯與 Nextcloud「管理設定 → Office」裡的 Collabora 設定頁不受影響。
- 轉給 Collabora 的路徑（`/hosting/`、`/browser/`、`/cool/`）中，位址含 Collabora 十六進位編碼形式（`cool/0x…`）的請求也一律回 404。add-on 固定關閉 Collabora 的 `hexify_embedded_urls`，文件編輯不會用到這種位址；Nextcloud 本身的位址（WebDAV、檔案）不受影響。
- `ENABLE_COLLABORA_ADMIN`：開啟時，Collabora 自己的登入接受 `COLLABORA_ADMIN_USER`／`COLLABORA_ADMIN_PASS`。關閉時管理帳號設為空白（每次啟動也換成沒人知道的隨機密碼），並以 Collabora 的啟動參數覆寫設定檔：帳號空白時 Collabora 拒絕所有管理登入，不論密碼、雜湊密碼或 PAM。寫入這些設定失敗時 Collabora 不啟動、記錄檔寫出錯誤（Nextcloud 照常運作），不會沿用先前的登入。不論開關，公開網址都不提供管理頁。
- 要使用時，只能從 Home Assistant 主機連進 add-on 內部（Collabora 只監聽 add-on 內的 `127.0.0.1:9980`）。需要能在主機上執行 `docker` 的 SSH（金鑰登入，例如關閉保護模式的 Advanced SSH & Web Terminal add-on），自己的電腦要有 `socat`：
  1. 在主機上查 add-on 的容器名稱：`docker ps --format '{{.Names}}' | grep woow-nextcloud-office`
  2. 在自己的電腦執行（只綁 127.0.0.1）：`socat TCP-LISTEN:9980,bind=127.0.0.1,reuseaddr,fork EXEC:"ssh <使用者>@<主機> docker exec -i <容器名稱> nc -N 127.0.0.1 9980"`
  3. 瀏覽器開 `http://127.0.0.1:9980/browser/dist/admin/admin.html`，用 Collabora 自己的登入。用完關掉 socat。

### Collabora admin console (English)

- Port 8000 (the public URL, also the LAN port) does not serve Collabora's admin console: `/collabora-admin/`, the admin pages under `/browser/dist/admin/` and `/browser/<version>/admin/`, the admin websocket `/cool/adminws` and `/cool/getMetrics` answer 404 (with any number of leading slashes, also in absolute form), and nginx adds no credentials to any request. Document editing and Collabora's settings page in Nextcloud (Administration settings → Office) are not affected.
- On the paths that go to Collabora (`/hosting/`, `/browser/`, `/cool/`), a request whose address contains Collabora's hex-encoded form (`cool/0x…`) also answers 404. The add-on keeps Collabora's `hexify_embedded_urls` off, so document editing never uses such addresses; Nextcloud's own addresses (WebDAV, Files) are not affected.
- `ENABLE_COLLABORA_ADMIN`: on, Collabora's own login accepts `COLLABORA_ADMIN_USER` / `COLLABORA_ADMIN_PASS`. Off, the admin username is set to empty (and the password to a new random one on every start), and Collabora's start options override its configuration file: with an empty username Collabora refuses every admin login, whatever the password, hashed password or PAM. If writing these settings fails, Collabora does not start and the log shows the error (Nextcloud keeps running); no earlier login is kept. Either way the public URL does not serve the console.
- To use it, reach Collabora inside the add-on from the Home Assistant host (it only listens on `127.0.0.1:9980` inside the add-on). You need SSH to the host that can run `docker` (key login, for example the Advanced SSH & Web Terminal add-on with protection mode off) and `socat` on your computer: find the container name with `docker ps --format '{{.Names}}' | grep woow-nextcloud-office`, run `socat TCP-LISTEN:9980,bind=127.0.0.1,reuseaddr,fork EXEC:"ssh <user>@<host> docker exec -i <container> nc -N 127.0.0.1 9980"` on your computer, open `http://127.0.0.1:9980/browser/dist/admin/admin.html` and sign in with Collabora's own login. Stop socat afterwards.
