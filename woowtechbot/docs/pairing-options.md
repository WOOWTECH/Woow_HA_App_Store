# HA 首次登入與手機配對

`0.1.7-rc.4` 起已實作管理設定、瀏覽器配對、手機 App 配對三頁，參考使用者指定的 PaaS 預覽（內部連結，不公開）。此為 HA 獨立功能，不依賴 PaaS 發布。真實 HA、公司 Mailcow 收件匣與一次性驗證碼登入都已完成；原生手機 App 的已驗證項目與剩餘範圍見下方「手機連線」，整體範圍見 [驗收範圍](acceptance.md)。

## 第一次使用

1. 可選填 `ingress_origin`，與你開啟 HA 的網址相同，只含 scheme、host、port。0.1.9 起留空即可：外掛從每個 Ingress 請求的 Host（及瀏覽器送出的 Origin，必須同一主機）判斷 HA 網址，並向 hassio 內部網路上的 HA Core（先試 `http://homeassistant:8123`，不通再試 `http://homeassistant`）確認管理員身分。HA 自己以 SSL 憑證直接加密，或前面的反向代理會改寫主機名稱時，才需要填。
2. 可選填 `first_admin_email`。它只在首次尚無管理員時初始化，並記錄完成狀態；之後請在 woowtechbot 管理成員。清空 App 內的管理員名單或修改 HA 的初始信箱都不會再次套用。
3. 從 HA 側邊欄開啟外掛，進入「管理設定」。後端向 HA Core 查驗目前登入者是否為管理員。
4. 選「瀏覽器配對」→「產生配對碼」→「開啟並配對」。應用會顯示配對確認，完成後即進入 woowtechbot。
5. 需要其他裝置時，可回到 HA 入口下的 `/_woowtechbot/`，或使用應用原有的「設定 → 手機與裝置」。

配對碼十分鐘到期且只能使用一次。重新產生會先撤銷同一 HA 帳號、同一裝置類別的待用碼；取消不會撤銷已登入的 session，也不影響另一個 HA 帳號的待用碼。瀏覽器與手機各有一個待用碼。所有碼只在記憶體與授權畫面中暫存，不寫日誌或持久化儲存；到期、耗用或驗證失敗時畫面會清除。

## 手機連線

先設定 `public_url` 為手機可達的 woowtechbot 獨立入口，例如可信區網或 VPN 中的 `http://主機:18799`，或有 TLS 的反向代理網址。不能使用 HA Ingress 的臨時子路徑。

手機頁在本機將已設定的 `public_url` 與同一次短碼編成 `<public_url>/pair#code=…` QR；「開啟 App」按鈕仍使用原本的 `openmausbot://pair?...` deep link，並提供唯讀的「伺服器網址」與 12 字元「配對碼」、各自的複製按鈕；沒有把配對憑證交給第三方 QR 服務。網址只取 HA 外掛已設定的 `public_url`，前端要求完整 HTTP(S) origin，不接受相對網址、非根路徑、查詢或錨點，不採用 invite 內的地址。配對碼沿用同一次手機配對，移除顯示用連字號與空白、轉為大寫後，必須符合固定上游的 12 字元 alphabet（`23456789ABCDEFGHJKLMNPQRSTUVWXYZ`）；異常資料會拒絕並清除，不顯示或複製。不另外產生瀏覽器配對。未設定獨立入口時，手機配對按鈕會停用。

woowtech 手機掃描器的網頁 QR 目前要求 HTTPS，且必須與手機選定的服務同源。HTTP 區網入口仍可使用手動地址／配對碼或支援它的舊 App；不能把 HTTP QR 當成新版掃描器已支援。伺服器解碼與後端兌換測試不代表實體手機相機驗收。

MausBot 2.0 手動配對步驟：

1. 在 HA 手機頁按「產生手機配對」。
2. 在 App 的伺服器地址欄（提示 `cloud.example.com`），填入 HA 手機頁的「伺服器網址」。使用 woowtechbot 的獨立入口，不是 HA Ingress 網址，也不是 `openmausbot://pair?...`。
3. 將同一手機頁的 12 字元配對碼填入 App 的配對碼欄，再按「連線」（Connect）。

QR、deep link 與手動欄位共用同一次配對，只能兌換一次。到期、取消、服務回報已耗用或失去 HA 驗證時，前端會清空網址及配對碼，停用複製按鈕並清除 QR／deep link；頁面離開時也會清除。取消只撤銷待用配對，不會登出已登入裝置。切換為手動輸入不必重新產生配對碼。欄位不寫入日誌或瀏覽器儲存；已由使用者複製的系統剪貼簿內容不會由頁面自動清除。

