# aarch64（Raspberry Pi 等 arm64 主機）

**狀態（2026-12-07）：已合併進 main，尚未正式發布。** 兩種映像都已在真正的 arm64 建置機（GitHub 的 `ubuntu-24.04-arm`）上建出並通過驗證，並以**測試標籤**發布到 GHCR，套件已於 2026-12-07 改為**公開**（見「發布」）。在一台 Raspberry Pi 5（HAOS）上：精簡版先用等效組裝的映像驗證了 Supervisor 安裝、啟動、重啟與冷備份，發布出去的那份也由 Supervisor 安裝並啟動成功（`healthy`）；**完整版（發布出去的那份映像）通過全部工具層與執行期測試**。真模型對話與 HA 側邊欄畫面兩種都還沒驗證。這份文件記錄做了什麼、少了什麼、哪些事實已查證、哪些沒有。

## 兩種映像

外掛清單現在宣告 `arch: [amd64, aarch64]`，aarch64 的映像名是 `ghcr.io/woowtech/aarch64-woowtechbot`。

| | amd64（原本） | aarch64 完整版 | aarch64 精簡版（Lite） |
| --- | --- | --- | --- |
| 建置檔 | `Dockerfile` | `Dockerfile.aarch64` | `Dockerfile.aarch64-lite` |
| 建置指令 | `bash scripts/build.sh` | `OMB_ARCH=aarch64 bash scripts/build.sh` | `OMB_ARCH=aarch64 OMB_VARIANT=lite bash scripts/build.sh` |
| 伺服器、介面、瀏覽器、Claude Code／Codex | 有 | 有（上游 arm64 映像；瀏覽器用 Debian Chromium） | 同左 |
| 外掛層（配對、Ingress、發布網址、MCP 閘道、手機推播等） | 有 | 有 | 有 |
| 文件／資料工具層（PDF／Office 讀寫、OCR、文件與影片產生、espeak-ng） | 有 | 有（`toolchain/aarch64/`） | **沒有** |
| 映像大小（CI 的 `docker images`） | — | 6.85 GB | 2.12 GB |

三個 Dockerfile 的外掛層（從 `RUN groupadd` 起）由 `scripts/test-dockerfile-parity.py` 保持一致，只允許 `io.hass.arch` 標籤與 espeak-ng 資料的多架構目錄不同。

## 完整版的工具層怎麼來

工具層在 amd64 是人工提供、經審核的離線素材包（`toolchain/vendor/`）。aarch64 的同一份素材改成**可從公開來源重建**，並逐檔核對雜湊：

- `toolchain/aarch64/locks/conda-explicit.txt`：318 個 conda-forge `linux-aarch64`／`noarch` 套件（含 md5）。以 amd64 鎖定檔的 322 個套件為準、**版本全部相同**，只有 7 個 Intel 專用套件（`intel-gmmlib`、`intel-media-driver`、`level-zero`、`libopenvino-intel-cpu／gpu／npu-plugin`、`libvpl`）在 aarch64 不存在而拿掉，並補上 3 個 Arm 對應（`ld_impl_linux-aarch64`、`libopenvino-arm-cpu-plugin`、`libpkgconf`）。
- `toolchain/aarch64/locks/requirements-hashed.txt`：125 個 Python 套件。124 個是 cp312 的 aarch64／abi3／純 Python wheel（其中 93 個純 Python wheel 的雜湊與 amd64 鎖定檔相同）；`black` 與 `magika` 在 aarch64 沒有編譯版而退回純 Python 版；`jieba` 在 PyPI 只有原始碼包，改由雜湊鎖定的 sdist 安裝（`pip --no-build-isolation`）。
- `toolchain/aarch64/locks/SHA256SUMS` 與 `sources.json`：139 個素材檔，每個都有釘住的公開來源（LibreOffice 另有官方封存處備援）：PyPI、micromamba `2.10.0-0` 與 LibreOffice `26.2.7` 的 aarch64 發行檔（與 amd64 同版本）、`tessdata_best` 與 `google/fonts` 的固定 commit。與 CPU 無關的檔案（字型、語言資料、npm 鎖定檔）與 amd64 素材包是同樣的位元組。
- `python3 toolchain/scripts/fetch-vendor.py --arch aarch64` 把它們組成 `toolchain/vendor-aarch64/`（約 640 MB，實測 74 秒），任何雜湊不符的檔案會被刪除並中止。`scripts/test-fetch-vendor.py` 測這支腳本與鎖定檔彼此一致。
- `toolchain/Dockerfile.aarch64` 與 `toolchain/scripts/validate-inputs-aarch64.sh` 對應 amd64 的同名檔案。

