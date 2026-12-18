// Real app/HTTPS transport, local mail substitute only. Never sends email.
import assert from 'node:assert/strict';
import https from 'node:https';
import { readFile, writeFile } from 'node:fs/promises';

const phase = process.argv[2];
const fixtureToken = 'wtbha1.11111111-1111-4111-8111-111111111111.' + 'A'.repeat(43);
const fixtureAccessId = 'fixture-ha.access';
const fixtureAccessSecret = 'cfast_synthetic_fixture_only_not_a_real_service_token';
const deliveries = new Map();
const rejectedCodes = new Map();
let mode = 'ok', requests = 0, redirected = 0;
const server = https.createServer({ key: await readFile('/fixture/tls/key.pem'), cert: await readFile('/fixture/tls/cert.pem') }, async (req, res) => {
  if (req.url === '/redirect-target') { redirected++; res.writeHead(200); res.end('{}'); return; }
  try {
    assert.equal(req.url, '/api/woowtechbot/signin-mail');
    assert.equal(req.method, 'POST');
    assert.equal(req.headers.authorization, `Bearer ${fixtureToken}`);
    assert.equal(req.headers['cf-access-client-id'], fixtureAccessId);
    assert.equal(req.headers['cf-access-client-secret'], fixtureAccessSecret);
    assert.match(req.headers['content-type'], /^application\/json/);
    const chunks = []; for await (const chunk of req) chunks.push(chunk);
    const bytes = Buffer.concat(chunks);
    assert.equal(Number(req.headers['content-length']), bytes.length);
    assert(bytes.length <= 4096);
    const body = JSON.parse(bytes);
    assert.match(body.code, /^\d{8}$/);
    assert.deepEqual(Object.keys(body).sort(), ['code', 'host', 'to']);
    requests++;
    if (mode === 'html' || mode === 'false') {
      rejectedCodes.set(body.to, body.code);
      res.writeHead(200, { 'content-type': mode === 'html' ? 'text/html' : 'application/json' });
      res.end(mode === 'html' ? '<html>Access sign-in required</html>' : '{"ok":false}'); return;
    }
    if (mode === 'redirect') { res.writeHead(307, { location: 'https://localhost:8444/redirect-target' }); res.end(); return; }
    if (mode !== 'ok') { res.writeHead(Number(mode)); res.end('{"ok":false}'); return; }
    deliveries.set(body.to, body.code);
    res.writeHead(200, { 'content-type': 'application/json' }); res.end('{"ok":true}');
  } catch { res.writeHead(400); res.end('{}'); }
});
await new Promise(resolve => server.listen(8444, '0.0.0.0', resolve));
async function api(path, body, cookie, owner = false) {
  const response = await fetch(`http://127.0.0.1:${owner ? 8799 : 8080}${path}`, {
    method: body === undefined ? 'GET' : path === '/api/config' ? 'PATCH' : 'POST',
    headers: { 'content-type': 'application/json', ...(cookie ? { cookie } : {}) },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }), signal: AbortSignal.timeout(25_000),
  });
  const bytes = await response.text(); let value;
  try { value = JSON.parse(bytes); } catch {}
  return { status: response.status, value, cookie: response.headers.get('set-cookie')?.split(';')[0], bytes };
}
const checks = {};
try {
  if (phase === 'trusted') {
    const accounts = ['ok', 'busy', 'badkey', 'redirect', 'unavailable', 'html', 'false', 'pending'].map(name => `${name}@fixture.example.invalid`);
    assert.equal((await api('/api/config', { signIn: { admins: accounts, members: [] } }, null, true)).status, 200);
    assert.equal((await api('/api/auth/email/start', { email: 'unlisted@fixture.example.invalid' })).status, 403);
    assert.equal(requests, 0); checks.allowlistBeforeRelay = true;
    for (const [name, behavior, status] of [['busy', '429', 429], ['badkey', '401', 502], ['redirect', 'redirect', 502], ['unavailable', '503', 502]]) {
      mode = behavior;
      assert.equal((await api('/api/auth/email/start', { email: `${name}@fixture.example.invalid` })).status, status, `relay_${name}`);
      checks[name] = true;
    }
    assert.equal(redirected, 0); checks.redirectNeverFollowed = true;
    for (const name of ['html', 'false']) {
      mode = name; const email = `${name}@fixture.example.invalid`;
      assert.equal((await api('/api/auth/email/start', { email })).status, 502, `false_success_${name}`);
      assert.equal((await api('/api/auth/email/verify', { email, code: rejectedCodes.get(email) })).status, 401);
    }
    checks.htmlAndFalseSuccessRejected = true;
    checks.threeIndependentCredentialHeaders = true;
    mode = 'ok';
    const email = accounts[0];
    assert.equal((await api('/api/auth/email/start', { email })).status, 200);
    const code = deliveries.get(email); assert.match(code, /^\d{8}$/);
    const beforeResend = requests;
    assert.equal((await api('/api/auth/email/start', { email })).status, 429);
    assert.equal(requests, beforeResend); checks.resendThrottle = true;
    const signedIn = await api('/api/auth/email/verify', { email, code, label: 'Synthetic HTTPS relay fixture' });
    assert.equal(signedIn.status, 200); assert(signedIn.cookie);
    assert(signedIn.value.session.scopes.includes('admin')); checks.adminEmailLogin = true;
    assert.equal((await api('/api/auth/email/verify', { email, code })).status, 401); checks.oneUseCode = true;
    assert.equal((await api('/api/auth/session', undefined, signedIn.cookie)).value.kind, 'session');
    const config = await api('/api/config', undefined, signedIn.cookie);
    assert.equal(config.status, 200);
    for (const secret of [fixtureToken, fixtureAccessId, fixtureAccessSecret]) assert(!config.bytes.includes(secret));
    checks.tokenNotInConfigApi = true;
    const pendingEmail = accounts.at(-1);
    assert.equal((await api('/api/auth/email/start', { email: pendingEmail })).status, 200);
    await writeFile('/fixture/state.json', JSON.stringify({ cookie: signedIn.cookie, pendingEmail, pendingCode: deliveries.get(pendingEmail) }), { mode: 0o600 });
    checks.httpsRequestContract = true;
  } else if (phase === 'restart') {
    const state = JSON.parse(await readFile('/fixture/state.json', 'utf8'));
    assert.equal((await api('/api/auth/session', undefined, state.cookie)).value.kind, 'session'); checks.emailSessionPersists = true;
    assert.equal((await api('/api/auth/email/verify', { email: state.pendingEmail, code: state.pendingCode })).status, 401); checks.pendingCodeInvalidatedByRestart = true;
  } else if (phase === 'untrusted' || phase === 'wrong-hostname') {
    const email = 'tls@fixture.example.invalid';
    assert.equal((await api('/api/config', { signIn: { admins: [email], members: [] } }, null, true)).status, 200);
    assert.equal((await api('/api/auth/email/start', { email })).status, 502);
    assert.equal(requests, 0); checks.tlsFailureSendsNoCredential = true;
  } else throw new Error('unknown_phase');
  console.log(JSON.stringify({ ok: true, phase, checks, mailSubstitute: true, realDelivery: false }));
} catch {
  console.log(JSON.stringify({ ok: false, phase, checks, error: 'signin_integration_failed', mailSubstitute: true, realDelivery: false }));
  process.exitCode = 1;
} finally {
  server.closeAllConnections(); await new Promise(resolve => server.close(resolve));
}
