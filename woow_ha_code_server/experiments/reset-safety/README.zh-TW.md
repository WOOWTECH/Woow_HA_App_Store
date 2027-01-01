# HA code-server reset 停用（0.1.22）：保守檢查與合成模型

這裡只有合成測試與模型：不部署、不執行真 reset。add-on 0.1.22 停用了 0.1.21（#38）的一次性 reset；本目錄是這個變更的測試，以及一個不接產品的模型。0.1.22 對 `PARITY_CONTRACT.md` 只改 reset 相關的六處：開頭新增的 HA 限制引言、開頭 `GATE` 說明改成「目前沒有目標提供」、§3 reset 列的 HA 儲存格、§3 reset 段落的 Status、§9 1.5 的 HA reset 條目，以及 §9 1.5 Status 裡 HA 的條件（改成「HA reset 重新啟用並發布」）；其餘內容與 0.1.21 相同。

0.1.22 刻意**停用 reset 功能**：布林 true、選項讀取失敗／非法、存在舊 receipt、receipt 查詢出錯或父目錄不可用，均讓 init-woow 以非零碼結束，並因此停止啟動（建好的映像上實際跑過哪些情境，見下方「停止」的說明）；false 時僅在兩輪絕對路徑及固定目錄描述符相對路徑均回 ENOENT、父目錄身分核對一致後允許繼續。seed 前再次檢查。helper 不刪檔、不清 receipt、不呼叫 Supervisor；init 明確檢查結果並在 seed 之前退出。這不提供未知狀態的自動復原程序，不會宣稱既有 reset contract 已達成。不能據此推斷舊映像、外部 writer、外部資料或 restore 已受保護，也不能證明沒有舊版曾發生部分刪除；缺 receipt 不證明沒有歷史中斷。`bashio` 的真實錯誤/回傳契約與目錄權限語意仍待隔離實機驗證；s6 的停止行為只在 CI 建好的 amd64 映像、模擬 Supervisor 下驗證過（見下方「停止」），真 Supervisor 與 Home Assistant 上仍未驗證。seed 前的檢查不是鎖：其後 receipt 仍可能出現，Supervisor 選項也可能 false→true；合成反例確認仍可進入假 seed（見下方最後檢查只做偵測）。沒有跨程序或不合作 writer 的強制邊界，不能宣稱這些競態已解。

`model.py` 是**不接產品**的純合成狀態機：假 oracle 必須事先可信地授權唯一請求，並提供不可回滾、跨重啟、原子且排他的持久狀態；這些能力本 repo 尚未實作。它先保留 `reserved` 才嘗試 intent，在寫 ack 前保留 `ack-pending`；故障、被中斷、假記錄與重啟不自動重播，且 ack 後重新執行保守回 unknown。fake store 的同步故障是模擬，fake Supervisor 是記憶體物件；這不驗證真 fsync、斷電、身份認證、跨還原、併發鎖、其他選項的 CAS 或 exactly-once。布林無可信 request ID，真實 unknown 要如何恢復仍待 owner 決策。

0.1.21（#38）的一次性 reset 行為及其 `tests/reset-pi-state.sh` 功能驗收自 0.1.22 起不再適用；這支檔案改為執行 no-effect 測試，CI 步驟名稱同步更新，不能以此宣稱舊功能通過。

0.1.27 用一次性確認碼重新提供重置（選項 `reset_code`、程式 `woow-reset-by-code`），舊開關維持停用。它的測試在 `tests/reset-by-code.py`，沿用本目錄的 `init_fragment.py` 執行 init-woow 的原文；`model.py` 仍不接產品。

## 0.1.23：確認收據（`acknowledge_reset_receipt`）

