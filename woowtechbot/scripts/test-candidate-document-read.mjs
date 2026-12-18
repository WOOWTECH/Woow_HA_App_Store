// Synthetic integration only: scripted loopback model, real API/upload/turn/parser.
// Run inside verify-image.sh's disposable fresh-HOME, network-none container.
// This does NOT establish live-model selection or commercial/mobile acceptance.
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { execFileSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { setTimeout as sleep } from 'node:timers/promises';

const base = 'http://127.0.0.1:8799';
let stage = 'runtime';
let current;
const problems = [];
const evidence = [];
async function request(path, method = 'GET', body) {
  return fetch(base + path, { method, redirect: 'error', signal: AbortSignal.timeout(10000),
    headers: { origin: base, 'content-type': 'application/json' },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }) });
}
async function api(path, method = 'GET', body, status = 200) {
  const res = await request(path, method, body);
  assert.equal(res.status, status);
  return res.json();
}
function pdf(text) {
  const stream = `BT /F1 12 Tf 50 750 Td (${text}) Tj ET`;
  const objects = ['<< /Type /Catalog /Pages 2 0 R >>', '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>', `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`];
  let out = '%PDF-1.4\n';
  const offsets = [];
  for (const [i, object] of objects.entries()) { offsets.push(out.length); out += `${i + 1} 0 obj\n${object}\nendobj\n`; }
  const start = out.length;
  out += `xref\n0 6\n0000000000 65535 f \n${offsets.map(n => `${String(n).padStart(10, '0')} 00000 n \n`).join('')}trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n${start}\n%%EOF\n`;
  return Buffer.from(out);
}
const frame = (delta, finish_reason) => `data: ${JSON.stringify({ choices: [{ index: 0, delta, finish_reason }] })}\n\n`;
const provider = createServer(async (req, res) => {
  try {
    if (req.method === 'GET') {
      res.setHeader('content-type', 'application/json');
      res.end(JSON.stringify({ data: [{ id: 'document-image-fixture' }] })); return;
    }
    let raw = '';
    for await (const chunk of req) { raw += chunk; assert(raw.length < 2 * 1024 * 1024); }
    const body = JSON.parse(raw);
    res.writeHead(200, { 'content-type': 'text/event-stream' });
    const send = (delta, reason = 'stop') => res.end(frame(delta, reason) + 'data: [DONE]\n\n');
    if (!body.tools?.length) { send({ content: 'Synthetic auxiliary response.' }); return; }
    assert(current);
    const tool = body.tools.find(t => t.function?.name === 'agents_document_read');
    assert(tool, 'document_read absent from model catalog');
    const result = body.messages.findLast(m => m.role === 'tool');
    if (result) {
      assert.equal(result.tool_call_id, current.callId);
      // Only echo actual parser output; never manufacture a fixture answer.
      assert(String(result.content).includes(current.marker));
      for (const value of current.values) assert(String(result.content).includes(value));
      current.parserResponse = true;
      send({ content: String(result.content) }); return;
    }
    const prompt = body.messages.map(m => typeof m.content === 'string' ? m.content : JSON.stringify(m.content)).join('\n');
    // 207 supplies a small CSV to API-only models inside the attachment envelope.
    // Only this exact uploaded text may appear there. Still require one real tool
    // call, its matching response and a successful stored tool result below.
    const previews = [...prompt.matchAll(/<attachment-contents>(.*?)<\/attachment-contents>/gs)];
    if (current.format === 'csv') {
      assert.equal(previews.length, 1, 'expected one inline CSV');
      assert.equal(JSON.parse(previews[0][1]).text, current.csv);
    } else {
      assert.equal(previews.length, 0, 'unexpected binary document preview');
    }
    const outside = current.format === 'csv' ? prompt.replace(previews[0][0], '') : prompt;
    assert(!outside.includes(current.marker), 'fixture answer outside the uploaded file');
    const ids = [...prompt.matchAll(/Attachment source message_id: ([\w-]+)/g)].map(m => m[1]);
    const refs = [...prompt.matchAll(/<attached-file\s+path="([^"]+)"/g)].map(m => m[1]);
    assert.equal(ids.length, 1);
    assert(refs.includes(current.reference));
    const { messages } = await api(`/api/threads/${current.threadId}/messages?limit=100`);
    const stored = messages.find(m => m.id === ids[0]);
    assert(stored && !stored.text.includes(current.marker) && stored.text.includes(`path="${current.reference}"`));
    current.messageId = ids[0];
    current.calls++;
    assert.equal(current.calls, 1);
    send({ tool_calls: [{ index: 0, id: current.callId, type: 'function', function: {
      name: tool.function.name, arguments: JSON.stringify({ message_id: ids[0], reference: current.format === 'pdf' ? current.reference : `proof.${current.format}` }),
    } }] }, 'tool_calls');
  } catch (error) {
    problems.push('provider-contract-' + (error.code === 'ERR_ASSERTION' ? 'assertion' : 'response'));
    if (!res.headersSent) res.writeHead(500);
    res.end();
  }
});
try {
  assert.equal(process.env.HOME, '/data');
  assert.notEqual(process.getuid(), 0);
  stage = 'unauthorized-internal-route';
  assert.equal((await request('/api/internal/documents/read', 'POST', {})).status, 401);
  await new Promise((resolve, reject) => { provider.once('error', reject); provider.listen(0, '127.0.0.1', resolve); });
  stage = 'configure-loopback-provider';
  await api('/api/config', 'PATCH', { openaiCompat: { key: 'synthetic-image-only',
    url: `http://127.0.0.1:${provider.address().port}/v1`, model: 'document-image-fixture' },
    features: { agentsToolBridge: false, llmThreadTitles: false } });
  await api('/api/instances/openaiCompat/refresh-models', 'POST', {});
  const mimes = { pdf: 'application/pdf', xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', csv: 'text/csv' };
  for (const format of ['pdf', 'xlsx', 'csv']) {
    stage = `${format}-fixture`;
    const marker = `IMAGE-${format.toUpperCase()}-${randomUUID()}`;
    const values = { pdf: ['17', '29', '493'], xlsx: ['13', '19', '247'], csv: ['23', '31', '713'] }[format];
    const bytes = format === 'pdf' ? pdf(`${marker} quantity 17 price 29 total 493`) :
      format === 'csv' ? Buffer.from(`marker,quantity,price,total\n${marker},23,31,713\n`) :
      execFileSync('/usr/bin/prlimit', ['--as=536870912', '--cpu=10', '--', '/opt/woowtechbot/conda/bin/python3', '-I', '-c',
        'from openpyxl import Workbook; import io,sys; w=Workbook(); w.active.append([sys.argv[1],13,19,247]); b=io.BytesIO(); w.save(b); sys.stdout.buffer.write(b.getvalue())', marker],
      { timeout: 15000, maxBuffer: 1024 * 1024, stdio: ['ignore', 'pipe', 'pipe'],
        env: { PATH: '/usr/bin:/bin', LANG: 'C.UTF-8', OPENBLAS_NUM_THREADS: '1', OMP_NUM_THREADS: '1' } });
    stage = `${format}-create-upload`;
    const { bot } = await api('/api/bots', 'POST', { name: `Synthetic document ${format}`, useDefaults: false,
      // Creation profile fields belong in settings (new-bot-defaults.ts).
      settings: { computer: 'off', browser: false, mcpServers: [], toolScope: { allow: [] } },
      modelSelection: { instanceId: 'openaiCompat', model: 'document-image-fixture' }, requireAvailableModel: true }, 201);
    // bots-create.ts returns 201; bot-patch.ts returns 200 with the persisted wire bot.
    const restricted = { computer: 'off', browser: false, mcpServers: [],
      toolScope: { allow: ['mcp:agents:document_read'] } };
    const { bot: configured } = await api(`/api/bots/${bot.id}`, 'PATCH', restricted);
    for (const [key, value] of Object.entries(restricted)) assert.deepEqual(configured[key], value);
    // Raw HTTP WireBot uses threadId; activeTaskId is the headless/MCP projection.
    const threadId = configured.threadId;
    assert(threadId);
    const upload = await fetch(`${base}/api/files?name=proof.${format}`, { method: 'POST',
      headers: { origin: base, 'content-type': mimes[format] },
      body: bytes, signal: AbortSignal.timeout(10000) });
    assert.equal(upload.status, 201);
    const saved = await upload.json();
    assert.equal(typeof saved.path, 'string');
    current = { format, marker, values, csv: format === 'csv' ? bytes.toString('utf8') : null, reference: saved.path, threadId, callId: `read-${format}`, calls: 0 };
    stage = `${format}-active-turn`;
    // bot-messages.ts returns 202 for the accepted direct-send receipt.
    await api(`/api/bots/${bot.id}/messages`, 'POST', { threadId,
      text: `Read this newly uploaded document using document_read.\n\n<attached-file path="${saved.path}" name="proof.${format}" />` }, 202);
    const deadline = Date.now() + 60000;
    let messages;
    let terminal;
    do {
      assert.equal(problems.length, 0);
      ({ messages } = await api(`/api/threads/${threadId}/messages?limit=100`));
      const sourceIndex = messages.findIndex(m => m.id === current.messageId);
      terminal = sourceIndex < 0 ? undefined : messages.slice(sourceIndex + 1).find(m => m.turnTerminal);
      if (terminal) break;
      await sleep(250);
    } while (Date.now() < deadline);
    assert(terminal && terminal.turnSucceeded === true, 'document turn must succeed');
    assert.equal(current.calls, 1);
    assert(current.messageId && current.parserResponse);
    const result = messages.find(m => m.tool?.name === 'agents_document_read' && m.tool.ok === true);
    assert(result && typeof result.tool.output === 'string');
    // openai-chat stores toolDetailPreview (depth-limited), not the full provider input.
    // parserResponse above is set only after the provider checked every actual result value.
    for (const value of [marker, ...values]) {
      assert(terminal.text.includes(value));
    }
    evidence.push({ format, catalog: true, storedMessageReference: true, parserOutput: true, turnSucceeded: true });
  }
  assert.equal(problems.length, 0);
  console.log(JSON.stringify({ documentReadSmoke: true, fakeModel: true, liveModelAcceptance: false,
    unauthorizedInternal401: true, evidence, cleanup: 'provider closed; synthetic data destroyed with container' }));
} catch (error) {
  // This fixture has only synthetic data and a loopback provider; never dump config or headers.
  const diagnostic = { stage, error: String(error?.message ?? error).slice(0, 500),
    format: current?.format, calls: current?.calls, parserResponse: current?.parserResponse ?? false,
    providerProblems: problems };
  if (current?.threadId) {
    try {
      const { messages } = await api(`/api/threads/${current.threadId}/messages?limit=100`);
      diagnostic.tools = messages.filter(m => m.tool).map(m => ({ name: m.tool.name, ok: m.tool.ok,
        failure: m.tool.ok === false ? String(m.tool.output).slice(0, 500) : undefined }));
      diagnostic.terminal = messages.filter(m => m.turnTerminal).map(m => ({ succeeded: m.turnSucceeded }));
    } catch { diagnostic.messageReadFailed = true; }
  }
  console.error(`document-read smoke FAILED: ${JSON.stringify(diagnostic)}`);
  process.exitCode = 1;
} finally {
  provider.closeAllConnections();
  if (provider.listening) await new Promise(resolve => provider.close(resolve));
}
