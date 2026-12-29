'use strict';
const { notice } = require('./option-notices.cjs');

const FEATURE = '公司登入信代寄';
// A relay that is filled in only partly, or wrongly, leaves sign-in mail off (pairing still
// works) instead of stopping the add-on. The reason is fixed text without any supplied value.
class MailOptionProblem extends Error {
  constructor(message, reason) { super(message); this.reason = reason; }
}
const problem = (message, reason) => { throw new MailOptionProblem(message, reason); };

function disabled(inherited) {
  return { enabled: Boolean(inherited.OMB_SIGNIN_SMTP_URL?.trim()), env: {
    OMB_SIGNIN_RELAY_URL: '', OMB_SIGNIN_RELAY_TOKEN: '',
    OMB_SIGNIN_ACCESS_CLIENT_ID: '', OMB_SIGNIN_ACCESS_CLIENT_SECRET: '',
  } };
}

function mailSettings(options, inherited = {}) {
  try { return relaySettings(options, inherited); }
  catch (error) {
    if (!(error instanceof MailOptionProblem)) throw error;
    return { ...disabled(inherited), notice: notice('signin_relay', FEATURE, error.reason, error.message.replace(/^signin relay: /, '')) };
  }
}

function relaySettings(options, inherited) {
  const rawUrl = options.signin_relay_url ?? inherited.OMB_SIGNIN_RELAY_URL ?? '';
  const rawToken = options.signin_relay_token ?? inherited.OMB_SIGNIN_RELAY_TOKEN ?? '';
  const rawAccessId = options.signin_access_client_id ?? inherited.OMB_SIGNIN_ACCESS_CLIENT_ID ?? '';
  const rawAccessSecret = options.signin_access_client_secret ?? inherited.OMB_SIGNIN_ACCESS_CLIENT_SECRET ?? '';
  if ([rawUrl, rawToken, rawAccessId, rawAccessSecret].some(value => typeof value !== 'string')) {
    problem('signin relay: settings must be text', '設定值要是文字');
  }
  if (/[\r\n]/.test(rawAccessId) || /[\r\n]/.test(rawAccessSecret)) {
    problem('signin relay: invalid Cloudflare Access credential format', 'Cloudflare Access 憑證格式不對');
  }
  const url = rawUrl.trim(), token = rawToken.trim();
  const accessId = rawAccessId.trim(), accessSecret = rawAccessSecret.trim();
  if (Boolean(accessId) !== Boolean(accessSecret)) {
    problem('signin relay: supply both Cloudflare Access client fields', 'Cloudflare Access 的 Client ID 與 Client Secret 要一起填');
  }
  if (!url && !token) {
    if (accessId) problem('signin relay: Cloudflare Access requires a complete relay configuration', '只填了 Cloudflare Access，缺少代寄網址與專用權杖');
    return disabled(inherited);
  }
  if (!url) problem('signin relay: supply both the service URL and its dedicated token', '缺少代寄網址');
  if (!token) problem('signin relay: supply both the service URL and its dedicated token', '缺少專用權杖');
  const endpoint = '代寄網址格式不對（要 HTTPS，路徑 /api/woowtechbot/signin-mail，不含帳密或查詢參數）';
  let parsed;
  try { parsed = new URL(url); } catch { problem('signin relay: invalid service URL', endpoint); }
  if (parsed.protocol !== 'https:' || parsed.username || parsed.password || parsed.search || parsed.hash ||
      parsed.pathname !== '/api/woowtechbot/signin-mail') problem('signin relay: use the HTTPS sign-in mail endpoint without credentials or query', endpoint);
  const tokenPattern = /^(?:wtb1|wtbha1)\.[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.[A-Za-z0-9_-]{43}$/;
  if (!tokenPattern.test(token)) {
    problem('signin relay: invalid dedicated token format', '專用權杖格式不對');
  }
  if ((accessId && (!/^[\x21-\x7e]+$/.test(accessId) || accessId.length > 512)) ||
      (accessSecret && (!/^[\x21-\x7e]+$/.test(accessSecret) || accessSecret.length > 2048))) {
    problem('signin relay: invalid Cloudflare Access credential format', 'Cloudflare Access 憑證格式不對');
  }
  return { enabled: true, env: {
    OMB_SIGNIN_RELAY_URL: parsed.href, OMB_SIGNIN_RELAY_TOKEN: token,
    OMB_SIGNIN_ACCESS_CLIENT_ID: accessId, OMB_SIGNIN_ACCESS_CLIENT_SECRET: accessSecret,
    OMB_SIGNIN_SMTP_URL: '', OMB_SIGNIN_SMTP_FROM: '',
  } };
}
module.exports = { mailSettings };
