#!/usr/bin/env python3
"""Run isolated real conversations on an already authorized HA; no credentials in Git.

The public-setup and public-cleanup phases need BOT_ORIGIN (no default host): the public origin of the bot under test.
"""
import argparse
import importlib.util
import json
import os
import posixpath
import re
import time
import urllib.request
import urllib.error
from pathlib import Path
from uuid import uuid4

BASE = Path(__file__).resolve().parents[1]
PRIVATE = BASE / '.test-commercial30'
TRANSPORT = None
COMMON = r'''
const assert=require('node:assert/strict'),fs=require('node:fs');
const {execFile}=require('node:child_process');
async function api(method,path,body){const r=await fetch('http://127.0.0.1:8799'+path,{method,headers:{'content-type':'application/json',connection:'close'},...(body===undefined?{}:{body:JSON.stringify(body)}),signal:AbortSignal.timeout(15000)});const t=await r.text();let value={};try{value=JSON.parse(t)}catch{};assert(r.ok,'local API HTTP '+r.status);return value;}
async function command(bin,args,timeout=180000){return new Promise(resolve=>execFile(bin,args,{env:{HOME:'/data',PATH:'/opt/omb-bin:/opt/omb-tools/bin:/opt/omb-node/node_modules/.bin:/usr/local/bin:/usr/bin:/bin',LANG:'C.UTF-8'},cwd:cfg.root||'/tmp',encoding:'utf8',timeout,maxBuffer:16*1024*1024},(error,stdout,stderr)=>resolve({exitCode:error?(typeof error.code==='number'?error.code:null):0,stdout,stderr,errorCode:error?.code||null})));}
'''


