'use strict';
// Test-only transport: the authorized test key arrives over stdin, never a file.
const http = require('node:http'), https = require('node:https'), fs = require('node:fs'), crypto = require('node:crypto');
const origin = new URL(process.env.TEST_MODEL_ORIGIN);
if (origin.protocol !== 'https:' || origin.username || origin.password || origin.pathname !== '/' || origin.search || origin.hash) throw Error('invalid model origin');
const pngHash = crypto.createHash('sha256').update(fs.readFileSync('/fixture/red.png')).digest('hex');
let key = '';
const deadline = setTimeout(() => process.exit(1), 15_000).unref();
process.stdin.setEncoding('utf8');
process.stdin.on('data', chunk => { key += chunk; if (key.length > 8192) process.exit(1); });
process.stdin.once('end', () => {
  clearTimeout(deadline); key = key.trim();
  if (!key || /[\r\n]/.test(key)) process.exit(1);
  http.createServer((req, res) => {
    if (req.url === '/healthz') { res.writeHead(200); res.end('ready'); return; }
    if (!['/v1/models', '/v1/chat/completions', '/v1/responses'].includes(req.url)) { res.writeHead(404); res.end(); return; }
    const chunks = []; let bytes = 0;
    req.on('data', chunk => { bytes += chunk.length; if (bytes > 16*1024*1024) req.destroy(); else chunks.push(chunk); });
    req.on('end', () => {
      const body = Buffer.concat(chunks); let observation;
      if (req.url.endsWith('/chat/completions')) {
        try {
          const j = JSON.parse(body);
          const images = (j.messages || []).flatMap(m => Array.isArray(m.content) ? m.content : []).filter(c => c.type === 'image_url');
          observation = { model: j.model, stream: j.stream === true, maxTokens: j.max_tokens,
            matchingImages: images.filter(c => { const url = c.image_url?.url || ''; return url.startsWith('data:image/png;base64,') && crypto.createHash('sha256').update(Buffer.from(url.split(',')[1], 'base64')).digest('hex') === pngHash; }).length };
        } catch { res.writeHead(400); res.end(); return; }
      }
      const upstream = https.request(new URL(req.url, origin), { method: req.method, headers: {
        'content-type': 'application/json', 'content-length': body.length, authorization: `Bearer ${key}`,
      } }, response => {
        if (observation) fs.appendFileSync('/evidence/provider.jsonl', JSON.stringify({ ...observation, status: response.statusCode })+'\n');
        res.writeHead(response.statusCode, { 'content-type': response.headers['content-type'] || 'application/json' });
        response.pipe(res);
      });
      upstream.setTimeout(120_000, () => upstream.destroy());
      upstream.on('error', () => { if (!res.headersSent) res.writeHead(502); res.end(); });
      res.on('close', () => { if (!res.writableEnded) upstream.destroy(); });
      upstream.end(body);
    });
  }).listen(9000, '0.0.0.0', () => console.log('model fixture proxy ready'));
});
