# rc.13：HA 登入快取與發布網站相容性（2026-11-22）

原 `local_woowtechbot` 已由 rc.12 升至 **0.1.7-rc.13**。真正 CF 網址與 HA 側邊欄的登入／配對 `no-store` 已驗收；其後使用者核准路由方案升級，獨立發布網址也已啟用，module、JSON、瀏覽器草稿與外掛重啟保存已在安裝版通過，見[後續實機驗收](rc13-published-origin-live-acceptance.md)。

[機器可讀證據](validation/installed-ha-rc13-parity-20261122.json)分開保存 source、完整候選映像、安裝版與尚待完成的項目。程式 [PR #13](https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on/pull/13) 已合併，來源 `11315905346a8d392411b6118adea766f552c8bf`，merge `a56e29b6d17d6074844ac2924e895882e7b7eaf7`；push、PR 與 main CI 均成功。[私有 rc.13 預發行](https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on/releases/tag/v0.1.7-rc.13)保持 experimental，未改公開範圍。

## 映像與升級

| 證據 | 值 |
|---|---|
| OCI index | `sha256:2e3a69f0ed5b769e41bda81930191b26ff15ca03316cbb0aa77b41b919c82535` |
| linux/amd64 manifest | `sha256:3af371f42538bfcd527e46df20e2eb6e77ec45c2f4127652812af82d92599de6` |
| 實機 config digest | `sha256:fac87f596cfcd981bbc462c7cc34d82af04c08c916e799b239396d57cb09aa48` |
| 升級前 partial cold backup | `75fe94ff`，73,082,880 bytes，job done、零 errors |
| 執行狀態 | started／healthy、boot auto、Ingress 開啟、RestartCount 0、無 OOM |

外部 KubeVirt builder 沿用完全相同的 20 層工具基底，未在 HA 建置。工具實測 36／36、55 Python imports、OSS edition、兩個 CLI 版本、未配對與偽造 Ingress 拒絕均通過。完整映像的真正 hosting relay 分別跑舊模式與獨立發布來源模式，兩者的公開／模擬 Ingress、Office MIME、重啟保存、暫時 token 輪替與私有 API 拒絕均通過；新模式另檢查轉址、Origin 與 WebSocket 拒絕。這些候選測試不冒充真實 Supervisor／CF。

先按精確 amd64 manifest 拉取、核對 config digest，沿用既有 local registry 及 Supervisor update 路徑完成升級。更新提交後開始的 36 個監測點，HA 與 bot 均為 200；監測沒有涵蓋更新開始前全窗口，因此不宣稱零中斷。Supervisor 稍後未保留 update job；成功依據是實際版本、執行 digest 與健康，不捏造 job 完成紀錄。

原 bot 1、原 session 2、應用設定與資料格式、外掛 options 及三個 CF 1.1.3 通道的設定／運作狀態均保留。rc.12 映像、metadata 與既有含 Codex 登入的回復備份保留；本輪未執行 rc.13 還原或降版。

## 真實 CF 與 HA 側邊欄

`scripts/test-installed-auth-cache-live.py` 真正登入 HA、點側邊欄、由 Supervisor WebSocket 核對 rc.13／started。兩個入口各使用自己的單次配對碼與 Cookie；沒有攔截或替換回應，也未寄信。

| 實際操作 | CF | HA Ingress |
|---|---:|---:|
| 未登入讀 session | 403、no-store | 403、no-store |
| 兩種配對 API 的錯誤 Content-Type | 415、no-store | 415、no-store |
| 有效單次配對 | 200、no-store | 200、no-store |
| Cookie 登入讀 session | 200、no-store | 200、no-store |
| 登出 | 200、no-store | 200、no-store |
| 登出後再次讀 session | 403、no-store | 403、no-store |

Cookie 均確認 host-only、HttpOnly、Secure、SameSite=Lax；證據僅存屬性，不保存值。自己的兩個 app session 與 HA browser login 已撤銷，待用配對碼清空；原 session 保留。

## 模型與測試工具修正

升級後 Claude Haiku 與 Codex `gpt-6-luna` 各自完成真實訂閱 CLI nonce 回覆，以及應用內專用新 bot 的 nonce 回覆；每次應用回覆均以完整歷史核對，零工具事件、既有 bot 身分保留，自己的 bot 刪除。此為升級後可用性，不是額外的 rc.13 重啟／冷還原四階段測試。

Claude 應用測試首次失敗是舊測試工具要求 `toolScope.allow=[]`；固定的上游 `shared/tool-scope-support.ts` 明確要求該 adapter 保留 `native:*`。測試工具依契約調整，仍排除 MCP，並保留「一個精確回覆、零工具事件」的成功條件；沒有放寬產品授權程式或忽略工具事件。首次失敗與清理結果保留在證據中。

初次建置素材傳送亦因 umask 077 導致非 root 程序讀檔 EACCES；改用保留 Git 模式的 archive 重新建置後，全映像檢查通過。失敗映像未推送或安裝。第一次 GHCR push 的舊登入失效，改用隔離的授權登入成功；兩端臨時 registry 憑證均已刪除。

## 發布頁與剩餘條件

288 項程式回歸、8 項準備後驗證碼 relay 測試與 12 項真實 Chromium 隔離檢查通過。Chromium 使用真正 relay／edge、合成 HA／app 上游，涵蓋 module、相對 JSON、計算、編輯草稿、reload／新頁／瀏覽器程序重開保存、側邊欄與第三方 iframe、管理站隔離；原始碼驗證範圍見[獨立來源文件](published-origin.md)。

使用者核准後，Security Access 67 已升為三組月繳 TWD 600、用量 2／3，`published_url` 已設為 `https://apps.example.com`。真實 CF、HA 側邊欄、module／JSON、管理站隔離、瀏覽器程序重啟與外掛重啟保存均已通過，完整結果與清理見[獨立發布網址實機驗收](rc13-published-origin-live-acceptance.md)。此處需要的能力是獨立瀏覽器來源，不要求 PaaS；其他部署可使用自己的反向代理。

稍早 Android task 因停留舊 `paas-bot.example.com`、`waiting_on_phone` 而取消的紀錄保留。使用者重新提供 MCP 後，已實際從既存連線選到 `bot.example.com`、Connected，讀回 HA 專用未知回覆，完成原生 UI 真實收發與 Settings 背景返回；Android Chrome 的獨立發布頁 module、相對 JSON、計算及草稿 reload／新分頁保存亦已通過。見[rc.13 Android 實機續測](rc13-android-mika-live-acceptance.md)，不能把早先失敗當作目前仍未連到 HA。

原生 QR／通知點擊／行動網路、rc.13 整機重啟與完整災難還原仍未測；GitHub／GHCR 保持私有，公開分發須另有產品決定。
