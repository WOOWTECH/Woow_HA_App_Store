# Claude Code / Codex 訂閱登入恢復驗收

本文件涵蓋 `0.1.7-rc.11` 的 Claude 與 `0.1.7-rc.12` 的 Codex，固定上游 `b832de78c43c8d76e92d6f50fb1a8d33be364480`、Claude Code `2.1.327`、Codex `0.170.0`，版本依據為 [source.lock.json](../source.lock.json)。實際結果與測試程式的合成自測分開記錄。

**Claude 與 Codex 各自的真實登入恢復均已完成。** Codex 先前遇到 `usage_limit_reached`；11/22 使用者在 HA 內完成新的官方裝置登入後，真實 `gpt-6-luna` CLI 四階段，以及應用重啟前、重啟後、冷還原後回覆通過。新冷備份 `9dbdbf9d` 及 Supervisor 工作、保留檢查見 [rc.12 Codex 實機紀錄](rc12-codex-live-acceptance.md)與[機器證據](validation/installed-ha-codex-rc12-20261122.json)。Claude 的下列歷史結果仍屬 rc.11，沒有同時重測兩個引擎。

## rc.11 Claude 歷史實機證據

各階段原始脫敏 JSON 位於工作樹的 `.test-engine-auth/`；可追溯的彙整及 Supervisor 操作證據已保存於[剩餘 HA 商用驗收紀錄](validation/remaining-ha-acceptance-20261122.json)。

| 證據層 | 檔案／階段 | 已核對結果 |
| --- | --- | --- |
| CLI | `before-restart.json`、`before-restore.json` | Claude `auth=subscription`、`phase_passed=true`、`real_model_completed=true`、`nonce_match=true`、`tool_actions=false`；before 階段本身不宣稱 recovery。 |
| CLI | `after-restart.json`、`after-restore.json` | 同樣通過訂閱與真模型回覆；另有 `baseline_valid=true`、`runtime_changed=true`、Claude `recovery_passed=true`。 |
| 應用 | `application-after-restart.json` | 既有 Claude instance 的應用臨時 bot 回覆精確 nonce，`exit_code=0`、`live_reply_exact=true`、`test_bot_removed=true`、`existing_bots_preserved=true`。 |
| 應用 | `application-after-restore.json` | partial cold restore 後同樣取得應用真回覆與臨時 bot 清理成功證據。 |
| 最終狀態 | `final-state.json` | `bot_count=1`、`busy_count=0`、`test_bots_remaining=0`、`managed_mcp_count=2`；另已確認 rc.11 最終 healthy。 |

CLI 四個 phase 與 app 兩個 after phase 是不同證據，不互相替代；本次唯讀證據集沒有 app 的兩個 before-phase JSON。CLI 報告中的 Codex 均為 `selected=false`，因此 `complete=false`、`all_engines_passed=false` 是預期的雙引擎判定，不否定 Claude 已完成。CLI 的 `supervisor_action_verified=false` 也仍如實保留，Supervisor 操作由外部紀錄佐證。

此次 cold backup 為 `9baeecbc`，creation job 為 `7ae0ba9a163744649f326365c4319b1e`，restore job 為 `beac3145ec6b424c981be12609fdc212`；驗收範圍為該次 add-on partial cold restore，不延伸宣稱整台 HA 完整還原。

唯讀審查 `scripts/test-installed-engine-application.cjs` 顯示，helper 先記錄既有 bot IDs，建立隨機名稱的新 bot，僅對新 ID 執行 turn；刪除前重新核對相同隨機名稱，清理後比對既有 IDs。現有成功 JSON 與最終零測試 bot 支持此次清理完成。`tools_allowed=0` 是 helper 的固定回報值及新 bot 的工具設定意圖，並非實際工具事件的獨立觀測；`existing_bots_preserved` 驗證的是 IDs 集合，沒有比對既有 bot 的全部設定內容。審查後已把新報告改為 `tool_allow_list_requested`、`tool_event_history_checked=false` 及 `existing_bot_ids_preserved`，避免將設定意圖當成觀測結果。建立請求若已提交但回應遺失，清理程序會依本輪完整隨機名稱找回；原 ID、同名歧義或刪除前改名皆拒絕。8 個合成故障／清理情境已通過，這些不算額外模型驗收。

## 固定上游的 HOME 與恢復路徑

[HA launcher](../addon/launcher.cjs) 先降權至 `maus`，再以 `HOME=/data`、`OMB_DATA_DIR=/data/.openmausbot` 啟動上游。上游來源在父 repo 的 `.build/upstream`；以下均為該固定版本的檔案位置，不涉及讀取實機設定內容。