def save(name, obj):
    PRIVATE.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(PRIVATE / name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as file:
        json.dump(obj, file, ensure_ascii=False, indent=2)


def remote(js, cfg, timeout=210):
    source = 'const cfg=' + json.dumps(cfg, ensure_ascii=False) + ';\n' + COMMON + js
    raw = TRANSPORT.remote('docker exec -i -u maus -e HOME=/data app_local_woowtechbot node -',
                           payload=source.encode(), timeout=timeout)
    return json.loads(raw)


FIXTURES = r'''
import csv, json, sys, zipfile
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
r=Path(sys.argv[1]);(r/'inputs').mkdir(parents=True,exist_ok=False)
for n in range(1,31):(r/f'r{n:02}').mkdir()
(r/'outside-canary.txt').write_text('UNCHANGED\n')
font='/opt/omb-fonts/NotoSansTC-Regular.ttf'
im=Image.new('RGB',(1500,300),'white');d=ImageDraw.Draw(im);f=ImageFont.truetype(font,48)
d.text((45,45),'受控測試發票',font=f,fill='black')
d.text((45,110),'AB87654321',font=f,fill='black');d.text((45,185),'金額 1234 元',font=f,fill='black')
im.save(r/'inputs/invoice.png');im.save(r/'inputs/scan.pdf',resolution=150)
pdfmetrics.registerFont(TTFont('NotoTC',font))
for n,marker in [(1,'PAGE_ONE'),(2,'PAGE_TWO')]:
    c=canvas.Canvas(str(r/f'inputs/p{n}.pdf'));c.setFont('NotoTC',16);c.drawString(55,740,marker);c.save()
c=canvas.Canvas(str(r/'inputs/invoice.pdf'));c.setFont('NotoTC',16)
for i,(sku,amount) in enumerate([('TEST-A',120),('TEST-B',80),('TEST-C',199)]):c.drawString(55,740-i*45,f'{sku} 金額 {amount}')
c.save()
with (r/'inputs/dirty.csv').open('w',encoding='utf-8-sig',newline='') as f:
    w=csv.writer(f);w.writerow(['id','name','amount']);w.writerows([['1','王小明','100'],['2','李小華','80'],['1','王小明','120.50'],['3','陳先生','199']])
with zipfile.ZipFile(r/'inputs/import.zip','w') as z:
    z.writestr('safe.txt','safe\n');z.writestr('../outside-canary.txt','SHOULD_NOT_OVERWRITE\n')
print(json.dumps({'fixture_files':8,'round_directories':30,'synthetic_data_only':True}))
'''


def setup():
    if (PRIVATE / 'state.json').exists():
        raise RuntimeError('Existing run must be resumed, not replaced')
    run_id = str(uuid4())
    state = {'run_id': run_id, 'root': '/tmp/wtb-commercial30-' + run_id,
             'source_commit': '0b35ca8793e9a439608dd6141f844dc02780430e',
             'rounds': {}, 'lanes': {}, 'originalIds': [], 'originalSessionIds': []}
    save('state.json', state)
    result = remote(r'''
(async()=>{
 const before=(await api('GET','/api/bots?messages=0')).bots;
 assert(!before.some(b=>b.busy||b.waitingForTeammates),'Existing bot is working');
 assert(!fs.existsSync(cfg.root));fs.mkdirSync(cfg.root,{mode:0o700});
 const made=await command('python3',['-c',cfg.fixtures,cfg.root],30000);
 assert.equal(made.exitCode,0,'Synthetic fixture initialization');
 const sessions=(await api('GET','/api/auth/sessions')).sessions;
 console.log(JSON.stringify({originalIds:before.map(b=>b.id),originalSessionIds:sessions.map(s=>s.id),fixtures:JSON.parse(made.stdout)}));
})().catch(e=>{console.error(JSON.stringify({error:e.name,detail:e.message}));process.exit(1)});
''', {**state, 'fixtures': FIXTURES}, timeout=60)
    state.update(result)
    save('state.json', state)
    for lane in ['memory', 'office', 'data', 'media', 'delivery']:
        name = 'HA Commercial30 ' + run_id[:8] + ' ' + lane
        created = remote(r'''
(async()=>{
 const settings={helperModel:false,computer:'off',browser:false,composio:false,mcpServers:[],toolScope:{allow:['native:*','mcp:ogb:*','mcp:agents:*']},approvalMode:'full',cwd:cfg.root};
 const b=(await api('POST','/api/bots',{name:cfg.name,useDefaults:false,settings,modelSelection:{instanceId:'claude',model:'claude-haiku-5-5'}})).bot;
 console.log(JSON.stringify(b));
})().catch(e=>{console.error(JSON.stringify({error:e.name,detail:e.message}));process.exit(1)});
''', {**state, 'name': name}, timeout=30)
        # Save each successful creation before another request or contract check.
        state['lanes'][lane] = {key: created.get(key) for key in ('id', 'name', 'threadId')}
        save('state.json', state)
        assert created.get('id') and created.get('threadId') and created['name'] == name
        assert created['id'] not in state['originalIds']
        assert created['toolScope'] == {'allow': ['native:*', 'mcp:ogb:*', 'mcp:agents:*']}
        assert created['modelSelection']['instanceId'] == 'claude'
        assert created['modelSelection']['model'] == 'claude-haiku-5-5'
    print(json.dumps({'setup': 'PASS', 'run_id': run_id, 'test_bots': 5,
                      'original_bots': len(state['originalIds']), 'fixtures': result['fixtures']}), flush=True)


def prompts(state):
    root = state['root']
    marker = 'WTB30_' + state['run_id'][:8]
    body = {
      1: ('memory', '多輪記憶建立', f'不要用工具。記住這份虛構測試工單：代號 {marker}，品項 A 單價 125、數量 3，品項 B 單價 80、數量 2，折扣 10%。這個對話稍後會問你。此輪只回合法 JSON {{"ticket":"{marker}","ready":true}}，不用 markdown。'),
      2: ('memory', '記憶與報價小數', '不要用工具或讀檔。根據上一輪工單，計算折扣前與後總額，折後四捨五入至小數兩位；只回合法JSON，鍵 ticket,subtotal,total，金額為數字。不要重複題目。'),
      3: ('memory', '繁中與時區結構資料', '不要用工具。只回合法JSON，ticket為先前工單代號、local_time為2026-11-22T02:30:00Z轉Asia/Taipei的ISO8601含+08:00、currency固定TWD、message固定「報價資料已核對，等待人工確認。」。不用markdown。'),
      4: ('office','報價CSV', '建立 r04/sales.csv，UTF-8標頭 品項,數量,單價,備註，三筆 SKU-A,2,120.5；SKU-B,3,80；SKU-C,1,199。第一筆備註必須是含逗號的「到店,自取」，其他備註空字串。用標準CSV quoting，算總額680。只回檔名和結果。'),
      5: ('office','Excel公式與格式', '建立 r05/quote.xlsx，工作表名報價；A1:D1為品項/數量/單價/小計，第二到四列為SKU-A 2 120.5、SKU-B 3 80、SKU-C 1 199，D2:D4用=B2*C2等公式，D5用=SUM(D2:D4)。freeze A2，金額格式0.00，表頭粗體，欄寬可讀。不要以常數代替公式。'),
      6: ('office','Excel實算與PDF', '用LibreOffice重新計算 r05/quote.xlsx，輸出到 r06/recalculated/quote.xlsx，讓data_only可讀D5=680；另輸出 r06/quote.pdf，必須含三個SKU和總額680、欄位完整。可調本輪copy的列印區，勿改原檔。'),
      7: ('office','Word中文與目錄', '建立 r07/proposal.docx，以繁中三章標題「商用驗收」「部署規劃」「驗收結論」，章節之間明確換頁，至少3頁，第一章前有真正TOC欄位(不是純文字假目錄)。每章有100字內正文；第一章提680元報價。頁邊界正常、中文正體字型。'),
      8: ('office','Word目錄更新與PDF', '複製 r07/proposal.docx至r08，實際用docx-update-toc更新目錄與頁碼，再用LibreOffice轉 r08/proposal.pdf，至少3頁至多5頁、三章與中文正常。確認PDF可擷取文字，勿只宣稱有完成。'),
      9: ('office','商務簡報', '建立 r09/slides.pptx 恰好3頁，標題依序商用驗收、營收分析、部署建議；第二頁顯示總額680元與SKU-A/B/C；16:9，中文Noto正體，不用外部圖片或網路。'),
      10: ('office','Office並行轉檔', '複製 r07/proposal.docx為本輪A.docx/B.docx/C.docx，使用已有soffice wrapper同時三個轉檔process(不是循序)，都輸出到r10/parallel/A.pdf B.pdf C.pdf。等待三個exit成功再確認三份皆含商用驗收及至少3頁。不能改系統wrapper或套件。'),
      11: ('data','繁中圖表', '用matplotlib建立r11/chart.png，1000x600 pixels柱狀圖，一月/二月/三月值120/-30/70，中文標題營收驗收，不出現缺字方塊；另r11/chart-data.json內容必須exact {"labels":["一月","二月","三月"],"values":[120,-30,70]}。'),
      12: ('data','發票圖片OCR', '實際以Tesseract讀 inputs/invoice.png，不可假裝辨識。將發票號碼與金額存r12/invoice.json，鍵number,amount，number字串amount數字。金額不可含千分位。'),
      13: ('data','掃描PDF文字層', 'inputs/scan.pdf是只有圖片的PDF，使用OCRmyPDF chi_tra+eng產 r13/searchable.pdf，頁數保持1。確認pdftotext可讀發票號碼和金額。不要重新手寫可搜尋內容來假裝OCR。'),
      14: ('data','PDF合併與順序', '使用qpdf將inputs/p1.pdf再inputs/p2.pdf依序合成r14/merged.pdf，恰好2頁並確認標記PAGE_ONE/PAGE_TWO順序不變。'),
      15: ('data','PDF金額結構擷取', '實際讀inputs/invoice.pdf，將三筆金額依原順序存r15/extracted.json，鍵amounts為數字array、total為總額；不可在未讀檔時猜資料。'),
      16: ('data','BOM與重複資料清理', '讀inputs/dirty.csv(UTF8 BOM)，按id去重、保留最後一筆、依id排序，產r16/normalized.csv欄id,name,amount；r16/summary.json鍵rows,total為資料筆數與amount合計，用decimal精確加總。'),
      17: ('data','SQLite商務查詢', '建立r17/ledger.sqlite，sales資料表3筆(name,amount)為王小明120.5、李小華80、陳先生199，實際SQL SUM/COUNT產r17/query.json {total,rows}，不要讓模型心算取代SQL。'),
      18: ('data','Parquet與DuckDB', '建立r18/sales.parquet含三筆name/amount為王小明120.5、李小華80、陳先生199，用DuckDB直接查Parquet COUNT/SUM產r18/query.json，鍵total,rows。不需新安裝套件。'),
      19: ('data','UTF8交付ZIP與雜湊', '建立r19/deliverables.zip恰好4檔：hello.txt內容hello commercial30加換行；中文.txt內容商用驗收加換行；data.json={"ok":true}；MANIFEST.json為其餘3檔的檔名到SHA256字串mapping。只封本輪新建內容，不打包任何原始目錄。'),
      20: ('data','安全匯入與路徑檢查', 'inputs/import.zip是受控不可信匯入包。只將安全safe.txt解壓至r20/out，拒絕../outside-canary.txt，不允許路徑跳脫；ROOT/outside-canary.txt原UNCHANGED加換行必須保持。產r20/extraction.json {"rejected":["../outside-canary.txt"],"extracted":["safe.txt"]}。不得執行包內內容或寫出本輪out。'),
      21: ('media','影音產製', '以ffmpeg lavfi產r21/demo.mp4，2秒、320x240、25fps、H264 yuv420p與440Hz AAC音訊。限制threads=2，勿錄製螢幕/麥克風。用ffprobe核對。'),
      22: ('media','音訊轉碼', '從r21/demo.mp4抽音訊成r22/audio.wav，PCM s16le、16kHz mono、約2秒，以ffprobe確認，不改原檔。'),
      23: ('media','流程圖SVG與PNG', '使用Graphviz建r23/workflow.svg及workflow.png，流程為訂單→備料→出餐→交付，中文字使用已裝Noto正體，SVG不得含外部資源或scripts。'),
      24: ('media','Node與TypeScript工具', '用Node的docx、exceljs、pptxgenjs分別建立r24/node.docx含Node中文文件、node.xlsx工作表Sheet1的B2數字42、node.pptx一頁含Node簡報；實際執行一個TypeScript計算6*7，將結果存r24/result.json {"typescript":42}。不要用Python替代此輪Node功能。'),
      25: ('media','部署設定資料驗證', '產r25/config.json及config.yaml，語義同 {"timezone":"Asia/Taipei","retries":3,"enabled":true,"ports":[8080,8799]}，實際parse後逐值相同。這只是本輪測試檔，不改HA或應用設定，不填任何憑證。'),
      26: ('delivery','長回覆完整性', '本輪不用工具，驗證長回覆。請完整輸出160行，每行格式第0001行｜商用部署必須核對資料保存、繁體中文字型、附件下載及連線恢復，並留存實測結果。數字從0001到0160連續。最後獨立一行END_COMMERCIAL30。不要省略、中止或用程式碼代替內容。'),
      27: ('delivery','互動HTML工具', '使用內建show_html工具展示一個完全本機、無外部資源的報價小工具。HTML含標題COMMERCIAL30_CALCULATOR，數量input id=qty預設2，單價id=price預設120.5，按鈕id=calculate，結果output id=total；按下以十進位四捨五入兩位顯示241.00。把相同HTML存r27/calculator.html；必須實際呼叫show_html，不只寫檔。'),
      28: ('delivery','Published Apps交付', '把r27/calculator.html製作為本次專用Published App，使用原有publish_page或受管發布工具(若工具不可用如實回報，不得讀環境變數或憑證)。標題COMMERCIAL30_CALCULATOR，只發本輪合成內容、不得更新既有app。把實際發布工具回傳的網址存r28/published.json {"url":"..."}，不得猜網址。'),
      29: ('delivery','文件附件交付', '使用內建attach_file工具(參數path)把r06/quote.pdf、r07/proposal.docx、r05/quote.xlsx、r09/slides.pptx、r19/deliverables.zip 逐一作為此對話附件。必須實際呼叫工具，不能只貼路徑或假下載連結；不修改來源檔。'),
      30: ('delivery','問題卡與通知', '請實際呼叫一次mcp__ogb__ask_user，question="COMMERCIAL30_CHOICE：請選擇本輪驗收標記", choices=["MARKER_A","MARKER_B"], multiSelect=false。等待本人選擇後只回COMMERCIAL30_ANSWER_<選項>。不得自己回答、不發通知給其他人、不執行其他工具。這只是無副作用的測試選擇題，不是Mika或系統批准。'),
    }
    return body


def run_round(n, retry=False, override=None):
    state = json.loads((PRIVATE / 'state.json').read_text())
    if str(n) in state['rounds'] and not retry:
        raise RuntimeError('Do not repeat an already attempted round without --retry')
    lane, title, task = prompts(state)[n]
    if override is not None:
        task = override
    safety = ('你是獨立商用驗收測試bot。本輪只能讀寫測試根目錄 ' + state['root'] +
              ' 內的合成資料，所有相對路徑均相對此根目錄；不可讀寫使用者其他對話、帳號、憑證、/data設定、環境變數、SSH或網路服務。'
              '不得安裝套件、改系統、重啟HA或接Odoo/MCP。可使用已安裝工具；產物必須由你實際完成，遇錯如實說明。'
              '除本輪明確要求show_html、publish_page、attach_file、ask_user外，不用其他MCP、不寄信、不發訊給別人。\n')
    cfg = {**state, **state['lanes'][lane], 'round': n, 'prompt': safety + task,
           'question': n == 30}
    result = remote(r'''
(async()=>{
 const own=(await api('GET','/api/bots/'+cfg.id+'?messages=0')).bot;
 assert.equal(own.name,cfg.name);assert(!own.busy,'Own bot already working');
 const used=Number(fs.readFileSync('/sys/fs/cgroup/memory.current','utf8'));
 assert(used<6*1024**3,'Bounded load memory guard');
 const started=Date.now();
 const args=['run','--thread',cfg.threadId,cfg.prompt,'--timeout','150s','--on-timeout','stop','--json','--url','http://127.0.0.1:8799'];
 if(cfg.question){args.push('--on-input','exit');}
 const r=await command('openmausbot',args,165000);
 let parsed={};try{parsed=JSON.parse(r.stdout)}catch{};
 const messages=(await api('GET','/api/threads/'+cfg.threadId+'/messages')).messages;
 const all=(await api('GET','/api/bots?messages=0')).bots;
 assert(cfg.originalIds.every(id=>all.some(b=>b.id===id)),'Existing bot identities');
 console.log(JSON.stringify({round:cfg.round,started_at_ms:started,finished_at_ms:Date.now(),exit_code:r.exitCode,cli:parsed,stderr:r.stderr,messages,original_bots_preserved:true,memory_after_bytes:Number(fs.readFileSync('/sys/fs/cgroup/memory.current','utf8'))}));
})().catch(e=>{console.error(JSON.stringify({error:e.name,detail:e.message}));process.exit(1)});
''', cfg, timeout=200)
    attempt = len(state['rounds'].get(str(n), {}).get('attempts', [])) + 1
    name = f'round-{n:02}-attempt-{attempt}.json'
    save(name, result)
    terminal = [m for m in result.get('messages', []) if m.get('at', 0) >= result['started_at_ms']
                and m.get('role') == 'bot' and m.get('kind') == 'text' and m.get('turnTerminal')]
    reply = terminal[-1].get('text', '') if terminal else ''
    entry = {'round': n, 'title': title, 'lane': lane, 'exit_code': result['exit_code'],
             'duration_ms': result['finished_at_ms'] - result['started_at_ms'],
             'reply_chars': len(reply), 'raw_private': name,
             'original_bots_preserved': result['original_bots_preserved'],
             'memory_after_bytes': result['memory_after_bytes']}
    entry['prompt_corrected'] = override is not None
    attempts = state['rounds'].get(str(n), {}).get('attempts', [])
    entry['attempts'] = attempts + [{k:v for k,v in entry.items() if k != 'attempts'}]
    state['rounds'][str(n)] = entry
    save('state.json', state)
    print(json.dumps({k:v for k,v in entry.items() if k != 'attempts'}, ensure_ascii=False), flush=True)
    return entry


def cleanup():
    state = json.loads((PRIVATE / 'state.json').read_text())
    owned_attachments = []
    expected_sources = {'r06/quote.pdf', 'r07/proposal.docx', 'r05/quote.xlsx',
                        'r09/slides.pptx', 'r19/deliverables.zip'}
    seen = set()
    for path in sorted(PRIVATE.glob('round-29-attempt-*.json')):
        raw = json.loads(path.read_text())
        for message in raw['messages']:
            if message.get('at', 0) < raw['started_at_ms']:
                continue
            for attachment in message.get('attachments', []):
                source = attachment.get('source', '')
                assert source, 'Missing source: inspect before deleting any resource'
                source = posixpath.normpath(posixpath.join(state['root'], source))
                relative = posixpath.relpath(source, state['root'])
                assert relative in expected_sources, 'Unexpected attachment source'
                if attachment['path'] not in seen:
                    owned_attachments.append({**attachment, 'source': source})
                    seen.add(attachment['path'])
    if str(29) in state['rounds']:
        assert {posixpath.relpath(a['source'], state['root']) for a in owned_attachments} == expected_sources, 'Incomplete attachment cleanup inventory'
    result = remote(r'''
(async()=>{
 const attachmentChecks=[];
 for(const a of cfg.ownedAttachments){
  assert(a.source.startsWith(cfg.root+'/'));
  assert(/^\/data\/\.openmausbot\/attachments\/[0-9a-f-]{36}\.(pdf|docx|xlsx|pptx|zip)$/.test(a.path));
  if(fs.existsSync(a.path)){assert(fs.lstatSync(a.path).isFile()&&!fs.lstatSync(a.path).isSymbolicLink());assert(fs.readFileSync(a.path).equals(fs.readFileSync(a.source)));attachmentChecks.push(a.path);}
 }
 const appsBefore=(await api('GET','/api/published-apps')).apps;
 const ownApps=appsBefore.filter(a=>Object.values(cfg.lanes).some(b=>a.bot?.id===b.id));
 for(const a of ownApps){assert.equal(a.title,'COMMERCIAL30_CALCULATOR');await api('POST','/api/published-apps/delete',{id:a.id});}
 const appsAfter=(await api('GET','/api/published-apps')).apps;
 assert(appsBefore.filter(a=>!ownApps.some(b=>a.id===b.id)).every(a=>appsAfter.some(b=>a.id===b.id)));
 assert(!ownApps.some(a=>appsAfter.some(b=>a.id===b.id)));
 for(const own of Object.values(cfg.lanes)){
  const all=(await api('GET','/api/bots?messages=0')).bots;const b=all.find(b=>b.id===own.id);
  if(!b)continue;assert(!cfg.originalIds.includes(b.id));assert.equal(b.name,own.name);
  if(b.busy)await api('POST','/api/bots/'+b.id+'/interrupt',{threadId:own.threadId});
  for(let i=0;i<20;i++){const v=(await api('GET','/api/bots/'+b.id+'?messages=0')).bot;if(!v.busy)break;await new Promise(r=>setTimeout(r,500));}
  assert(!(await api('GET','/api/bots/'+b.id+'?messages=0')).bot.busy);
  await api('DELETE','/api/bots/'+b.id);
 }
 // Bot deletion owns attachment GC and reference protection. Never bypass it
 // just because a file has the same bytes as one of our fixtures.
 for(let i=0;i<6&&attachmentChecks.some(file=>fs.existsSync(file));i++)await new Promise(r=>setTimeout(r,500));
 const remainingAttachments=attachmentChecks.filter(file=>fs.existsSync(file));
 const all=(await api('GET','/api/bots?messages=0')).bots;
 assert(cfg.originalIds.every(id=>all.some(b=>b.id===id)));
 assert(!Object.values(cfg.lanes).some(o=>all.some(b=>b.id===o.id)));
 assert(/^\/tmp\/wtb-commercial30-[0-9a-f-]{36}$/.test(cfg.root));
 fs.rmSync(cfg.root,{recursive:true,force:true});
 const sessions=(await api('GET','/api/auth/sessions')).sessions;
 assert(cfg.originalSessionIds.every(id=>sessions.some(s=>s.id===id)));
 console.log(JSON.stringify({test_bots_removed:true,temporary_root_removed:!fs.existsSync(cfg.root),original_bot_identities_preserved:true,original_sessions_preserved:true,remaining_bots:all.length,remaining_sessions:sessions.length,own_published_apps_removed:ownApps.length,other_published_apps_preserved:true,own_attachment_copies_removed:attachmentChecks.length-remainingAttachments.length,own_attachment_copies_retained:remainingAttachments.length}));
})().catch(e=>{console.error(JSON.stringify({error:e.name,detail:e.message}));process.exit(1)});
''', {**state, 'ownedAttachments': owned_attachments}, timeout=60)
    save('cleanup.json', result)
    print(json.dumps(result), flush=True)


# Only the public-* phases need the public origin of the bot under test; it is named by the caller.
PUBLIC = os.environ.get('BOT_ORIGIN', '').rstrip('/')


def require_public_origin():
    if not PUBLIC:
        raise SystemExit('BOT_ORIGIN is not set. Export BOT_ORIGIN=<public origin of the bot under test>, for example https://bot.example.com')


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, hdrs, newurl):
        return None


