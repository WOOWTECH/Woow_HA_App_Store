# 驗收紀錄說明

本目錄放各版驗收的機器可讀紀錄，每份對應 `docs/` 裡的一份驗收文件。

## 示範名稱（2026-12-15 起）

公開前，紀錄與驗收文件中的真實主機名稱、客戶服務名稱與機器名稱已統一換成保留或示範名稱；結果、數值與結構沒有改動。同一個角色在所有檔案中使用同一個名稱：

| 角色 | 名稱 |
| --- | --- |
| bot（HA 外掛）的公開網址 | `https://bot.example.com` |
| Home Assistant 的公開網址 | `https://ha.example.com` |
| 獨立發布網站的網址 | `https://apps.example.com` |
| 部署在 PaaS 上的 bot | `paas-bot.example.com` |
| 手機當時保存的過期 PaaS 服務 | `old-paas-bot.example.com` |
| 專用 HA 測試機 | `ha-test.example.com`（文字中寫「專用 HA 測試機」） |
| PaaS 入口網站 | `paas.example.com` |
| 推播測試主機 | `push-test.example.com` |
| 建置主機 | 文字中寫「建置主機」，欄位值為 `build-host` |

`scripts/check-internal-names.py`（由 `scripts/check.sh` 執行）會擋下之後再度寫入內部主機名稱、家目錄路徑或機器暱稱。

## 雜湊

紀錄內的 SHA-256 記的是驗收當下的檔案。除了下面第一項，都不能拿來驗證現在的檔案：

- `installed-ha-rc9-20261121.json` 內六份證據檔（`ha-*-rc9-*.json`）的雜湊已在名稱改寫後重新計算，對得上現在的檔案。
- 腳本的雜湊（例如 `scripts/test-installed-ha-load.sh`、`scripts/test-phone-reconnect-live.mjs`）維持驗收當時的值，對應改寫前的提交 `d07fef7` 的版本；這些腳本已改成從環境變數取得來源。在此之前就有許多紀錄裡的程式雜湊與現行檔案不同，作法一致。

## 即時驗收腳本的來源設定

即時驗收腳本不再內建任何主機名稱：要測哪個 HA、bot 或發布網站，由呼叫者指定；沒設定時腳本會停下並說明怎麼設。

| 腳本 | 需要 |
| --- | --- |
| `test-installed-pairing-live.py`、`test_pr7_phone_manual_live.py`、`test_pr7_phone_manual_active_live.py`、`test_pr7_phone_manual_expiry_live.py` | `HA_ORIGIN`（HA 的來源） |
| `test-installed-auth-cache-live.py`、`test-installed-published-apps-live.py` | `HA_ORIGIN`、`BOT_ORIGIN`（bot 的公開來源） |
| `test-installed-published-origin-live.py` | `HA_ORIGIN`、`APPS_ORIGIN`（發布網站的來源）、`BOT_ORIGIN` |
| `test-ha-pairing-live.py` | `--origin`（HA）；`--mode production` 或 `--delete-published-app` 另需 `--public-origin` 或 `BOT_ORIGIN` |
| `run-commercial30-ha.py`（`public-setup`、`public-cleanup`）、`commercial30_delivery.py` | `BOT_ORIGIN` |
| `test-installed-ha-load.sh` | `HA_ORIGIN`、`PUBLIC_URL`（bot 的公開來源） |
| `test-phone-reconnect-live.mjs`、`test-phone-event-replay.mjs`（live 模式） | `BOT_ORIGIN`，必須是不含路徑、查詢與帳密的 https 來源；live 只會連這一個來源 |
| `test-company-relay.mjs`（`verify` 階段） | `COMPANY_RELAY_SENDER`（受測 Odoo 固定使用的寄件地址） |

來源一律不含結尾斜線與路徑，例如 `https://bot.example.com`。
