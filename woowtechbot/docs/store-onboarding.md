# 上架 WOOW App Store：從今天到「商店可安裝」

查證日：2026-12-15（台北）。對照的是 WOOW App Store（`WOOWTECH/Woow_HA_App_Store`，簡稱 Store）`main` 當時的 `.addon-sync/addon_sync.py`、`branch_rules.py`、`registry.json`、`SOURCES.md`、`README.md` 與共用 workflow（Store `main` 為 703fbae）。Store 之後有改動時，以 Store 自己的文件為準，再回頭修這份。

本檔不含任何密碼或 token，只寫 secret 的名稱。

## 一、怎麼讀這份清單

每一步都有一個「誰做」的標記：

- **【負責人專屬】**：只有負責人能做（可見度、套件網頁設定、token 這類帳號層級的事）。
- **【第二帳號核准】**：要經過 Store `main` 的 PR 加 1 個核准，核准的帳號不能是開 PR 的帳號。
- **【代理可做】**：代理用現有的 `gh` 登入就能做。其中會合併、發布、花 CI 分鐘或改設定的，仍要負責人明說「做」才執行。

每一步的結論也有查證標記：**【已驗證】** 表示我對照過 Store 程式碼、GitHub 唯讀 API，或在本機實際跑過（括號寫怎麼驗）；**【未驗證】** 表示在這裡驗不到（括號寫原因）。沒有標記的敘述只是步驟說明。

## 二、現況（2026-12-15）

| 項目 | 現況 | 怎麼知道的 |
| --- | --- | --- |
| repo 可見度 | private | 唯讀 API：`private: true`。Store 的 GitHub 讀取層遇到 private 來源直接擋下（`Private source cannot be exported to public Store`），封存檔也是匿名抓 codeload，所以**公開是上架的前提**【已驗證：讀 `addon_sync.py`】 |
| 分支規則 | 設不了、也讀不到 | 免費帳號的 private repo：API 回 403「Upgrade to GitHub Pro or make this repository public」【已驗證】 |
| Release | 13 個，全是 prerelease（`v0.1.7-rc.9`～`rc.29`） | 唯讀 API。`ref_policy: release` 只出貨「正式（非 prerelease）」Release，所以目前沒有任何東西可以出貨【已驗證：`stable_versions` 排除 prerelease】 |
| `config.yaml` 版本 | `0.1.7-rc.32`（#54 預計改成 `0.1.7-rc.33`） | 本 repo |
| aarch64 映像 | `0.1.7-rc.32` 存在、可匿名讀 | 用 Store 自己的 `image_ready` 實跑【已驗證】 |
| amd64 映像 | 最新只到 `0.1.7-rc.29`；`rc.32` 回 404 | 同上【已驗證】。rc.33 兩個架構都還沒有 |
| GHCR 套件 | 兩個都是 public；`amd64-woowtechbot` 沒連到本 repo（`repository` 為空），`aarch64-woowtechbot` 有 | 唯讀 API【已驗證】。擁有者類型是 User |
| Store registry／目錄 | 沒有這個 repo，目錄 38 個項目、沒有 `woowtechbot` | 讀 `registry.json` 與 `catalog.json`【已驗證】 |
| 主線 CI | `source-and-proxy` 在 `d07fef7` 成功（push 觸發） | 唯讀 API【已驗證】 |
| Store 收不收這份內容 | 收。把本分支的 `git archive` 丟進 Store 的 `context_files`、`config_from_files`：333 個檔、封存檔 1.5 MB（上限 256 MiB）、展開 4.1 MB（上限 512 MiB），沒有連結或特殊檔，manifest 通過 | 本機實跑【已驗證】 |
| `config.yaml` 的 `stage` | `stable` | 本 repo。見 A3 |

`source_path` 是 `.`，所以 Store 會把整個 repo（上述 333 個檔，只略過 `.git`、`.github`、`.gitignore`、`repository.yaml` 等）複製進 Store 的 `woowtechbot/` 目錄。公開前的內部名稱清理，同時也決定了 Store repo 裡會有什麼。

## 三、這個 PR 備好了什麼，沒做什麼

備好：

