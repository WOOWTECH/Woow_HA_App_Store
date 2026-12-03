# 離線 HAOS：合成 addon 原生冷備測試（尚未真機驗證）

此工具只供 **新建、可丟棄、完全隔離、純合成資料** 的 `dev-haos-pg17-lab-31c4b9/haos-pg17-offline`。不適用共享 HA、客戶資料或既有備份。生成器在本機離線建立一對隨機 128-bit nonce addon；target `backup: cold`，controller 不參與備份，兩者均不映射 `/share` 或 `/app_config`，不使用 host network、Docker socket、host PID 或對外 port。controller 的 Supervisor manager 權限很高，只可在確認完全隔離的測試 VM 使用。

**目前不能宣稱此 VM 可跑通。** 使用者已觀察到 Supervisor 2026.11.0 的 install 被 `internet_host` 阻擋，且 local build 需要 `docker:29.8.2-cli` 並使用 `--pull`。jobs 設定已重置。本工具不忽略 Supervisor conditions、不接網、不修改現有服務；若 install 仍被擋，停在這裡。下述 loopback registry 可避開 Supervisor local build 的 builder pull，但**不能解除 `internet_host` 條件**。Docker registry 協定、Supervisor 2026.11.0 API 及 CLI 參數尚未在該 VM 實測。

上游只讀研究基線為本機 Supervisor `0ba7dd2a68e95e2c59dba0513c7040018d997ba6`；實機版本並非該 commit 的已驗證對應。上游 `App.install` 選有 `image` 的 addon 時走 Docker pull；Docker daemon 的 `127.0.0.1` 是 HAOS guest 的 loopback，Supervisor 內自己的 loopback 則不是。其可選 manifest-fetch 預查嘗試 HTTPS，失敗可能退回 Docker pull；其他版本如不相容必須停止。job `/jobs/{id}` 有 `done`、`errors` 與 `child_jobs`，必須檢查所有層。partial backup 仍進入全域 FREEZE 並保存 repositories；它不證明 `/share` 或 `/app_config` 已備份。工具要求 mounts、registries、額外 repository、既有備份與其他已安裝 addon 皆為空／不存在才會提交。

## 安全前提與限制

1. 操作方須從 k3s 設定和 VM console **獨立核對**：這是指定全新 VM，沒有實體／虛擬網卡或可用外部路由，沒有共用磁碟、客戶資料、其他 addon、備份、設定密鑰或其他操作者。不得為實驗接網或調整 jobs 忽略條件。VM 標籤和隨機 nonce 是操作標記，**不是 VM 身分或網路隔離的密碼學證明**；controller 無法從 addon 自己驗證 guest 網卡或 host 掛載。無法證明時不要安裝／啟動。
2. console 以只讀方式核對本次版本、硬體網路與空間；不輸出 container 環境：

   ```sh
   ha supervisor info
   ip -o link show
   ip route show
   ip -6 route show
   df -h /mnt/data
   docker image inspect "$(docker inspect --format '{{.Image}}' homeassistant)" --format '{{json .RepoDigests}}'
   ```

   `homeassistant` 容器名稱或工具不存在即停止；輸出須由操作方確認沒有外部連線能力。Docker bridge/veth 不是證明 guest 無網卡。若沒有可用的、已快取且含 `python3` 的可信 Core image digest，停止。兩份 `docker save`、壓縮層、映像與備份可能需要數 GiB 額外空間；不夠就停止。
3. **不要 `docker commit hassio_cli`。** 上游 `supervisor/docker/cli.py` 將具有 host 權限的 `SUPERVISOR_TOKEN` 注入該容器環境；commit 可能把容器設定中的權杖寫入映像。以下以 `homeassistant` 的**映像 ID／可信 RepoDigest** 作基底，不複製正在運行容器的環境或可寫層；registry import 也拒絕映像 config 含 `SUPERVISOR_TOKEN` 或 `HASSIO_TOKEN`。這不保證映像檔案內容沒有其他秘密，須確認是乾淨官方預載映像。

## 本機生成（不接 VM）

將前述 console 只讀取得且確認本地快取的 `name@sha256:<64 hex>` 指給 `BASE_DIGEST`。以下只寫本機新私有目錄；保留輸出的 nonce、addon 名稱與檔案摘要。實際 Supervisor 版本應與實機相符。

```sh
umask 077
STAGE_DIR="$(mktemp -d /tmp/haos-cold-stage.XXXXXXXX)"
BASE_DIGEST='填入可信且已預載的 name@sha256:摘要'
python3 odoo18ce/tests/supervisor_native_lab/prepare.py \
  --parent "$STAGE_DIR" --image "$BASE_DIGEST" --supervisor-version 2026.11.0 \
  --vm-label dev-haos-pg17-lab-31c4b9/haos-pg17-offline
```