0.1.23 新增字串選項 `acknowledge_reset_receipt`（預設空白），讓帶著 0.1.21 收據、每次啟動都停下的安裝可以再啟動。只有 init-woow 的**第一次**檢查會把選項值交給 helper；第二、三次檢查拿到空值，只做偵測。全部成立才放行：`reset_pi_state` 是 false；選項不是空的；收據在 0.1.22 的父目錄身分檢查下以 `O_NOFOLLOW` 打開後是一般檔案、不超過 64 位元組，去掉一個結尾換行後符合 `^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$`，而且和選項值逐字相同。放行只做一件事：用同一個父目錄 fd，`os.link(..., follow_symlinks=False)` 建 `<收據>.acknowledged-<編號>`（已存在就停下），核對新名字與打開的檔案是同一個 `(st_dev, st_ino)`、舊名字也還是它，再 `os.unlink` 舊名字，最後重跑 0.1.22 的「兩次 ENOENT」檢查才繼續；init-woow 記一行 INFO。不用 `os.rename`，不刪資料、不寫選項、不呼叫 Supervisor。編號不符、空檔、符號連結、目錄、過大、格式不符、控制字元、查詢或 I/O 錯誤（包括 link／unlink 時的 EIO）、新名字已存在，一律停下。停止訊息只在通過格式檢查後才印出編號，從不印收據原始位元組。沒有收據但選項有值：照常啟動，記一則 WARNING 請使用者清空。

`test_acknowledge.py` 是這部分的合成測試：相符時改名保留（同一個 inode、內容與 mtime 不變，樹裡其他項目都不變）、結尾換行的各種變化、未帶選項時顯示編號、編號不符（各種近似值都不放行，也不印出選項值）、選項開著、符號連結（不論指向哪裡都不跟隨）、目錄與 FIFO、空檔與過大、控制字元（訊息裡不出現）、新名字已存在（檔案、符號連結、目錄）、殘留選項、查詢錯誤與無法讀取的收據；以受控替身讓 `os.link`、`os.unlink` 回 EIO 或 EEXIST、unlink 後收據又出現、新名字被換成別的檔案；並用 init_fragment 的 Harness 跑 init-woow 原文：第一次檢查放行後正常啟動且只有一行 INFO、下一次啟動只有一行 WARNING、不符與選項開著在 workspace 之前停下、選項讀取失敗停下、啟動途中才出現（且編號相符）的收據在之後的檢查仍會停下。`test_receipt_eio.py` 另以 strace 在真 helper 的 `linkat`／`unlinkat` 注入 EIO。`test_writer_contract.py` 改成：helper 在所有選項值、收據形式與確認值的組合下，只有「false＋0.1.21 格式收據＋相符編號」會改變樹，而且只是那一個改名。

建好映像上的情境（`tests/stop-path`，CI 的 `Reset stop path (built amd64 image)` job）：A1 在預先放好資料、帶 0.1.21 格式收據的全新資料上確認；A2 編號不符、A3 收據是符號連結，兩者都必須停下；U3 先跑已發布的 0.1.21 留下收據，再用讀到的編號確認。這些在本分支只在假 docker 上跑過驅動程式測試，建好的映像要等 CI。真 Supervisor、真 Home Assistant、aarch64 映像實際執行都未驗證。

## 本產品 writer 的固定條件與最後檢查

`test_writer_contract.py` 固定本 add-on 自己的 writer：rootfs 只有 helper 會提到 receipt；helper 在合成樹上除了上面那一個確認改名之外，任何輸入都不改任何檔案、不呼叫 Supervisor；rootfs 沒有未審查的遞迴刪除；映像內每個會寫 `/data` 或執行使用者命令的 s6 服務都要等 init-woow 完成。上游 addon-vscode 7.2.0（`8549c138`）的 `init-user` 只依賴 `base`，會寫 `/data/.ssh`、`.zsh_history`、`git`、`claude` 並以 root `eval` 使用者的 `init_commands`；0.1.22 新增 `s6-rc.d/init-user/dependencies.d/init-woow`，使它不再與 guard→seed 視窗並行（沒有這條邊時會並行，是依 s6-rc 的相依語意與上游相依檔推斷，沒有在執行中的 add-on 上觀察）。

