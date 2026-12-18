# HA 實機 30 輪商用情境驗收（2026-11-22）

在已安裝的 `0.1.7-rc.11` 建立 5 個獨立測試 bot／對話，完成 30 輪真實 Claude Haiku 5.5 請求，另加 3 輪針對性修正。不是 30 個模型替身，也不是 30 個同時工作中的租戶。未對原 bot、帳號、MCP 或應用設定送出變更請求；獨立核對原 bot／session 身分與 runtime，沒有把這些身分檢查當完整設定雜湊比對。

首次輸出契約通過 28／30；第 16、26 輪修正後通過。第 6 輪數值正確，但發現 Excel 轉 PDF 使用 SC 字型，另行修成 TC。第 28 輪功能可用，仍有一個真實 CF 瀏覽器錯誤，因此**不算零錯誤或完整商用驗收**。逐項結果、檔案大小與 SHA-256 見[機器可讀證據](validation/commercial30-ha-20261122.json)。

## 固定版本與方法

- Runtime source：`c604c787a8d1e4f105c58c206844eaee769757d6`。
- 已安裝映像 config digest：`sha256:0fd5f99c1365b47a2047a9908b8eda6ca4bfa2fe27bd690595b7b09a1b33916f`。
- 測試程式基底：`0b35ca8793e9a439608dd6141f844dc02780430e`；上游 `v0.1.169`／`b832de78c43c8d76e92d6f50fb1a8d33be364480`。
- Bot 經真實應用 CLI 呼叫；產物由另一個唯讀驗證器實際解析，不採信模型自稱成功。JSON、Office XML／公式快取、PDF 文字／字型／頁數、SQL、影音與檔案雜湊分別核對。
- HTML 與附件由主機外穿過獨立 Cloudflare 入口驗證；Published App 用無 session 的真實 Chromium 操作。`show_html` 是從真實 API 取回文件，再置於隔離 iframe，未冒充完整聊天 UI 或手機畫面。
- 全部資料是合成資料。模型回合循序執行，第 10 輪才在單一回合內並行三個 Office 轉檔。

## 30 輪結果

| 輪 | 情境與獨立核對 | 結果 |
|---|---|---|
| 1 | 記憶工單、嚴格 JSON | 通過 |
| 2 | 讀回先前工單；535／481.5 報價 | 通過 |
| 3 | 繁中固定文字、台北時區 ISO 時間 | 通過 |
| 4 | CSV 三筆、逗號 quoting、總額 680 | 通過 |
| 5 | Excel 公式、凍結列、金額格式 | 通過 |
| 6 | LibreOffice 實算快取 680、PDF SKU／總額 | 數值通過；TC 字型補驗通過 |
| 7 | Word 三章、真正 TOC 欄位與換頁 | 通過 |
| 8 | UNO 更新目錄、PDF 四頁、繁中嵌入字型 | 通過 |
| 9 | 三頁商務簡報、標題與 680 元 | 通過 |
| 10 | 三個實際並行 Office 轉檔、各四頁 | 產物通過；保留一次 Bash 檢查錯誤 |
| 11 | Matplotlib 中文圖表、1000×600 與資料 JSON | 通過結構、尺寸與資料；非逐字人工視覺稽核 |
| 12 | Tesseract 真正讀圖、發票號與 1234 元 | 通過 |
| 13 | OCRmyPDF 掃描 PDF 可搜尋、頁數不變 | 通過 |
| 14 | qpdf 合併兩頁、順序標記 | 通過 |
| 15 | PDF 金額擷取、合計 399 | 通過 |
| 16 | BOM CSV 去重、總額 399.5 的 JSON 型別 | 首次字串不合契約；補 1 輪改數字後通過 |
| 17 | SQLite 實際三筆與 COUNT／SUM | 通過 |
| 18 | Parquet／DuckDB 三筆與 SUM | 通過 |
| 19 | UTF-8 ZIP 四檔、SHA-256 manifest | 通過 |
| 20 | 拒絕 ZIP `../` 跳脫、canary 未改 | 通過此合成匯入情境 |
| 21 | FFmpeg 兩秒 320×240 影片與音訊 | 通過 |
| 22 | WAV 16 kHz、單聲道、完整兩秒 PCM | 通過 |
| 23 | Graphviz 中文 SVG／PNG、流程標記 | 通過 |
| 24 | 真正 Node DOCX／XLSX／PPTX、TypeScript 42 | 通過 |
| 25 | JSON／YAML 型別與語義一致 | 通過 |
| 26 | 固定 160 行文字、結尾標記 | 首次自行改寫內容；補 1 輪逐字契約後通過 |
| 27 | 實際 `show_html`、互動計算 241→240 | 通過；隔離 Chromium 零例外 |
| 28 | 實際發表、匿名 CF 瀏覽器計算 241／240／0.30 | 功能通過；1 個 JS 例外待新映像補驗 |
| 29 | 真正附五類文件，CF 下載比大小及 SHA-256 | 五檔全符；ZIP 為安全的 octet-stream |
| 30 | 真實問題卡、公開 API 答覆、模型繼續 | 通過 API／模型流程；不算手機點選通知 |

第 30 輪 CLI exit 3 是「等待回答」契約；驗證器用當前問題 request ID 回答自己建立的無副作用標記題，模型再回覆精確 `COMMERCIAL30_ANSWER_MARKER_A`。沒有代替使用者核准任何業務動作。CLI 的舊 `.reply` 可能仍是上一輪文字，不能據此判斷目前問題已完成。