## 驗證

**GitHub 的 arm64 執行器（`.github/workflows/aarch64-image.yml`，不發布）：** 完整版建置約 6 分鐘、驗證約 1 分鐘；精簡版約 2 分鐘。完整版通過：

- `smoke.sh`：Word 轉 PDF 再取文字、Node 函式庫。
- `portability.sh`：LibreOffice 並行轉檔、目錄更新、字型對應。polars 的「模擬沒有 AVX 的 x86 CPU」一段只在 x86 有意義，在 aarch64 略過（執行階段選擇與 DataFrame 運算照跑）。
- `sandbox-verify-tools.sh`：**36 項全過**，含繁中圖表、PDF 字型內嵌、LibreOffice 重算、繁中 OCR、FFmpeg、Ghostscript、OCRmyPDF、WeasyPrint、pandoc、OpenCC、jieba、duckdb、uv、Node 函式庫與 tsx。
- 執行期斷言：配對與登出、公開邊界 403、Ingress 邊界 403、`edition=oss`、`claude`／`codex` 版本。
- 文件交付：csv、docx、html、mp4、pdf、png、pptx、svg、xlsx、zip 十種格式都能產生並附上。

**Raspberry Pi 5 實測（2026-12-07，精簡版）：** 機器是 Raspberry Pi 5 Model B、4 GB、HAOS 核心 6.12.75（`CONFIG_ARM64_VA_BITS_39=y`，使用者位址空間 512 GiB）、Supervisor 2026.12.0。映像是等效組裝（上游 arm64 映像＋在 x86 編的 `dist`／`dist-server`／`skills`＋引擎 CLI＋未修改的 `Dockerfile.aarch64-lite`）；之後 CI 用真正的 `scripts/build.sh` 建出的 Lite 通過同樣的執行期斷言。

| 項目 | 結果 |
| --- | --- |
| 上游 arm64 映像在該核心啟動 | 5 秒內健康；介面、DuckDB、機器人瀏覽器（Chromium 156）正常 |
| Claude Code 2.1.327（Bun 單檔）、Codex 0.170.0 | `--version` 成功（Antigravity 的 tcmalloc 位址空間問題沒有出現在它們身上） |
| Supervisor 安裝（預建映像）、啟動 | 成功；`healthy`；網路 `hassio`、AppArmor `docker-default`、非特權；無 AppArmor 拒絕、OOM、segfault |
| 重啟 | 11 秒後恢復，`/data` 保留 |
| 冷備份（只含此外掛） | 7 秒、2.86 MB；預建映像不進備份 |
| 記憶體 | 閒置約 183–442 MiB；開一個機器人瀏覽器分頁約多 195 MiB |
| 磁碟 | 精簡版在該 Pi 的 docker 顯示 3.17 GB（CI 的數字是 2.12 GB，約 1.5 倍） |

在這台 Pi 上 Supervisor 自己的本機建置走不通（它的 `docker build` 在 Supervisor 容器的網路裡解析不到 ghcr.io，且一律強制向登錄服務查底層映像），所以本機外掛安裝改走「預建映像」路徑：在 Pi 上開一個只綁 127.0.0.1 的臨時 registry，外掛設定用 `image: localhost:5000/…`。這也是使用者實際安裝的路徑。

## 完整版在 Pi 5 上的實測（2026-12-07）

映像是發布到 GHCR 的那一份（`0.1.7-rc.31-test.1`，摘要 `sha256:11f59d79ed0e…`），不是等效組裝；在 Pi 上載入後摘要相同。機器同上：Raspberry Pi 5 Model B、4 GB、HAOS 核心 6.12.75（39 位元位址空間）、Supervisor 2026.12.0，HA 與其他 10 個容器照常執行。

| 項目 | 結果 |
| --- | --- |
| 下載與載入 | 壓縮 2.65 GB，約 10 分鐘（約 3–8 MB/s）下載、約 25 分鐘解開；可用磁碟從 11.9 GB 降到 2.9 GB（約 9 GB） |
| `smoke.sh`（Word 轉 PDF 再取文字、Node 函式庫） | 通過，5 秒 |
| `portability.sh`（LibreOffice 並行轉檔、目錄更新、字型對應） | 通過，10 秒 |
| `sandbox-verify-tools.sh` | **36 項全過**，39 秒 |
| 執行期斷言 | 全過：`healthy`、`edition=oss`、公開邊界 403、Ingress 邊界 403、`claude` 2.1.327、`codex` 0.170.0 |
| 文件產生與交付（csv、docx、html、mp4、pdf、png、pptx、svg、xlsx、zip） | 全過；含旁白影片的「完整」模式 23 秒 |
| 記憶體（cgroup 峰值，含檔案快取） | 執行中的外掛容器在斷言與文件煙霧測試期間 939 MiB；`portability.sh` 458 MiB；`sandbox-verify-tools.sh` 661 MiB（容器上限都是 2 GB） |
| 核心訊息 | 沒有 OOM、segfault 或 AppArmor 拒絕 |