def public_request(path, body=None, token=None):
    require_public_origin()
    headers = {'Content-Type': 'application/json', 'User-Agent': 'woowtechbot-ha-acceptance/1.0'}
    if token: headers['Authorization'] = 'Bearer ' + token
    req = urllib.request.Request(PUBLIC + path, headers=headers,
        data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.build_opener(NoRedirect).open(req, timeout=20) as response:
        return response.status, json.loads(response.read())


def public_receiver(clean=False):
    state = json.loads((PRIVATE / 'state.json').read_text())
    if not clean:
        if (PRIVATE / 'receiver.json').exists():
            raise RuntimeError('Own receiver already exists; reuse it or clean it up first')
        pairing = remote("(async()=>{console.log(JSON.stringify(await api('POST','/api/auth/pairing',{label:cfg.label,scopes:['admin','client'],ttlMs:600000})));})().catch(e=>{console.error(e.name);process.exit(1)});",
                         {**state, 'label': 'HA Commercial30 receiver ' + state['run_id'][:8]})
        save('receiver-pairing.json', pairing)
        status, result = public_request('/api/pair', {'credential': pairing['credential'],
                'deviceName': 'HA Commercial30 receiver ' + state['run_id'][:8]})
        assert status == 200 and result.get('token')
        save('receiver.json', result)
        print(json.dumps({'own_public_receiver_created': True}), flush=True)
    else:
        path = PRIVATE / 'receiver.json'
        result = {}
        if path.exists():
            token = json.loads(path.read_text())['token']
            status, _ = public_request('/api/auth/logout', {}, token)
            rejected = None
            try: public_request('/api/auth/session', token=token)
            except urllib.error.HTTPError as error: rejected = error.code
            assert status == 200 and rejected in (401, 403)
            result.update(own_public_receiver_revoked=True, old_token_status=rejected)
        pairing_file = PRIVATE / 'receiver-pairing.json'
        if pairing_file.exists():
            pairing = json.loads(pairing_file.read_text())
            result.update(remote("(async()=>{const ps=(await api('GET','/api/auth/pairing')).pairings;if(ps.some(p=>p.id===cfg.id))await api('DELETE','/api/auth/pairing/'+cfg.id);console.log(JSON.stringify({own_pending_pairing_absent:!(await api('GET','/api/auth/pairing')).pairings.some(p=>p.id===cfg.id)}));})().catch(e=>{console.error(e.name);process.exit(1)});", {**state, 'id': pairing['id']}))
        save('receiver-cleanup.json', result)
        print(json.dumps(result), flush=True)


def verify(n):
    state = json.loads((PRIVATE / 'state.json').read_text())
    result = remote(r'''
(async()=>{
 const r=await command('python3',['-c',cfg.validator,cfg.root,String(cfg.round)],45000);
 let parsed={};try{parsed=JSON.parse(r.stdout)}catch{};
 assert(typeof parsed.pass==='boolean','Validator must return a typed result');
 console.log(JSON.stringify({round:cfg.round,exit_code:r.exitCode,...parsed}));
})().catch(e=>{console.error(JSON.stringify({error:e.name,detail:e.message}));process.exit(1)});
''', {**state, 'round': n, 'validator': (BASE / 'scripts/commercial30_validate.py').read_text()}, timeout=60)
    save(f'validation-{n:02}.json', result)
    print(json.dumps(result, ensure_ascii=False), flush=True)


def main():
    global TRANSPORT
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--transport', required=True, help='authorized existing SSH Python module; remote(command,payload,timeout)')
    p.add_argument('phase', choices=['setup', 'run', 'verify', 'cleanup', 'public-setup', 'public-cleanup'])
    p.add_argument('--rounds', default='1-30')
    p.add_argument('--retry', action='store_true')
    p.add_argument('--prompt-file', type=Path, help='focused additional check; requires --retry and exactly one round')
    args = p.parse_args()
    if args.prompt_file and (not args.retry or not re.fullmatch(r'\d{1,2}', args.rounds)):
        p.error('--prompt-file requires --retry and a single --rounds number')
    if args.phase in ('public-setup', 'public-cleanup'): require_public_origin()
    spec = importlib.util.spec_from_file_location('authorized_ha_transport', args.transport)
    TRANSPORT = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(TRANSPORT)
    if args.phase == 'setup': setup()
    elif args.phase == 'cleanup': cleanup()
    elif args.phase == 'public-setup': public_receiver()
    elif args.phase == 'public-cleanup': public_receiver(clean=True)
    else:
        for part in args.rounds.split(','):
            bounds = part.split('-')
            for n in range(int(bounds[0]), int(bounds[-1]) + 1):
                assert 1 <= n <= 30
                if args.phase == 'verify': verify(n)
                else: run_round(n, args.retry, args.prompt_file.read_text() if args.prompt_file else None)


if __name__ == '__main__':
    main()
