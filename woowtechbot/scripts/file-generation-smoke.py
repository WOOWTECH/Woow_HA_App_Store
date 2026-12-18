#!/usr/bin/env python3
"""Generate and reopen representative artifacts without touching bot data."""
import argparse
import csv
import hashlib
import json
import subprocess
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from docx import Document
from openpyxl import Workbook, load_workbook
from PIL import Image
from pptx import Presentation
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas


def run(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=30).stdout


def generate(root):
    word = Document()
    word.add_paragraph("繁體中文產檔驗證")
    word.save(root / "sample.docx")
    assert Document(root / "sample.docx").paragraphs[0].text == "繁體中文產檔驗證"

    ppt = Presentation()
    ppt.slides.add_slide(ppt.slide_layouts[1]).shapes.title.text = "繁體中文簡報"
    ppt.save(root / "sample.pptx")
    assert Presentation(root / "sample.pptx").slides[0].shapes.title.text == "繁體中文簡報"

    fonts = [Path("/opt/woowtechbot/fonts/NotoSansTC-Regular.ttf"), Path("/opt/omb-fonts/NotoSansTC-Regular.ttf")]
    font = next(path for path in fonts if path.is_file())
    pdfmetrics.registerFont(TTFont("TestTC", str(font)))
    pdf = canvas.Canvas(str(root / "sample.pdf"))
    pdf.setFont("TestTC", 14)
    pdf.drawString(50, 750, "繁體中文 PDF 驗證")
    pdf.save()
    assert "繁體中文 PDF 驗證" in run("pdftotext", str(root / "sample.pdf"), "-")

    sheet = Workbook()
    sheet.active.append(["標題", 42])
    sheet.save(root / "sample.xlsx")
    assert load_workbook(root / "sample.xlsx").active["B1"].value == 42
    with (root / "sample.csv").open("w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerow(["標題", 42])
    with (root / "sample.csv").open(encoding="utf-8", newline="") as f:
        assert next(csv.reader(f)) == ["標題", "42"]

    Image.new("RGB", (64, 64), "blue").save(root / "sample.png")
    with Image.open(root / "sample.png") as image:
        assert image.size == (64, 64)
    svg = '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><circle cx="32" cy="32" r="24" fill="blue"/></svg>'
    (root / "sample.svg").write_text(svg, encoding="utf-8")
    assert ElementTree.parse(root / "sample.svg").getroot().tag.endswith("svg")
    (root / "sample.html").write_text('<!doctype html><meta charset="utf-8"><title>驗證</title><p>繁體中文</p>', encoding="utf-8")
    assert "繁體中文" in (root / "sample.html").read_text(encoding="utf-8")

    run("ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=64x64:r=10", "-t", "1", "-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(root / "sample.mp4"))
    info = json.loads(run("ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height", "-of", "json", str(root / "sample.mp4")))
    assert any(s.get("codec_name") == "h264" and s.get("width") == 64 for s in info["streams"])
    run("ffmpeg", "-nostdin", "-v", "error", "-i", str(root / "sample.mp4"), "-f", "null", "-")

    with zipfile.ZipFile(root / "sample.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(root.glob("sample.*")):
            if path.suffix != ".zip":
                z.write(path, path.name)
    with zipfile.ZipFile(root / "sample.zip") as z:
        assert z.testzip() is None and z.read("sample.html") == (root / "sample.html").read_bytes()
    expected = {"pdf", "docx", "pptx", "mp4", "html", "zip", "xlsx", "csv", "png", "svg"}
    files = [{"name": p.name, "bytes": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in sorted(root.glob("sample.*"))]
    assert {Path(p["name"]).suffix[1:] for p in files} == expected
    assert all(p["bytes"] > 0 for p in files)
    result = {"passed": True, "formats": sorted(expected), "networkRequired": False, "modelTurnStarted": False, "files": files}
    (root / "manifest.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, help="Retain samples in a new or empty disposable directory")
    args = parser.parse_args()
    if args.output_dir:
        args.output_dir.mkdir(parents=True, exist_ok=True)
        if any(args.output_dir.iterdir()):
            parser.error("--output-dir must be empty")
        generate(args.output_dir)
    else:
        with tempfile.TemporaryDirectory(prefix="woowtechbot-artifacts-") as tmp:
            generate(Path(tmp))