- `.github/workflows/woow-addon-sync.yml`：照 Store 的範本（參考 `Woow_ha_vpn_tailscale_package`），呼叫 Store 的共用 publisher，並在有新通知時用 `APP_STORE_DISPATCH_TOKEN` 通知 Store。只多一條保險：`publish` job 要 `github.event.repository.private` 是布林 `false` 才跑，所以 repo 還是 private 時全部 job 都被跳過（依 GitHub 的語意推論：不會紅燈、不計費分鐘；見第七節），公開後不必再改檔。
- `.github/workflows/woow-addon-release.yml`：手動（`workflow_dispatch`、只能從 `main`）發第一個正式 Release 的入口，呼叫 Store 的共用 release workflow。Store 的 release 步驟不看 CI 也不看映像，所以前面加了一個 gate job 補上這兩件事。同樣在 private 時被跳過。
- `SECURITY.md`：通報方式指向 GitHub 的私下通報（公開並啟用後才有效，見 B2）。
- `scripts/check-internal-names.py`：保持目前這棵樹沒有內部網域、家目錄路徑與機器名稱（`scripts/check.sh` 會跑；規則與允許清單見檔頭與 `docs/validation/README.md`）。

沒做（都要由人決定或不在本任務範圍）：改 registry、改可見度或任何 repo 設定、設 secret、發 Release 或 tag、發布映像、動 Store。

## 四、步驟（照順序）

### A. 還是 private 的時候

**A1　合併三個 PR：#55 → #54 → 本 PR　【代理可做】（負責人明說才合併）**

- 順序：#55 先（它的寫入預檢在 amd64 套件沒連好時，會直接印出該去哪個頁面改）；#54 把版本推到 `0.1.7-rc.33`，接下來要發布的映像就是這個版本；本 PR 帶 Store 需要的檔案。
- 三個 PR 有幾個檔案兩邊都動到，但改的行不同，`git merge-tree` 檢查沒有衝突【已驗證：結果見本 PR 說明】。
- **不要在 B1 之後、C1 的 Store PR 合併之前再合併任何東西到 `main`**（原因見 B1）。

**A2　把 amd64 映像套件連到本 repo　【負責人專屬】**

- 頁面：`https://github.com/users/WOOWTECH/packages/container/amd64-woowtechbot/settings` → 「Manage Actions access」→「Add Repository」→ 選 `Woow_ha_woowtechbot_add_on` → 角色選「Write」。沒連好時，工作流程的 `GITHUB_TOKEN` 推不上這個套件，D1 的 amd64 那次會失敗。
- 【已驗證】擁有者是 User（`gh api users/WOOWTECH`）、套件現況（API）。網址與按鈕名稱和 #55 的 `scripts/check-ghcr-write.py` 印出的訊息一致。
- 【未驗證】我沒有用網頁開過這個設定頁。

**A3　檢查商店階段標示**

- `config.yaml` 固定使用 `stage: stable`。執行 `python3 scripts/test-release-inputs.py` 核對原檔及產出的安裝說明。
- 商店會同步 Release 提交的設定。上架後請在 Home Assistant 重新載入商店並核對版本與標示。
- 雙架構映像及正式 Release 的檢查仍須完成。

**A4　公開前決定：歷史與文字要不要處理　【負責人專屬】（編輯 PR／Release 文字可由代理做，需先同意）**

目前這棵樹已清乾淨，但公開之後，下列範圍也會原樣可見。哪一筆含有內部名稱另外交給負責人，不寫在這裡，因為本檔、PR 說明與留言都會一起公開。

| 範圍 | 說明 |
| --- | --- |
| git 歷史 | 遠端各分支的全部 commit，包含舊版檔案內容、commit 訊息、作者與提交者信箱 |
| PR、issue 與留言 | 現在的文字，加上每次編輯前的版本（「edited」下拉選單） |
| Release 說明 | 現在的文字 |
| 分支與 tag | 包含已合併或試驗用的工作分支 |
| Actions 執行紀錄 | 全部 run 的日誌。截至 2026-12-15 的 313 個 run 已全部下載掃描：沒有憑證、內部主機名稱或機器名稱 |