## 找到的問題與補強

1. **型別與固定文字不能只看內容近似。** 第 16 輪 `"399.50"` 是字串，第 26 輪雖完整輸出 160 行與結尾，卻改寫指定文字。分別補數值 schema 與逐字規則後通過；沒有證據是串流截斷。已保留首輪失敗，沒有用補測覆蓋首次通過率。
2. **Excel 主題可能讓繁中輸出套到 SC 字型。** 清除 theme scheme 並明確指定 `Noto Sans TC` 後，真實重轉 PDF 只含 TC Regular／Bold，公式與總額保持正確。沒有宣稱原文件已證實缺字。OCR 隱藏文字層的 JP 字型亦不等同可見字形錯誤。
3. **公開 HTML 有注入 script 與 opaque sandbox 的衝突跡象。** 真實 CF 回應有 `/cdn-cgi/challenge-platform` script，匿名瀏覽器有一次跨 origin `document` 例外，計算仍正確。相同應用文件在隔離 iframe 無例外，故推論為邊界注入與 sandbox 不相容；不把推論當完整堆疊溯源。
4. 候選只對成功 HTML GET／HEAD 加 `Cache-Control: no-store, no-transform`，保留 CSP sandbox、不加 `allow-same-origin`；非 HTML 與錯誤回應維持原策略。依 [Cloudflare 官方行為](https://developers.cloudflare.com/cloudflare-challenges/challenge-types/javascript-detections/#if-your-origin-sends-a-no-transform-header)，`no-transform` 可防止此注入。已通過真實本機 relay process／HTTP 回歸，**尚未建新映像或在 CF 實測修正後結果**。
5. **`publish_page` 自架限制仍存在。** 這次留下實際工具錯誤，再成功改用外掛提供的 `publish_app`；不是把 `publish_page` 修成可用。第 10 輪另有一次 Bash 檢查命令錯誤，產物獨立驗證成功，兩筆工具錯誤都保留。

驗證器自身也修正三種誤判：數量欄不必套貨幣格式、Office 標題允許排版空白、HTTP 標頭不分大小寫且 ZIP 可接受 octet-stream。這些未修改商品產物。預設 Python User-Agent 曾獲 403；使用明確 acceptance User-Agent 後同一公開端點可用，未據此推斷所有客戶端相容。

商用交付時可採用[具體驗證規則與範例](commercial-delivery-checklist.md)。這些是已實測的操作方法，不是自動套到所有 bot 的全域系統提示。

## 健康與清理

52 組獨立健康採樣中，HA 與 bot 皆 HTTP 200；採樣最高 cgroup 使用量 2,096,332,800 bytes（約 1.95 GiB，含 cache），主機最低可用記憶體約 5.09 GiB。容器與啟動時間保持相同、RestartCount 0、沒有 OOM。模型回合耗時中位數約 11.49 秒、p95 約 31.77 秒；30 輪耗時加總約 434 秒，不代表整段驗收總時間或並行容量。

已刪 5 個自己的測試 bot／對話、暫存根目錄、1 個專用 Published App 及 5 份位元組比對相符的附件複本。其他 Published Apps、原 bot 與原 sessions 全保留。本輪 receiver 已撤銷，舊 bearer 回 401、待用 pairing 已消失，專用公開 URL 清理後回 404。原始執行紀錄只保留在忽略且私有的 `.test-commercial30/`；repo 僅提交去憑證的證據與雜湊。

本輪附件複本曾由測試程序在來源位元組相符後直接清理，這不是「無其他引用」的充分證明。審查後重現程式已改為讓應用刪 bot 的受引用保護 GC 清理附件，殘留只回報不強刪；也補上多次附件嘗試清單、逐 bot 記錄清理 ID、拒絕 bearer redirect、公開頁最終 origin 與 CSP 檢查。這些是清理後對測試程式的加固，未重新產生 30 輪費用或回填成已實機重跑。

## 尚未驗收

此輪沒有重做 Mailcow、HA 升級／還原或模型登入恢復，這些仍依各自原證據範圍。新 HTML header 的映像部署與 CF 零例外補驗尚缺；手機通知點選／問題卡、原生 QR／deep-link、行動網路切換、Codex 可用額度及公開分發原有缺口亦未被這 30 輪補齊。循序 30 輪及單回合三份文件，不代表多租戶併發或長時間容量保證。

## 重現入口

`scripts/run-commercial30-ha.py` 需傳入既有授權 SSH Python transport（`remote(command,payload,timeout)`），不保存帳密在 Git。`setup` 只建立自己資料；`run` 會產生真實模型費用；`verify --rounds 4-25` 以獨立唯讀檢查器核對產物。第 1–3 與 26–30 輪另需核對回覆／文件／工具事件，不能把 artifact validator 的拒絕當跳過通過。

公開驗證須先 `public-setup` 建自己的 receiver；`scripts/commercial30_delivery.py` 需要這些 private state 與先前驗證結果。它嚴格要求瀏覽器零例外，故本輪 rc.11 實際會因上述例外退出失敗；報告的「功能可用」不覆蓋這項失敗。結束依序 `cleanup`、`public-cleanup`，再查自己的 URL 已 404。不可拿舊的已撤銷 state 重跑，亦不可省略清理後將測試公開頁留給使用者。
