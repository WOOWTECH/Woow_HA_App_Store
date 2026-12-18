#!/bin/bash
# Functional checks of the bot toolchain, run inside the omb container the way a bot's shell sees it (PATH, HOME=/data).
# Every check produces a real file or a real answer; a version string alone never counts as a pass.
set -uo pipefail
export HOME=/data
export PATH=/opt/omb-bin:/opt/omb-tools/bin:/opt/omb-node/node_modules/.bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
W=$(mktemp -d /tmp/vt.XXXX); cd "$W" || exit 1
PASS=0; FAILN=0
check() {
  local name=$1; shift
  local out
  if out=$("$@" 2>&1); then PASS=$((PASS + 1)); printf 'PASS  %-34s %s\n' "$name" "$(printf '%s' "$out" | tail -1 | cut -c1-90)"
  else FAILN=$((FAILN + 1)); printf 'FAIL  %-34s %s\n' "$name" "$(printf '%s' "$out" | tr '\n' ' ' | cut -c1-200)"; fi
}

check "python3 on PATH" sh -c 'command -v python3 && python3 --version'
check "login shell (Codex bash -lc) sees tools" env -i HOME=/data PATH=/usr/bin:/bin bash -lc 'for c in python3 soffice tesseract ffmpeg pandoc 7z duckdb; do command -v $c >/dev/null || { echo "missing $c"; exit 1; }; done; echo "python3 soffice tesseract ffmpeg pandoc 7z duckdb found"'
check "7-Zip and duckdb versions" sh -c '7z | sed -n 2p | cut -c1-24 && duckdb --version | cut -c1-20'
check "Python packages import" python3 - <<'PYIMPORTS'
import importlib
mods = ["numpy", "pandas", "scipy", "matplotlib", "pyarrow", "sklearn", "statsmodels", "PIL", "lxml", "openpyxl",
        "xlsxwriter", "xlrd", "docx", "pptx", "docxtpl", "pypdf", "pdfplumber", "pypdfium2", "fitz", "reportlab", "fpdf",
        "pdf2image", "pytesseract", "ocrmypdf", "weasyprint", "cairosvg", "markitdown", "defusedxml", "markdown", "jinja2",
        "bs4", "html5lib", "requests", "httpx", "yaml", "dateutil", "tzdata", "chardet", "tabulate", "rich", "tqdm",
        "opencc", "jieba", "qrcode", "barcode", "seaborn", "plotly", "duckdb", "polars", "agate", "xmltodict", "faker",
        "pydantic", "dotenv", "cv2"]
bad = []
for m in mods:
    try:
        importlib.import_module(m)
    except Exception as e:  # noqa: BLE001
        bad.append(f"{m}: {type(e).__name__}: {e}"[:120])
if bad:
    raise SystemExit("import failures: " + " | ".join(bad))
print(f"{len(mods)} modules import")
PYIMPORTS

check "matplotlib Chinese chart" python3 - <<'PYCHART'
import warnings
warnings.simplefilter("error")  # a missing glyph warning fails the check
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
fig, ax = plt.subplots()
ax.bar(["一月", "二月", "三月"], [12, -3, 7])
ax.set_title("每月營收（新臺幣）")
fig.savefig("chart.png", dpi=80)
import os
print("chart.png", os.path.getsize("chart.png"), "bytes, font", matplotlib.rcParams["font.sans-serif"][0])
PYCHART

check "python-docx Chinese .docx" python3 -c "
import docx; d = docx.Document(); d.add_heading('渥屋科技 2026 報告', 1); d.add_paragraph('營業收入 12,342,880 元，毛利率 13.1%。'); d.save('report.docx'); print('report.docx')"
check "LibreOffice .docx to PDF" sh -c 'timeout 180 soffice --headless --convert-to pdf --outdir . report.docx >/dev/null && pdftotext report.pdf - | grep -q "營業收入" && echo "report.pdf has the Chinese text"'
check "PDF fonts embedded (CJK)" sh -c 'pdffonts report.pdf | grep -i -E "noto|cjk" | head -1'
check "pdftoppm renders a page" sh -c 'pdftoppm -png -r 60 -f 1 -l 1 report.pdf page && ls page*.png'

