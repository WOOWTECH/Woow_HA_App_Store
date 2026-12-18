# 透過 PaaS Security Access 連接 HA 外掛

woowtechbot 執行在 HA 主機。Cloudflared Web GUI 維持對外通道，PaaS Security Access 管理網址、訂閱與該通道的連結身分。HA 側邊欄繼續使用 Ingress；手機及獨立瀏覽器使用固定 HTTPS 網址。

## 設定步驟

1. 在自己的 PaaS 工作區開通 Security Access，新增指向 woowtechbot 的 HTTP 路由。這次驗證的原安裝主機名稱是 `local-woowtechbot`、對外服務 port 是 `8080`；其他安裝須使用其實際 add-on 主機名稱。
2. 使用 [Cloudflared Web GUI](https://github.com/WOOWTECH/Woow_ha_cf_tunnel_webgui) 的 PaaS 頁籤，取得授權短碼，在 PaaS 核准裝置，選擇工作區與 Security Access 服務。
3. 檢查路由與綁定預覽，再按「連結並啟用」。公開路由需要明確確認。連線後應顯示服務可用、通道 running、單一 connector、沒有綁定衝突。
4. 在 woowtechbot 的 HA 設定填入固定 `public_url`，例如 `https://bot.example.com`。`ingress_origin` 仍填 HA 自己的 origin。儲存並重新啟動外掛後，從 HA 側邊欄「瀏覽器配對」取得一次性外部連結；手機 App 使用「手機 App 配對」。
5. 在另一個未配對的瀏覽器開啟固定網址，完成配對後才可使用應用。Mailcow 尚未配置時也可使用這條配對流程。

已承載 HA／SSH 的通道不能直接改綁新服務。此次在同一主機使用獨立的 canonical CF add-on 實例，兩個既有 connector 都保留。各服務的訂閱與費用仍由 PaaS 計算，連結動作不會免除費用。

## 已驗證的配置

2026-11-21 使用 Cloudflared Web GUI `1.1.3`，從真實 HA 登入頁、側邊欄及 CF GUI 執行授權、選擇、預覽、確認、連結與重新啟動。PaaS 回讀顯示 binding claimed、connector 數量 1、無衝突，外部 HTTP probe 回 200。原來的 `1.0.3` 實例另更新至 `1.1.3` 並保留設定與備份；所有映像均為預建映像。

此配置使用公開 CF 路由及 woowtechbot 配對登入，沒有另啟用 Cloudflare Access 的互動式登入頁。未配對的 `/api/auth/session` 與 `/api/bots` 回 403；健康端點回 200。寄信 API 的 CF Service Auth 是公司端的另一項設定，不能以此通道連通結果推論 Mailcow 已能寄信。

## rc.12 安裝版對照（2026-11-22）

沿同一條實際連結完成 rc.11→rc.12 升級：CF Web GUI 仍是最新已發行的 1.1.3，Security Access 67 回讀 claimed、單一 connector、無衝突、通道 running。路由仍指向 `http://local-woowtechbot:8080`，沒有解除／重綁服務；三個既有 CF add-on 的 options SHA-256 全部未變。

公開模式應看 `service_ready=true`。`access_ready=false` 表示沒有啟用 Cloudflare Access 登入保護；本例 `public_routes` 包含 bot hostname、review ready 且 issues 空，不是服務斷線。應用本身仍要求配對／session。不要為了讓 access_ready 變 true，任意加上會攔住手機 bearer 的互動登入頁。

模型實際發布的同一份 HTML，經匿名 CF 與真正 HA Ingress 都以 SHA-256 核對原檔，GET／HEAD 保留 no-store、no-transform 及不含 allow-same-origin 的 sandbox。兩個瀏覽器入口計算皆正確、零網頁 JS 例外。配對管理頁也使用已安裝檔案完成真剪貼簿與兌換，不再是靜態替換。詳細[實機證據與限制](rc12-cf-live-acceptance.md)。