兩個 rootfs 掃描（誰提到 receipt、遞迴刪除）只看本 repo 自己的檔案：在 git 工作樹用 `git ls-files`（追蹤的檔案，加上沒被 repo 的 `.gitignore` 忽略的未追蹤檔案）；在沒有 `.git` 的匯出樹（`git archive`）看 `rootfs/` 底下全部檔案，但略過名為 `node_modules` 的目錄，而且只在 `.gitignore` 忽略 `node_modules` 時才略過。`test_rootfs_scan_skips_only_ignored_install_output` 檢查這個前提；在工作樹另檢查沒有追蹤的 rootfs 檔案落在 `node_modules` 底下（匯出樹沒有索引可查）。建置時裝進 `rootfs/opt/woow-agent-tools/node_modules` 的第三方套件（CI 在這個測試之前執行 `npm ci`，映像裡也有）不在這份來源合約內。

上游那一半的 s6 圖是測試裡**寫死的常數** `UPSTREAM`，取自 addon-vscode `8549c138`（v7.2.0）與 debian-base `c25a5862`（v9.5.0）的固定來源，0.1.28 依 addon-vscode `01edf545`（v8.0.0）與 debian-base `f3105c2b`（v9.6.0）重新核對（s6 樹與 dependencies.d 相同），不是從映像讀出來的。測試只讀本 repo，CI 不連網重查；上游在同一個 `8.0.0` tag 底下改了什麼（映像只綁 tag、沒有 digest），這個測試**不會發現**。`test_upstream_table_matches_build_yaml` 只在 `build.yaml` 換了 base image 時失敗，提醒要依新來源重推這張表。

`test_final_guard.py` 以 init-woow 第 3 段到檔尾的原文（系統路徑全換成合成路徑，換不到或殘留即失敗）測最後檢查。最後檢查在這次啟動途中**實際能偵測的只有 receipt 這一臂**：最後檢查之前出現的 receipt、receipt 為符號連結、父目錄不可搜尋或查詢錯誤，都讓 init-woow 在 `init-woow: done` 前以非零退出，receipt 原樣保留。**選項那一臂不是啟動途中的偵測器**：依 bashio v0.19.0（`9762129f`，`lib/apps.sh:644-674`）的原始碼（未檢查建好的映像），bashio 從 `/tmp/.bashio` 快取回傳選項，快取最晚在 init-woow 第 23 行第一次 `bashio::config` 時（第一次檢查之前）就填好、沒有期限，init-woow 也不清快取，所以第二、三次檢查看到的是第一次讀到的值；本目錄的假 bashio 沒有快取，`option` 子案例只證明「回傳 true 時會停止」這條程式路徑，不代表真容器看得到啟動途中的翻轉。`config-fail` 子案例同樣是假 bashio 的回傳。