2026-12-15 對遠端全部分支與 tag 的 commit 掃過常見的憑證形狀（GitHub、OpenAI／Anthropic、AWS、Google、Slack、Stripe、私鑰、JWT、通道 token）：只有一個測試夾具用的假值，沒有真的憑證。這是形狀比對，不是證明；剩下的只是主機名稱、內部連結與路徑這類內部資訊。選項：

1. **接受歷史原樣**，只編輯可編輯的文字（PR 與 Release 說明），並刪掉不需要的工作分支。最省事，也不影響 SHA。編輯 PR 說明會把原文留成歷史版本，所以編輯後要再從「edited」下拉選單逐筆選 **Delete revision from history**。
2. **改寫歷史**（例如 `git filter-repo`）：所有 SHA 改變，Release／tag 與 PR 連結都會失效，要強制推送。若真要做，必須在 Store 登記之前（Store 的通知與 Release 都以 SHA 為準）。
3. **另開一個乾淨的新 repo**：repo 名稱是 Store registry 的 key，也是 GHCR 套件的連結對象，等於 A2 到 C 全部重做。

本檔不替負責人決定。commit 訊息與信箱無法編輯，除非走選項 2。【未驗證】刪除 PR 說明的舊版本沒有實際操作過；Release 說明有沒有編輯紀錄沒有查證。

**A5　備好 Store registry 要用的 ticket 編號　【負責人專屬】**

- Store 要求每個受管來源的 ruleset 含 `Upgrade comparison / compare`，或在 registry 寫 `upgrade_comparison_pending` 並註明負責接上的 ticket（兩者只能有一個；編號必須符合 `#數字`）【已驗證：`branch_rules.expected_checks` 與 `test_addon_sync.py` 的規則】。
- 本 repo 的 `check.yml` 在 PR 上不建 amd64 映像，也沒有 `Upgrade comparison` 呼叫端，所以第一版先寫 pending，並開一張「接上升版比對」的 ticket，把編號留給 C1。
- 接上它需要在 PR 上建出 amd64 映像並用 Store 的 `addon-image`、`addon-sbom` 步驟交出。【未驗證】完整映像很大（`docs/aarch64.md` 記的 aarch64 完整版在 CI 是 6.85 GB，amd64 沒有記錄），能否在 PR 的 runner 磁碟與時間內建好，我沒有試。

### B. 公開與 repo 設定

**B1　把 repo 改成 public　【負責人專屬】**

- 頁面：repo → Settings → General → 最下方 Danger Zone → Change visibility → Make public。命令列：`gh repo edit WOOWTECH/Woow_ha_woowtechbot_add_on --visibility public`。
- 【未驗證】介面字樣；本機 `gh` 2.45.0 的說明沒有列 `--accept-visibility-change-consequences`，較新的 `gh` 可能要求加上它。
- **公開之後會發生的事**：`woow-addon-sync.yml` 的 `publish` job 開始執行（push 到 `main`、三個 workflow 完成、以及排程：UTC 00:23、06:23、12:23、18:23，即台北 02:23、08:23、14:23、20:23）。在 C1 的 Store PR 合併之前，Store 的 registry 沒有這個 repo，`publish` 會因 `KeyError` 失敗（紅燈）。這是預期、無害的，但會留下失敗紀錄。所以 B 和 C 請在同一個時段做完，做完之前不要合併任何東西到 `main`。【已驗證：`publish()` 直接讀 `registry['providers'][repo]`，`main()` 沒有接這個例外】
- 公開後 `README.md` 教人直接加入本 repo 網址的做法也會通；那條路與 Store 的外掛 ID 不同（`<儲存庫雜湊>_woowtechbot`），資料不共用。這是依 `docs/distribution.md` 已記的命名規則推論，未實測。

**B2　開安全功能　【負責人專屬】（指令部分經同意代理可執行）**

- Private vulnerability reporting：Settings → Code security → Private vulnerability reporting → Enable；或 `gh api --method PUT repos/WOOWTECH/Woow_ha_woowtechbot_add_on/private-vulnerability-reporting`。啟用後確認 `https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on/security/advisories/new` 打得開，那就是 `SECURITY.md` 指的網址。
- Secret scanning 與 push protection：公開 repo 在同一頁檢查是否已開，沒開就開。
- 【未驗證】private 時 `GET …/private-vulnerability-reporting` 回 404（已實測），所以公開後的啟用路徑、介面字樣與預設狀態我都沒試過。

