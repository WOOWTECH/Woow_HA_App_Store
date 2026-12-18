# HA rc.23 Android 推播驗收（2026-11-26 UTC）

原 HA 於 2026-11-27 升級 rc.24。這版只改伺服器名稱，應用層與 rc.23 相同；升級後原手機註冊 rev1 與 relay 綁定仍然有效。本安裝的 Android 推播自 **`0.1.7-rc.23`** 起啟用；[PR #31](https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on/pull/31) 已合併。這頁取代先前「rc.22／push OFF／rc.23 尚未部署」的候選狀態。時間均為 UTC，台北時間為隔日 11-27。公開機器證據見 [ha-android-fcm-20261127.json](validation/ha-android-fcm-20261127.json)。

## 原安裝與接線

21:36:37Z 唯讀核對：Supervisor 版本 `0.1.7-rc.23`、容器 healthy／restarts 0，公開 `/api/health` HTTP 200，未登入 `/api/auth/session` HTTP 403，均無 redirect。執行中應用版本 `0.1.169`，容器 image config ID 為 `sha256:cb83a8e7784ee4a1d04407e904a33d75a3bcd9d64f1a043cb97451795543fa31`。這是 config ID，不能當 OCI manifest digest，也不表示多架構或 Podman release 產物已發布。

rc.23 在既有 0008、0016、0017 後套用 PaaS 共用 `0018-android-push.patch`，SHA256 `f53bca4f04622d5718fc01f3fcc2b85c7c1de1931aae9be1a7ac0edffdae322a`。它提供 client session 裝置註冊、持久化通知佇列、撤銷與 relay 協定。新安裝 `android_push_enabled` 仍預設 `false`；啟用須設定該安裝專屬 credential 與 HTTPS relay。本 HA 使用自己的身份連到 `https://push-test.example.com/v1/android-push`，不共用 lab／Podman 身份；Google sender 私鑰不放在 HA，relay 使用 WIF。

共用修補的 Android push 12/12、HA 選項驗證 3/3、完整候選工具 36/36 及 PR 檢查已通過。它們是建置／服務端證據，真手機結果另列如下。原 HA 升級、配對後的 session 與 QA 資料沿用，這輪不重配、不撤銷原註冊。

## 手機版本與結果

手機由 Android 父代理唯一操作；HA 只操作自己的 QA API，PaaS 獨立讀取 relay。下表結果均包含手機通知實收及實際本文點擊，沒有用 relay ACK 代替手機收件。

| App 版本／來源 | 已完成範圍 | 對應事件 |
| --- | --- | --- |
| 3820 一般包，diagnostics=false | 背景人工 attention、程序不存在時 FCM 喚起、真模型自然完成 | `f7ff2583…`、`810540c3…`、`25a3d373…` |
| woow.21／3821 | 背景人工 attention；普通程序離線後恢復 WiFi，延後收到自然完成通知與新 marker | `c6cb2499…`、`d25bf5cf…` |
| woow.22／3822，source `9e0382d2` | 普通 Home 背景真模型自然完成 | `24d54265…` |
| woow.22／3822，source **`0a78edb2`** | 普通背景自然完成、冷程序人工 attention、普通程序離線恢復自然完成，三項均 PASS | `e6ca1bdd…`、`fec0157f…`、`66cd3a47…` |

修正版 `0a78edb2` 的已安裝 APK SHA256 為 `177b980a36b4d6099873149d0f684c421c926bf5b39587e4845462e71008ae05`，一般包、diagnostics=false。來源不同即分開驗收，即使 versionCode 都是 3822，也不挪用舊來源的結果。原簽章覆蓋更新及 firstInstallTime／原 profiles 保留由 Android 回報。此輪不是 App 內安裝路徑的重測，也不能宣稱先前 Play Protect 掃描阻擋已修復。

## 修正版三項交叉證據

**普通背景自然完成。** 唯一 sendId `fa731315-8781-4655-b18d-5966d5b70a2f`，正常 message API 21:22:04.369Z 接受，真 Codex `gpt-6.2-sol` 於 21:22:08.742Z 成功，答案精確 `android-qa-ha-0a78-fa731315`。原生 done／outbox 產生 finished 事件 `e6ca1bdd-9ab0-40f9-b26b-123bb1494b77`。Android 21:22:22.112153Z 實見精確 tag、results／SECRET 通知，展開群組點真正本文後到 HA QA bot／composer，畫面有精確 marker。HA 21:24:14.688Z posttap 與 PaaS 21:25:19.306Z sent／finished 指紋核對通過。

**程序不存在時的喚起。** Android 21:38:43.160769Z 確認 PID absent、stopped=false，持續監看；這是 stop-app，不是 force-stop。HA 唯一人工 attention 事件 `fec0157f-3a73-4f4d-a9d7-8938798c856c`，send 21:39:24.704Z／HTTP 200 exact ACK 21:39:25.541Z。AMS 顯示 Firebase receiver 在 21:39:24.940Z 啟動 PID 11718，落在 send／ACK 之間，未手動啟動 App。21:39:38.285599Z 手機有唯一精確 tag、attention／SECRET 及可見通知；點本文到原 HA QA bot／composer。HA 21:40:53.263Z posttap 與 PaaS 21:41:36.811Z sent／attention 指紋核對通過。這項沒有模型請求。

**普通程序離線恢復。** Android 21:43:38.089907Z 再次確認 Home、WiFi=0、mobile_data=0、default network=none。HA 只提交一次正常訊息，sendId `434ee058-906c-4f5f-9fa4-369194e4eac0`，API 21:44:04.627Z HTTP 202；真 provider 21:44:08.548Z 成功且答案精確 `android-qa-ha-0a78-434ee058`。原生 finished 事件 `66cd3a47-3b10-423d-bc85-27b2141d422f` 的期限為 21:54:08.557Z，relay 21:44:14.490Z 已 sent。Android 21:45:05.412176Z 實查仍無網路且該通知不存在，21:45:06.498489Z 只恢復 WiFi，21:45:25.316611Z 出現唯一完整 tag／results SECRET；21:45:41.443173Z 再確認 network 114、mobile_data=0。實際本文導到原 HA QA bot／composer，21:46Z 畫面看到精確新 marker。PaaS 21:45:24.509Z 獨立核對 sent／finished 六欄與 expiry 指紋；HA 21:47:03.059Z posttap 確認 seed、client live、原 registration rev1 及 outbox jobs0。這項是 WiFi 斷網恢復，不是 cold 或行動網路切換。

兩次自然完成都經正式訊息 API 與真 provider；未人工注入 notify／relay send／outbox，也未失敗重試。自然路徑的 ACK 由原生 outbox 清空、relay sent 與精確 binding 交叉佐證，沒有另擷取每筆 HTTP ACK 的毫秒時間。冷程序的人工事件則有直接 HTTP 狀態及 exact ACK 時間；兩種證據不混寫。

所有手機測試都是單一 seed，沒有 thread picker。完整 tag、QA 畫面／marker 與服務端 `bot.threadId` 能交叉核對目標；沒有另外讀取手機內部 selected-thread-ID，因此不宣稱獨立證明該內部值。最後原 client／service／registration rev1 均保留、outbox jobs0；所有後續事件與模型 HOLD，舊 ready 不可重用。

## 尚未通過的項目與已備材料

| 項目 | 現有證據與限制 | 下一次實測所需條件 |
| --- | --- | --- |
| 原生相機 QR 解碼、取消後未兌換 | 3820 已開啟 scanner UI；真鏡頭對外部 QR 解碼與 cancel-no-redemption 未驗。HA 舊入口使用 legacy deep link，不能直接當新 scanner 格式通過。 | 已備符合 scanner 契約的 `https://<HA origin>/pair#code=…` QR 本機產圖器，無真碼。需手機鏡頭實際對準另一個螢幕後，才產短效一次碼；分別驗取消不兌換與掃描後真配對。不得以 ADB 灌碼代替。 |
| WiFi／行動網路切換 | POCO SIM state `ABSENT,LOADED`，network.type `Unknown,Unknown`；曾 data-on／WiFi-off 仍無 default network。不是沒有 SIM 或硬體。 | 先建立可用行動數據並記錄原設定，再由手機控制者提供新 ready；目前 WiFi=1／mobile_data=0 已恢復。 |
| 真裝置 token 輪換、登出撤銷 | 隔離候選的合成 token 真 client logout→relay rev2 tombstone 已通過；不是手機 token 輪換或真手機登出驗收。 | 另有可丟棄 QA profile／專用 binding 及手機操作時段，避免破壞保留的登入。 |
| HA 原安裝真上游 LLM gateway | 目前 gateway disabled、無 upstream；現有 Codex 訂閱真推理已通過，兩者是不同路徑。 | 此安裝自己的授權上游設定。未借用其他服務的金鑰或更改共用模型帳號。 |

HA 的單次冷程序與離線執行材料已備：fresh-ready 檢查、唯一 coordination claim、提交前持久記錄、獨占鎖與不自動重試；觀測模式只讀既有 sendId／事件。12 項本機 ready 驗證、4 個嵌入式 JS 語法檢查與 4 項 QR 格式／渲染檢查通過，僅是材料檢查，不替代手機驗收。QR 與可用行動數據仍是實體條件；它們不是普通 direct update 發布的阻擋條件。Android 發布及其 CI head 由 Android 端管理，HA 這輪只補驗收文件，不更動其發行產物。

## 保留的候選撤銷證據

rc.23 隔離候選曾以真 client session 對 App API 註冊合成 token、取得 relay ACK，然後由同一 session 登出，後續裝置 API HTTP 401。PaaS 12:24:04Z 獨立確認註冊 `2a24dd7f-225d-4013-ac6c-aa6f460d480a` 為 rev2 tombstone、token 已移除、events0；未發 FCM。先前 `07a7d85b-3470-4416-8fa3-c163314122c8` 是人工補撤銷，不列為 App logout 通過。這些候選結果與原手機的真 FCM 結果分開保存。

2026-11-30 補測：已實作 HA QR 協定修正並完成隔離真後端／Chromium 解碼；HA 與 PaaS 的伺服器短效 token、CSV 往返也已有新實測。尚未部署或完成手機相機、FCM token 驗收，見 [本輪精確範圍](phone-qr-acceptance-20261130.md)。
