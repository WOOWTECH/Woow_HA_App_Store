(() => {
  const prefix = document.querySelector('meta[name=ingress-prefix]').content;
  const token = document.querySelector('meta[name=paseo-token]').content;
  const $ = id => document.getElementById(id);
  // Look like the rest of Pi Web's Settings. Embedded there (same origin), copy the host page's palette and
  // fonts and keep following them; opened on its own, use the theme saved by Pi Web (style.css has the
  // palettes). Never fatal: without it the page keeps the light palette.
  try {
    const root = document.documentElement;
    const inSettings = new URLSearchParams(location.search).get('embedded') === '1' && window.parent !== window;
    let host = null;
    if (inSettings) { root.classList.add('is-embedded'); try { host = window.parent.document.documentElement; } catch {} }
    const copied = ['color-scheme', '--bg', '--bg-panel', '--bg-hover', '--bg-selected', '--border', '--text', '--text-muted', '--text-dim',
      '--accent', '--accent-hover', '--accent-contrast', '--font-ui', '--font-ui-weight', '--font-mono', '--font-mono-weight'];
    const follow = () => {
      let theme;
      if (host) {
        const style = window.parent.getComputedStyle(host);
        for (const name of copied) { const value = style.getPropertyValue(name).trim(); if (value) root.style.setProperty(name, value); }
        theme = host.dataset.theme || (host.classList.contains('dark') ? 'dark' : 'light');
        root.classList.toggle('dark', host.classList.contains('dark'));
      } else {
        try { theme = localStorage.getItem('pi-theme'); } catch {}
        if (!['light', 'dark', 'mist', 'rose', 'pine'].includes(theme)) theme = matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
        root.classList.toggle('dark', theme === 'dark' || theme === 'pine');
      }
      root.dataset.theme = theme;
    };
    follow();
    if (host) {
      const watch = new MutationObserver(follow);
      watch.observe(host, { attributes: true, attributeFilter: ['class', 'data-theme', 'style'] });
      addEventListener('pagehide', () => watch.disconnect());
    } else addEventListener('storage', event => { if (event.key === 'pi-theme') follow(); });
  } catch { try { document.documentElement.dataset.theme ||= 'light'; } catch {} }
  // Every target is an official site opened in a new tab; this page serves no copy of one.
  const targets = {
    paseo: { label: 'Paseo', origin: 'https://app.paseo.sh' },
    woowtech: { label: 'Woowtech Smart', origin: 'https://smart.woowtech.io' },
    apporo: { label: 'Apporo Smart', origin: 'https://smart.apporo.ai' },
  };
  const knownTarget = value => Object.hasOwn(targets, value);
  const embedded = new URLSearchParams(location.search).get('embedded') === '1';
  if (embedded) $('back').target = '_parent';
  window.addEventListener('keydown', event => { if (embedded && event.key === 'Escape') parent.document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); });
  let busy = false, savedTarget = 'paseo', draftDirty = false, state = null;
  let busyAction = null, startAttempt = null, pollTimer = null, controller = null, generation = 0, lastSent = 0;
  const labels = { installing: '準備服務中', starting: '啟動中', running: '執行中', ready: '執行中',
    disabled: '已停止', stopped: '已停止', restart_required: '需要重新啟動', error: '服務發生錯誤', unavailable: '套件未啟用' };
  const providers = { claude: 'Claude Code', codex: 'Codex', pi: 'Pi' };
  const providerStates = { ready: '可用', unknown: '狀態不明' };
  const serviceReady = () => state?.running && state?.reachable && !state?.configurationPending
    && ['running', 'ready'].includes(state?.phase);
  const activeLabel = () => targets[state?.activeTarget]?.label || '尚未啟動';
  // While a start is in progress the page asks every second: the next status request goes out 1 s after the previous
  // one was sent, or POLL_GAP_MS after its answer when that took longer (the bridge answers in about 1-2 s on pi1).
  // Otherwise it waits for the user. A start that is not confirmed within START_DEADLINE_MS is reported, never retried.
  const START_POLL_MS = 1000, POLL_GAP_MS = 200, START_DEADLINE_MS = 120000;
  // Why a start failed, from the plugin's own error code (bridge.mjs passes only plugin codes). An unlisted code is
  // shown as it is, with a pointer to the plugin log.
  const reasons = {
    DAEMON_IDENTITY_UNSAFE: '背景服務的身分檔（.pi-paseo-owner.json）權限太寬，常見於舊版留下的檔案；外掛為了安全不接手這個服務。請更新 Agent Connect 外掛，或把該檔權限改成只有本人可讀寫（600）。',
    DAEMON_IDENTITY_UNVERIFIABLE: '無法確認背景服務的身分，外掛為了安全不接手這個服務。請停止服務後再啟動一次。',
    DAEMON_NOT_OWNED: '背景服務不是目前的使用者啟動的，外掛不會接手它。',
    RUNTIME_NOT_OWNED: '服務的程式檔不屬於目前的使用者，外掛不會使用它。',
    DAEMON_UNREACHABLE: '背景服務已啟動，但沒有回應。',
    DAEMON_REQUEST_TIMEOUT: '背景服務回應逾時。',
    DAEMON_STATE_CHANGED: '啟動途中，背景服務的狀態被其他操作改變了。',
    DAEMON_TRANSITION_UNVERIFIED: '無法確認背景服務已完成切換。',
    RESTART_REQUIRED: '服務需要重新啟動才能套用變更。',
    CONFIGURATION_PENDING: '連線標的已變更，但尚未套用。',
    CONFIG_CORRUPT: 'Paseo 設定檔已損壞，外掛不會覆寫它。',
    CONFIG_INVALID: 'Paseo 設定檔內容無效，外掛不會覆寫它。',
    CONFIG_INCOMPATIBLE: 'Paseo 設定檔的版本不相容，外掛不會覆寫它。',
    NODE_VERSION_UNSUPPORTED: '這個映像的 Node.js 版本不受支援。',
    PORT_UNAVAILABLE: '背景服務需要的連接埠已被占用。',
    NPM_UNAVAILABLE: '找不到 npm，無法準備服務需要的程式。',
    PROVIDER_INSTALL_FAILED: '無法安裝 AI 工具需要的程式。',
    PROVIDER_AUTH_REQUIRED: 'AI 工具尚未登入，請到設定的「AI 帳號」登入。',
    PROVIDER_RATE_LIMITED: 'AI 服務暫時限制請求次數，請稍後再試。',
    PROVIDER_QUOTA_EXHAUSTED: 'AI 帳號的額度已用完。',
    PROVIDER_BILLING_REQUIRED: 'AI 帳號需要先設定付款方式。',
    PROVIDER_TIMEOUT: 'AI 工具回應逾時。',
    PROVIDER_LAUNCH_FAILED: 'AI 工具無法啟動。',
    PROVIDER_VERSION_MISMATCH: 'AI 工具的版本與服務不相容。',
    STATE_CORRUPT: '外掛的狀態檔已損壞。',
    LOCK_BUSY: '另有服務操作正在處理。', RUNTIME_BUSY: '另有服務操作正在處理。', STATE_BUSY: '另有服務操作正在處理。',
    UNSAFE_SYMLINK: '服務資料夾裡有不安全的連結，外掛為了安全而停止。',
    UNSAFE_LOCK: '服務的鎖定檔不安全，外掛為了安全而停止。',
    RELEASES_UNSAFE: '服務版本資料夾的權限不安全，外掛為了安全而停止。',
    COMMAND_TIMEOUT: '啟動步驟逾時。',
    COMMAND_UNAVAILABLE: '缺少啟動服務需要的指令。',
    COMMAND_FAILED: '啟動服務的指令執行失敗。',
    PS_UNAVAILABLE: '系統沒有可用的 ps 指令，無法確認背景服務。',
    PS_INCOMPATIBLE: '系統的 ps 指令格式不相容，無法確認背景服務。',
    RUNTIME_FAILED: '外掛回報了一般錯誤。',
  };
  const codePattern = /^[A-Z][A-Z0-9_]{2,63}$/;
  function failureText(code) {
    if (typeof code !== 'string' || !codePattern.test(code)) return '';
    const text = reasons[code] || (code.startsWith('PROVIDER_') ? 'AI 工具回報錯誤。'
      : code.startsWith('OMNIGENT_GATEWAY_') ? 'Omnigent 閘道設定有問題。' : '');
    return text ? `${text}（代碼 ${code}）` : `外掛回報錯誤（代碼 ${code}），請查看外掛紀錄。`;
  }
  const notStartedMessage = '服務沒有開始啟動：外掛沒有排程背景服務，狀態仍是「已停止」，不必再等待。常見原因是舊版留下的停止紀錄；請更新 Agent Connect 外掛，或查看外掛紀錄。';
  // An error recorded before the bridge received this start belongs to an earlier attempt (same clock: the bridge's).
  const staleError = data => Boolean(startAttempt?.scheduled && startAttempt.startedAt && data.errorAt
    && Date.parse(data.errorAt) < Date.parse(startAttempt.startedAt));
  function pendingMessage() {
    return `目前仍執行 ${activeLabel()}；已儲存 ${targets[savedTarget].label}。請先按「停止服務」，確認停止後再按「啟動服務」，以套用標的。現有對話不會因重複按啟動而被中斷。`;
  }
  function clearPair() { $('pair-link').hidden = true; $('pair-link').removeAttribute('href'); }
  function updateControls() {
    const dirty = $('target').value !== savedTarget;
    const unavailable = !state?.enabled;
    const pending = state?.configurationPending === true;
    $('target').disabled = busy || unavailable || !state?.targetSelectionAvailable;
    $('save').disabled = busy || unavailable || !state?.targetSelectionAvailable || !dirty;
    $('refresh').disabled = busy;
    $('start').disabled = busy || unavailable || dirty || Boolean(startAttempt);
    $('start').textContent = busyAction === 'start' || startAttempt ? '啟動中…' : '啟動服務';
    $('stop').textContent = busyAction === 'stop' ? '停止中…' : '停止服務';
    $('stop').disabled = busy || unavailable;
    $('pair').disabled = busy || unavailable || dirty || pending || !serviceReady() || Boolean(startAttempt);
    $('open').hidden = unavailable || dirty || pending || !serviceReady() || Boolean(startAttempt);
    $('open').href = targets[savedTarget].origin + '/';
    $('open').textContent = `開啟 ${targets[savedTarget].label} 對話介面`;
    $('target-notice').textContent = dirty ? '尚未儲存標的，請先儲存，再啟動服務或配對。'
      : pending ? pendingMessage()
      : state && !state.targetSelectionAvailable ? '目前套件支援 Paseo；更新 Agent Connect 套件後可切換標的。' : '';
  }
  // Same rule as the bridge: exactly `<target origin>/#offer=<base64url>`, nothing else.
  function pairingUrl(value, target) {
    if (typeof value !== 'string' || /[\\\x00-\x20\x7f]/.test(value)) throw Error('PAIRING_ORIGIN_INVALID');
    let url;
    try { url = new URL(value); } catch { throw Error('PAIRING_ORIGIN_INVALID'); }
    const origin = targets[target].origin;
    if (url.origin !== origin || url.username || url.password || url.pathname !== '/' || url.search || !/^#offer=[A-Za-z0-9_-]+$/.test(url.hash) || !value.startsWith(origin + '/#')) throw Error('PAIRING_ORIGIN_INVALID');
    return value;
  }
  function schedulePoll() {
    clearTimeout(pollTimer); pollTimer = null;
    if (startAttempt) pollTimer = setTimeout(() => { void request(undefined, {}, true); }, Math.max(POLL_GAP_MS, lastSent + START_POLL_MS - Date.now()));
  }
  function renderStatus(action, data) {
    if (startAttempt && savedTarget !== startAttempt.target) {
      startAttempt = null;
      $('notice').textContent = '其他操作已變更連線標的。請確認目前設定；本頁不會覆寫或重新啟動服務。';
    } else if (state.configurationPending && state.running && !(startAttempt && ['installing', 'starting'].includes(state.phase))) {
      startAttempt = null; $('notice').textContent = pendingMessage();
    } else if (state.phase === 'restart_required') {
      startAttempt = null; $('notice').textContent = '服務需要重新啟動。請先按「停止服務」，確認停止後再按「啟動服務」。';
    } else if (action === 'start' && data.startScheduled !== true && ['disabled', 'stopped'].includes(state.phase)) {
      // The plugin did not schedule its supervisor: nothing will start, so waiting out the deadline would only hide it.
      startAttempt = null; $('notice').textContent = notStartedMessage;
    } else if (state.phase === 'error' && !data.startScheduled && !staleError(data)) {
      startAttempt = null;
      const reason = failureText(data.errorCode);
      $('notice').textContent = reason ? `服務啟動失敗：${reason}`
        : '服務啟動未完成。請重新整理狀態並查看外掛紀錄；尚未確認連線成功。';
    } else if (serviceReady()) {
      startAttempt = null;
      $('notice').textContent = `服務已啟動 · ${activeLabel()} · 外掛 ${data.version || '未安裝'}`;
    } else if (startAttempt && Date.now() >= startAttempt.deadline) {
      startAttempt = null;
      const reason = staleError(data) ? '' : failureText(data.errorCode);
      $('notice').textContent = '尚未確認啟動完成。服務可能仍在準備中，請重新整理狀態；本頁不會自動重試啟動或停止服務。'
        + (reason ? ` 最近一次錯誤：${reason}` : '');
    } else if (startAttempt) {
      $('notice').textContent = `正在啟動 ${targets[startAttempt.target].label}，會自動更新狀態…`;
    } else {
      $('notice').textContent = `外掛 ${data.version || '未安裝'} · ${labels[data.phase] || data.phase || '尚未啟動'} · 已儲存 ${targets[savedTarget].label}`;
    }
  }
  async function request(action, payload = {}, background = false) {
    if (busy || (background && controller)) { if (background) schedulePoll(); return; }
    if (action === 'pair' && $('pair').disabled) return;
    if (action === 'start' && $('target').value !== savedTarget) {
      $('notice').textContent = '尚未儲存標的，請先按「儲存標的」再啟動服務。'; return;
    }
    if (action === 'start' && state?.configurationPending && state?.running) {
      $('notice').textContent = '尚未套用新的標的。' + pendingMessage(); return;
    }
    if (action === 'stop' || action === 'save') startAttempt = null;
    // Bind progress to the clicked target, before awaiting the bridge. Another
    // settings page can save a different target while lifecycle() is pending.
    if (action === 'start') startAttempt = { target: savedTarget, deadline: Date.now() + START_DEADLINE_MS };
    controller?.abort();
    const current = ++generation, abort = new AbortController(); controller = abort; lastSent = Date.now();
    const timeout = setTimeout(() => abort.abort(), action === 'stop' ? 120000 : 30000);
    busy = !background; busyAction = background ? null : action || 'refresh';
    if (!background) {
      clearPair();
      $('notice').textContent = action === 'start' ? `正在啟動 ${targets[savedTarget].label}…`
        : action === 'stop' ? '正在停止服務，請稍候…'
        : action === 'save' ? '正在儲存標的…' : action === 'pair' ? '正在產生配對連結…' : '正在讀取服務狀態…';
    }
    updateControls();
    const requestedTarget = payload.target;
    try {
      const response = await fetch(prefix + '/api/paseo', { method: action ? 'POST' : 'GET', cache: 'no-store', signal: abort.signal, headers: { 'X-Paseo-Token': token, 'Content-Type': 'application/json' }, ...(action ? { body: JSON.stringify({ action, ...payload }) } : {}) });
      const data = await response.json();
      if (current !== generation) return;
      if (!response.ok) throw Error(data.error?.code || 'REQUEST_FAILED');
      if (action === 'pair') {
        if (data.target !== requestedTarget || savedTarget !== requestedTarget || $('target').value !== requestedTarget || state?.configurationPending) throw Error('CONFIGURATION_PENDING');
        $('pair-link').href = pairingUrl(data.url, requestedTarget); $('pair-link').hidden = false;
        $('pair-link').textContent = `開啟並配對 ${targets[requestedTarget].label}`;
        $('notice').textContent = '連結已產生，請點選下方連結完成配對。';
      } else {
        const target = data.settings?.target ?? data.selectedTarget ?? 'paseo';
        if (!knownTarget(target)) throw Error('INVALID_TARGET');
        if (action === 'save' && $('target').value === requestedTarget) draftDirty = false;
        savedTarget = target;
        if (!draftDirty) $('target').value = target;
        state = data;
        if (action === 'start' && startAttempt) Object.assign(startAttempt, { scheduled: data.startScheduled === true, startedAt: typeof data.startedAt === 'string' ? data.startedAt : null });
        renderStatus(action, data);
        $('engines').replaceChildren(...(data.providers || []).map(row => { const card = document.createElement('article'); card.className = row.status === 'ready' ? 'plain is-ready' : 'plain';
          card.textContent = `${providers[row.provider] || row.provider}：${providerStates[row.status || 'unknown'] || row.status}${row.chatVerified ? '（已驗證對話）' : ''}`; return card; }));
      }
    } catch (error) {
      if (current !== generation) return;
      state = null; startAttempt = null; clearPair();
      $('notice').textContent = error.name === 'AbortError'
        ? '等待回應逾時，尚未確認操作結果。請重新整理狀態；本頁不會重送啟動或停止指令。'
        : error.message === 'UNTRUSTED_REQUEST' ? '設定頁已過期，請從 Home Assistant 重新開啟 Agent Connect。'
        : error.message === 'CONFIGURATION_PENDING' ? '操作未完成：連線標的已變更或尚未套用。請重新整理狀態，確認標的後停止再啟動服務。'
        : ['STATE_BUSY', 'RUNTIME_BUSY', 'LOCK_BUSY'].includes(error.message) ? '另有服務操作正在處理。本次操作未完成，請稍候重新整理狀態後再試。'
        : '操作未完成：' + error.message + '。請重新整理狀態後再試。';
    } finally {
      clearTimeout(timeout);
      if (current === generation) { controller = null; busy = false; busyAction = null; updateControls(); schedulePoll(); }
    }
  }
  $('target').onchange = () => { draftDirty = true; clearPair(); updateControls(); };
  $('save').onclick = () => request('save', { target: $('target').value });
  $('refresh').onclick = () => request(); $('start').onclick = () => request('start', { target: savedTarget });
  $('pair').onclick = () => request('pair', { target: savedTarget });
  $('stop').onclick = () => { if (confirm('停止 Agent Connect 服務？目前進行中的對話會中斷。')) return request('stop'); };
  function leavePage() {
    ++generation; startAttempt = null; clearTimeout(pollTimer);
    controller?.abort(); controller = null; busy = false; busyAction = null;
    state = null; clearPair(); updateControls();
  }
  window.addEventListener('pagehide', leavePage);
  window.addEventListener('pageshow', event => { if (event.persisted) { leavePage(); void request(); } });
  updateControls(); void request();
})();
