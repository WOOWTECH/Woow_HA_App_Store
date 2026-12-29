#!/usr/bin/env python3
"""Prepare a new metadata-only store tree locally; never create or publish a repo."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import runpy


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repository-url', required=True)
    parser.add_argument('--destination', type=Path, required=True)
    args = parser.parse_args()
    if not re.fullmatch(r'https://github\.com/WOOWTECH/[A-Za-z0-9_.-]+', args.repository_url):
        parser.error('expected an explicit WOOWTECH GitHub repository URL')
    root = Path(__file__).resolve().parents[1]
    target = args.destination.absolute()
    if target.exists() or target.is_symlink():
        parser.error('destination must not already exist')
    try:
        runpy.run_path(str(root / 'scripts/check-release-inputs.py'))['check'](root)
    except ValueError as exc:
        parser.error(str(exc))
    lock = json.loads((root / 'source.lock.json').read_text())
    config = (root / 'config.yaml').read_text()
    if re.findall(r'^version: "([^"]+)"$', config, re.M) != [lock['version']]:
        parser.error('manifest and source lock versions disagree')
    if 'image: ghcr.io/woowtech/{arch}-woowtechbot\n' not in config:
        parser.error('expected the published GHCR image')
    addon = target / 'woowtechbot'
    addon.mkdir(parents=True, mode=0o755)
    (target / 'repository.yaml').write_text(
        'name: woowtechbot Home Assistant add-on\nmaintainer: WOOWTECH\n'
        f'url: {args.repository_url}\n')
    for name in ['LICENSE', 'NOTICE']:
        shutil.copyfile(root / name, target / name)
        shutil.copyfile(root / name, addon / name)
    for name in ['icon.png', 'logo.png']:
        shutil.copyfile(root / name, addon / name)
    (addon / 'config.yaml').write_text(config)
    (target / 'README.md').write_text(
        '# woowtechbot Home Assistant add-on\n\n'
        '基於 OpenMausBot 開源專案。此倉庫只提供 HA 商店設定與使用說明；'
        '功能由完整預建映像提供，不在 HA 主機建置。\n\n'
        '在 HA「設定 → 應用程式 → 商店 → 儲存庫」加入本倉庫網址。'
        '發布前仍需完成 GitHub／GHCR 存取與商店安裝驗收。\n\n'
        '既有 local_woowtechbot 與商店安裝具有不同 ID；'
        '請保留原安裝與備份，未完成遷移演練前不要刪除原安裝。\n')
    (addon / 'README.md').write_text(
        '# woowtechbot\n\n'
        f'版本 {lock["version"]}，amd64 與 aarch64（含 Raspberry Pi 等 arm64 主機）均採用完整映像。'
        '兩種架構都包含 AI 團隊、Claude Code、Codex、OpenAI 相容模型、瀏覽器、PDF 與 Office 讀寫、OCR、文件與影片產生。'
        '精簡版僅用於測試，商店不提供。'
        '模型訂閱／金鑰由使用者自行登入；CLI 存在不代表帳號有可用額度。\n\n'
        '所有選項都是選填，安裝後可直接啟動，再從側邊欄管理頁產生配對碼；'
        'ingress_origin 留空時自動使用目前的 HA 網址。'
        'first_admin_email 選填，只初始化第一個管理員；'
        'email 驗證碼另需受控的公司代寄連線，未設定仍可配對。\n\n'
        '手機 App 使用 public_url 指定的獨立 HTTPS／VPN 入口，不能使用 Ingress 臨時路徑。'
        '未測原生手機的鎖屏／喚醒行為時，不應宣稱已完成真機驗收。\n\n'
        '/data 保存登入與資料；Supervisor 使用冷備份。備份內含憑證，請妥善保護。'
        '還原需使用對應版本，勿直接以舊映像開啟新資料。\n\n'
        '本專案使用 Apache-2.0，保留 LICENSE／NOTICE；'
        '基於 https://github.com/milind-soni/OpenMausBot，不代表上游背書。\n')
    (addon / 'DOCS.md').write_text((addon / 'README.md').read_text())
    (addon / 'CHANGELOG.md').write_text((root / 'CHANGES.md').read_text())
    manifest = {str(p.relative_to(target)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(target.rglob('*')) if p.is_file()}
    print(json.dumps({'kind': 'local_store_draft', 'published': False,
                      'version': lock['version'], 'files': manifest}, ensure_ascii=False))


if __name__ == '__main__':
    main()
