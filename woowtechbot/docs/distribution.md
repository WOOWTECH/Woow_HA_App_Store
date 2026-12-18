# HA 商店與映像分發

2026-11-30 最新私有預建版本為 **0.1.7-rc.28**，原 HA 已升級且 healthy。GHCR manifest 為 `sha256:07acf41da71759b6243f9bd356da72794f3d179330fdb0416efde1c50dcddb26`；映像、QR、隔離升級與備份回復的結果見 [rc.28 驗收](rc28-release-acceptance-20261130.md)。未更改 repo／GHCR visibility，也未宣稱完成公開商店或跨 ID 遷移。以下 rc.11 的完整下載／隔離商店紀錄仍保留原版本範圍；rc.12 的[不可變 digest](validation/installed-ha-rc12-cf-20261122.json)及[真 CF／HA 對照](rc12-cf-live-acceptance.md)供歷史查核。

基準 `a0119dc818159a54113f24c3e1a31f7f3b31289a`／`0.1.7-rc.11`。維持 visibility，不發布、不建置、不變更原 HA 安裝／CF／帳號；11/22 後續在同一 HA 使用獨立臨時外掛補驗 Supervisor 商店流程。

**已確認 repo 與 GHCR package 存在且均為 private，rc.11 已發布的 digest 與原安裝驗收紀錄一致。** 若選擇公開匿名分發，目前的 private 存取政策必須先由使用者決定；維持 private 也是可選交付方式。實際私有商店流程與經授權的 GHCR 全新 OCI 完整下載已在 11/22 補驗；公開分發及原安裝跨 ID 遷移仍須分別驗收。

| 分類 | 具體事實與影響 |
| --- | --- |
| 公開匿名分發的存取條件 | 現況 private，不能宣稱已提供公開匿名 repo／package 存取。由使用者選定 public／private 範圍，這不是本次可自行變更的設定。 |
| 未完成的預建映像驗收 | 隔離 Supervisor 的私有商店加入／安裝／更新／冷還原已通過（內網 Git＋既有 registry）。公開 GitHub／GHCR 的客戶端取得路徑仍待決定後驗收，不能以內網測試代替。 |
| 既有 local 安裝遷移 | 商店 ID 為 `<repository_hash>_woowtechbot`，與 `local_woowtechbot` 不同；需另驗遷移及回復，不能承諾加入 repo 後自動原地更新。這不阻擋商店全新安裝。 |
| 原碼重建觀察 | `toolchain/vendor/` 未提供，共 141 個鎖定素材；沒有素材發行檔。只影響取得材料後從原碼重建，不構成已發布預建映像的安裝 blocker。 |
| lock 重新產生觀察 | `lock-wheels.py` 引用缺少的 `toolchain/locks/sandbox-pip-installed.txt`；既有 `requirements-hashed.txt` 已提供。這是重新產生 lock 的缺口。 |
| 授權盤點觀察 | 完整材料清單本次未核對；沒有 primary 依據認定無權分發，故不列法律 blocker。根目錄 LICENSE／NOTICE、QR LICENSE、三款 UI 字型 OFL 存在。 |
| CI 觀察 | 現有 check workflow 成功且僅做來源測試。沒有自動 build／push 不否定既有人工建置、發布與安裝的 digest 鏈。 |

## Current read-only API 證據

以下均為實際唯讀 `gh api --method GET --include` 回應。日期為 **2026-11-21 UTC**，加八小時即台北 11/22；只保留允許欄位與 response headers。`R` = `/repos/WOOWTECH/Woow_ha_woowtechbot_add_on`。

