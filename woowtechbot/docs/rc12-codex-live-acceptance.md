# rc.12 Codex 真實登入與恢復驗收

2026-11-22，使用者完成 HA 內官方裝置登入後，原 `local_woowtechbot` 的 **Codex CLI 與應用回覆、Supervisor 重啟、partial cold restore 均通過**。沒有複製其他主機的登入檔。這補上 Codex 的缺口；整體商用驗收仍有原生手機與分發項目。

[機器可讀證據](validation/installed-ha-codex-rc12-20261122.json)保留實際階段結果、Supervisor 工作、保存檢查與失敗分類；不包含帳號身分、裝置登入碼、token 或憑證內容。

## 版本與實機結果

- 外掛 `0.1.7-rc.12`，映像來源 `511eaf8ecaff0605cc92d1416b87424fd19bde60`。
- 實機 image config digest：`sha256:9cb3bbde125c24bbd504c8505fd85f29935bb1c5a4374c7f0bf4af9bcf3cd00e`。
- Codex CLI `0.170.0`，預設 `codex` instance，真實模型 `gpt-6-luna`。
- 此次只修改驗收腳本與紀錄，沒有換映像或在 HA 建置。

| 階段 | CLI 真實模型 | woowtechbot 應用 |
| --- | --- | --- |
| 重啟前 | ChatGPT subscription、exit 0、精確隨機字串 | 新建專用 bot，真回覆精確符合、exit 0 |
| Supervisor 重啟後 | baseline 有效、runtime 已更換、recovery passed | 真回覆再次符合，不需重登 |
| 冷備份／還原前 | 獨立 `before-restore` baseline 通過 | 沿用上列成功的應用結果，沒有額外 before-restore app turn |
| Supervisor 冷還原後 | baseline 有效、runtime 已更換、recovery passed | 真回覆符合，完整歷史 `hasMore=false`、零工具事件 |

CLI 四階段均有正式完成事件與精確 nonce，沒有工具行為。應用三階段都刪除自己的 bot，再核對原 bot IDs。Codex 不能移除原生工具類別，因此測試選擇 `native:*`、排除 MCP；「沒有工具事件」來自訊息歷史檢查，不把設定意圖當觀測結果。

CLI 報告的 `complete=false`、`all_engines_passed=false` 仍原樣保留，因為本輪只選 Codex，沒有同時重測 Claude。`supervisor_action_verified=false` 亦不回填，實際操作由外部 Supervisor 與容器紀錄佐證。Claude 的 rc.11 結果仍在[模型恢復紀錄](engine-auth-recovery.md)，不冒充 rc.12 重測。

## 真正重啟、備份與還原

Supervisor restart API 成功，容器 ID、啟動時間與 CLI runtime fingerprint 確實更換。新冷備份 **`9dbdbf9d`** 為 **73,072,640 bytes**，只包含這個外掛，沒有 HA Core 或其他 folders。建立工作 `4ef53c38df1240a0a0d9ec72869941e0` 與還原工作 `42753b37d7fa492cb13d55c5c2c5e288` 均 `done=true`、零 errors。

備份後刻意改掉自己的 marker，還原後讀到備份前內容。這份備份包含使用者剛完成的新 Codex 登入，沒有還原舊帳號備份。既有 1 個 bot、2 個 session、應用設定 SHA-256 及外掛 options 保持相同；三個 CF 通道的 options 在還原前後一致，均 started。最後外掛 healthy、boot auto、Ingress 開啟、RestartCount 0、無 OOM。

觀測冷備份／還原期間共 92 組健康採樣：HA 92 次為 200，bot 83 次 200、9 次 502。監測在明確的 restart 完成後才開始，不宣稱涵蓋該次重啟，也不稱冷備份／還原無中斷。本次沒有重做整台主機重啟、Mailcow、Odoo 或 CF GUI 的全部互動。

自己的 bot、marker、容器暫存與已完成登入的私人工作紀錄已清理，新登入保留。還原後登入檔 mode 為 0644，但 `/data` 與 `.codex` 都維持 0700；已將該登入檔收回 0600，未讀取其內容。新備份及五份既有回復點保留。

## 首次失敗與驗收腳本修正

1. 首三次應用檢查使用空工具清單，Codex 在送出模型請求前拒絕：原生工具選擇不受支援，必須保留 `native:*`。這是驗收設定錯誤，沒有因此改動使用者 bot。
2. `openmausbot run` 建立新的 task thread，原腳本查初始 thread；已改查 CLI 回傳且屬於新 bot 的 thread。
3. CLI 成功契約是 `status=settled`、`state=completed`、`ok=true`、`exitCode=0`。兩次已成功的模型回合因腳本誤判狀態而未計入通過，原結果保留；修正後重新執行通過。
4. 獨立審查指出單頁歷史不能保證沒有較早的工具事件，已加 `hasMore=false` 與數字時間戳檢查。這個完整歷史守線是在重啟檢查之後加入，並於還原後真正執行，不回填成先前已執行。

應用驗收腳本 14 個合成回歸情境及完整 `scripts/check.sh` 均通過；該檢查的 Node TAP 分組共 276 項，零失敗、零 skip。這些是測試工具／來源檢查，實機結論依上面的真實模型及 Supervisor 結果。

## Android 的實際阻礙

依使用者要求，確實呼叫 `mika_unlock_device` 一次。回覆 `credential_configured=true`，同時 `status=attempt_blocked`、`device_locked=true`、`ready=false`；沒有連續重試或繞過。工具說明要求曾失敗的憑證嘗試須在裝置端重新設定後才會解除封鎖。

最近一次 Mika task 另回報自身模型 `usage_limit_reached`，這與 HA 內已恢復的 Codex 是不同登入。本輪沒有新增原生 App 通過項。仍待原生 QR／deep-link、通知點擊與問題選項、鎖定後自動回原對話及 FCM；平板沒有行動網路硬體，不能冒稱已測 cellular handoff。公開 repo／GHCR 範圍及對應分發驗收亦仍待產品決定。
