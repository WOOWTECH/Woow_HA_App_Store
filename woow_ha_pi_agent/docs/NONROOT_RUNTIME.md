# HA 0.15.31：非 root 執行與資料移轉

本變更修正官方 Paseo 0.18.1 啟動 Claude CLI 時觸發的 root 權限拒絕。
Agent Connect 0.1.28、Omnigent 0.3.43、官方 daemon 0.18.1 及全部封存檔、
來源版本、SHA256 pin 維持原值。沒有修改官方 server、權限模式或 root guard。

## 執行邊界

固定帳號 `piagent`（UID/GID 1000）使用原有 `/data/pi-agent/home`。
Pi Web → Paseo → Omnigent → provider／原生 worker／瀏覽器終端機繼承此身分。
共用啟動器清除附加群組與 capabilities，設定 no-new-privileges；沒有 sudo。
共享 MCP／skills 初始化也在降權後執行。npm、uv 與 XDG cache 都放在此 HOME。
Next 的 `.next/cache` 連至容器內 UID/GID 1000、0700 的 `/var/cache/pi-agent-next`；
此可重建快取不含帳號資料，其他建置程式碼維持 root 所有且不可由 runtime 寫入。
Pi Web 每次啟動輪替的預覽密鑰檔（`prerender-manifest.json` 與 Next 16.4 實際讀取的 `server/preview-props.json`）放在 UID/GID 1000、0700 的 `/var/cache/pi-agent-preview`，`.next` 內只留連結。建置期間 root 執行的冒煙測試會啟動真正的 Pi Web 並重寫這些檔案（新 inode、擁有者 root、0600）；映像最後一步把它們還原為 UID/GID 1000 擁有的 0600 檔，並在仍有他人所有的檔案時讓建置失敗，否則第一次啟動讀不到而一直重啟。輪替失敗時 Pi Web 拒絕啟動，記錄是上游的訊息（如「Cannot start pi-web safely. .next/server/preview-props.json could not be read.」），0.16.0 起不再附 `EACCES` 等錯誤代碼。
唯一例外：Agent Connect 每次啟動都會改內建 Paseo 執行環境兩類目錄的權限並換掉其中的收據檔，因此只有 `/opt/woow/paseo-runtime` 與 `releases/` 下的各 release 目錄（不遞迴、不含任何檔案）屬 UID/GID 1000；其內所有檔案仍屬 root 且不可由執行使用者寫入，建置時以 UID 1000 檢查（`patches/assert-paseo-runtime-owner.mjs`）。0.15.31 沒有這一步，服務永遠無法就緒（修正見 0.15.32）。
影像內的 npm、Python、uv、CLI 與套件仍由 root 安裝並供一般使用者讀取／執行；
split 前只將公開 runtime 程式碼／receipt 正規化為 `a+rX,go-w`，並以數字 UID 1000
實際檢查 `runtimeReady`；不改套件位元組或使用者資料。執行期間的安裝只可寫入使用者 HOME。既有 Supervisor 環境整合維持原路徑。

兩個設定頁（Omnigent、Agent Connect）的 bridge 監聽 Unix socket，由 nginx 轉送。nginx 的 worker 以 `nobody` 執行，
連到 socket 需要路徑上每一層資料夾的「穿越」權限；0.15.32 以前 socket 在 `/data/pi-agent` 裡，資料根一旦是 700
（合理的私有設定），nginx 就得到 `EACCES`，Home Assistant 顯示 502。0.15.33 起 socket 改放
`/run/pi-agent-settings/{omnigent,paseo}-ha.sock`：`pi-agent-init` 每次啟動以 root 建立此資料夾（UID/GID 1000、
0711：可穿越、不可列出，裡面只有這兩個 socket，socket 為 0666）；bridge 只接受真正的資料夾（不是連結）且屬自己，
權限不對就改回 0711，並移除 0.15.32 以前留在資料根的同名 socket（只移除 socket，其他檔案不動）。資料根的權限
不再影響設定頁，add-on 也不會為此放寬資料根。nginx 維持 `nobody`，不取得資料根的存取權。

root 僅負責 s6、nginx、`video-tools` 的外層殼（只啟動並等待降權後的安裝程式），以及啟動前的 Supervisor 選項、時區與維護作業。
`pi-agent-init` 是 Pi Web 與 `video-tools`（0.15.30 起的影片工具背景服務）共同的必要前置作業；
先完成資料所有權移轉，再處理明確設定的 video reset。`video-tools` 仍由 root 的 s6 長駐服務
啟動，其安裝程式立即降為 UID 1000 並留在同一個程序群組，停止時一併結束；影音套件下載與安裝
以 UID 1000 執行，與 Pi Web 平行，不阻塞聊天啟動。`pi-agent-init` 本身仍是 oneshot：首次升級
移轉大型資料樹期間若停止容器，Supervisor 可能在 10 秒後強制終止（exit 137）；已完成的所有權變更
不會回退，下次啟動續行。

## 第一次升級

1. 由擁有者先備份／快照，在新的明確發布授權後才合併發版；本 PR 保持草稿。
2. Supervisor 停止舊映像的所有程序後，啟動新映像。
3. root bootstrap 先完整驗證 `/data/pi-agent`，然後僅將此私有資料樹的
   root 所有權轉為 UID/GID 1000；已移轉的資料可重複執行。