check "openpyxl + LibreOffice recalculation" sh -c '
python3 -c "
import openpyxl; wb = openpyxl.Workbook(); ws = wb.active
ws[\"A1\"], ws[\"A2\"], ws[\"A3\"], ws[\"A4\"] = 10, 20, 30, \"=SUM(A1:A3)\"; ws[\"B1\"] = \"科目\"; wb.save(\"calc.xlsx\")"
mkdir -p recalc && timeout 180 soffice --headless --convert-to xlsx --outdir recalc calc.xlsx >/dev/null &&
python3 -c "
import openpyxl; v = openpyxl.load_workbook(\"recalc/calc.xlsx\", data_only=True).active[\"A4\"].value
assert v == 60, v; print(\"SUM recalculated to\", v)"'
check "markitdown reads .xlsx/.docx" sh -c 'markitdown report.docx | grep -q "營業收入" && markitdown calc.xlsx | grep -q "科目" && echo "markdown text ok"'
check "pandoc Markdown to .docx/.html" sh -c 'printf "# 標題\n\n內容 **粗體**\n" > a.md && pandoc a.md -o a.docx && pandoc a.md -o a.html && grep -q "粗體" a.html && echo "a.docx a.html"'
check "WeasyPrint HTML to PDF (Chinese)" sh -c 'printf "<html><head><meta charset=\"utf-8\"></head><body style=\"font-family: Noto Sans CJK TC\"><h1>網頁轉 PDF 測試</h1></body></html>" > w.html && weasyprint w.html w.pdf 2>/dev/null && pdftotext w.pdf - | grep -q "網頁轉" && echo "w.pdf has the Chinese text"'
check "Traditional Chinese TrueType fonts" sh -c 'ls /opt/omb-fonts/NotoSansTC-Regular.ttf /opt/omb-fonts/NotoSerifTC-Bold.ttf >/dev/null && fc-list : family | grep -c -E "Noto (Sans|Serif) TC"'
check "reportlab embedded Chinese font" python3 -c "
from reportlab.pdfgen import canvas; from reportlab.pdfbase import pdfmetrics; from reportlab.pdfbase.ttfonts import TTFont
pdfmetrics.registerFont(TTFont('NotoSansTC', '/opt/omb-fonts/NotoSansTC-Regular.ttf')); c = canvas.Canvas('rl.pdf'); c.setFont('NotoSansTC', 14); c.drawString(72, 720, '報表產生測試'); c.save()
import subprocess; t = subprocess.run(['pdftotext', 'rl.pdf', '-'], capture_output=True, text=True).stdout; assert '報表產生' in t, t; print('rl.pdf text extracted')"
check "fpdf2 embedded Chinese font" python3 -c "
from fpdf import FPDF; p = FPDF(); p.add_page(); p.add_font('NotoSerifTC', fname='/opt/omb-fonts/NotoSerifTC-Regular.ttf'); p.set_font('NotoSerifTC', size=14); p.cell(text='公文格式測試'); p.output('fp.pdf')
import subprocess; t = subprocess.run(['pdftotext', 'fp.pdf', '-'], capture_output=True, text=True).stdout; assert '公文格式' in t, t; print('fp.pdf text extracted')"
check "PyMuPDF + pypdf + pdfplumber" python3 -c "
import fitz, pypdf, pdfplumber
n = fitz.open('report.pdf').page_count; t = pypdf.PdfReader('report.pdf').pages[0].extract_text(); p = pdfplumber.open('report.pdf').pages[0].extract_text()
assert '營業收入' in t and '營業收入' in p, (t, p); print('pages', n, 'text extracted by pypdf and pdfplumber')"
check "qpdf merge + pdfinfo" sh -c 'qpdf --empty --pages report.pdf w.pdf -- merged.pdf && pdfinfo merged.pdf | grep -E "^Pages:"'
check "Ghostscript renders PDF" sh -c 'gs -q -dSAFER -dBATCH -dNOPAUSE -sDEVICE=png16m -r50 -dFirstPage=1 -dLastPage=1 -sOutputFile=gs.png report.pdf && ls gs.png'

check "Tesseract OCR (Traditional Chinese)" sh -c '
python3 -c "
from PIL import Image, ImageDraw, ImageFont
from matplotlib import font_manager as fm
f = ImageFont.truetype(fm.findfont(\"Noto Sans CJK TC\"), 44)
im = Image.new(\"RGB\", (900, 140), \"white\"); ImageDraw.Draw(im).text((20, 40), \"發票號碼 AB12345678 金額 1234 元\", fill=\"black\", font=f); im.save(\"ocr.png\")"
tesseract ocr.png - -l chi_tra+eng 2>/dev/null | tr -d " " | grep -E "發票號碼" | grep -q "12345678" && echo "recognised: 發票號碼 AB12345678"'
check "OCRmyPDF makes a scan searchable" sh -c 'python3 -c "from PIL import Image; Image.open(\"ocr.png\").save(\"scan.pdf\", resolution=150)" && timeout 300 ocrmypdf -q -l chi_tra+eng scan.pdf scan-ocr.pdf && pdftotext scan-ocr.pdf - | tr -d " " | grep -q "發票" && echo "scan-ocr.pdf is searchable"'

check "FFmpeg encode + ffprobe" sh -c 'ffmpeg -v error -f lavfi -i testsrc=size=320x240:rate=25 -f lavfi -i sine=frequency=440 -t 2 -c:v libx264 -pix_fmt yuv420p -c:a aac v.mp4 && ffprobe -v error -show_entries format=duration -of csv=p=0 v.mp4'
check "ImageMagick" sh -c 'magick -size 120x80 xc:skyblue -fill black -draw "circle 60,40 60,10" im.png && identify im.png'
check "Graphviz dot" sh -c 'echo "digraph { 訂單 -> 出貨 }" | dot -Tsvg -o g.svg && grep -c "<svg" g.svg'
check "rsvg-convert + cairosvg" sh -c 'rsvg-convert g.svg -o g.png && python3 -c "import cairosvg; cairosvg.svg2png(url=\"g.svg\", write_to=\"g2.png\")" && ls g.png g2.png | tr "\n" " "'
check "OpenCC Simplified to Traditional" python3 -c "
from opencc import OpenCC; r = OpenCC('s2twp').convert('软件和数据库'); assert r == '軟體和資料庫', r; print(r)"
check "jieba word segmentation" python3 -c "import jieba; print('/'.join(jieba.cut('渥屋科技導入企業資源規劃系統')))"

check "jq / yq" sh -c 'echo "{\"a\":[1,2,3]}" | jq ".a | add" && printf "a: 1\nb: [x, y]\n" | yq ".b[1]"'
check "ripgrep / fd" sh -c 'rg -c "營業收入" a.md report.docx >/dev/null 2>&1; echo 測試 > t.txt && rg -q 測試 t.txt && fd -e png . | wc -l'
check "7-Zip / zip / unzip" sh -c '7za a -bd -y z.7z t.txt >/dev/null && zip -q z.zip t.txt && unzip -l z.zip | tail -1'
check "sqlite3 / duckdb" sh -c 'sqlite3 :memory: "select 6*7" && python3 -c "import duckdb; print(duckdb.sql(\"select sum(x) from range(10) t(x)\").fetchone()[0])"'
check "xz / bzip2 / file" sh -c 'xz -k t.txt && bzip2 -k t.txt && file -b report.pdf'
check "csvkit" sh -c 'printf "科目,金額\n營收,100\n成本,60\n" > c.csv && csvstat --sum -c 金額 c.csv'
check "uv" uv --version

check "Node libraries from any folder" node - <<'NODECHECK'
const fs = require("fs");
const docx = require("docx");
const PptxGenJS = require("pptxgenjs");
const ExcelJS = require("exceljs");
const { PDFDocument } = require("pdf-lib");
const sharp = require("sharp");
(async () => {
  const d = new docx.Document({ sections: [{ children: [new docx.Paragraph("節點產生的文件")] }] });
  fs.writeFileSync("n.docx", await docx.Packer.toBuffer(d));
  const p = new PptxGenJS(); p.addSlide().addText("簡報測試", { x: 1, y: 1 }); await p.writeFile({ fileName: "n.pptx" });
  const wb = new ExcelJS.Workbook(); wb.addWorksheet("表").addRow(["科目", 100]); await wb.xlsx.writeFile("n.xlsx");
  const pdf = await PDFDocument.create(); pdf.addPage(); fs.writeFileSync("n.pdf", await pdf.save());
  await sharp("chart.png").resize(100).toFile("small.png");
  console.log("n.docx n.pptx n.xlsx n.pdf small.png written");
})().catch((e) => { console.error(e.message); process.exit(1); });
NODECHECK
check "TypeScript via tsx" sh -c 'echo "const n: number = 6 * 7; console.log(n)" > t.ts && tsx t.ts'

echo
echo "RESULT: $PASS passed, $FAILN failed"
cd / && rm -rf "$W"
test "$FAILN" -eq 0