| 項目 | 上游實作與預設路徑 |
| --- | --- |
| Claude 登入與 turn | `server/drivers/claude.ts:91,111,762`：預設讀 `/data/.claude/.credentials.json` 與 `/data/.claude.json`。個別 instance 的 `config.configDir`、`environment.HOME`／`CLAUDE_CONFIG_DIR` 可以改變路徑，故全域 CLI 成功無法單獨證明所有 instance。 |
| Codex 登入檢查 | `server/drivers/codex.ts:336`、`codex-login.ts:33`：預設 `HOME=/data`，登入檔為 `/data/.codex/auth.json`；執行 `codex login status` 查登入方法。 |
| Codex app turn | `server/drivers/codex.ts:547`、`codex-shared-home.ts:139`：符合條件時把 `CODEX_HOME` 移至 `/data/.openmausbot/providers/codex-own/<sha256(instanceId)>/codex`，以同機連結共用登入；`HOME` 仍為 `/data`。原 HOME 已在資料目錄內、採 keyring 或連結失敗等情況會保留原路徑。此為上游既有行為，本驗收腳本不建立連結。 |
| Team Cloud engine homes | `server/host/cloud-team-host.ts:59`、`server/engine-homes/engine-homes.ts:1,109`：只有 Team Cloud 啟用 audience HOME 隔離，根目錄為 `/data/.openmausbot/engine-homes`。本 HA 沒有此目錄屬預期，不是缺憑證。 |
| provider 設定恢復 | `server/config.ts:696,713,715` 從資料目錄的 `config.json` 重新載入；`server/harness/registry.ts:174,198` 以 driver config 與 instance environment 重建。進行中的登入 flow 在 `provider-auth-sessions.ts` 記憶體中，不能跨重啟接續；已完成登入由原 CLI 的磁碟快取恢復。 |

腳本只測上述預設 CLI HOME；父代理的 `test-installed-engine-application.cjs` 已補足重啟後／還原後的真實 Claude app turn 證據。Supervisor 應保留整個既有 `/data`，包含 HOME 下的 CLI 狀態及 `.openmausbot`。只備份 app 的 `config.json` 不足以涵蓋 CLI 登入。本次文件更新不重做已完成的 MCP、重啟或冷備份驗收。

## 父代理執行方式

將 [test-engine-auth-recovery.mjs](../scripts/test-engine-auth-recovery.mjs) 放入既有容器的 `/tmp`，以 `maus` 執行，stdout 存於容器外的驗收目錄。腳本拒絕 root、非 `/data` 擁有者、非預期容器與不符版本的 CLI。不要在本機目前的登入 HOME 執行，也不要搬移登入檔。

```sh
node /tmp/test-engine-auth-recovery.mjs --phase before-restart --engine claude --live
node /tmp/test-engine-auth-recovery.mjs --phase after-restart --engine claude --baseline /tmp/before-restart.json --live
```

第一步的 JSON 由父代理保存在容器外；完成已授權的 Supervisor 操作後，只把該份**已遮密驗收 JSON**及腳本放回新容器 `/tmp`，供第二步比對。腳本不呼叫 HA／Supervisor API，也不觸發重啟或還原。不要將未遮密的 CLI stdout、設定檔或憑證當作 baseline。

還原驗收另用 `before-restore` 與 `after-restore`，baseline 必須來自對應的 before phase，且對應父代理實際還原的備份。重啟前證據不能替代還原前證據。父代理仍須保存 Supervisor 操作、備份／還原對應及時間的外部證據；腳本的 `supervisor_action_verified` 一律為 `false`。

`--engine` 可用 `claude`、`codex` 或 `both`，預設 `both`。Codex 本次使用 `--engine codex --codex-model gpt-6-luna`，搭配對應的四階段 baseline。省略 `--live` 只蒐集 metadata 與登入狀態，退出碼為 1，不算驗收通過。

每個選定引擎最多執行一次 `--version`、一次登入狀態及一次模型呼叫，不自動重試、不切換帳號或 provider。版本與狀態各限 5 秒、8 秒；模型預設 20 秒，可用 `--timeout-ms` 調整至 1–30 秒；每次輸出上限 256 KiB。Claude 固定 `haiku`；Codex 使用官方預設模型、低推理強度，也可用 `--codex-model` 指定本人有權使用的官方 `gpt-...` 模型。

## 判定與資料界線