**B3　套用 `main` 的 ruleset　【負責人專屬】（經同意代理可執行）**

- Store 要求（`branch_rules.py`）：規則 `pull_request`、`required_status_checks`、`deletion`、`non_fast_forward` 都要在且為 active；`pull_request` 的核准數必須是 0、不要求 CODEOWNERS；`bypass_actors` 必須是空的；registry 的 `required_checks` 都要在必要檢查裡【已驗證】。免費帳號只有公開後才能設，所以排在 B1 之後。
- 內容照 `Woow_ha_odoo` 現行的 ruleset（唯讀取得），必要檢查換成本 repo 的 job 名稱 `source-and-proxy`：

```sh
gh api --method POST repos/WOOWTECH/Woow_ha_woowtechbot_add_on/rulesets --input - <<'JSON'
{
  "name": "main: PR and green checks",
  "target": "branch",
  "enforcement": "active",
  "conditions": { "ref_name": { "include": ["~DEFAULT_BRANCH"], "exclude": [] } },
  "bypass_actors": [],
  "rules": [
    { "type": "deletion" },
    { "type": "non_fast_forward" },
    { "type": "pull_request", "parameters": {
        "allowed_merge_methods": ["merge", "squash"],
        "dismiss_stale_reviews_on_push": false,
        "require_code_owner_review": false,
        "require_last_push_approval": false,
        "required_approving_review_count": 0,
        "required_review_thread_resolution": false } },
    { "type": "required_status_checks", "parameters": {
        "do_not_enforce_on_create": false,
        "strict_required_status_checks_policy": false,
        "required_status_checks": [ { "context": "source-and-proxy" } ] } }
  ]
}
JSON
```

- 套用後確認：`gh api repos/WOOWTECH/Woow_ha_woowtechbot_add_on/rules/branches/main --jq '[.[].type] | sort'`，應得到 `["deletion","non_fast_forward","pull_request","required_status_checks"]`。
- 從這一刻起不能直接推 `main`，一律走 PR，而且 `source-and-proxy` 必須通過。`check.yml` 在 PR 上跑、沒有 path filter，符合 Store 的要求【已驗證：`check.yml` 與 Store README】。
- 【未驗證】上面這份 POST 本體沒有實際送出（private repo 送不出去，本任務也不改設定）；欄位以參考 repo 的 GET 回應為準。

**B4　設定 secret `APP_STORE_DISPATCH_TOKEN`　【負責人專屬】**

- 寫入與其他來源同一把 token（Store `SOURCES.md`「Store dispatch token」：fine-grained PAT，resource owner `WOOWTECH`，只選 `Woow_HA_App_Store`，Contents: read and write，不會過期）：`gh secret set APP_STORE_DISPATCH_TOKEN -R WOOWTECH/Woow_ha_woowtechbot_add_on`（從標準輸入或提示輸入；不要貼在對話、PR 或 issue 裡）。
- 不設也不會失敗：`notify-store` 只印警告，Store 改靠自己的排程（每 5 分鐘一次，但 GitHub 排程常延遲）接新版。
- 【已驗證】做法與範圍（讀 `SOURCES.md`）、`gh secret set` 預設讀標準輸入（`gh` 說明）。【未驗證】那把 token 目前仍有效（我不能碰 secret，也不能送 dispatch）。

### C. 在 Store 登記

**C1　開 Store 的 registry PR　【第二帳號核准】**