「停止」在本目錄的合成測試裡的意思是 init-woow 以非零碼結束、沒有印出 done。之後 s6 怎麼處理，在 CI 建好的 amd64 映像上跑過兩次，都是 #42 的 `Reset stop path (built amd64 image)` job，在 Woow_HA_App_Store 升級測試的模擬 Supervisor 下執行。第一次是 GitHub Actions [run 48812997991](https://github.com/WOOWTECH/Woow_ha_code_server_add_on/actions/runs/48812997991)，映像用 #41 提交 `911384b` 的產品檔案建好（映像標籤的 revision 是 `6d9f6ab`，即 `911384b` 合併 #42 的 `788b97c`，後者只改 `.github/workflows/build.yml` 與 `tests/stop-path/`），每個情境都用全新的資料。第二次是 [run 48830542060](https://github.com/WOOWTECH/Woow_ha_code_server_add_on/actions/runs/48830542060)，是在內容相同的映像上重跑，不是獨立的重新建置：建置時檢出的是 `0b01de5`（revision 是 `ce6267e`，即 `0b01de5` 合併 #42 的 `350f6c8`，同樣只改這兩處 CI 檔案），`0b01de5` 與 `911384b` 在所有建置映像用的檔案上都相同，而且映像的每一層都直接取自第一次執行的建置快取（第一次執行自己建了 `COPY rootfs/ /` 那一層和之後的兩步；兩個映像記錄的建立時間相同，revision 標籤不同）。這次除了重跑 S0 到 S3（判定相同），另加兩個預先放好資料的情境 S1b、S2b（見本段最後）。兩個映像裡 `init-woow` 與 `woow-reset-pi-state` 的 sha256 都和 `911384b`、`0b01de5` 的來源相同；`0b01de5` 之後的提交在 `init-woow` 裡只改了第 9 步區段自己的註解（緊接在最後一次 `check_reset_guard` 呼叫之上），所以這些提交裡的 `init-woow` sha256 與映像裡的不同；`woow-reset-pi-state` 在 `858227e` 之前仍相同，`858227e` 起只改了兩則停止訊息的文字（選項開著的那則，以及收據存在或查詢失敗的那則，結尾各多一句指向說明文件「Recovering from a stopped start」），分支與結束碼都沒變，所以之後的 helper sha256 也與映像裡的不同，建好映像的日誌裡是舊的字句。第一次執行的三個情境：receipt 存在（選項 false）、選項 `reset_pi_state` 為 true（沒有 receipt）、receipt 查詢錯誤（以 helper 的 `WOOW_RESET_RECEIPT` 指到一般檔案底下的路徑，查詢回 ENOTDIR），結果都一樣：helper 的 `reset_pi_state:` 訊息和 init-woow 的停止行都有印出、沒有 `init-woow: done`，init-woow 在第一次檢查以 1 結束；s6-rc 記錄 `unable to start service init-woow: command exited 1`；依賴 init-woow 的 init-code-server、code-server、init-user、woow-connectors 都沒有啟動，watchdog 的 `/healthz` 沒有回應；不依賴它的 nginx-direct、init-mysql、init-mosquitto 有啟動，隨後被停止；容器以結束碼 1 停止（啟動後約 3 秒；映像設定 `S6_BEHAVIOUR_IF_STAGE2_FAILS=2`）。第一次檢查之後才會寫入的路徑（`/data/pi-agent`、`/data/vscode/User/settings.json`、`/data/vscode/extensions`、`/data/claude`、`/data/.ssh`、`/data/.zsh_history`、`/data/git`、`/share/projects` 與其中的 `.vscode/tasks.json`）都不存在；receipt（以及 ENOTDIR 情境裡那個一般檔案）的 inode、mtime、sha256 前後相同，另外兩個情境也沒有產生 receipt。同一次執行的對照組（沒有 receipt、選項 false）在同一映像上印出 `init-woow: done`、watchdog 在 2.5 秒時回應，並在執行中列出 `init-user` 編譯後的相依包含 `init-woow`。第二次執行的 S1b（receipt 存在、選項 false）與 S2b（選項 true、沒有 receipt）在啟動前先在 `/data/pi-agent` 與 `/data/claude` 放好已知檔案（共 12 項：6 個檔案、6 個目錄，含兩個根目錄），在 `docker run` 之前與容器停止之後各列一次（類型、inode、權限、擁有者、大小、mtime，檔案另有 sha256）。兩個情境都和 S1、S2 一樣在第一次檢查停下（容器以結束碼 1 停止，啟動後 3.4、3.5 秒）；放好的 12 項每一項前後完全相同，放好的目錄裡沒有多出任何項目，其餘第一次檢查之後才會寫入的路徑都不存在，S1b 的 receipt 前後相同，S2b 沒有產生 receipt。

**仍未驗證**：真 Supervisor（watchdog 會不會重新啟動已停止的 add-on、HA 介面顯示什麼）、真 Home Assistant、aarch64 映像實際執行、建好的映像上到第三次（最後）檢查才出現的 receipt（只在合成檔案上測過）、其他查詢錯誤與 receipt 形式（EIO、EACCES、receipt 是符號連結或目錄；只在合成檔案上測過）、啟動途中真 bashio 的選項快取、真實安裝裡的其他資料（預先放資料的那次執行只用了幾個已知檔案，不是真實安裝的內容）、啟動途中被刪掉又以完全相同的中繼資料重建的項目（前後兩次列表看不出來）、在 0.1.21 的資料上帶著 receipt 升級（停止的檢查相同，但沒有跑過），以及合併後發布流程另外建的映像（從合併後的檔案樹建置，可能也包含先合併的其他 PR，例如 #40；#37 已合併進這個分支，只改了一個翻譯檔的檔名，翻譯檔不在映像裡）。