記下輸出的 `bundle` 和 `nonce`，並將下列 `BUNDLE` 設為該輸出的絕對路徑。以下 archive 位於 bundle 之外，不包含同目錄中的其他內容：

```sh
BUNDLE='/tmp/填入生成器輸出的完整bundle路徑'
NONCE='填入生成器輸出的32位小寫hex'
case "$NONCE" in *[!0-9a-f]*|'') exit 1;; esac
[ "${#NONCE}" -eq 32 ] || exit 1
tar -C "$BUNDLE" -cf "$STAGE_DIR/bundle.tar" registry.py \
  "pg17_cold_target_$NONCE" "pg17_cold_control_$NONCE"
sha256sum "$STAGE_DIR/bundle.tar"
tar -tvf "$STAGE_DIR/bundle.tar"
```

利用 console 可貼上的 base64 將**僅該 archive** 傳入 guest 的新私有目錄；傳前後比對 SHA-256，先用 `tar -tf`／`tar -tvf` 檢查只有生成器輸出的相對檔案且無 link，再解開。傳輸機制與此 VM 的 console 容量尚未驗證；不要附加網卡或共享客戶磁碟來傳輸。內容是合成程式，不能含 token。

## Guest console：離線映像與 registry（尚未真機驗證）

以下由操作方在確認隔離後執行，不是本次執行紀錄。假設 `LAB_DIR` 是 guest 新建的私有目錄，已解開 bundle 的 `registry.py` 與兩個 addon 目錄；填入生成器 nonce，並填入上述原樣 digest。每次使用新 nonce，若目錄、容器或 tag 已存在即停止，不能覆蓋既有物件。

```sh
set -eu
umask 077
LAB_DIR='/tmp/填入本次全新私有目錄'
NONCE='填入32位小寫hex'
BASE_DIGEST='填入前述可信 name@sha256:摘要'
case "$NONCE" in *[!0-9a-f]*|'') exit 1;; esac
[ "${#NONCE}" -eq 32 ] || exit 1
TARGET_DIR="$LAB_DIR/pg17_cold_target_$NONCE"
CONTROL_DIR="$LAB_DIR/pg17_cold_control_$NONCE"
TARGET_IMAGE="127.0.0.1:51831/pg17-target-$NONCE:1.0.0"
CONTROL_IMAGE="127.0.0.1:51831/pg17-control-$NONCE:1.0.0"
REG_CONTAINER="pg17-synthetic-registry-$NONCE"
docker image inspect "$BASE_DIGEST" >/dev/null
! docker image inspect "$TARGET_IMAGE" >/dev/null 2>&1
! docker image inspect "$CONTROL_IMAGE" >/dev/null 2>&1
! docker container inspect "$REG_CONTAINER" >/dev/null 2>&1
docker run --rm --network none --read-only --cap-drop ALL --entrypoint python3 \
  "$BASE_DIGEST" -c 'import sys; print(sys.version.split()[0])'
docker build --pull=false --network=none -t "$TARGET_IMAGE" "$TARGET_DIR"
docker build --pull=false --network=none -t "$CONTROL_IMAGE" "$CONTROL_DIR"
docker image save -o "$LAB_DIR/target.tar" "$TARGET_IMAGE"
docker image save -o "$LAB_DIR/control.tar" "$CONTROL_IMAGE"
docker run --rm --network none --read-only --cap-drop ALL \
  --mount "type=bind,source=$LAB_DIR,target=/work" --entrypoint python3 "$BASE_DIGEST" \
  /work/registry.py prepare --state-dir /work/registry --nonce "$NONCE" \
  --target-tar /work/target.tar --control-tar /work/control.tar
docker run -d --name "$REG_CONTAINER" --network host --read-only --cap-drop ALL \
  --security-opt no-new-privileges --mount "type=bind,source=$LAB_DIR/registry,target=/registry,readonly" \
  --mount "type=bind,source=$LAB_DIR/registry.py,target=/registry.py,readonly" \
  --entrypoint python3 "$BASE_DIGEST" /registry.py serve --state-dir /registry
docker pull "$TARGET_IMAGE"
docker pull "$CONTROL_IMAGE"
```