測試前提：.34 原本只剩 8.4 GB，裝不下，所以經使用者同意清掉 Docker 的建置快取（約 4.3 GB，只是舊的建置暫存），並過程中以低於 1 GB 就停止的看守監控；測完移除完整版映像，磁碟回到約 11.9 GB。**完整版是用 `docker run` 跑的，沒有經由 Supervisor 安裝**（Supervisor 整合已由精簡版驗證，兩者外掛層相同）。

## 大小與 Pi 的容量

- 完整版映像在 CI 是 6.85 GB（工具層約 4.7 GB）；**在 Pi 上實測佔用約 9 GB**（壓縮映像 2.65 GB 加解開的內容），下載與解開需要的暫存空間也在這個數字裡。所以完整版要在磁碟至少約 12 GB 可用的 Pi 上安裝，建議 20 GB 以上，才不會讓 HA 的資料庫與日誌失去空間。
- 測試用的 Pi 5 原本只剩 8.4 GB，裝不下完整版（清掉約 4.3 GB 建置快取後才裝得下，且只剩 2.9 GB）；它適合精簡版。記憶體 4 GB 跑得動測試，建議 8 GB。
- 工具層平時不佔記憶體（LibreOffice、ffmpeg 等只在被呼叫時啟動）；上面是單一測試期間的峰值。多個對話同時進行時的用量沒有在 Pi 上量過。

## 發布（手動，GHCR）

`.github/workflows/image-publish.yml` 是唯一會把映像（amd64 或 aarch64，由 `arch` 輸入選擇）推到 GHCR 的流程：只能手動啟動、只能從預設分支、`confirm` 欄位不是 `PUBLISH` 時只建置與驗證（乾跑，不推）。

- 目標映像由 `config.yaml` 的 `image:` 推出：`ghcr.io/woowtech/aarch64-woowtechbot`；流程會檢查它在 GitHub 擁有者的命名空間內。
- 標籤規則：**正式標籤**必須等於清單版本（例如 `0.1.7-rc.31`），而且只有完整版可以用；**測試標籤**必須是 `<版本>-test.<n>`（完整版）或 `<版本>-lite-test.<n>`（精簡版），所以測試映像不會被誤認成正式版。其他標籤一律拒絕。
- 推送前會用跟 `aarch64-image.yml` 相同的流程建置並驗證；推送時加上 `org.opencontainers.image.source` 標籤，讓套件連到這個倉庫。
- 建置之前（幾秒內）先做**寫入權限預檢**（`scripts/check-ghcr-write.py`）：用工作流程的 `GITHUB_TOKEN` 向 GHCR 換取有 push 範圍的 token，再開始一次 blob 上傳（`POST /v2/<name>/blobs/uploads/`，是 `docker push` 的第一個請求）就放著不管：GHCR 不支援取消上傳（2026-12-15 實測回 HTTP 405），沒收到資料的上傳會自己過期。它不送資料、不完成上傳、不寫 manifest，所以不會發布；那次實測前後，兩個套件的版本清單完全相同（沒有新增或變動任何版本）。`confirm=PUBLISH` 時被拒絕就在建置前停止，並用繁體中文與英文說明套件設定要怎麼改（見上方的 Manage Actions access）；乾跑時只顯示警告，建置照跑。逾時、5xx 或沒見過的狀態碼視為「無法確定」，不擋發布，由推送步驟決定。單元測試用本機假的 GHCR 驗證各種回應，已接進 `scripts/check.sh`。
- **已發布的測試映像**（2026-12-07；套件 `aarch64-woowtechbot` 起初是私有，擁有者當天在 GitHub 網頁改成**公開**。GitHub 沒有改套件可見度的 API，只能在網頁設定頁按。公開後用不帶任何憑證的請求核對過：兩個標籤的摘要與下列相同，並實際下載設定檔與最小的一層，雜湊都核對無誤；套件連到本倉庫，其餘 174 個容器套件的可見度沒有變）：
  - `ghcr.io/woowtech/aarch64-woowtechbot:0.1.7-rc.31-test.1`：完整版，`sha256:11f59d79ed0e3dfb1c9d40cb4c2c3f2d21459919e5f65d668a7c82253b892ea6`，壓縮 2.65 GB。
  - `ghcr.io/woowtech/aarch64-woowtechbot:0.1.7-rc.31-lite-test.1`：精簡版，`sha256:47c4e62f72c9309169416a3cb5e94e74f9c83449eb698c8cd68879b7d72b70a7`，壓縮 0.88 GB。
  - 公開之前要拉取需要憑證；Pi 上的測試（當時套件還是私有）是由另一台有權限的電腦取得短效、只讀這一個套件的登錄權杖，再讓測試機自己下載並載入。現在不需要憑證即可拉取；尚未在 Pi 上用 Supervisor 實際走一次公開拉取。
