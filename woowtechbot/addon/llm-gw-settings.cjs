'use strict';
const { emptyOption, notice } = require('./option-notices.cjs');

const DEFAULT_MAX_TOKENS = 32000;
const FEATURE = '模型輸出上限閘道';

// llm_gw_enabled, llm_gw_upstream and llm_gw_max_tokens are optional (0.1.9).
// - Switch off or absent: no gateway.
// - Switch on without a usable model service URL: no gateway, a notice; the add-on still starts
//   (before 0.1.9 it stopped with "llm_gw_upstream is required"). The checks are the ones
//   llm-gw.mjs makes at start, so the gateway is never started only to exit and stop the add-on.
// - llm_gw_max_tokens absent: 32000. Not a whole number from 1 to 1000000: 32000, with a notice.
// The notices never contain the URL (it could carry a key by mistake).
function llmGatewaySettings(options = {}) {
  const notices = [];
  let maxTokens = DEFAULT_MAX_TOKENS;
  const rawMax = options.llm_gw_max_tokens;
  if (!emptyOption(rawMax)) {
    const value = Number(rawMax);
    if (Number.isSafeInteger(value) && value >= 1 && value <= 1000000) maxTokens = value;
    else notices.push(notice('llm_gw_max_tokens', 'OpenAI 相容模型輸出上限',
      '要是 1 到 1000000 的整數，先用預設 32000', 'llm_gw_max_tokens must be a whole number from 1 to 1000000; using 32000'));
  }
  if (options.llm_gw_enabled !== true) return { enabled: false, upstream: '', maxTokens, notices };
  const raw = options.llm_gw_upstream;
  if (emptyOption(raw)) {
    notices.push(notice('llm_gw', FEATURE, '缺少模型服務網址', 'llm_gw_upstream is required when the gateway is on'));
    return { enabled: false, upstream: '', maxTokens, notices };
  }
  let url = null;
  try { url = typeof raw === 'string' ? new URL(raw.trim()) : null; } catch { url = null; }
  if (!url || !['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.search || url.hash) {
    notices.push(notice('llm_gw', FEATURE, '模型服務網址格式不對（要 http(s) 網址，不含帳密或查詢參數）',
      'llm_gw_upstream must be an http(s) URL without credentials, query or fragment'));
    return { enabled: false, upstream: '', maxTokens, notices };
  }
  return { enabled: true, upstream: raw.trim(), maxTokens, notices };
}

module.exports = { DEFAULT_MAX_TOKENS, llmGatewaySettings };
