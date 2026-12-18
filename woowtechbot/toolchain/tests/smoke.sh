#!/bin/sh
set -eu
for c in python3 node npm soffice tesseract pdftotext pandoc ffmpeg duckdb 7z jq yq rg fd; do command -v "$c" >/dev/null || { echo "missing: $c" >&2; exit 1; }; done
python3 -m pip check
python3 - <<'PY'
from docx import Document
from pathlib import Path
import tempfile, subprocess
with tempfile.TemporaryDirectory() as p:
    f=Path(p)/'test.docx'
    d=Document(); d.add_paragraph('營業收入測試'); d.save(f)
    subprocess.run(['soffice','--headless','--convert-to','pdf','--outdir',p,str(f)],check=True,timeout=120)
    text=subprocess.check_output(['pdftotext',str(f.with_suffix('.pdf')),'-'],text=True)
    assert '營業收入測試' in text, text
print('Chinese DOCX -> PDF -> text OK')
PY
node -e "for (const m of ['docx','pptxgenjs','exceljs','pdf-lib','sharp']) require(m); console.log('Node modules OK')"
tesseract --list-langs 2>&1 | grep -qx chi_tra
echo 'smoke tests passed'
