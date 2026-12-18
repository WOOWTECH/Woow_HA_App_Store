# 商用交付驗證規則與範例

以下規則來自 [30 輪真實對話驗收](commercial30-acceptance.md)。用在有明確交付要求的對話；不會自動變更既有 bot 或使用者設定。

## 金額與結構化資料

提示範例：

> 以 Decimal 加總；最後 JSON schema 為 rows: integer、total: number。總額 399.5 必須是 `{"rows":3,"total":399.5}`，不可把 total 寫成字串。重新 parse 後檢查型別，勿只顯示「399.50」視為成功。

Excel 同時確認原公式與實際重算快取：`D5` 為 `=SUM(D2:D4)`，LibreOffice 重算後用 `openpyxl.load_workbook(..., data_only=True)` 讀到數字 680。貨幣格式只要求金額欄；數量欄不必有小數。

## 繁中 Office／PDF

提示範例：

> 複製一份工作簿，將中文 cell font 明確設 `Noto Sans TC`、清除 theme scheme，保留粗體、公式及數值格式。實際轉 PDF，核對 SKU、總額、頁數及 `pdffonts` 的 TC Regular／Bold；不要改原交付檔後宣稱它原本就正確。

Word 的 TOC 必須是真正欄位，再以 `docx-update-toc` 更新；PDF 要核對目錄、頁碼與章節。並行使用已包裝的 `soffice`，每個 process 有自己的 profile，所有 exit code 與產物都要檢查。

## 長回覆與檔案

固定測試樣板應寫明「每行僅編號改變，其餘逐字相同」，獨立檢查行數、連續編號、完整內容與結尾標記。看到完整結尾但內容被改寫，應記為內容契約失敗，不能直接歸因輸出截斷。大量正式資料優先交付檔案並核對大小／雜湊。

提示範例：

> 用 `attach_file` 的 `path` 參數附 PDF／DOCX／XLSX／PPTX／ZIP，不能只貼容器路徑。實際由公開登入入口下載，以 SHA-256 對照來源檔。ZIP 若以 `application/octet-stream` 交付，記錄實際 MIME；不可據此推定附件損壞。

## 互動網頁與問題卡

自架版網頁分享使用本外掛提供的 `publish_app`。`show_html` 是對話中的互動文件；只有實際發布工具回傳的 URL 才能作為公開成品連結。分別測試預設、修改與小數結果，再檢查 JS 例外與 CSP；畫面數字正確也不能掩蓋 console error。

問題卡須等待實際選項回覆，才能繼續。CLI 的等待狀態可能附上一輪 `.reply`；以當前 request ID、回合時間與後續模型訊息判斷完成。測試程式只能回答自己建立的無副作用測試題，不能延伸為替人核准付款、寄信或正式變更。

每次驗收保留首次失敗與補測兩份結果，列明真實模型、檔案、HTTP／瀏覽器證據及未測範圍；結束撤銷自己的 session 並刪除合成資源。