4. 不搬家、不複製帳號 token、不重建身分、不覆寫原有資料內容或模式。
   若有舊 root daemon 的 `paseo.pid`，僅在其 PID 已不存在且沒有 root 程序宣告相同
   daemon HOME 時，原 inode 改名保留為 `.paseo.pid.root-migration-*`，讓新程序
   產生自己的 UID 記錄；不偽造舊記錄或 process-birth proof 的 UID。
   PID 仍存在、無法確認、或記錄非預期時拒絕移轉，需要停止程序後重試。
   原有 auth、MCP、歷史、Paseo server-id／keypair、停用／移除記錄沿用原路徑。
   執行中的套件可照原本行為更新自己的操作狀態；不會因移轉而自動登入或啟用。

移轉器使用不跟隨 symlink 的 descriptor，完整驗證後才變更所有權，不跨裝置，
並拒絕 `/data/pi-agent` 本身或樹內的 mount（包含同裝置 bind mount）、
未能完整清點的 hard link、setuid/setgid、非預期 UID/GID、特殊檔案；兩個 HA bridge 在
0.15.32 以前留在資料根的 socket 不移轉，交由 bridge 啟動時移除。symlink 的目標不會被讀取或更改。
合法的私有樹內 hard link 會先按 device/inode 完整清點，要求觀察到的路徑數
等於 `st_nlink`；每個 inode 只 chown 一次，保留共同 inode、內容與模式，
不複製或拆散憑證／套件的共用連結。含外部或未知 alias 的 inode 在任何所有權
變更前拒絕。
`/config`、`/share`、`/data/options.json`、其他掛載、`/root` 均不在移轉範圍。

若自訂資料中存在上述情形，bootstrap 會以固定錯誤碼拒絕啟動，保留資料。
所有權變更中斷後可重試；變更期間必須保持服務停止，不是線上交易式移轉。
不會自動 chmod 放寬存取。root-only 的外部掛載或 symlink 目標不會因本變更
自動開放給 UID 1000；需要擁有者另行指定資料與最小存取權，或繼續使用舊映像。
一般使用者也無法再從終端機執行系統層級 apt 安裝；工具應烘焙進映像或安裝於 HOME。

## 回復

停止候選映像，回到原 0.15.30 映像及原資料路徑即可：舊映像以 root 執行，
可讀取已轉為 1000 的原檔案，不需要反向遞迴 chown。若要完整還原升級前
所有權與操作狀態，應還原升級前快照；不可在新服務運作中改回 root。

## 驗證與限制

CI 以純合成資料測試 root→1000 的所有權、位元組、inode、mtime、0600 權限、
身分／停用／歷史／憑證保留，以及拒絕跨範圍操作。兩個架構的最終已安裝映像
均在 `--network none` 中以只監聽 loopback 的精確 Supervisor fixture
供應 base image 必要的 options/config 與固定 metadata，啟動真正的 s6/Pi Web，再以同一資料 volume 重啟，
檢查三層 launcher／Next 程序 UID、node-pty login shell、原生 PID writer、
Omnigent Python 及快取寫入。已安裝 Next 的 `FileSystemCache` 使用 `flushToDisk`
且停用記憶體 cache，實際寫入、以新實例讀回並檢查 UID/GID、權限與 root 程式碼所有權。
此 s6 原檔保留 fixture 將三個套件（含 shared-runtime）明確設為 disabled，
對 custom MCP、auth、身分與歷史維持嚴格原檔比對。另一個獨立合成 HOME/data
以同映像原版 shared-state helper／SDK 驗證 enabled：只新增預期 memory entry，
保留 custom MCP、以 UID 1000 寫入，並連續初始化兩次檢查穩定性。
因為上述 fixture 停用 Agent Connect，0.15.31 沒有測到它的啟動；0.15.32 起另有 `agent-connect-pair` seam：
在 /tmp 下的另一個合成資料目錄，經 `pi-agent-as-user` 以 UID 1000 執行本 add-on 的設定頁橋接，
真的啟動 Agent Connect、等到就緒並產生 Paseo 配對連結，只檢查連結格式、不輸出連結，結束時停止 daemon；
不影響上述嚴格原檔比對。
健康、marker、實際 UID/GID／capabilities／no-new-privileges、無授權與 root guard
是硬前置條件；通過後各 seam 分別記錄，普通失敗仍收齊其餘 seam 與重啟證據，
任一失敗最終仍非零退出。硬前置條件失敗立即停止，不啟動後續 probes。

官方 Claude provider 的 `claudeQuery` 實際啟動 SDK 子程序並檢查 UID；
另檢查原始 CLI 的 initialize。兩者只初始化，沒有 prompt 或 model turn。
另用空 HOME 檢查真實 `auth status` 必須回報未登入，root 的官方 guard 仍須拒絕。
不會進行 provider 登入、實際模型請求或外部 MCP 連線。套件下載屬建置步驟；
執行驗證的外部網路已關閉，僅本機 loopback 健康探測。

這些證據不等同實機全 provider 驗收。實機重啟、已有有效授權帳號的 Claude／Codex／Pi
turn、原生工作與終端機、Supervisor ingress／影音功能，需在擁有者另行授權發布與
部署後驗收。此工作不操作任何實機，不合併、不標 ready、不 tag、不建立 Release 或 Store 發布。

參考：[HA s6 依賴](https://contributors.home-assistant.io/apps/guides/s6-overlay/)、
[Claude 開發容器](https://code.claude.com/docs/en/devcontainer)。