| GET 路徑 | Server Date 時分秒 UTC | HTTP | X-GitHub-Request-Id | 結果 |
| --- | --- | --- | --- | --- |
| `R` | `23:00:54` | 200 | `8ABE:16022F:B95BDB:137FDF6:6B0222A6` | `private=true`、`visibility=private`、default branch `main`、license `Apache-2.0` |
| `R/git/ref/heads/main` | `23:01:45` | 200 | `A5A4:2215B4:BAADEF:139CD8B:6B0222D9` | `a0119dc818159a54113f24c3e1a31f7f3b31289a` |
| `R/actions/runs?head_sha=a0119dc818159a54113f24c3e1a31f7f3b31289a&per_page=20` | `23:00:56` | 200 | `8AE4:2F97FB:BA5E51:13913AD:6B0222A8` | run `44959285135`、`completed/success`；完成 `22:57:01Z` |
| `R/releases?per_page=100` | `23:00:55` | 200 | `8ACA:15D103:B81B2B:136EA35:6B0222A7` | rc.9／rc.10／rc.11 為 prerelease；rc.11 ID `453794446`、published `15:43:26Z`，無 assets |
| `R/git/tags/2f7840e7fd55f82b871a1ff0e3274d5b76eb900c` | `23:02:56` | 200 | `B53C:2FEC32:BD8660:13C9C70:6B022320` | `v0.1.7-rc.11` 指向 commit `c604c787a8d1e4f105c58c206844eaee769757d6` |
| `/users/WOOWTECH/packages/container/amd64-woowtechbot` | `23:18:53` | 200 | `A904:29D313:BD8E10:13DA583:6B0226DD` | owner type **User**，package ID `17131429`，visibility **private** |
| `/users/WOOWTECH/packages/container/amd64-woowtechbot/versions?per_page=100` | `23:18:54` | 200 | `A90A:16D918:BD62FA:13DB49E:6B0226DD` | rc.11 version ID `1610591509`，tag `0.1.7-rc.11`，digest 如下 |

預期拉取 reference：`ghcr.io/woowtech/amd64-woowtechbot:0.1.7-rc.11`。
current versions API 的 rc.11 digest 為 **`sha256:d841baa5e422848b8821eb3c89e37101ddb6d18206b2f54db49a60fed924de4a`**，與 [原安裝 rc.11 驗收 JSON](validation/installed-ha-rc11-20261121.json) 的 `release.oci_index_digest` 相同。

原紀錄另有 image config `sha256:0fd5f99c1365b47a2047a9908b8eda6ca4bfa2fe27bd690595b7b09a1b33916f`、本機 registry manifest `sha256:d408f8044a3e22333717f068199f9e377cf4f131fc5c9999fe1be4f5bbe5fff6`，以及精確 digest 拉取、安裝前 config digest 比對與 `built_on_ha=false` 的結果。**人工建置／GHCR 發布／本機 registry 安裝鏈保留為有效既有證據**；三種 digest 對應不同物件，不能互換。

tag 與目前 main 的差異只在 `CHANGES.md`、`README.md`、`docs/acceptance.md`、該驗收 JSON；不以 main CI 或 tag 差異否定既有映像紀錄。
另一次匿名 manifest HEAD 於 `23:01:47 UTC` 回 401 Bearer challenge，未請求 token；它不等同完整拉取驗收，也不作為 package 存在性判據。

## 最小本地檢查結果與內容觀察

