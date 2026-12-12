# Changelog

## v5.9.3

Add-on 5.9.3；EMQX broker 5.8.9（不變）。

ngrok 對外連線改為必須驗證、走專用監聽埠。**有開 ngrok 的安裝請在升級前看完**：

- 開啟 ngrok 時，外掛另開一個只聽本機的 EMQX 監聽埠 `127.0.0.1:11883`（Dashboard 裡叫
  `tcp:ngrok`）給 ngrok 轉發，不再轉發區網的 1883。區網的監聽埠、EMQX 的授權規則與
  Home Assistant 的 MQTT 整合都不變；`EMQX_LISTENERS__TCP__DEFAULT__BIND` 也不再影響 ngrok。
- 經 ngrok 連入的用戶端一定要用 MQTT 帳密登入：專用監聽埠拒絕沒有帳號的用戶端；外掛開通道前
  會確認 EMQX 已啟用驗證（沒有帳號、帳密亂填的試連都被以帳密錯誤或未授權拒絕，也就是 MQTT 回應
  代碼 4、5；其他結果一律不開通道），通道開著時每 30 秒再確認一次，驗證被關掉時最遲在下一次確認
  （約 30 秒內）停止通道。還沒設定驗證的安裝，升級後通道會先停著、記錄檔說明原因；照說明文件
  「在 Dashboard 開啟 MQTT 驗證」設好後，不必重新啟動就會自動開通。
- 新選項「對外 MQTT 傳遞真實來源位址（PROXY protocol）」（`ngrok_proxy_protocol`，預設開）：
  EMQX 看得到每個 ngrok 用戶端的真實來源位址。ngrok 舊版（legacy）或免費帳號不允許
  PROXY protocol，記錄檔會顯示 `ERR_NGROK_9014`，需要升級 ngrok 方案；關閉這個選項時外掛不開通道。
- 公開網址改由 ngrok 服務在通道開通時印到記錄檔（拿掉另外的 ngrok-announce 服務）。

## v5.9.2

Add-on 5.9.2; EMQX broker 5.8.9 (unchanged).

- ngrok forwards the port EMQX's MQTT TCP listener actually binds. It used to
  forward 1883 always; with the listener moved through
  `EMQX_LISTENERS__TCP__DEFAULT__BIND` (for example to run next to the
  Mosquitto add-on, which keeps 1883) the tunnel would have published
  whatever else listens on 1883. Both `1885` and `ip:1885` forms are read;
  a value without a valid port leaves ngrok idle instead of falling back
  to 1883
- Docs: how to run EMQX next to the Mosquitto add-on (move the TCP listener
  to 1885 and turn off the SSL listener with two `env_vars`)

## v5.9.1

Add-on 5.9.1; EMQX broker 5.8.9 (the last Apache-2.0 open-source release;
5.9+ is the Business Source License enterprise edition and is not used).

- Add-on and broker versions are now stated separately everywhere
  (add-on 5.9.x ships EMQX 5.8.9)
- Erlang cookie: each installation now generates its own random cookie on
  first start and keeps it in `/data/emqx/node.cookie` (mode 600). It used to
  be the Home Assistant hostname, which anyone on the LAN could guess
- Node name is pinned in `/data/emqx/node.name`. Existing installations keep
  the node name their database already uses, so all data (users,
  authentication, ACL, rules) is kept; renaming the Home Assistant host no
  longer switches EMQX to an empty database. New installations use
  `emqx@127.0.0.1`
- The node name's host is mapped to 127.0.0.1 so `emqx ctl` keeps working
- The add-on log no longer prints `env_vars` values, only their names
- Add a Supervisor watchdog on `/api/v5/status`
- Build: EMQX and ngrok downloads retry on flaky networks, and are verified
  against pinned SHA-256 checksums before they are unpacked; a mismatch fails
  the build
- Build: ngrok is pinned to 3.39.11 (it used to follow the floating "stable"
  build)
- Build: `procps` is no longer pinned to a Debian point release, which broke
  local builds after a Debian 13 update
- Base image `ghcr.io/hassio-addons/debian-base` 9.2.0 → 9.5.0 (still Debian 13)
- CI: reject any EMQX other than 5.8.x and check that versions agree
- Docs: correct MQTT broker host names (`a0d7b954-emqx` is the community
  add-on's name and does not apply here), and warn about anonymous MQTT, the
  default Dashboard login and ngrok exposure
- Unchanged on purpose: anonymous MQTT access and the default Dashboard
  login `admin` / `public` behave as before

## v5.9.0

Add-on 5.9.0; EMQX broker **5.8.9** (unchanged). The "5.9.0" is the add-on
version only. It is not EMQX 5.9.0, which was never released as open source.

- Add built-in ngrok TCP tunnel for raw MQTT on port 1883
- Log the resolved public ngrok URL to the add-on log
- New options: `ngrok_enabled`, `ngrok_authtoken`, `ngrok_tcp_addr`
- MQTT-over-WebSocket (8083) remains out of scope (use Cloudflare Tunnel)

## v5.8.9

- Initial WOOWTECH fork of hassio-addons/addon-emqx
- EMQX v5.8.9
- Traditional Chinese translations and documentation
- WOOWTECH branding
