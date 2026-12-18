import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { execFile } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { promisify } from 'node:util';

const execFileAsync = promisify(execFile);
const base = 'http://127.0.0.1:8080';
const token = process.env.FIXTURE_TOKEN;
const work = process.env.LOAD_WORKDIR;
const mode = process.argv[2] || 'load';
const report = {
  result: 'FAIL',
  mode,
  checks: {},
  artifacts: {},
  workload: { concurrentPipelines: ['docx-pdf-text', 'csv-pandas-duckdb', 'synthetic-image-tesseract'], sseStreams: 4, healthIntervalMs: 500, httpDurationSeconds: 35 },
  latenciesMs: {},
};

function digest(file) {
  return createHash('sha256').update(fs.readFileSync(file)).digest('hex');
}

async function command(file, args, timeout = 90000) {
  await execFileAsync(file, args, { cwd: work, timeout, maxBuffer: 1024 * 1024 });
}

async function documentPipeline() {
  const py = `from docx import Document\nd=Document()\nd.add_heading('合成負載報告', 1)\nd.add_paragraph('訂單數量 120，總金額 4200 元。')\nd.save('report.docx')\n`;
  await command('python3', ['-c', py]);
  await command('timeout', ['90', 'soffice', '--headless', '--convert-to', 'pdf', '--outdir', work, path.join(work, 'report.docx')]);
  const { stdout } = await execFileAsync('pdftotext', [path.join(work, 'report.pdf'), '-'], { timeout: 15000, maxBuffer: 1024 * 1024 });
  assert.match(stdout, /訂單數量/);
  assert.match(stdout, /4200/);
  return ['report.docx', 'report.pdf'];
}

async function dataPipeline() {
  const py = `import csv\nwith open('orders.csv','w',encoding='utf-8',newline='') as f:\n w=csv.writer(f); w.writerow(['category','amount']); w.writerows([('A',100),('A',200),('B',900),('B',1100),('C',1900)])\nimport pandas as pd\ndf=pd.read_csv('orders.csv'); got=df.groupby('category').amount.sum().to_dict(); assert got=={'A':300,'B':2000,'C':1900},got\nimport duckdb\nrows=duckdb.sql(\"select category, sum(amount) total from read_csv_auto('orders.csv') group by 1 order by 1\").fetchall()\nassert rows==[('A',300),('B',2000),('C',1900)],rows\nopen('aggregate.json','w',encoding='utf-8').write('{\\\"groups\\\":3,\\\"total\\\":4200}\\n')\n`;
  await command('python3', ['-c', py]);
  const result = JSON.parse(fs.readFileSync(path.join(work, 'aggregate.json'), 'utf8'));
  assert.deepEqual(result, { groups: 3, total: 4200 });
  return ['orders.csv', 'aggregate.json'];
}

async function ocrPipeline() {
  const py = `from PIL import Image,ImageDraw,ImageFont\nim=Image.new('RGB',(1100,160),'white'); d=ImageDraw.Draw(im); f=ImageFont.truetype('/opt/omb-fonts/NotoSansTC-Regular.ttf',44); d.text((20,45),'發票號碼 AB12345678 金額 1234 元',font=f,fill='black'); im.save('invoice.png')\n`;
  await command('python3', ['-c', py]);
  const { stdout } = await execFileAsync('tesseract', ['invoice.png', 'stdout', '-l', 'chi_tra+eng'], { cwd: work, timeout: 30000, maxBuffer: 1024 * 1024 });
  const compact = stdout.replaceAll(/\s/g, '');
  assert.match(compact, /12345678/);
  assert.match(compact, /1234/);
  fs.writeFileSync(path.join(work, 'ocr-result.txt'), compact, { mode: 0o600 });
  return ['invoice.png', 'ocr-result.txt'];
}