**這是服務啟動前的偵測，不是預防**：最後檢查前 seed 已寫的檔案保留；最後檢查之後才建立的 receipt，本次啟動不會發現，下一次啟動在 workspace 與 seed 前停止。「晚到 receipt 必須阻止 seed 寫入」這個性質**仍未達成**。測試鉤子是在固定時點執行的合成 writer，不是真並行程序。`test_receipt_eio.py` 另以 strace 只在第三次（最後）檢查注入 EIO；`tests/reset-pi-state.sh`（CI 步驟會呼叫）也會跑它。strace 不存在或無法 ptrace／注入時，整個檔案的測試會**顯示為 skipped 並附原因**（環境變數 `GITHUB_ACTIONS=true` 時另在 stderr 寫一行 `::warning`，Actions 是否把它顯示為警告未驗證）；skip 不等於通過，前置檢查通過後 trace 沒有 `(INJECTED)` 仍是失敗。本變更在 GitHub Actions 的一次執行（PR #41，run 48794361929 的 `Verify shared-file hashes` job；`ubuntu-latest` 那次給的是 runner 映像 `ubuntu-26.04` 版本 `20261129.15.1`）日誌裡，兩個 EIO 測試都是 `ok`，`Ran 2 tests` 之後是 `OK`，沒有 skipped，也沒有本檔的 `::warning`；依上面前置檢查的寫法，這表示那次的 runner 上 strace 能追蹤並注入。這只是那一次、那個映像版本的事實：`ubuntu-latest` 會換映像，之後的執行仍可能 skip，所以 CI 綠燈本身不代表 EIO 測試有跑，要看日誌。

`test_product_guard.py` 的 `test_change_after_preseed_recheck_is_not_a_lock` 只執行第一、二次檢查，從不執行 init-woow 的最後（第三次）檢查；它釘的是「第二次檢查之後的變化照樣進到假 seed」。最後檢查之後的 receipt 由 `test_final_guard.py` 的 `test_receipt_after_final_check_is_seen_only_by_next_start` 釘住。讀產品檔的六個測試檔（`test_writer_contract.py`、`test_final_guard.py`、`test_receipt_eio.py`、`test_product_guard.py`、`test_receipt_probe_unit.py`、`test_acknowledge.py`）都接受 `HA_RESET_SOURCE_ROOT`，可以拿同一份測試檔去測另一棵匯出的來源樹。

### 殘留（仍做不到或未驗證）