- 在 `WOOWTECH/Woow_HA_App_Store` 開 PR，由另一個帳號核准（Store `main` 的 ruleset：PR 加 1 個核准）。順序規則：來源 repo 的 ruleset（B3）要先在，否則 Store PR 的 `Source branch rules / check-pr` 會失敗【已驗證：`branch-rules.yml` 的註解與 `README.md`】。
- 改三個檔案：
  1. `.addon-sync/registry.json`：加入第六節的草稿項目，`upgrade_comparison_pending` 填 A5 的編號。
  2. `README.md`：照其他外掛加一列（例如 ``| `woowtechbot` | woowtechbot | 0.1.7-rc.33 | 預建映像 | 一句話說明 |``），之後版本欄由同步自動更新，新增的列不會自動出現【已驗證：`sync_readme_versions` 只改既有列的版本欄】。
  3. `.addon-sync/SOURCES.md`：來源表加一列（欄位：來源 repo、發布政策、context、slug／通道、Store 目錄、rebrand、CI／映像要求、交付方式、狀態；本外掛是「正式 Release（`main`）」、`.`、`woowtechbot`／stable、`woowtechbot`、`check.yml`、預建映像（amd64、aarch64））。「rebrand」欄怎麼填我沒查到規則，照 Store 維護者的慣例。
- 不需要改 `sidebar_titles.py`：本外掛的 `panel_title` 已經是 `woowtechbot`，那份表只列要另外改標題的外掛【已驗證】。
- 草稿項目的形狀我用 Store 的 `addon_sync.py`、`branch_rules.py` 與 `registry.json`（本機未修改複本）驗過，詳見第六節。【未驗證】Store PR 上完整的 CI（整套 `test_addon_sync.py` 需要 Store 的整個目錄，我只跑了和 registry 形狀有關的斷言）。

**C2　確認登記後 publisher 不再失敗　【代理可做】**

- Store PR 合併後：`gh workflow run "WOOW addon source notification" -R WOOWTECH/Woow_ha_woowtechbot_add_on --ref main`，再看 `gh run list -R WOOWTECH/Woow_ha_woowtechbot_add_on -w "WOOW addon source notification" -L 3`。
- 預期綠燈，報告狀態是 `waiting`（還沒有正式 Release），不是失敗【已驗證：沒有正式 Release 時 `own_release_commit` 丟 `Deferred`，報告為 `waiting`，結束碼 0】。

### D. 映像、第一個正式 Release 與同步

**D1　發布兩個架構的映像　【代理可做】（負責人明說才執行；每次最長 150 分鐘、耗 CI 分鐘）**

- 版本取 A1 之後 `config.yaml` 的版本（完整版）。兩個架構各發一次（同組 concurrency，第二次會排隊）：

```sh
gh workflow run "image publish (manual)" -R WOOWTECH/Woow_ha_woowtechbot_add_on --ref main \
  -f arch=amd64 -f variant=full -f tag=<config.yaml 的 version> -f confirm=PUBLISH
gh workflow run "image publish (manual)" -R WOOWTECH/Woow_ha_woowtechbot_add_on --ref main \
  -f arch=aarch64 -f variant=full -f tag=<config.yaml 的 version> -f confirm=PUBLISH
```

- 建議排在 B1 之後：aarch64 用 `ubuntu-24.04-arm`，public repo 的 arm runner 是否免費我沒查證，private 可能計費。
- 不必另外手動驗：D2 的 gate 會用 Store 同樣的匿名請求檢查兩個架構。同版號的映像不可覆寫（Store 發現 tag 在驗證後被改寫會擋下），要改就發新版本。
- 【已驗證】參數名稱（`image-publish.yml` 原文）。【未驗證】實際耗時與計費。

**D2　發第一個正式 Release　【代理可做】（負責人明說才執行；這一步等於對外出貨）**

