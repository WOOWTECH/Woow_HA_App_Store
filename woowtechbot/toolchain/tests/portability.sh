#!/bin/bash
set -euo pipefail
w=$(mktemp -d)
trap 'rm -rf "$w"' EXIT
cd "$w"
python3 /test/polars-compat.py
env -i HOME="${HOME:-/tmp}" PATH=/usr/bin:/bin bash -lc 'for c in python3 soffice docx-update-toc tesseract ffmpeg pandoc 7z duckdb; do command -v "$c" >/dev/null || { echo "missing $c" >&2; exit 1; }; done; test "$(command -v python3)" = /opt/omb-tools/bin/python3'
python3 - <<'PY'
import warnings
warnings.simplefilter('error')
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
plt.title('每月營收（新臺幣）'); plt.plot([1, 2]); plt.savefig('chart.png')
PY
for pair in 'Microsoft JhengHei|Noto Sans TC' '微軟正黑體|Noto Sans TC' '新細明體|Noto Serif TC' '標楷體|Noto Serif TC' 'sans-serif:lang=zh-tw|Noto Sans TC'; do
  query=${pair%%|*}; expected=${pair#*|}
  actual=$(fc-match -f '%{family}\n' "$query")
  [[ "$actual" == *"$expected"* ]] || { echo "$query -> $actual (expected $expected)" >&2; exit 1; }
done
python3 - <<'PY'
import docx
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
d=docx.Document(); d.add_paragraph('目錄'); p=d.add_paragraph()
def fld(k):
    e=OxmlElement('w:fldChar'); e.set(qn('w:fldCharType'),k); r=OxmlElement('w:r'); r.append(e); p._p.append(r)
fld('begin'); r=OxmlElement('w:r'); t=OxmlElement('w:instrText'); t.set(qn('xml:space'),'preserve'); t.text=' TOC \\o "1-3" \\h \\z \\u '; r.append(t); p._p.append(r); fld('separate')
r=OxmlElement('w:r'); t=OxmlElement('w:t'); t.text='尚未更新'; r.append(t); p._p.append(r); fld('end')
for title in ['營收分析','結論與建議']:
    d.add_page_break(); d.add_heading(title,1)
d.save('toc.docx')
PY
docx-update-toc toc.docx updated.docx
soffice --headless --convert-to pdf --outdir . updated.docx
pdftotext -f 1 -l 1 updated.pdf first.txt
grep -q '營收分析' first.txt
grep -q '結論與建議' first.txt
! grep -q '尚未更新' first.txt
for n in 1 2 3; do mkdir "$n"; soffice --headless --convert-to pdf --outdir "$n" toc.docx >"$n.log" 2>&1 & pids[$n]=$!; done
for n in 1 2 3; do wait "${pids[$n]}"; test -s "$n/toc.pdf"; done
echo 'portability checks passed'