- 哪個版本號正式發布、amd64 同版本映像由誰推，都是發版時另外決定的事；這個流程本身不決定它們。
- **2026-12-15 更新（用 GitHub 的套件 API 與 Actions 紀錄核對）**：`aarch64-woowtechbot` 在 2026-12-08 已經有正式標籤 `0.1.7-rc.32` 與 `0.1.7-rc.32-lite-test.1`（套件已連到本倉庫）。`amd64-woowtechbot` 最新仍是 `0.1.7-rc.29`（2026-11-30）：它沒有連到本倉庫（推測當初是人工推上去的），這個流程的 `GITHUB_TOKEN` 沒有寫入權限，12-08 兩次 amd64 手動發布（`0.1.7-rc.32`）都跑完建置與驗證（各約 10–12 分鐘）後，在最後推送時被拒（`denied: permission_denied: write_package`）。修正只有套件擁有者能做、沒有 API：到該套件的設定頁，在 **Manage Actions access** 加入本倉庫並給 **Write**。在那之前 amd64 映像推不上去。候選版本 `0.1.7-rc.33`（兩種 CPU 同版）不改變這一點。

## 沒有驗證的事（驗收前不得對外宣稱可用）

1. **真模型對話。** 沒有登入 Claude／Codex，沒有送過任何一則對話；CLI 只驗到能啟動。
2. **HA 側邊欄的 Ingress 畫面與瀏覽器配對頁。** 需要 HA 網頁登入；只驗了 Ingress 邊界對非 Supervisor 來源回 403。
3. **完整版映像經由 Supervisor 在 Pi 上安裝**（只用 `docker run` 驗過工具層與執行期；磁碟不允許同時留著完整版與其他東西）。
4. 多個對話同時進行的記憶體（先前在 x86 量到每個對話的引擎約 250–700 MB；arm64 只量了閒置與一個瀏覽器分頁）。
5. 還原、版本升級、手機 App 連線、發布網址（`public_url`）。
6. 正式發布與商店流程：aarch64 套件已有正式標籤 `0.1.7-rc.32`（2026-12-08，見上方 12-15 更新），但本文件的 Pi 實測結果是 `0.1.7-rc.31` 的兩個**測試標籤**，沒有在 Pi 上測過 rc.32 或之後的版本；amd64 同版本映像不在 GHCR（只到 rc.29）。另外，正式標籤只有完整版能用；商店若要同時提供精簡版，需要另開一個外掛定義與套件名稱。
7. aarch64 素材包的授權盤點沿用 amd64 的同等程度（雜湊鎖定、來源明確），**不是**獨立審核。

Google Antigravity 不在這個版本內（已決定 HA 外掛不加）。

## 驗收清單

- [x] 精簡版：Pi 5 的 HAOS 上由 Supervisor 安裝、啟動、重啟、冷備份、卸載。
- [x] 兩種映像：在 arm64 建置機上用 `scripts/build.sh` 建出並通過驗證。
- [x] 完整版：工具層全部測試與十種文件格式交付在 arm64 上通過。
- [x] 完整版：在 Pi 5 上載入發布的映像，工具層、執行期與文件交付全部通過並量了記憶體。
- [ ] 完整版：經由 Supervisor 在磁碟足夠的 Pi 上安裝。
- [ ] 真模型回覆一輪（Claude／Codex 擇一登入）。
- [ ] HA 側邊欄 Ingress 與配對頁在 Pi 上開啟正常。
- [x] 發布流程（手動、乾跑預設）首次實際推送兩個測試標籤成功。
- [x] 套件改為公開（2026-12-07，擁有者在網頁操作）；不帶憑證的請求可取得兩個標籤的清單、設定與映像層。
- [ ] 正式標籤、amd64 同版本映像與商店流程，另案。
