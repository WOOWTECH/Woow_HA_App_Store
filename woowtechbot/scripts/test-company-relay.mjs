// Full candidate app -> real Odoo -> local SMTP STARTTLS sink. No real mail.
import assert from 'node:assert/strict';
import { readFile, writeFile } from 'node:fs/promises';

const phase = process.argv[2];
const first = 'ha-owner@customer-mail.com';
const second = 'ha-second@customer-mail.com';
async function api(path, body, cookie, owner = false) {
  const response = await fetch(`http://127.0.0.1:${owner ? 8799 : 8080}${path}`, {
    method: body === undefined ? 'GET' : path === '/api/config' ? 'PATCH' : 'POST',
    headers: { 'content-type': 'application/json', ...(cookie ? { cookie } : {}) },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }), signal: AbortSignal.timeout(25000),
  });
  let value; try { value = await response.json(); } catch {}
  return { status: response.status, value, cookie: response.headers.get('set-cookie')?.split(';')[0] };
}
// The fixed sender is configured on the Odoo under test; the caller names it, no address is built in.
const expectedSender = process.env.COMPANY_RELAY_SENDER;
if (phase === 'verify' && !expectedSender) {
  console.error('COMPANY_RELAY_SENDER is not set. Export COMPANY_RELAY_SENDER=<fixed sender address of the Odoo under test>, for example info@mail.example.com');
  process.exit(2);
}
const checks = {};
try {
  if (phase === 'start') {
    assert.equal((await api('/api/config', { signIn: { admins: [first, second], members: [] } }, null, true)).status, 200);
    assert.equal((await api('/api/auth/email/start', { email: 'unlisted@customer-mail.com' })).status, 403);
    checks.unlistedRefused = true;
    assert.equal((await api('/api/auth/email/start', { email: first })).status, 200);
    checks.httpsToRealOdooAccepted = true;
  } else if (phase === 'verify') {
    const chunks = []; for await (const chunk of process.stdin) chunks.push(chunk);
    const delivered = JSON.parse(Buffer.concat(chunks).toString('utf8'));
    assert.match(delivered.code, /^\d{8}$/);
    assert.equal(delivered.sender, expectedSender);
    assert.equal(delivered.registered_host, true);
    assert.equal(delivered.subject, 'woowtechbot 登入代碼 / woowtechbot sign-in code');
    const result = await api('/api/auth/email/verify', { email: first, code: delivered.code, label: 'Company relay isolated fixture' });
    assert.equal(result.status, 200); assert(result.cookie); assert(result.value.session.scopes.includes('admin'));
    assert.equal((await api('/api/auth/email/verify', { email: first, code: delivered.code })).status, 401);
    await writeFile('/fixture/session.json', JSON.stringify({ cookie: result.cookie }), { mode: 0o600 });
    checks.fixedSenderAndHost = true; checks.deliveredCodeLogsInOnce = true;
  } else if (phase === 'smtp-refused') {
    assert.equal((await api('/api/auth/email/start', { email: second })).status, 502);
    checks.smtpRefusalPropagates = true;
  } else if (phase === 'restart') {
    const state = JSON.parse(await readFile('/fixture/session.json', 'utf8'));
    assert.equal((await api('/api/auth/session', undefined, state.cookie)).value.kind, 'session');
    checks.emailSessionPersists = true;
  } else if (phase === 'revoked') {
    assert.equal((await api('/api/auth/email/start', { email: first })).status, 502);
    checks.backendRevocationPropagates = true;
  } else throw new Error('unknown phase');
  console.log(JSON.stringify({ ok: true, phase, checks, realOdoo: true, smtpStarttlsSink: true, mailcowDelivery: false }));
} catch {
  console.log(JSON.stringify({ ok: false, phase, checks, error: 'company_relay_integration_failed', mailcowDelivery: false }));
  process.exitCode = 1;
}