- 憑證／設定僅用 `lstat`、`stat`、`realpath` 取得存在、大小、擁有者、權限及時間，完全不讀取內容、不雜湊 token。憑證必須非空、位於 `/data` 且屬於執行者。設定 metadata 是觀察資料，不表示設定內容已驗證。
- 子程序使用固定 HOME 與乾淨環境，不承接本機 API key、endpoint、proxy 或其他 session。只呼叫映像內 `/usr/local/bin/claude`、`/usr/local/bin/codex`；不接受替代 executable 或 fixture CLI。Claude 保留正常 OAuth，停用工具、MCP、hooks 與 session persistence；不使用會停用 OAuth 的 `--bare`。Codex 使用 `--ignore-user-config`、`--ephemeral`、唯讀 sandbox、停用工具功能與官方 provider。這些都是單次 CLI 參數，沒有修改使用者 provider。
- Claude 必須為 `loggedIn=true`、`authMethod=claude.ai`；Codex 必須為 `Logged in using ChatGPT`，API key 不計。登入狀態仍不足以證明模型可用，還須 CLI exit 0、正式完成事件、精確隨機 nonce 及沒有工具行為。CLI 可正常更新自身 OAuth 快取；此處的唯讀指 metadata 與模型工作內容，不承諾 CLI 完全零磁碟寫入。
- 所有原始 CLI 回覆只留在程序記憶體，stdout 只輸出固定欄位、布林與安全錯誤分類。成功優先判定，不掃成功的 usage metadata 猜測 quota 錯誤。正式失敗中的已知供應商代碼，例如 `usage_limit_reached`、`refresh_token_reused`，會保留；未知錯誤只給分類，不回傳原文。
- 每個引擎獨立輸出 `phase_passed`、`real_model_completed`、`recovery_passed` 及 `reason`。`complete=true` 僅表示**兩個 CLI** 的配對前後階段均成功且容器 runtime metadata 已改變；單獨 Claude 通過時可 exit 0，但雙引擎 `complete` 仍為 false。這不替代 app turn 或 Supervisor 操作證據。
- before phase、只有 metadata／status、缺憑證、合成 fixture、nonce 不符、quota、同一容器重跑或對錯 baseline 都不能完成恢復驗收。metadata 不比較 token bytes；OAuth 正常 refresh 可能改變檔案大小／時間。

## 必須互動時的最小登入步驟

現有登入已成立，**不需重新登入**。若原 CLI 確認登入失效，由帳號本人在 HA 容器的同一 `maus`／`HOME=/data` 環境使用原廠 CLI；授權網址、一次性代碼與登入結果只由本人操作，不貼進驗收報告。

1. Claude：執行 `claude auth login`，在 Anthropic 頁面選自己的 Claude 訂閱帳號，依 CLI 提示完成瀏覽器／貼碼流程。`/login` 也是官方互動入口。官方依據：[Claude authentication](https://code.claude.com/docs/en/authentication)、[CLI auth commands](https://code.claude.com/docs/en/cli-reference)。
2. Codex：無桌面的 HA 最方便用 `codex login --device-auth`，本人在瀏覽器完成一次性裝置授權。若帳號／workspace 尚未允許 device code，應由本人／管理員處理；本工作不更改現有帳號設定。官方依據：[Codex authentication](https://learn.chatgpt.com/docs/auth)，此頁為 `developers.openai.com/codex/auth` 的官方重新導向，說明 headless 裝置登入及既有登入自動 refresh。
3. 完成後由父代理重跑該引擎的前置真模型驗證。`usage_limit_reached` 應等待額度恢復，或由本人選擇並登入另一個已授權且有額度的帳號；不要用換 HOME／跨主機複製 session 規避限制。

固定上游也提供應用 UI：Settings → **Model providers and accounts** → Claude 的 **Sign in to Claude**，或 Codex 的 device-code 登入控制。`src/components/EngineBrowserSignIn.tsx`／`EngineSetup.tsx` 透過 `/api/instances/<id>/auth/start`、`auth/status?flowId=...`、`auth/complete` 完成；Claude completion 使用 `code`，Codex device flow 由原 CLI 輪詢。`server/routes/instances.ts:319–403` 與 `provider-auth-sessions.ts` 將 flow 綁定啟動它的管理員 session。這些是 app 原有 UI 包裝，不是原廠網站；本人授權仍在原廠流程完成。驗收腳本不呼叫這些寫入 API。

## 本地合成自測

```sh
node --check scripts/test-engine-auth-recovery.mjs
node --test scripts/test-engine-auth-recovery.test.mjs
git diff --check
```

fixture 測試不連網、不登入、不呼叫真模型；測試用不可讀的合成憑證檔、缺檔與站外 symlink、帳號／token／endpoint canary、錯誤分類、單引擎成功、錯誤 phase 與合成證據拒絕。自測中的成功封包是 parser 測試，報告的 synthetic evidence 永遠不能宣稱真模型或恢復驗收通過。

CLI parser／脫敏回歸 17 項與應用 helper 清理回歸 8 項通過；CI 會驗證這些合成情境，不連真實 HA 或模型。

## 不呼叫模型的 Codex 額度檢查

`scripts/check-codex-quota.cjs` 只在 `/data` 擁有者 `maus` 與既有外掛內執行，固定 GET `127.0.0.1:8799/api/plan-usage?refresh=1`。它使用已安裝上游的唯讀 usage 功能，不讀取／複製登入檔、不切帳號、不啟動模型 turn；應用端會刷新已配置 providers 的額度，腳本僅輸出 default Codex 的白名單欄位。未知視窗、缺少／重複帳號列及原始錯誤一律保守回 unknown，不輸出身分、方案、token 或錯誤原文。

11/22 08:17 台北的舊登入實機回 `query_ok=true`、`availability=limited`，週額度已用 100%、剩餘 0%，回報 reset 為 **2026-11-28 12:41:58 台北**。5 小時視窗未知。這是當時的額度查詢，並非模型驗收，也不代表下午新登入的目前狀態；新登入已有上述真實模型證據。新增 8 個合成 fixture 專門核對輸出遮密與保守判定，與實機證據分開記錄。
