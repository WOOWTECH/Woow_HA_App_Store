# 發布網站的獨立網址

rc.13 新增選填的 `published_url`，讓發布網站使用自己的瀏覽器來源。JavaScript module、相對路徑 JSON 和 `localStorage` 可正常使用；bot 與 HA 的管理站仍保持隔離。

## 配置

例如：

```yaml
public_url: https://bot.example.com
ingress_origin: https://ha.example.com
published_url: https://apps.example.com
```

三個欄位均不含路徑與結尾斜線。發布網址必須是 HTTPS，且主機名稱不能與 bot 或 HA 相同，也不能是它們的父／子網域；只改 port 不足以隔離 Cookie。

在反向代理新增 `apps.example.com` → `http://<實際外掛主機名稱>:8081`，保留原 bot → 8080 路由。8081 預設不對 HA 主機發布 port，CF connector 可走 add-on 網路的服務名稱；若改用其他代理，需依自己的網路提供相同轉送。此接法不要求使用 PaaS；現有 CF Web GUI／Security Access 使用者可在 PaaS 的路由管理新增同一條通道的第二個 hostname。

使用 Security Access 時，先確認方案至少有兩條路由的額度；新增發布網址也會計入路由數。額度不足時先維持 `published_url` 空白，不要覆蓋既有 bot 路由或先啟用無法連線的發布網址。

先核對路由與版本，再儲存新設定並重新啟動。發布網址本身供他人匿名開啟公開作品，不放 bot 管理員的互動登入頁；作品仍需在 bot 內設為公開，私有作品回 404。

## 既有作品

作品索引與檔案仍在 `/data/.woowtechbot-hosting`，不重建、不更換 site ID。新發布結果使用獨立網址；原 bot 網址與 HA Ingress 的 `/published/…` 會保留路徑及 query 轉送到它，故舊連結可繼續開啟。經 HA 側邊欄導覽時，發布作品在自己的來源載入。

瀏覽器草稿屬於發布網址的本機儲存；不是 HA 備份中的伺服器資料。不同瀏覽器、裝置或瀏覽器隱私政策可能有各自的儲存空間。要讓網站資料跨裝置同步，仍需網站本身的後端或匯出功能。

## 隔離

獨立入口只接受公開檔案的 GET／HEAD，不提供 `/api`、配對入口或 WebSocket；代理不轉送 Cookie、Authorization 或使用者偽造的 forwarding headers。發布 HTML 保留 sandbox，只有在已驗證的獨立主機名稱模式才允許自己的來源。bot 的公開與 Ingress 管理入口額外拒絕發布來源及 opaque origin 的請求；其他原生客戶端沿用應用既有授權檢查。

公開作品保留被其他網站嵌入的能力；管理站隔離依靠獨立來源與 API 授權，不靠限制誰能顯示公開作品。嵌入頁面與作品仍受瀏覽器跨來源邊界限制。管理站登入 Cookie 須保持 host-only；目前 OpenMausBot 的 session cookie 不設 Domain，實機驗收另檢查回應屬性而不記錄 token。

## 回復

清空 `published_url` 後重新啟動，回到原本同網址的 opaque sandbox 模式，原檔案與作品 ID 保留。這個模式只支援已驗證的基本 HTML／傳統 script；module、JSON 與瀏覽器儲存會再次受到限制。勿單獨拿掉 sandbox 來替代獨立網址。

`scripts/test-publication-browser.py` 是隔離 Chromium 回歸：真實 relay 與代理，應用／HA 上游為合成服務，不會連正式 HA、郵件或模型。真實安裝、CF、HA Ingress、重啟與資料保存必須另有驗收紀錄。