- 指令：`gh workflow run "WOOW addon release (manual)" -R WOOWTECH/Woow_ha_woowtechbot_add_on --ref main`。
- gate 先檢查：`check.yml` 在這個 commit 有一次成功、非 PR 的 run；兩個架構的映像（`config.yaml` 的 `image` 範本，版本取 `scripts/check-release-inputs.py`）能被匿名讀到。通過後呼叫 Store 的共用 release workflow，在這個 commit 建立 `v<版本>`（例如 `v0.1.7-rc.33`）正式 Release（非 prerelease、設為 latest、自動產生說明）。
- 【已驗證】gate 兩段我都在本機對真實的 repo 與 GHCR 跑過：今天的版本（rc.32）會被擋在 amd64 映像；aarch64 的 rc.32、amd64 的 rc.29 各自通過；`d07fef7` 通過 CI 檢查，沒跑過的 commit 被擋。
- 【已驗證】版本規則（用 Store 的 `config_version`、`comparison_target` 實跑）：目前沒有正式 Release，所以任何版本都能當第一個；`0.1.7-rc.33` 之後可以接 `0.1.7`；一旦發了 `0.1.7`，同版號的 rc 會被擋。第一個正式版的版號要不要帶 `-rc.N`，是負責人的決定。
- 會被擋的情形：registry 還沒登記（`KeyError`）；同名 tag 已存在且指向別的 commit；版本不比最新正式 Release 新。舊的 13 個 prerelease 不必動，Store 不看它們。
- 備案（不靠這個 workflow）：GitHub 的 Releases 頁 → Draft a new release → tag `v<版本>`、Target 選 `main`、不勾 pre-release、勾 latest → Publish；或在 Store checkout 內 `python .addon-sync/addon_sync.py release --repo WOOWTECH/Woow_ha_woowtechbot_add_on --sha <完整 40 碼> --apply`（`GITHUB_TOKEN` 要能寫本 repo）。【未驗證】兩種備案都沒有實跑。

**D3　同步到 Store　【代理可做】**

- 用 workflow token 建的 Release 不會觸發其他 workflow，所以 `woow-addon-sync.yml` 聽的是 `WOOW addon release (manual)` 完成這件事（`workflow_run`）。它執行時，共用 publisher 會再檢查 CI、兩個架構的映像與版本，通過就把通知寫到本 repo 的 `woow-addon-sync` 分支，`notify-store` 再對 Store 送 `woow-addon-ready`（有 B4 的 secret 才送）。
- Store 的「Synchronize validated WOOW addons and Local Download」收到 dispatch 或每 5 分鐘的排程時同步；也可以手動：`gh workflow run "Synchronize validated WOOW addons and Local Download" -R WOOWTECH/Woow_HA_App_Store -f only=woowtechbot`（動 Store，需負責人同意）。
- 被擋時，Store 該次 run 的摘要有 blocked／waiting 註記；修好來源後，先重跑來源的通知 workflow，再重跑 Store 同步。
- 【已驗證】流程與條件（讀 `addon_sync.py` 的 `publish`、`consume`、`validate_entry`、`enforce_source_policy`，以及兩個 workflow）。【未驗證】端到端實跑（本任務不能送任何 dispatch）。

**D4　核對 Store 目錄　【代理可做】**

```sh
gh api repos/WOOWTECH/Woow_HA_App_Store/contents/.addon-sync/catalog.json -H "Accept: application/vnd.github.raw" \
  --jq '.components.woowtechbot | {version, source_sha, store_path}'
```

- `version` 要等於 Release 的版本。再依 Store `SOURCES.md` 的新增來源第 6 步，核對 ha-rebrand 的 `sync-state.json` 與 Store 目錄、`catalog.json` 的 catalog ID 一致。【未驗證】ha-rebrand 的位置與讀取權限我沒有查。

**D5　在測試用 Home Assistant 上從 Store 安裝　【負責人專屬】**

- 設定 → 應用程式 → 應用程式商店 → 右上角 ⋮ → 儲存庫 → 加入 `https://github.com/WOOWTECH/Woow_HA_App_Store` → 重新整理 → 找到 woowtechbot → 安裝。
- 【未驗證】沒有在實機上做過。

### E. 之後的日常更新

1. PR 改版本號（`config.yaml` 與 `source.lock.json` 要一致，`scripts/check-release-inputs.py` 會檢查）→ `source-and-proxy` 通過 → 合併。
2. D1（兩個架構）→ D2 → D3。
3. 升版比對接上後（A5 的 ticket）：先在 ruleset 加 `Upgrade comparison / compare`，再改 registry（拿掉 pending、在 `required_checks` 加上它）；順序反過來，Store PR 的規則監測會失敗【已驗證：Store README】。
4. public repo 若 60 天沒有活動，GitHub 會停用排程；push 與 `workflow_run` 觸發不受影響，到 Actions 頁面按 Enable workflow 即可（Store `SOURCES.md`）。

## 五、常見紅燈