1. 主機 root、其他容器或 add-on、Supervisor（選項 API、restore 的控制平面資料）等 add-on 外的 writer 不受上述任何條件約束；最後檢查後到服務啟動之間、以及執行期間仍可能被寫入，只有下一次啟動會發現 receipt。
2. 選項那一臂讀 bashio 快取，看不到啟動途中的變更（見上）。若快取目錄不可用、每次都打 API，最後檢查會多一次 Supervisor 讀取，暫時性失敗會讓整次啟動停止（fail-closed，不是放寬）。
3. 降版或還原回 0.1.21 會帶回 0.1.21 的 reset：選項為 false 時刪掉 0.1.22 保留的 receipt（`v0.1.21` 的 `woow-reset-pi-state:86-93`），選項為 true 且沒有 receipt 時刪除 `/data/pi-agent` 與 `/data/claude`（同檔 `:103`）。0.1.22 的「receipt 原樣保留」只在 0.1.22 的程式碼執行時成立。選項為 false 時只刪 receipt 這一點，也是 DOCS「Before updating from 0.1.21」請使用者更新前在 0.1.21 上清掉 receipt 所依靠的行為；還原 0.1.21 備份的風險寫在 DOCS「Recovering from a stopped start」。
4. 0.1.23 起可以用 `acknowledge_reset_receipt` 確認 0.1.21 格式的 receipt（見上方 0.1.23 一節）；其他形式的 receipt 在 add-on 裡仍沒有出口。DOCS 的「Before updating from 0.1.21」寫更新前在 0.1.21 上檢查並清除 receipt，「Recovering from a stopped start」寫已經停下時怎麼辦（確認收據的步驟；解除安裝再重裝是最後手段），helper 選項開著與 receipt 存在或查詢失敗這兩則停止訊息都指向後者。`init_commands` 那時不會執行（建好的映像上 init-user 沒有啟動，見上方「停止」），不能拿來恢復（0.1.21 及更早版本沒有這條相依邊，它可能與 init-woow 並行執行，雖然不可靠）。
5. 最直接受影響的是從 0.1.21 升級、receipt 還在的使用者（0.1.21 在 reset 已執行、但選項關不掉時會留下 receipt）：預期每次啟動都會停下，選項關掉之後也一樣（停止的檢查與上方在建好的映像上跑過的相同，但沒有在 0.1.21 的資料上跑過升級）。Supervisor 的 watchdog 若在這種停止後重新啟動 add-on，預期每次都會在第一次檢查就停下；watchdog 是否重試、重試幾次都未驗證。
6. `init-user` 現在在 init-woow 之後讀 `with-contenv` 環境，`packages` 的 `apt-get` 與 `init_commands` 的 `eval`（root、帶 `SUPERVISOR_TOKEN`）看得到 init-woow 發布的環境，包括步驟 1 的使用者 `env_vars`，以及步驟 8 的 `PI_*`、`CLAUDE_CONFIG_DIR`、`CODEX_HOME`、`DISABLE_AUTOUPDATER` 與設定了 `anthropic_api_key` 時的 `ANTHROPIC_API_KEY`。code-server 終端機本來就拿得到這些值，不是新的權限，但屬行為改變。
7. 使用者若依賴 `init_commands` 先於 init-woow 執行（例如先建立 init-woow 要用的東西），順序改了；repo 內未發現這類依賴，使用者端未知。啟動時間增加未量測。
8. s6 停止語意與新標記只在 CI 建好的 amd64 映像、模擬 Supervisor 下驗證過（見上方「停止」）；真 Supervisor、真 Home Assistant、aarch64 映像實際執行、建好的映像上到最後檢查才出現的 receipt、建好的映像上的其他查詢錯誤與 receipt 形式、真 bashio 版本與啟動途中的快取行為、真實安裝裡的其他資料、啟動途中被刪掉又以相同中繼資料重建的預放項目、合併後發布流程建的映像，都沒有驗證（細節見上方「仍未驗證」）；上游服務表是寫死常數（見上）。

可重播（只用內存或 TemporaryDirectory、假 curl）：

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -B experiments/reset-safety/test_writer_contract.py
PYTHONDONTWRITEBYTECODE=1 python3 -B experiments/reset-safety/test_final_guard.py
PYTHONDONTWRITEBYTECODE=1 python3 -B experiments/reset-safety/test_acknowledge.py
PYTHONDONTWRITEBYTECODE=1 python3 -B experiments/reset-safety/test_model.py
PYTHONDONTWRITEBYTECODE=1 sh tests/reset-pi-state.sh   # 含 test_receipt_eio.py；沒有 strace 時顯示 skipped
PYTHONDONTWRITEBYTECODE=1 python3 -B experiments/reset-safety/test_receipt_eio.py
# 對另一棵匯出的來源樹（例如 git archive v0.1.21 匯出的樹）跑同一份測試檔：
HA_RESET_SOURCE_ROOT=<匯出樹> PYTHONDONTWRITEBYTECODE=1 python3 -B experiments/reset-safety/test_final_guard.py
sh tests/code-server-log-level.sh
bash -n rootfs/etc/s6-overlay/scripts/init-woow
sh -n rootfs/usr/local/bin/woow-reset-pi-state
git diff --check
```

EIO 測試以 strace 僅注入自行啟動子程序對暫存合成 receipt 的查詢；另以受控替身測絕對／相對 `EIO`、`EACCES`、`ESTALE`、`ENOTDIR`、父目錄辨識變更、兩次查詢間出現檔案及父目錄符號連結。正常無 receipt 和非 root 不可搜尋目錄皆有控制；以 root 執行時，不可搜尋目錄的子案例會顯示為 skipped，不會悄悄消失。strace 或 ptrace 不可用時測試顯示為 skipped 並附原因，不得當作通過；此測試不是啟動真服務或測試真磁碟。