2026-11-22 主線已在 Pixel Tablet／Android 16（SDK 36），使用官方 [Google Play MausBot](https://play.google.com/store/apps/details?id=com.openmausbot.companion) 2.0.0（20000，`com.openmausbot.companion`，安裝來源 `com.android.vending`）實測：原始 invite 無法啟用「連線」，且未顯示格式錯誤；將 HTTPS 伺服器網址填入伺服器地址欄（提示 `cloud.example.com`），並在配對碼欄填入同一次 12 字元碼即成功，原生聊天回覆正確測試 nonce，返回再開仍保留登入。這項觀察不能證明 App 已變更 link 協定或確認解析失敗根因。這次尚未驗證真實 QR 掃碼與 deep-link 啟動；背景、鎖屏及手機生命週期另由主線驗收。本次新增的 HA 手動欄位仍須整合部署後驗收；本機合成 UI／portal 測試不算手機實機通過。

瀏覽器「開啟並配對」留在 HA iframe；複製連結優先使用已設定的獨立入口。沒有獨立入口時，複製出的 HA 連結仍需要在另一個瀏覽器先登入同一台 HA，亦可改用配對碼。

11/22 後續已用隔離 HA 管理員，在真後端驗證新欄位的產碼、真正剪貼簿、取消後舊碼拒絕、兌換後清除與手機尺寸；PR #7 已合併，實機映像仍為 rc.11。詳見[配對頁真 HA 整合](pairing-ui-live-acceptance.md)。Android 的通知與背景連線設定另外見[通知指南](android-notifications.md)，不需要填寄信欄位。

## 管理員授權

Ingress 只接收 Supervisor 位址的流量，並驗證設定的 Host／Origin／Ingress prefix。取碼 API 另要求同源請求、自訂操作標頭及目前 HA 使用者的短效 access token；後端連到固定 `ingress_origin`（留空時依序是內部固定的 `http://homeassistant:8123`、`http://homeassistant`，絕不取自請求）的 Core WebSocket，以 `auth/current_user.is_admin` 判斷，每次請求重新查驗。沒有 `ingress_origin` 時，Host 與 Origin 不需事先設定，但 Origin 仍必須與 Host 同一主機，寫入類請求一定要帶 Origin，Ingress 頁面的 frame-ancestors 改為 `'self'`。

不依據 `panel_admin`、前端 `hass.user` 或外來 `X-Remote-User-*` 標頭授予權限。獨立 8080 入口不能使用管理員取碼 API；HA 權杖也不會轉送進 OpenMausBot。沒有新增 Supervisor／Home Assistant API 服務權杖權限。HA 無法連線、權杖已撤銷或非管理員皆拒絕取碼。

前端從同源 HA 的 `home-assistant.hass.auth` 取得權杖；使用其 `expired`／`refreshAccessToken()`，不額外保存 refresh token。這個前端橋接已在 Core 2026.10.1 的真實瀏覽器查驗；其他版本若橋接不可用會顯示需從 HA 側邊欄重新登入，不會降低權限要求。

官方依據：[HA Auth client](https://github.com/home-assistant/home-assistant-js-websocket/blob/master/lib/auth.ts)、[Core 驗證 API](https://github.com/home-assistant/core/blob/2026.10.1/homeassistant/components/auth/__init__.py)、[Ingress](https://contributors.home-assistant.io/apps/guides/ingress/)、[選項 schema](https://contributors.home-assistant.io/apps/guides/options/)。

## Email 與寄信

管理員 email 是收件身分，寄件人依使用者要求使用 woowtech Odoo prod 的名義，透過 Mailcow。外掛不搬用 SMTP 密碼，亦不需要擴大 HA 對 Mailcow 的網路規則；它只呼叫受控的公司代寄 API。

rc.6 新增 HA 選項 `signin_relay_url`／`signin_relay_token`，對應公司代寄端的固定 HTTPS 登入信端點與專屬權杖。外掛只送收件人、一次性代碼和來源提示；寄件身分及信件內容由公司代寄端決定。HA 專用權杖格式為 `wtbha1.<小寫 UUID>.<43 字元 base64url 隨機值>`；既有客戶端的 `wtb1.<小寫 UUID>.<43 字元 base64url 隨機值>` 仍相容。它只授權固定的一次性驗證碼郵件代寄，不能用來登入 SMTP 或取得 Home Assistant 存取權。測試模式的收件者允許清單由後端執行，HA 用戶端不自行判斷允許對象。權杖不能借用其他服務的權杖；本台 HA 已使用專用憑證與登記主機完成受控收件者驗收。

當且僅當這個固定 API path 受 Cloudflare Access Service Auth 保護時，可再成對填入 `signin_access_client_id`／`signin_access_client_secret`。外掛會在同一個 server-side POST 分別送出 `CF-Access-Client-Id`、`CF-Access-Client-Secret` 與原有的 Odoo `Authorization: Bearer`；任一 CF 欄位缺漏、relay 本身未完整設定、含 CR/LF 或超長都會 fail closed。CF credential 不限定舊式 64 hex，以兼容新舊格式，但只接受有界限的 header-safe 文字。

CF Service Token 只證明機器可通過限定 path 的邊界，不能拿 Odoo token 代替，也不能關閉 origin 的 HA client、收件 allowlist、到期／撤銷及 rate limit。fetch 固定不跟 redirect；即使 Access 登入頁最後回 200 HTML 也不算 API 成功。relay token、CF Client ID/Secret 都列為 server-only credential，不會進入 bot shell 或 caller 環境。實際 HA 路徑不需要 Service Auth；專用 relay token 已經由公開 API 完成驗收，選填的 CF 欄位保留給未來精確 path 受 Access 保護的部署。

尚無寄信連線時，管理頁顯示未設定，email start／verify 明確回 503；仍可使用 HA 管理員配對。子程序固定 `OMB_CONTROL_PLANE_URL` 為空，禁止寄信缺省時回到上游帳號服務。已設定狀態只代表有連線設定，不能證明送達。部分設定、非 HTTPS、錯誤端點、不合法權杖或不完整 Service Auth 會在啟動／送信前明確拒絕，錯誤與日誌不包含輸入的秘密。代寄拒收、逾時或轉址不會退回其他寄信方式。

Mailcow 端到端已完成：公司端回報 SMTP `sent`，真實收件匣收到八碼驗證碼，公開入口簽發管理員 session，登出成功，原碼重用回 401。HA 初始化不使用永久 `OMB_SIGNIN_EMAILS`，避免每次啟動覆寫應用內的管理員清單。
