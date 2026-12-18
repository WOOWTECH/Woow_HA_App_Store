# 安全性政策

## 支援的版本

目前只有最新發佈的版本在支援範圍內（`main` 分支與最近一次 Release；版本號見 `config.yaml` 的 `version`）。較舊的候選版本不另外提供修補，請先升級到最新版本。

## 如何私下通報

請不要用公開的 issue、討論區或 pull request 描述安全問題。請使用 GitHub 的私下通報：

1. 開啟本專案頁面的 **Security** 分頁，按 **Report a vulnerability**（直接連結：<https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on/security/advisories/new>）。
2. 填寫下列內容後送出。通報內容只有你與專案維護者看得到。

若看不到 **Report a vulnerability** 按鈕，請開一個只寫「需要私下通報管道」的 issue，不要附任何細節。

在修正發佈前，請不要公開問題細節。

## 請附上

- 受影響的版本（外掛資訊頁或 `config.yaml` 的 `version`）、架構（amd64 或 aarch64）與 Home Assistant 版本。
- 問題的描述、影響（誰能做到什麼）與重現步驟。
- 相關的日誌或設定；請先遮掉密碼、權杖、配對碼與私有網址。
- 若你已有修補建議，也請附上。

請只測試你自己的 Home Assistant 與本外掛，不要對他人的系統做測試，也不要在通報裡附真實的憑證。

## 範圍

本專案是 Home Assistant 外掛的包裝，加上一組對上游的修補（在 `patches/`）。屬於上游 [OpenMausBot](https://github.com/milind-soni/OpenMausBot) 本身的問題，也請向上游回報；若這裡打包的版本受影響，仍歡迎在這裡通報。

---

# Security policy (English)

**Supported versions.** Only the latest published version is currently supported (the `main` branch and the most recent Release; see `version` in `config.yaml`). Older candidate versions are not patched separately; please upgrade first.

**Reporting a vulnerability.** Please do not describe a security problem in a public issue, discussion or pull request. Use GitHub's private vulnerability reporting: open the **Security** tab of this repository and choose **Report a vulnerability** (<https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on/security/advisories/new>). If that button is missing, open an issue that only says you need a private reporting channel, with no details. Please keep the details private until a fix is released.

**What to include.** The affected version, architecture (amd64 or aarch64) and Home Assistant version; what the problem is, its impact and steps to reproduce; relevant logs or settings with passwords, tokens, pairing codes and private URLs removed; a suggested fix if you have one. Test only your own Home Assistant and this add-on, and do not include real credentials.

**Scope.** This repository is the Home Assistant add-on packaging plus a set of patches to the upstream project (`patches/`). For a flaw in upstream [OpenMausBot](https://github.com/milind-soni/OpenMausBot) itself, please also report it upstream.
