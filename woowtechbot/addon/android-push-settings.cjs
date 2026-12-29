'use strict';
const { emptyOption, notice } = require('./option-notices.cjs');

const FEATURE = 'Android 遠端推播';
const OFF = Object.freeze({ WOOWTECH_ANDROID_PUSH: '0' });

// Switched on but without a usable relay URL or installation token: push stays off and the add-on
// still starts. The reason never contains the URL or the token.
function off(reason, log) {
  return { enabled: false, env: { ...OFF }, notice: notice('android_push', FEATURE, reason, log) };
}

function androidPushSettings(options) {
  if (options.android_push_enabled !== true) return { enabled: false, env: { ...OFF } };
  const credential = options.android_push_credential;
  if (emptyOption(credential)) return off('缺少安裝權杖', 'Android push needs its relay installation token');
  if (typeof credential !== 'string' || !/^[A-Za-z0-9_-]{43,128}$/.test(credential)) {
    return off('安裝權杖格式不對', 'Android push requires a dedicated base64url relay credential');
  }
  if (emptyOption(options.android_push_relay_url)) return off('缺少中繼網址', 'Android push needs its HTTPS relay URL');
  const format = '中繼網址格式不對（要 HTTPS，路徑 /v1/android-push，不含帳密或查詢參數）';
  let url;
  try { url = new URL(options.android_push_relay_url); }
  catch { return off(format, 'Android push requires an HTTPS relay URL'); }
  if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash ||
      url.pathname !== '/v1/android-push') {
    return off(format, 'Android push relay must be an HTTPS /v1/android-push URL without credentials or query');
  }
  return { enabled: true, env: {
    WOOWTECH_ANDROID_PUSH: '1',
    WOOWTECH_ANDROID_PUSH_RELAY: url.href,
    WOOWTECH_ANDROID_PUSH_CREDENTIAL: credential,
  } };
}

module.exports = { androidPushSettings };
