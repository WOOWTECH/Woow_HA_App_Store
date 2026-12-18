'use strict';

function mailSettings(options, inherited = {}) {
  const rawUrl = options.signin_relay_url ?? inherited.OMB_SIGNIN_RELAY_URL ?? '';
  const rawToken = options.signin_relay_token ?? inherited.OMB_SIGNIN_RELAY_TOKEN ?? '';
  const rawAccessId = options.signin_access_client_id ?? inherited.OMB_SIGNIN_ACCESS_CLIENT_ID ?? '';
  const rawAccessSecret = options.signin_access_client_secret ?? inherited.OMB_SIGNIN_ACCESS_CLIENT_SECRET ?? '';
  if ([rawUrl, rawToken, rawAccessId, rawAccessSecret].some(value => typeof value !== 'string')) {
    throw new Error('signin relay: settings must be text');
  }
  if (/[\r\n]/.test(rawAccessId) || /[\r\n]/.test(rawAccessSecret)) {
    throw new Error('signin relay: invalid Cloudflare Access credential format');
  }
  const url = rawUrl.trim(), token = rawToken.trim();
  const accessId = rawAccessId.trim(), accessSecret = rawAccessSecret.trim();
  if (Boolean(accessId) !== Boolean(accessSecret)) {
    throw new Error('signin relay: supply both Cloudflare Access client fields');
  }
  if (!url && !token) {
    if (accessId) throw new Error('signin relay: Cloudflare Access requires a complete relay configuration');
    return { enabled: Boolean(inherited.OMB_SIGNIN_SMTP_URL?.trim()), env: {
      OMB_SIGNIN_RELAY_URL: '', OMB_SIGNIN_RELAY_TOKEN: '',
      OMB_SIGNIN_ACCESS_CLIENT_ID: '', OMB_SIGNIN_ACCESS_CLIENT_SECRET: '',
    } };
  }
  if (!url || !token) throw new Error('signin relay: supply both the service URL and its dedicated token');
  let parsed;
  try { parsed = new URL(url); } catch { throw new Error('signin relay: invalid service URL'); }
  if (parsed.protocol !== 'https:' || parsed.username || parsed.password || parsed.search || parsed.hash ||
      parsed.pathname !== '/api/woowtechbot/signin-mail') throw new Error('signin relay: use the HTTPS sign-in mail endpoint without credentials or query');
  const tokenPattern = /^(?:wtb1|wtbha1)\.[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.[A-Za-z0-9_-]{43}$/;
  if (!tokenPattern.test(token)) {
    throw new Error('signin relay: invalid dedicated token format');
  }
  if ((accessId && (!/^[\x21-\x7e]+$/.test(accessId) || accessId.length > 512)) ||
      (accessSecret && (!/^[\x21-\x7e]+$/.test(accessSecret) || accessSecret.length > 2048))) {
    throw new Error('signin relay: invalid Cloudflare Access credential format');
  }
  return { enabled: true, env: {
    OMB_SIGNIN_RELAY_URL: parsed.href, OMB_SIGNIN_RELAY_TOKEN: token,
    OMB_SIGNIN_ACCESS_CLIENT_ID: accessId, OMB_SIGNIN_ACCESS_CLIENT_SECRET: accessSecret,
    OMB_SIGNIN_SMTP_URL: '', OMB_SIGNIN_SMTP_FROM: '',
  } };
}
module.exports = { mailSettings };
