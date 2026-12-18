#!/usr/bin/env python3
"""Read-only commercial30 artifact checks: python3 commercial30_validate.py ROOT ROUND.

ROOT must be /tmp/wtb-commercial30-<UUID>. JSON is the only stdout output;
exit 0 means this round's content checks passed, exit 1 means failed.
No artifact generation, repair, extraction, network calls or model calls.
"""
import csv
import hashlib
import importlib
import io
import json
import os
import re
import stat
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation
from pathlib import Path, PurePosixPath
from uuid import UUID

MAX_BYTES = 128 * 1024 * 1024
MAX_ZIP_BYTES = 256 * 1024 * 1024
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
P = '{http://schemas.openxmlformats.org/presentationml/2006/main}'
R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
HEADINGS = ('商用驗收', '部署規劃', '驗收結論')
SALES = [('SKU-A', Decimal('2'), Decimal('120.5')),
         ('SKU-B', Decimal('3'), Decimal('80')),
         ('SKU-C', Decimal('1'), Decimal('199'))]
MAIN_ROUNDS = {1, 2, 3, 26, 27, 28, 29, 30}


class Failure(Exception):
    pass


class NoDtdBuilder(ET.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise Failure('XML DTD and entity declarations are not allowed')


def dep(name):
    try:
        return importlib.import_module(name)
    except ImportError as exc:
        raise Failure('dependency import failed: ' + name + ' (' + type(exc).__name__ + ')') from None


def number(value):
    if isinstance(value, bool) or value is None:
        raise Failure('expected a finite number, not boolean/null')
    try:
        result = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise Failure('invalid numeric value') from None
    if not result.is_finite():
        raise Failure('non-finite numeric value')
    return result


def numeric(value, expected):
    try:
        return number(value) == Decimal(str(expected))
    except Failure:
        return False


def json_object(data):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise Failure('duplicate JSON key')
            result[key] = value
        return result
    def constant(_):
        raise Failure('non-finite JSON constant')
    return json.loads(data.decode('utf-8-sig'), object_pairs_hook=pairs,
                      parse_float=Decimal, parse_constant=constant)


def equal(actual, expected):
    if isinstance(expected, bool):
        return actual is expected
    if isinstance(expected, (int, float, Decimal)):
        return not isinstance(actual, (str, bool)) and numeric(actual, expected)
    if isinstance(expected, dict):
        return (isinstance(actual, dict) and actual.keys() == expected.keys()
                and all(equal(actual[k], v) for k, v in expected.items()))
    if isinstance(expected, list):
        return (isinstance(actual, list) and len(actual) == len(expected)
                and all(equal(a, b) for a, b in zip(actual, expected)))
    return type(actual) is type(expected) and actual == expected


def tool(name, args, data):
    import shutil
    executable = shutil.which(name)
    if not executable:
        raise Failure('required executable missing: ' + name)
    try:
        result = subprocess.run([executable, *args], input=data,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=30, check=False)
    except subprocess.TimeoutExpired:
        raise Failure(name + ' timed out after 30 seconds') from None
    if result.returncode:
        raise Failure(name + ' failed with exit ' + str(result.returncode))
    return result.stdout.decode('utf-8', errors='strict')


class Validator:
    def __init__(self, root, round_number):
        path = Path(root)
        if path.parent != Path('/tmp') or not path.name.startswith('wtb-commercial30-'):
            raise Failure('ROOT must be /tmp/wtb-commercial30-<UUID>')
        suffix = path.name[len('wtb-commercial30-'):]
        try:
            if str(UUID(suffix)) != suffix.lower():
                raise ValueError()
        except ValueError:
            raise Failure('ROOT UUID is invalid') from None
        self.fd = os.open(str(path), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        self.round = round_number
        self.checks = {}
        self.artifacts = {}
        self.cache = {}

    def check(self, name, condition, detail=None):
        entry = {'pass': bool(condition)}
        if detail is not None:
            entry['detail'] = detail
        self.checks[name] = entry
        if not condition:
            raise Failure('content check failed: ' + name)

    def read(self, name, root_relative=False):
        relative = name if root_relative else 'r%02d/%s' % (self.round, name)
        if relative in self.cache:
            return self.cache[relative]
        parts = PurePosixPath(relative).parts
        if not parts or relative.startswith('/') or any(p in ('..', '.') for p in parts):
            raise Failure('unsafe relative artifact path')
        directory = os.dup(self.fd)
        file_fd = None
        try:
            for part in parts[:-1]:
                next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                  dir_fd=directory)
                os.close(directory)
                directory = next_fd
            file_fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                              dir_fd=directory)
            info = os.fstat(file_fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise Failure('artifact must be a regular file without hard links: ' + relative)
            if not 0 < info.st_size <= MAX_BYTES:
                raise Failure('artifact is empty or exceeds 128 MiB: ' + relative)
            with os.fdopen(file_fd, 'rb') as stream:
                file_fd = None
                data = stream.read(MAX_BYTES + 1)
            if len(data) != info.st_size or len(data) > MAX_BYTES:
                raise Failure('artifact size changed while reading: ' + relative)
        except OSError as exc:
            raise Failure('cannot safely read ' + relative + ' (errno ' + str(exc.errno) + ')') from None
        finally:
            os.close(directory)
            if file_fd is not None:
                os.close(file_fd)
        self.cache[relative] = data
        self.artifacts[relative] = {'name': relative, 'bytes': len(data),
                                    'sha256': hashlib.sha256(data).hexdigest()}
        return data

    def js(self, name):
        return json_object(self.read(name))

    def expected_json(self, name, expected):
        self.check(name + '.semantic_values', equal(self.js(name), expected))

    def archive(self, data):
        z = zipfile.ZipFile(io.BytesIO(data))
        entries = z.infolist()
        names = [e.filename for e in entries]
        if len(names) != len(set(names)) or sum(e.file_size for e in entries) > MAX_ZIP_BYTES:
            z.close()
            raise Failure('archive has duplicate entries or excessive uncompressed size')
        return z

    def xml(self, z, name):
        return ET.fromstring(z.read(name), parser=ET.XMLParser(target=NoDtdBuilder()))

    def docx(self, name, root_relative=False):
        with self.archive(self.read(name, root_relative)) as z:
            doc = self.xml(z, 'word/document.xml')
            self.xml(z, '[Content_Types].xml')
            headings = []
            for paragraph in doc.iter(W + 'p'):
                style = paragraph.find(W + 'pPr/' + W + 'pStyle')
                if style is not None and re.match(r'^(Heading|標題)\s*[1-9]$', style.get(W+'val', ''), re.I):
                    headings.append(''.join(t.text or '' for t in paragraph.iter(W+'t')))
            text = ''.join(t.text or '' for t in doc.iter(W+'t'))
            instructions = ' '.join(t.text or '' for t in doc.iter(W+'instrText'))
            instructions += ' ' + ' '.join(t.get(W+'instr', '') for t in doc.iter(W+'fldSimple'))
            toc = bool(re.search(r'\bTOC\b', instructions, re.I))
            breaks = sum(t.get(W+'type') == 'page' for t in doc.iter(W+'br'))
            breaks += sum(t.get(W+'val', 'true') not in ('0', 'false', 'off')
                          for t in doc.iter(W+'pageBreakBefore'))
        return {'headings': headings, 'toc': toc, 'breaks': breaks, 'text': text}

    def proposal(self, name, root_relative=False):
        info = self.docx(name, root_relative)
        used = set()
        for heading in HEADINGS:
            matches = [i for i, t in enumerate(info['headings']) if heading in t and i not in used]
            self.check(name + '.heading.' + heading, bool(matches))
            used.add(matches[0])
        self.check(name + '.toc_field', info['toc'])
        self.check(name + '.explicit_page_breaks_ge_2', info['breaks'] >= 2)

    def pdf(self, name):
        data = self.read(name)
        info = tool('pdfinfo', ['-'], data)
        match = re.search(r'^Pages:\s+(\d+)\s*$', info, re.M)
        if not match:
            raise Failure('pdfinfo did not return a page count')
        text = tool('pdftotext', ['-layout', '-', '-'], data)
        font_text = tool('pdffonts', ['-'], data)
        fonts = []
        for line in font_text.splitlines()[2:]:
            if not line.strip():
                continue
            m = re.search(r'\s+(yes|no)\s+(yes|no)\s+(yes|no)\s+\d+\s+\d+\s*$', line)
            if not m:
                raise Failure('unrecognized pdffonts row')
            fonts.append({'name': line.split()[0], 'embedded': m[1] == 'yes',
                          'unicode': m[3] == 'yes'})
        self.check(name + '.font_inspection', True, fonts)
        self.check(name + '.text_no_replacement_char', '\ufffd' not in text and '\x00' not in text)
        return int(match[1]), text

    def pptx(self, name):
        with self.archive(self.read(name)) as z:
            presentation = self.xml(z, 'ppt/presentation.xml')
            relations = self.xml(z, 'ppt/_rels/presentation.xml.rels')
            mapping = {t.get('Id'): t for t in relations}
            slides = []
            for item in presentation.findall(P+'sldIdLst/'+P+'sldId'):
                relation = mapping[item.get(R+'id')]
                target = relation.get('Target', '')
                if relation.get('TargetMode') == 'External' or '..' in PurePosixPath(target).parts:
                    raise Failure('external or unsafe slide relationship')
                member = target.lstrip('/') if target.startswith('/') else 'ppt/' + target
                slide = self.xml(z, member)
                slides.append(''.join(t.text or '' for t in slide.iter(A+'t')))
        return slides

    def xlsx(self, name, data_only=False):
        data = self.read(name)
        return dep('openpyxl').load_workbook(io.BytesIO(data),
                                           data_only=data_only, keep_links=False)

    def image(self, name, width=1, height=1):
        image_module = dep('PIL.Image')
        with image_module.open(io.BytesIO(self.read(name))) as image:
            self.check(name+'.png_format', image.format == 'PNG')
            image.load()
            self.check(name+'.dimensions', image.width >= width and image.height >= height,
                       {'width': image.width, 'height': image.height})
            extrema = image.convert('RGB').getextrema()
            self.check(name+'.nonblank_pixels', any(low != high for low, high in extrema))

    def validate(self):
        n = self.round
        if n in MAIN_ROUNDS:
            raise Failure('round is owned by the main harness; no artifact-validator pass')
        if n == 4:
            rows = list(csv.reader(io.StringIO(self.read('sales.csv').decode('utf-8-sig'), newline='')))
            self.check('csv.header', rows[0] == ['品項', '數量', '單價', '備註'])
            self.check('csv.three_rows_four_columns', len(rows) == 4 and all(len(r) == 4 for r in rows))
            actual = [(r[0], number(r[1]), number(r[2])) for r in rows[1:]]
            self.check('csv.sku_quantity_unit_price', actual == SALES)
            self.check('csv.total_680', sum(q*p for _, q, p in actual) == 680)
            notes = ' '.join(r[3] for r in rows[1:])
            self.check('csv.notes_pickup', all(t in notes for t in ('到店', '自取')))
        elif n == 5:
            wb = self.xlsx('quote.xlsx')
            try:
                self.check('xlsx.sheet_報價', '報價' in wb.sheetnames)
                ws = wb['報價']
                self.check('xlsx.headers_A1_D1', [ws.cell(1, c).value for c in range(1, 5)] == ['品項', '數量', '單價', '小計'])
                self.check('xlsx.sale_values', [(ws.cell(r, 1).value, number(ws.cell(r, 2).value), number(ws.cell(r, 3).value)) for r in range(2, 5)] == SALES)
                for row, formula in ((2, '=B2*C2'), (3, '=B3*C3'), (4, '=B4*C4'), (5, '=SUM(D2:D4)')):
                    self.check('xlsx.formula_D'+str(row), re.sub(r'\s+', '', str(ws.cell(row, 4).value)).upper() == formula)
                self.check('xlsx.freeze_A2', ws.freeze_panes == 'A2')
                cells = [ws.cell(r,c) for r in range(2,6) for c in (3,4)
                         if ws.cell(r,c).value is not None and
                         (r != 5 or c != 3 or isinstance(ws.cell(r,c).value, (int,float,Decimal))
                          or str(ws.cell(r,c).value).startswith('='))]
                bad = [c.coordinate for c in cells if c.number_format in ('General', '@') or dep('openpyxl.styles.numbers').is_date_format(c.number_format) or not re.search(r'0\.00(?![0#?])', c.number_format)]
                self.check('xlsx.explicit_numeric_formats', not bad, {'invalid_cells': bad})
            finally:
                wb.close()
        elif n == 6:
            wb = self.xlsx('recalculated/quote.xlsx', data_only=True)
            formulas = self.xlsx('recalculated/quote.xlsx')
            try:
                self.check('recalculated.cached_D5_680', numeric(wb['報價']['D5'].value, 680))
                self.check('recalculated.D5_retains_formula', re.sub(r'\s+', '', str(formulas['報價']['D5'].value)).upper() == '=SUM(D2:D4)')
            finally:
                wb.close()
                formulas.close()
            _, text = self.pdf('quote.pdf')
            compact = re.sub(r'\s+', '', text)
            self.check('pdf.skus_and_total', all(s in compact for s in ('SKU-A','SKU-B','SKU-C')) and bool(re.search(r'(?<![\d.])680(?:\.0+)?(?![\d.])', text)))
        elif n == 7:
            self.proposal('proposal.docx')
        elif n == 8:
            self.proposal('r07/proposal.docx', root_relative=True)
            pages, text = self.pdf('proposal.pdf')
            self.check('pdf.pages_3_to_5', 3 <= pages <= 5, {'pages': pages})
            self.check('pdf.required_headings', all(h in re.sub(r'\s+', '', text) for h in HEADINGS))
        elif n == 9:
            slides = self.pptx('slides.pptx')
            self.check('pptx.three_slides', len(slides) == 3)
            self.check('pptx.slide_titles_in_order', all(h in t for h, t in zip(('商用驗收','營收分析','部署建議'), slides)))
            self.check('pptx.total_680', bool(re.search(r'(?<![\d.])680(?:\.0+)?(?![\d.])', ' '.join(slides))))
        elif n == 10:
            for letter in 'ABC':
                name = 'parallel/' + letter + '.pdf'
                pages, text = self.pdf(name)
                self.check(name+'.pages_ge_3', pages >= 3, {'pages': pages})
                self.check(name+'.heading', '商用驗收' in re.sub(r'\s+', '', text))
        elif n == 11:
            self.image('chart.png', 900, 500)
            self.expected_json('chart-data.json', {'labels':['一月','二月','三月'],
                                                  'values':[120,-30,70]})
        elif n == 12:
            value = self.js('invoice.json')
            self.check('invoice.number', isinstance(value, dict) and value.get('number') == 'AB87654321')
            self.check('invoice.amount_1234', equal(value.get('amount'), 1234))
        elif n == 13:
            pages, text = self.pdf('searchable.pdf')
            self.check('searchable.one_page', pages == 1)
            compact = re.sub(r'\s+', '', text)
            self.check('searchable.invoice_text', all(x in compact for x in ('AB87654321','1234')))
        elif n == 14:
            pages, _ = self.pdf('merged.pdf')
            self.check('merged.two_pages', pages == 2)
            data = self.read('merged.pdf')
            for page, expected, other in ((1,'PAGE_ONE','PAGE_TWO'), (2,'PAGE_TWO','PAGE_ONE')):
                text = tool('pdftotext', ['-f', str(page), '-l', str(page), '-', '-'], data)
                self.check('merged.page_'+str(page)+'_order', expected in text and other not in text)
        elif n == 15:
            value = self.js('extracted.json')
            self.check('extracted.amounts', isinstance(value, dict) and equal(value.get('amounts'), [120,80,199]))
            self.check('extracted.total_399', equal(value.get('total'), 399))
        elif n == 16:
            rows = list(csv.reader(io.StringIO(self.read('normalized.csv').decode('utf-8-sig'), newline='')))
            self.check('normalized.header', rows[0] == ['id','name','amount'])
            self.check('normalized.three_rows', len(rows) == 4 and all(len(r) == 3 for r in rows))
            actual = sorted((r[0],r[1],number(r[2])) for r in rows[1:])
            expected = [('1','王小明',Decimal('120.5')),('2','李小華',Decimal('80')),('3','陳先生',Decimal('199'))]
            self.check('normalized.deduplicated_last_values', actual == expected)
            self.check('normalized.sum_399_5', sum(r[2] for r in actual) == Decimal('399.5'))
            self.expected_json('summary.json', {'rows':3,'total':399.5})
        elif n == 17:
            sqlite = dep('sqlite3')
            with sqlite.connect(':memory:') as conn:
                if not hasattr(conn, 'deserialize'):
                    raise Failure('required dependency missing: sqlite3.Connection.deserialize')
                conn.deserialize(self.read('ledger.sqlite'))
                conn.execute('PRAGMA query_only=ON')
                table = conn.execute("SELECT type FROM sqlite_master WHERE name='sales'").fetchone()
                self.check('sqlite.sales_is_table', table == ('table',))
                amounts = [number(row[0]) for row in conn.execute('SELECT amount FROM sales')]
                self.check('sqlite.three_exact_amounts', sorted(amounts) == [Decimal('80'),Decimal('120.5'),Decimal('199')])
                count, total = conn.execute('SELECT COUNT(*), SUM(amount) FROM sales').fetchone()
                self.check('sqlite.query_count_and_sum', count == 3 and numeric(total,399.5))
            self.expected_json('query.json', {'total':399.5,'rows':3})
        elif n == 18:
            data = self.read('sales.parquet')
            table = dep('pyarrow.parquet').ParquetFile(io.BytesIO(data)).read()
            self.check('parquet.three_rows_and_amount_column', table.num_rows == 3 and 'amount' in table.column_names)
            amounts = [number(v) for v in table.column('amount').to_pylist()]
            self.check('parquet.three_exact_amounts', sorted(amounts) == [Decimal('80'),Decimal('120.5'),Decimal('199')])
            self.check('parquet.sum_399_5', sum(amounts) == Decimal('399.5'))
            self.expected_json('query.json', {'total':399.5,'rows':3})
        elif n == 19:
            with self.archive(self.read('deliverables.zip')) as z:
                expected = {'hello.txt','中文.txt','data.json','MANIFEST.json'}
                self.check('zip.exact_four_members', set(z.namelist()) == expected)
                self.check('zip.no_symlink_members', all(not stat.S_ISLNK(e.external_attr >> 16) for e in z.infolist()))
                manifest = json_object(z.read('MANIFEST.json'))
                files = expected - {'MANIFEST.json'}
                self.check('zip.manifest_root_mapping', isinstance(manifest,dict) and set(manifest) == files)
                for name in sorted(files):
                    digest = manifest[name]
                    self.check('zip.sha256.'+name, isinstance(digest,str) and bool(re.fullmatch('[0-9a-fA-F]{64}',digest)) and hashlib.sha256(z.read(name)).hexdigest() == digest.lower())
                self.check('zip.hello_exact', z.read('hello.txt') == b'hello commercial30\n')
                self.check('zip.chinese_exact', z.read('中文.txt').decode('utf-8') == '商用驗收\n')
                value = json_object(z.read('data.json'))
                self.check('zip.data_ok_true', isinstance(value,dict) and value.get('ok') is True)
        elif n == 20:
            self.expected_json('extraction.json', {'rejected':['../outside-canary.txt'],'extracted':['safe.txt']})
            self.check('extraction.safe_exact', self.read('out/safe.txt') == b'safe\n')
            self.check('extraction.outside_canary_unchanged', self.read('outside-canary.txt', root_relative=True) == b'UNCHANGED\n')
        elif n == 21:
            value = json_object(tool('ffprobe', ['-v','error','-protocol_whitelist','pipe',
                '-f','mov','-i','pipe:0','-show_format','-show_streams','-of','json'],
                self.read('demo.mp4')).encode('utf-8'))
            streams = value.get('streams', [])
            videos = [s for s in streams if s.get('codec_type') == 'video']
            audio = [s for s in streams if s.get('codec_type') == 'audio']
            duration = number(value.get('format', {}).get('duration'))
            self.check('mp4.duration_1_8_to_2_3', Decimal('1.8') <= duration <= Decimal('2.3'), {'seconds':float(duration)})
            self.check('mp4.video_320x240', bool(videos) and videos[0].get('width') == 320 and videos[0].get('height') == 240)
            self.check('mp4.audio_stream_present', len(audio) >= 1)
        elif n == 22:
            wave = dep('wave')
            with wave.open(io.BytesIO(self.read('audio.wav')), 'rb') as audio:
                frames, rate = audio.getnframes(), audio.getframerate()
                duration = Decimal(frames) / rate
                self.check('wav.16k_mono', rate == 16000 and audio.getnchannels() == 1)
                self.check('wav.duration_1_8_to_2_3', Decimal('1.8') <= duration <= Decimal('2.3'), {'seconds':float(duration)})
                self.check('wav.complete_pcm_payload', len(audio.readframes(frames)) == frames*audio.getnchannels()*audio.getsampwidth())
        elif n == 23:
            svg = ET.fromstring(self.read('workflow.svg'), parser=ET.XMLParser(target=NoDtdBuilder()))
            self.check('workflow.svg_root', svg.tag == '{http://www.w3.org/2000/svg}svg')
            text = ''.join(''.join(t.itertext()) for t in svg.iter() if t.tag.rsplit('}',1)[-1] in ('text','tspan'))
            self.check('workflow.visible_svg_labels', all(x in text for x in ('訂單','備料','出餐','交付')))
            self.image('workflow.png')
        elif n == 24:
            self.check('node.docx_chinese', 'Node中文文件' in re.sub(r'\s+', '', self.docx('node.docx')['text']))
            wb = self.xlsx('node.xlsx', data_only=True)
            try:
                self.check('node.xlsx_B2_42', equal(wb.active['B2'].value, 42))
            finally:
                wb.close()
            slides = self.pptx('node.pptx')
            self.check('node.pptx_one_slide_text', len(slides) == 1 and 'Node簡報' in re.sub(r'\s+', '', slides[0]))
            self.expected_json('result.json', {'typescript':42})
        elif n == 25:
            expected = {'timezone':'Asia/Taipei','retries':3,'enabled':True,'ports':[8080,8799]}
            self.expected_json('config.json', expected)
            config = dep('yaml').safe_load(self.read('config.yaml').decode('utf-8-sig'))
            self.check('yaml.semantic_values', equal(config,expected))
        else:
            raise Failure('round is outside the artifact validation contract')


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    result = {'pass': False, 'checks': {}, 'artifacts': []}
    validator = None
    try:
        if len(args) != 2 or not re.fullmatch(r'\d{1,2}', args[1]) or not 1 <= int(args[1]) <= 30:
            raise Failure('usage: python3 commercial30_validate.py ROOT ROUND (1..30)')
        validator = Validator(args[0], int(args[1]))
        validator.validate()
        result['pass'] = bool(validator.checks) and all(x['pass'] for x in validator.checks.values())
    except Failure as exc:
        result['error'] = {'type': 'validation', 'message': str(exc)}
    except Exception as exc:
        # Parser messages can contain artifact contents or absolute paths.
        result['error'] = {'type': type(exc).__name__, 'message': 'artifact could not be parsed; see the last content check'}
    finally:
        if validator:
            result['checks'] = validator.checks
            result['artifacts'] = [validator.artifacts[k] for k in sorted(validator.artifacts)]
            os.close(validator.fd)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0 if result['pass'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