| 現象 | 原因 | 處理 |
| --- | --- | --- |
| `WOOW addon source notification` 因 `KeyError` 失敗 | 已公開，但 Store registry 還沒登記 | 完成 C1，之後的 run 會正常；之前的紅燈可忽略 |
| Release gate：`no successful run of check.yml` | 這個 commit 的 push run 還沒完成，或失敗了 | 等它完成；失敗就修好再來 |
| Release gate：`cannot be read anonymously` | 映像還沒發布，或套件不是 public | D1；套件可見度與 A2 |
| 通知狀態 `blocked: Published image unavailable` | 同上（publisher 也會檢查兩個架構的映像） | 同上 |
| Store：`Registry requires the add-on's own stable Release … at the notified commit` | 通知的 commit 不是 `v<版本>` 這個 Release 指向的 commit | 不要手動改 tag；讓 publisher 重新寫通知 |
| Store：`Producer version downgrade` 或版本不比現有的新 | 版號沒有比 Store 現有的新 | 發更新的版本，不要覆寫 tag |

## 六、草稿 registry 項目

照 `WOOWTECH/Woow_ha_pi_agent_add_on` 的形狀（同樣 `source_path` 為 `.`）。`upgrade_comparison_pending` 的值要換成 A5 的真實編號；`observe_workflow_names` 這個欄位 26 個來源都有填，但我讀到的 Store 程式沒有用它（應該是維護者的監測用），照填：

```json
"WOOWTECH/Woow_ha_woowtechbot_add_on": {
  "default_branch": "main",
  "required_workflows": [".github/workflows/check.yml"],
  "observe_workflow_names": [
    "HA add-on candidate checks",
    "image publish (manual)",
    "WOOW addon release (manual)"
  ],
  "ref_policy": "release",
  "branch_rules": {
    "required_checks": ["source-and-proxy"],
    "upgrade_comparison_pending": "#<ticket 編號>"
  },
  "components": [
    {
      "id": "woowtechbot",
      "source_path": ".",
      "config_file": "config.yaml",
      "store_path": "woowtechbot",
      "channel": "stable",
      "enabled": true
    }
  ]
}
```

我在本機對這個項目（`#<ticket 編號>` 以 `#1234` 代入）做了下列檢查，全部通過【已驗證】：

- Store 的三條 registry 形狀斷言：受管來源只能有 `required_checks` 與 `upgrade_comparison_pending`、`required_workflows` 不為空、沒有出貨卻不受把關；升版比對「列了檢查」與「寫了 ticket」二選一，ticket 符合 `#數字`。
- `branch_rules.expected_checks` 在 pending 時只要求 `source-and-proxy`，拿掉 pending 就多要求 `Upgrade comparison / compare`。
- `find_component`、`publishes_releases`、`release_tag`（得到 `v` 加版本）；`id`、`store_path` 在整份 registry 中唯一；欄位名稱全都是其他來源已經在用的；`config.yaml` 的 `slug` 等於 `id`，版本是帶引號的字串。

## 七、沒能驗證的事（彙整）

- 端到端：發 Release、publisher 寫通知、Store 同步、安裝到實機。我不能送 dispatch、不能動 Store。
- `format('{0}', github.event.repository.private) == 'false'` 在 GitHub 上實際求值的結果，以及排程事件的 payload 是否帶 `repository` 欄位（依 GitHub 文件與表達式語意推論，沒有辦法在不 dispatch 的情況下測；缺欄位時的結果是整個 job 被跳過，不會誤跑）。
- private 狀態下的 ruleset、公開後的 ruleset POST 與 private vulnerability reporting 的啟用、secret scanning 的預設狀態，以及這些頁面的介面字樣。
- `APP_STORE_DISPATCH_TOKEN` 目前是否有效。
- 套件設定頁（A2）、可見度頁（B1）的實際畫面。
- arm runner 的計費；完整映像的實際發布耗時。
- 升版比對在這個完整映像上是否可行（A5；aarch64 完整版在 CI 約 6.85 GB，amd64 沒有記錄）。
- 商店重新載入後的版本與階段標示（A3）。
- ha-rebrand `sync-state.json` 的核對（D4）。
