# 三版對齊獨立核對，2026-12-02

本輪只修改新建工作目錄；沒有推送、開 PR、合併、部署、操作 iPad、建立真邀請、傳訊給第三人，亦未存取或修改 PaaS 461/490 及租約。原工作目錄的 git 狀態在前後皆乾淨。沒有將舊對話中的部署授權延伸到本輪功能更新。

## 已有工作與版本

GitHub API 本輪唯讀核對：HA main `e77a8274f547003044fa004126fc3968d74ceba2`；Podman main `33d8df7bf1eb16877ef04afbe610db9ca0c06f98`。HA PR #39 原生 Bearer 推播與 #40 音訊 MIME 仍開啟；#41、#42 屬既有配對觀測／操作顯示線，沒有重作。Podman PR #19 是備份排程草稿，不另造排程。

| 平台 | 最後可核對的已安裝證據 | 候選／限制 |
| --- | --- | --- |
| HA | 12/02 02:29Z 唯讀證據 image `sha256:a834ca784447494880703d4e1e3ef1a9c6c2ee8e0be689b4108bb1a181efb2e0`，與 rc.29 發布證據一致；app 0.1.169 | QR 已在 rc.28 修正；推播 #39、音訊 #40 未合併 |
| Podman | 12/01 品牌交付紀錄為 0.1.7-rc.27-2；repo main 仍釘 HA rc.27 digest | 本輪未登入主機，不能稱 12/02 現況重新驗證；QR 尚用 legacy 格式，已在獨立候選修正 |
| PaaS | 12/01 交付紀錄為候選 tag 20261130.2332、digest `sha256:ad4edfff35a4142cb247ec20e5f0bcf914639612274bc7c6285b1ee08c81ad62` | 461/490 正由主線恢復，沒有探測或改動；此為歷史紀錄，不代表現況健康 |

版本證據來源：`work/woowtechbot-brand-theme-20261201/delivery.json`、`work/woowtechbot-podman-isolated-20261201/ios-readiness/ha-302-web-preflight-20261202/result.json`、本 repo `docs/validation/ha-rc29-brand-icons-20261201.json`。12/01 私有 workspace 聯合交付線已有大量額外候選，本輪不拿它代替發布 main，也不重做其配對／裝置工作。

## 本輪成果

1. `test/three-edition-parity-20261202`：在 HA rc.29 main 上以原提交整合 #39 `26f0b3f`、#40 `04186bb`，無衝突；保留版本字串，未發布。新本機提交為 `f01eb3e`、`c79160d`。
2. 修正音訊驗收程式的假成功：必須七種格式全數存在，逐項驗證 canonical MIME、no-store、下載／Range 位元組、未授權拒絕與刪除；失敗回非零結束碼，報告建立權限 0600。新增三項回歸測試，包括執行期失敗回傳。
3. PaaS 獨立分支 `test/woowtechbot-shared-parity-20261202`，基於本機來源 `a835683`，以原檔複製 0021／0022 並加入 series。兩端都從固定 OSS `b832de78` 重新準備來源，八個相關來源／測試檔 byte-identical，雜湊在 `.build/ha-paas-source-parity.json`。未改 PaaS 服務或交付設定。
4. Podman 獨立分支 `fix/phone-qr-parity-20261202` 修正終端機／Cockpit 的 scanner QR；細節見該 repo `docs/phone-qr-parity-20261202.md`。原生 Open App legacy 連結保留，不建立真邀請。

## 測試

- HA 固定來源重建成功；Node 24.22.1 下 `scripts/check.sh` 成功，11 組 Node 共 300 項，以及 checker 內的 Python／distribution 檢查皆通過。日誌 `.build/addon-check.log`。
- HA 五個附件／推播檔案 101 項通過，包括隔離 fixture 的 HTTP 原生 Bearer、環境隔離與拒絕路徑。日誌 `.build/focused-tests.log`。不是 FCM 實收或真手機驗收。
- HA `tsc -p tsconfig.server.build.json` 成功。`.build/server-build.log`。
- PaaS 準備來源後以 Node 24.22.1 重跑相同五個檔案，101 項通過。該工作目錄 `.build/focused-tests.log`。兩端共用現有候選的 node_modules，沒有重新安裝依賴，也不代表全新環境或完整產品測試。
- Podman `node --test tests/*.test.cjs` 51 項通過，使用假 owner API；沒有正式服務操作。
- 備份 PR #19 的固定 head `e8cf723` 在獨立 `fix/backup-parity-review-20261202` 工作目錄重跑：排程安全 6 項、保留政策 4 項通過，沒有功能更動或啟用 timer。

本機沒有 docker／podman／age，因此本輪不能重新聲稱正式映像隔離容器驗收、完整冷還原或加密異地工具已跑過。既有 11/30 容器證據保留原日期，未冒充本輪結果。

## 剩餘障礙

- #39／#40 要由 owner 審查合併、建置新 HA 映像；Podman 再採用實際發布 digest，PaaS 再依其 owner 流程發布。只有原碼相同不足以宣稱三版執行期已對齊。
- 備份 #19 已明確阻擋 installer 和實際冷備份：閒置觀察與停止服務之間缺少可持續持有的應用維護鎖。尚需覆蓋全部請求、背景事件／摘要寫入排空、shutdown、失敗解鎖；不能只用 timer 或重試繞過。忙碌重試、關機補跑、正式 SMTP 與異地目的地仍未完成。沒有寄測試信。
- 本輪沒有跨平台排程設定證據，不能宣稱 HA Supervisor 自動備份或 PaaS 備份排程等同完成；這些需各平台 owner 的隔離環境與排程／還原證據。
- 真鏡頭 QR、取消不兌換／成功單次兌換、原生 token 輪換／登出撤銷、FCM／APNs 背景送達與手機音訊下載／播放／分享仍需裝置 owner 驗收，且不在本輪操作範圍。