這個 Python registry 只讀、固定綁 `127.0.0.1:51831`，只提供本 nonce 的兩份 manifest／blob，沒有 push/delete；`--network host` 僅用於讓 Docker daemon 的 guest loopback 能連到它，VM 必須事先確認無外部 NIC。檢查 port 沒有先被占用；container 未成功啟動、Docker 拒絕 loopback HTTP、磁碟不足、pull 或 build 想要網路時立即停止。`docker build --pull=false` 能否使用實機 image digest、Python 路徑與 API 相容性均未驗證；registry 測試只用合成 Docker-save fixture，不是真 Docker pull。

## 提交備份與證據

僅當上述皆通過、Supervisor install conditions 原生通過時，操作方確認 local addon source 真正位置及兩個目標目錄均不存在，以 `mkdir` 專屬新目錄後才逐檔複製；不可覆蓋、不可以 `addons/local` 或任何 shared folder 作為**備份內容**。reload 會全域掃描 store，故必須仍符合全新 VM 前提。使用 `ha addons --help` 核對該版 CLI 後，僅安裝／啟動生成器輸出的 target、controller，先啟動 target，再以該版 CLI 設定 controller option `ack` 為 `DISPOSABLE_OFFLINE_VM_<nonce>` 並手動啟動 controller。未能從 console 安全設定 option 就停止；不得手工修改 Supervisor 認證或繞過 job 條件。

controller 再核對自身與 target 的精確 local slug、名稱、版本、started 狀態，且只允許兩個 addon、空備份、空 mounts／registry、無額外 repository，並要求 jobs 的 ignore conditions 為空。它在自身 `/data` 寫入不可覆寫 intent 並 fsync 後，只發一次以下 v1 請求：

```json
{"name":"synthetic-cold-<nonce>","filename":"synthetic-cold-<nonce>.tar","location":".local","addons":["local_pg17_cold_target_<nonce>"],"homeassistant":false,"folders":[],"background":false}
```

它必須取得新 slug、job id，立即寫入並同步 `backup-receipt.json`，確認 job 與子 job 已完成且無錯誤，備份 info 僅含 target、無 Core／folder／額外 repo，再確認 target 重啟日誌。重啟日誌只能證明兩次查詢之間發生重啟，須配合無其他操作者及實機 job 證據判讀，不能單獨證明重啟由備份引起。成功印 `SYNTHETIC_BACKUP_JOB_OK` 並保存 `backup-evidence.json`；這仍不是 restore 驗證，也未檢查 inner tar。Supervisor 可能在 archive 中有版本相關 metadata，不能假定天然無敏感內容。發生 timeout、進程死亡、未知 job、API 差異、失敗或條件不符時保留 intent／receipt／證據，**不重試、不刪除、不還原**。若在 receipt 同步前中斷，即使備份可能已完成也不一定有 slug 或 job id，須由操作方只讀調查。

工作樹檢查要求根節點的 UUID、工作名稱和 backup slug 與 receipt 相符；每個節點都必須有唯一的 32 位小寫十六進位 UUID、`done: true`、整數 `progress: 100`、空 `errors` 和明確的 `child_jobs` 陣列。樹最多 1024 個節點、深度最多 32，缺欄位、型別不符、循環、重複或超限都停止。這些嚴格格式目前由合成測試覆蓋，尚未確認每個目標 Supervisor 版本都以此格式回報子工作；不相容即停止，不放寬條件繼續。即使檢查通過，也只能說收到的樹符合條件，不能證明 Supervisor 沒有遺漏子工作、備份涵蓋所有依賴或可還原，更不能證明冷備份期間全部寫入者持續受控。此 lab controller 不在正式 add-on 中，也不能授權真實升級。

## 安全清理

成功後先從 console 收集並私下核對 controller 的 nonce、確切 target、backup slug、job id、版本及成功證據；不得輸出或保存 Supervisor token。最安全的清理是由操作方銷毀這台**確認專屬且可丟棄**的 VM。若 VM 必須保留，須逐項核對此 nonce 的 addon、backup 及 image 實際來源與 job 狀態，再由操作方使用該版 `ha addons --help`／`ha backups --help` 的精確單項操作；任何身份不確定均停止，無批次刪除。registry 可在核對名稱後僅停止／移除本次容器：

```sh
docker stop "$REG_CONTAINER"
docker rm "$REG_CONTAINER"
```

不得清理共用 image、其他備份或 addon；發現範圍外資料則保留現場。原生 restore、Odoo/PG 與正式升級並不在此工具範圍。

## 本機輕量測試

```sh
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider odoo18ce/tests/test_supervisor_native_lab.py
```

測試使用 API 替身及合成 Docker-save 內容，不接 HAOS、Docker daemon 或網路，不能當真機通過。