Supervisor 使用 `**/config.*` 探索，排除 hidden／rootfs，並加上 repository slug 前綴。因此根目錄 `repository.yaml`／`config.yaml` 可探索，並非結構 blocker；11/22 後續已在 Supervisor 實際新增獨立測試商店，明確回 `build=false`。來源：[Supervisor store/data.py](https://github.com/home-assistant/supervisor/blob/main/supervisor/store/data.py)、[官方配置參考](https://contributors.home-assistant.io/apps/reference/configuration/)。

- config 與 source lock 的版本及架構必須一致。image 使用無 tag 的 `{arch}` 模板，Supervisor 以 version 加 tag。商店設定採用 `stage: stable`，發布仍須核對雙架構映像及 Release。
- LICENSE／NOTICE 與 enterprise 排除、`oss-server` build guard 存在；屬靜態控制，未重做映像驗證。三款 UI 字型 SHA-256 符合 lock，OFL 存在。
- [qrcode-terminal 0.12.0 原包](https://registry.npmjs.org/qrcode-terminal/-/qrcode-terminal-0.12.0.tgz) 共 52,699 bytes，SHA-512 符合 vendor README，12 個保留檔逐位元一致；未執行套件程式。
- SHA256SUMS 的 141 項格式與三個文字 lock mirror 通過。工具素材來源交付、完整授權清單未在本次完成；不推論已發布映像無法安裝或無權分發。

先前四支測試腳本的模式命中作以下分類；**不報為已確認秘密外洩**，不列原值。最終檢查器不含 secrets scanner，未掃描歷史內容。

| 檔名 | 模式／分類 |
| --- | --- |
| `scripts/test-candidate-browser.sh` | `private_test_target_reference`，基礎設施資訊觀察 |
| `scripts/test-candidate-pairing.sh` | `private_test_target_reference`，基礎設施資訊觀察 |
| `scripts/test-candidate-published-apps.sh` | `private_test_target_reference`，基礎設施資訊觀察 |
| `scripts/test-candidate-signin.sh` | `synthetic_fixture_literal`／`fixture_context_literal`；合成測試值及 fixture 情境命中，不等於正式憑證 |

公開／私有範圍依使用者選定的分發方案執行。

## 已備妥的乾淨商店草稿

`scripts/prepare-store-distribution.py` 可在尚不存在的本機目錄產生 10 個商店設定、說明及授權檔。它核對 manifest／source lock 版本，複製完整預建映像的 config，完全不呼叫 GitHub、registry 或 HA。既有工作樹已實際產生草稿；沒有建立遠端商店或變更 visibility。

建議保留開發倉庫 private，另外建立只含上述檔案的公開商店並公開必要 GHCR 套件；也可選擇維持私有交付，或在檢查歷史內容後公開整個來源倉庫。公開既有 GHCR package 會同時影響其既有 rc 版本，需以這個完整範圍決定。新商店名稱及公開範圍尚待使用者選定，草稿中的預定網址不是已發布服務。

草稿使用相同 rc.11 全功能映像，不在 HA 建置。隔離商店探索、安裝／升級／還原已完成下列實驗；公開分發與既有 local ID 搬遷仍各自保持未完成。

## 2026-11-22 實際私有商店演練

在磁碟可用 652 GB 的 woowtech HA 上，使用獨立 `ca3d5966_woowtechbot`，沒有動 `local_woowtechbot`。試驗商店只有 10 個 metadata／說明／授權檔，預建映像使用已存在的內網 registry rc.10／rc.11 tag，沒有覆寫任何既有 tag。兩版 config digest 分別是 `83b5a35f…`、`0fd5f99c…`，完整值及步驟在 [機器證據](validation/independent-ha-acceptance-20261122.json)。

Supervisor Git 探索使用 shallow clone，必須提供 smart HTTP；測試 HTTP 容器只在 HA 內網接受 fetch，無 host port。這是臨時測試傳輸，不是公開商店。外掛 manual、無對外 port、MCP／relay／登入憑證全空。

1. 商店探測回 available、build=false，安裝 rc.10 後 healthy，寫入自有 marker。
2. Supervisor cold partial backup `4d733918`，job `ace1b2e5c27d4f29ad104aa613a2365e` done、零 errors；備份只含本次外掛。
3. 同一 Git 商店更新 metadata 到 rc.11，Supervisor 偵測 update_available，update job `f391df78989c439ea87a624aff558bbb` 之後實際版本／image ID 換成 rc.11，marker 不變、healthy。
4. 改掉測試 marker，透過備份 restore job `734a7f0c448e474ca38979754bf40eab` 完成還原，done、零 errors；版本、image ID 及 marker 都回 rc.10 備份狀態。
5. 移除本次測試外掛、repo、備份及 HTTP 容器；API／Docker 複查皆不存在。四個既有回復點保留，原 rc.11 的 runtime ID／啟動時間未變、healthy、auto、Ingress、零 OOM／RestartCount。

這補上了實際 Supervisor lifecycle，不證明公開匿名取得、任意跨資料格式降版，或 `local_woowtechbot` 跨 ID 的資料搬遷。 本次 Supervisor 為 2026.11.0、healthy=true；其 supported=false／unsupported=software 也原樣記錄，未調整或繞過主機支援檢查。

## 2026-11-22 私有 GHCR 完整取得

使用現有已授權 GitHub 身分取得僅供該 package pull 的短效 registry bearer，從全新 OCI 目錄完整下載 rc.11 的 linux/amd64 映像；沒有使用 HA 或 Docker 的既有 blob cache，沒有保存新的 PAT／registry token。大層改用 Range 續傳後，30 個 layer 加 config 全部按 descriptor 大小及完整 SHA-256 驗證，連同 index／manifest 共 **2,701,763,564 bytes**。

OCI index 為 `sha256:d841baa5e422848b8821eb3c89e37101ddb6d18206b2f54db49a60fed924de4a`，linux/amd64 manifest 為 `sha256:62ce09fbd72f8e39672179603342b42339349688a2f7981ab13b660becd7de7a`，config 為 `sha256:0fd5f99c1365b47a2047a9908b8eda6ca4bfa2fe27bd690595b7b09a1b33916f`，與原 HA 實際運行映像一致。結果寫成標準 OCI layout；本步沒有執行映像，執行證據來自前述已驗實機。

這完成了有權限的私有 package 完整取得，並未測匿名取得、公開商店或新的客戶帳號授權；repo／package 仍維持 private。每層 digest、位元數與完成時間見 [機器證據](validation/independent-ha-acceptance-20261122.json)。

## 公開路徑與跨 ID 遷移仍需補驗

1. 使用獨立、可丟棄的 amd64 HAOS／Supervisor 及合成 marker 資料；不操作現有 HA、使用者 bot／帳號、Odoo 或私密服務設定。
2. 沿用已發布的基線 A 與 digest 證據；由發版負責人選定同一商店來源及不可變的下一版本 B。不覆寫 rc.11 bytes，也不要求為了驗證預建映像安裝先重建工具 bundle。
3. 按選定 public／private 方式，在乾淨客戶端實際 clone 與完整 GHCR pull，記錄 tag、index／platform／config digest。私有試點由擁有者獨立提供試點存取，不搬移現有憑證。
4. 實驗 Supervisor 加入 repo、安裝 A，記錄 repo revision、Supervisor 版本、store ID、install job、實際映像與 health。以自建 marker 核對資料。
5. 備份 A 的實驗 add-on 後，經同一商店正常更新至 B；核對版本、digest、marker、health，確認沒有裝置端 build。
6. 保留可重新拉取的 A 與 A 備份，經受支援的 Supervisor 備份還原程序回復 A；核對版本、映像、marker。只切 tag 或使用舊映像讀 B 資料不算完整 rollback。
7. 另以合成 local 安裝驗證 `local_woowtechbot` → 商店 ID 的遷移及回復；不能假設不同 ID 的備份可以直接互換，不對原安裝進行操作。

內網商店 lifecycle、真正 GHCR 取得及公開分發各自分開記錄。結果須附實際 job／digest／marker，未執行填 `not_run`；合成 fixture 不能算手機實機或真訂閱通過。已通過的 MCP／重啟／冷備份不重做。

本地執行：`python3 -B scripts/check-distribution.py --self-test`（18 個合成檢查）及 `python3 -B scripts/check-distribution.py`。本地靜態檢查成功為 exit 0；bundle／lock 重新產生／授權盤點列為 observation，不以此判定預建映像安裝失敗。失敗 exit 1，必要輸入無效 exit 2，錯誤不回印原始內容。檢查器只支援目前簡單 scalar／`[amd64]` 格式，不取代完整 Supervisor schema。
