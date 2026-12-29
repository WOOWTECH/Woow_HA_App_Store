const { test } = require('node:test');
const assert = require('node:assert/strict');
const { mailSettings } = require('./mail-settings.cjs');
const url = 'https://mail.example.invalid/api/woowtechbot/signin-mail';
const token = 'wtb1.11111111-1111-4111-8111-111111111111.' + 'A'.repeat(43);
const haToken = 'wtbha1.22222222-2222-4222-8222-222222222222.' + 'A'.repeat(43);
const accessId = '0123456789abcdef0123456789abcdef.access';
const accessSecret = 'v2_CF-service-token.secret_with-mixed-format~2026';
// A relay that is filled in only partly or wrongly is turned off with a notice; it never throws,
// so the add-on still starts. The notice is checked like the old error message: no secrets.
function off(options, check = () => true) {
  const result = mailSettings(options);
  assert.equal(result.enabled, false);
  assert.equal(result.env.OMB_SIGNIN_RELAY_URL, '');
  assert.equal(result.env.OMB_SIGNIN_RELAY_TOKEN, '');
  assert.equal(result.env.OMB_SIGNIN_ACCESS_CLIENT_SECRET, '');
  assert.equal(result.notice.key, 'signin_relay');
  assert.equal(result.notice.feature, '公司登入信代寄');
  assert.ok(check({ message: JSON.stringify(result.notice), log: result.notice.log }));
  return result.notice;
}
test('unset relay preserves pairing-only operation', () => {
  assert.equal(mailSettings({}).enabled, false);
});
test('configured relay overrides SMTP without accepting sender or arbitrary message fields', () => {
  const result = mailSettings({ signin_relay_url: url, signin_relay_token: token }, { OMB_SIGNIN_SMTP_URL: 'smtp://fixture.invalid' });
  assert.equal(result.enabled, true);
  assert.equal(result.env.OMB_SIGNIN_RELAY_URL, url);
  assert.equal(result.env.OMB_SIGNIN_RELAY_TOKEN, token);
  assert.equal(result.env.OMB_SIGNIN_SMTP_URL, '');
});
test('HA-specific relay token is accepted and passed through unchanged', () => {
  const result = mailSettings({ signin_relay_url: url, signin_relay_token: haToken });
  assert.equal(result.enabled, true);
  assert.equal(result.env.OMB_SIGNIN_RELAY_TOKEN, haToken);
});
test('paired Cloudflare Access credentials are passed separately from the Odoo bearer', () => {
  const result = mailSettings({
    signin_relay_url: url, signin_relay_token: haToken,
    signin_access_client_id: accessId, signin_access_client_secret: accessSecret,
  });
  assert.equal(result.env.OMB_SIGNIN_RELAY_TOKEN, haToken);
  assert.equal(result.env.OMB_SIGNIN_ACCESS_CLIENT_ID, accessId);
  assert.equal(result.env.OMB_SIGNIN_ACCESS_CLIENT_SECRET, accessSecret);
  assert.equal(mailSettings({ signin_relay_url: url, signin_relay_token: haToken,
    signin_access_client_id: accessId, signin_access_client_secret: 'a'.repeat(64) }).enabled, true);
});
test('Cloudflare Access credentials require each other and a complete relay', () => {
  const partial = [
    { signin_relay_url: url, signin_relay_token: haToken, signin_access_client_id: accessId },
    { signin_relay_url: url, signin_relay_token: haToken, signin_access_client_secret: accessSecret },
    { signin_access_client_id: accessId, signin_access_client_secret: accessSecret },
  ];
  for (const options of partial) off(options, error =>
    !error.message.includes(accessId) && !error.message.includes(accessSecret));
});
test('Cloudflare Access credentials reject header injection and unreasonable lengths without assuming hex format', () => {
  for (const [id, secret] of [
    [accessId + '\r\nX-Evil: yes', accessSecret],
    [accessId, accessSecret + '\nX-Evil: yes'],
    ['\r' + accessId, accessSecret],
    [accessId, accessSecret + '\n'],
    ['i'.repeat(513), accessSecret],
    [accessId, 's'.repeat(2049)],
  ]) off({ signin_relay_url: url, signin_relay_token: haToken,
    signin_access_client_id: id, signin_access_client_secret: secret }, error =>
      !error.message.includes(id) && !error.message.includes(secret));
});
for (const bad of ['http://mail.example.invalid/api/woowtechbot/signin-mail', url+'?token=private', url+'#private', 'https://user:private@mail.example.invalid/api/woowtechbot/signin-mail', url+'/', 'not a URL']) {
  test('reject unsafe/mismatched relay endpoint: ' + bad.split(':')[0], () => {
    off({ signin_relay_url: bad, signin_relay_token: token }, error => !error.message.includes(bad) && !error.message.includes(token));
  });
}
test('partial settings fail without including the supplied secret', () => {
  for (const opts of [{ signin_relay_url: url }, { signin_relay_token: token }, { signin_relay_url: url, signin_relay_token: 'secret-value' }]) {
    off(opts, error => !error.message.includes('secret-value') && !error.message.includes(token));
  }
});
test('rejects other prefixes, malformed UUIDs, token lengths, and characters without leaking input', () => {
  const malformed = [
    'wtb2.' + token.slice('wtb1.'.length),
    'wtbother.' + token.slice('wtb1.'.length),
    token.replace('11111111', '1111111A'),
    token.replace('.' + 'A'.repeat(43), '.' + 'A'.repeat(42)),
    token.replace('.' + 'A'.repeat(43), '.' + 'A'.repeat(44)),
    token.replace(/A$/, '.'),
    haToken.replace('wtbha1.', 'WTBHA1.'),
  ];
  for (const badToken of malformed) {
    off({ signin_relay_url: url, signin_relay_token: badToken }, error =>
      error.log === 'invalid dedicated token format' && !error.message.includes(badToken));
  }
});
test('half-filled relay is off with a reason that names what is missing, and never throws', () => {
  assert.equal(off({ signin_relay_url: url }).reason, '缺少專用權杖');
  assert.equal(off({ signin_relay_token: token }).reason, '缺少代寄網址');
  assert.match(off({ signin_relay_url: 'not a URL', signin_relay_token: token }).reason, /代寄網址格式不對/);
  assert.match(off({ signin_access_client_id: accessId, signin_access_client_secret: accessSecret }).reason, /缺少代寄網址與專用權杖/);
  assert.match(off({ signin_relay_url: url, signin_relay_token: token, signin_access_client_id: accessId }).reason, /要一起填/);
  assert.equal(off({ signin_relay_url: 42 }).reason, '設定值要是文字');
  // An SMTP edition keeps its own mail when the relay is half-filled.
  const smtp = mailSettings({ signin_relay_url: url }, { OMB_SIGNIN_SMTP_URL: 'smtp://fixture.invalid' });
  assert.equal(smtp.enabled, true);
  assert.equal(smtp.notice.key, 'signin_relay');
});
test('empty options leave sign-in mail off without a notice', () => {
  for (const options of [{}, { signin_relay_url: '', signin_relay_token: '', signin_access_client_id: '', signin_access_client_secret: '' }]) {
    const result = mailSettings(options);
    assert.equal(result.enabled, false);
    assert.equal(result.notice, undefined);
  }
});