async function httpWorker(index, durationMs) {
  const controller = new AbortController();
  let sseBytes = 0;
  let sseEnded = false;
  let sseOpenThroughLoad = false;
  let healthCount = 0;
  const latency = [];
  const response = await fetch(`${base}/api/events`, {
    headers: { authorization: `Bearer ${token}`, accept: 'text/event-stream' },
    signal: controller.signal,
  });
  assert.equal(response.status, 200, `SSE worker ${index} status`);
  assert.match(response.headers.get('content-type') || '', /text\/event-stream/i);
  const reading = (async () => {
    const reader = response.body.getReader();
    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done) { sseEnded = true; break; }
        sseBytes += value.byteLength;
      }
    } finally {
      try { await reader.cancel(); } catch {}
    }
  })().catch(error => {
    if (!controller.signal.aborted) throw error;
  });
  const endAt = Date.now() + durationMs;
  try {
    while (Date.now() < endAt) {
      const started = performance.now();
      const health = await fetch(`${base}/api/health`, { signal: controller.signal });
      await health.arrayBuffer();
      latency.push(performance.now() - started);
      assert.equal(health.status, 200, `health worker ${index}`);
      healthCount++;
      await new Promise(resolve => setTimeout(resolve, 500));
    }
    sseOpenThroughLoad = !sseEnded;
  } finally {
    controller.abort();
    await Promise.race([reading, new Promise(resolve => setTimeout(resolve, 2000))]);
  }
  assert(healthCount > 0);
  assert.equal(sseOpenThroughLoad, true, `SSE worker ${index} ended during load`);
  return { healthCount, latency, sseBytes, sseConnected: true };
}

function percentile(values, p) {
  const sorted = [...values].sort((a, b) => a - b);
  return Number(sorted[Math.min(sorted.length - 1, Math.ceil(sorted.length * p) - 1)].toFixed(2));
}

try {
  assert(work && path.isAbsolute(work), 'work directory must be supplied as an absolute path');
  fs.mkdirSync(work, { recursive: true, mode: 0o700 });
  if (mode === 'restart-verify') {
    const manifestPath = path.join(work, 'artifact-manifest.json');
    const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
    for (const [name, hash] of Object.entries(manifest)) {
      assert.equal(digest(path.join(work, name)), hash, `artifact changed after restart: ${name}`);
    }
    const health = await fetch('http://127.0.0.1:8799/api/health');
    assert.equal(health.status, 200);
    report.checks = { artifactsSurvivedStopStart: true, httpHealth: true };
    report.artifacts = Object.keys(manifest);
    report.result = 'PASS';
    console.log(JSON.stringify(report));
  } else {
    assert.equal(mode, 'load', 'unknown mode');
    assert(token, 'synthetic fixture auth missing');
    // Use one deterministic per-container directory so the evidence survives docker stop/start.
    fs.rmSync(work, { recursive: true, force: true });
    fs.mkdirSync(work, { recursive: true, mode: 0o700 });
    const started = Date.now();
    const pipelines = await Promise.all([
      documentPipeline().then(files => ({ name: 'documentConversion', files })),
      dataPipeline().then(files => ({ name: 'dataProcessing', files })),
      ocrPipeline().then(files => ({ name: 'ocr', files })),
      Promise.all(Array.from({ length: 4 }, (_, i) => httpWorker(i + 1, 35000))).then(rows => ({ name: 'http', rows })),
    ]);
    const elapsed = Date.now() - started;
    const http = pipelines.find(x => x.name === 'http').rows;
    const latencies = http.flatMap(x => x.latency);
    assert(http.every(x => x.sseConnected && x.healthCount > 0));
    assert(http.every(x => x.sseBytes >= 0));
    const artifactNames = pipelines.filter(x => x.files).flatMap(x => x.files);
    const manifest = Object.fromEntries(artifactNames.map(name => [name, digest(path.join(work, name))]));
    fs.writeFileSync(path.join(work, 'artifact-manifest.json'), JSON.stringify(manifest, null, 2) + '\n', { mode: 0o600 });
    report.checks = { documentConversion: true, dataProcessing: true, ocr: true, httpHealth: true, sse: true };
    report.artifacts = artifactNames.map(name => ({ name, sha256: manifest[name] }));
    report.http = {
      healthRequests: http.reduce((n, row) => n + row.healthCount, 0),
      sseStreams: http.length,
      sseConnected: http.every(row => row.sseConnected),
      p50LatencyMs: percentile(latencies, 0.50),
      p95LatencyMs: percentile(latencies, 0.95),
      maxLatencyMs: Number(Math.max(...latencies).toFixed(2)),
    };
    report.durationMs = elapsed;
    assert(elapsed <= 120000, 'concurrent workload exceeded 120 second bound');
    report.result = 'PASS';
    console.log(JSON.stringify(report));
  }
} catch (error) {
  report.error = error?.name === 'AssertionError' ? 'artifact-or-protocol-assertion-failed' : 'workload-command-or-protocol-failed';
  process.exitCode = 1;
  console.log(JSON.stringify(report));
}
