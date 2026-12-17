(() => {
  const prefix = location.pathname.replace(/\/ai-accounts\/?$/, '');
  const token = document.querySelector('meta[name="ai-accounts-token"]').content;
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
  // The native Settings section embeds this private page. Escape closes the
  // host Settings dialog without adding another navigation path.
  if (new URLSearchParams(location.search).get('embedded') === '1' && window.parent !== window) {
    $('back').target = '_parent';
    document.addEventListener('keydown', event => {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      event.preventDefault();
      window.parent.document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    });
  }
  const LIVE = new Set(['starting', 'awaiting_code', 'awaiting_device', 'verifying']);
  const official = { claude: '開啟 Claude 登入頁', codex: '開啟 OpenAI 裝置登入頁' };
  const messages = {
    LOGIN_BUSY: '已經有一個登入正在進行，請先完成或取消它。',
    NO_LOGIN: '目前沒有進行中的登入，請重新整理。',
    CLI_UNAVAILABLE: '這台主機沒有可用的 CLI。',
    LOGIN_FAILED: '官方登入沒有完成（可能被拒絕、取消或網路中斷），請再試一次。',
    LOGIN_EXPIRED: '超過 15 分鐘沒有完成，這次登入已停止，請重新開始。',
    OUTPUT_LIMIT: 'CLI 的輸出不正常，已停止這次登入。',
    CODE_REJECTED: '授權碼不對或已過期：請回官方頁面重新複製整段授權碼，再貼一次。',
    CREDENTIALS_MISSING: '登入結束了，但沒有拿到登入資料，請再試一次。',
    CONFIG_INVALID: 'Claude Code 的設定檔（.claude.json）無法讀取：請在終端機執行一次 claude 讓它自動修復，再回來操作。',
    CREDENTIALS_INVALID: '登入檔的格式不對，已停止操作。',
    SWITCH_FAILED: '切換後檢查結果不一致：請重新整理確認目前使用的帳號，必要時重新登入一次。',
    STORE_UNSAFE: '帳號存放區的權限或檔案類型不對，已停止操作。',
    ACCOUNT_ACTIVE: '使用中的帳號不能移除：請先切換到別的帳號，或先登出。',
    ACCOUNT_NOT_FOUND: '找不到這個帳號，請重新整理。',
    CONFIRM_REQUIRED: '這個操作需要先確認。',
    INVALID_INPUT: '輸入的內容不正確。授權碼請整段貼上，中間不要有空白。',
    INVALID_PROVIDER: '不支援這個 CLI。',
    INVALID_ACTION: '不支援這個操作。',
    UNTRUSTED_REQUEST: '頁面已過期，請重新整理。',
    READ_FAILED: '讀取登入檔失敗。',
    NETWORK: '連不到設定服務，請重新整理後再試。',
  };
  const explain = code => messages[code] || `無法完成操作（${code}），請重新整理後再試。`;
  let view = null, inflight = null, poll = null, shownEnd = null;
  const node = (tag, text, className) => {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    if (className) element.className = className;
    return element;
  };
  const button = (label, handler, className) => { const element = node('button', label, className); element.type = 'button'; element.addEventListener('click', handler); return element; };
  const who = item => `${item?.email || '未識別的帳號'}${item?.plan ? `（${item.plan}）` : ''}${item?.organization ? ` · ${item.organization}` : ''}`;
  const label = key => view?.providers.find(item => item.key === key)?.label || key;

  function card(provider, loginLive) {
    const section = node('section', undefined, 'provider');
    section.append(node('h2', provider.label));
    if (provider.error) { section.append(node('p', `無法讀取這個 CLI 的登入檔：${explain(provider.error)}`, 'warn')); return section; }
    if (!provider.available) section.append(node('p', '這台主機沒有可用的 CLI，無法登入。', 'warn'));
    section.append(node('p', provider.active ? `目前使用：${who(provider.active)}${provider.active.saved ? '' : '（尚未存檔）'}` : '目前沒有登入。', 'current'));
    if (provider.envOverride?.length) section.append(node('p', `附加元件設定的環境變數 ${provider.envOverride.join('、')} 會優先於這裡的登入，切換可能不會生效。`, 'warn'));
    if (provider.accounts.length) {
      section.append(node('h3', '已存的帳號'));
      const list = node('ul', undefined, 'accounts');
      for (const account of provider.accounts) {
        const row = node('li', undefined, account.active ? 'is-active' : undefined);
        row.append(node('span', who(account), 'who'));
        if (account.active) row.append(node('strong', '使用中', 'badge'));
        else {
          row.append(button('切換', () => void request({ action: 'switch', provider: provider.key, id: account.id }), 'small'));
          row.append(button('移除', () => {
            if (confirm(`移除這台主機存的「${account.email || '這個帳號'}」？\n不會登出官方帳號；之後要用需要重新登入。`)) void request({ action: 'remove', provider: provider.key, id: account.id, confirm: true });
          }, 'small danger'));
        }
        list.append(row);
      }
      section.append(list);
    } else section.append(node('p', '還沒有存任何帳號。', 'hint'));
    const actions = node('div', undefined, 'actions');
    const first = !provider.active && !provider.accounts.length;
    const start = button(first ? '登入' : '新增帳號／重新登入', () => void request({ action: 'login', provider: provider.key }), first ? 'primary' : undefined);
    start.disabled = !provider.available || loginLive;
    actions.append(start);
    if (provider.active && !provider.active.saved) actions.append(button('儲存這個登入', () => void request({ action: 'save-current', provider: provider.key })));
    if (provider.active) actions.append(button('登出（保留存檔）', () => {
      if (confirm(`登出這台主機的 ${provider.label}？\n目前的登入會先存起來，之後可以一鍵切回。`)) void request({ action: 'deactivate', provider: provider.key, confirm: true });
    }));
    section.append(actions);
    return section;
  }

  function flow(login) {
    const live = Boolean(login && LIVE.has(login.phase));
    $('flow').hidden = !live;
    if (!live) { $('code').value = ''; return; }
    $('flow-title').textContent = `登入 ${label(login.provider)}`;
    const steps = login.provider === 'claude'
      ? ['按下面的「開啟 Claude 登入頁」（會開新分頁），用要加入的帳號登入並按「授權」。', '頁面會顯示一段授權碼：整段複製，貼到下面再按「送出授權碼」。']
      : ['按下面的「開啟 OpenAI 裝置登入頁」（會開新分頁），用要加入的 ChatGPT 帳號登入。', '輸入下面這組一次性代碼（15 分鐘內有效）。', '完成後這裡會自動更新，不用再按其他按鈕。'];
    $('flow-steps').replaceChildren(...steps.map(step => node('li', step)));
    const link = $('flow-link');
    if (typeof login.url === 'string' && login.url.startsWith('https://')) { link.href = login.url; link.textContent = official[login.provider]; link.hidden = false; }
    else { link.removeAttribute('href'); link.hidden = true; }
    $('device').hidden = !login.deviceCode;
    $('device-code').textContent = login.deviceCode || '';
    $('code-form').hidden = login.phase !== 'awaiting_code';
    $('flow-hint').textContent = login.phase === 'starting' ? '正在啟動官方登入…'
      : login.phase === 'verifying' ? '正在確認登入，請稍候…'
      : login.code === 'CODE_REJECTED' ? messages.CODE_REJECTED
      : login.provider === 'codex' ? '如果官方頁面說不能用裝置碼登入：請到 ChatGPT 設定的「安全性」開啟 Codex 的裝置碼登入，再按「取消登入」後重新開始。'
      : `請在 ${new Date(login.expiresAt).toLocaleTimeString()} 前完成。`;
  }

  function paint() {
    if (!view) return;
    const live = Boolean(view.login && LIVE.has(view.login.phase));
    $('providers').replaceChildren(...view.providers.map(provider => card(provider, live)));
    flow(view.login);
  }

  function notice(result, body, quiet) {
    const login = result.login;
    if (login && !LIVE.has(login.phase) && login.endedAt && login.endedAt !== shownEnd) {
      shownEnd = login.endedAt;
      if (login.phase === 'done') return `已登入 ${label(login.provider)}：${who(login.result)}，並設為使用中。新開的對話才會用新帳號；已開著的對話請關掉重開。`;
      if (login.phase === 'cancelled') return '已取消登入，原本的登入沒有變動。';
      return `${label(login.provider)} 登入沒有完成：${explain(login.code || 'LOGIN_FAILED')}`;
    }
    const operation = result.operation;
    if (!operation) return quiet ? null
      : view.providers.some(item => item.active || item.accounts.length) ? '可以切換帳號，或新增帳號。' : '還沒有任何登入：按「登入」開始。';
    switch (operation.action) {
      case 'login': return '請照下面的步驟在官方網站完成登入。';
      case 'code': return '已送出授權碼，正在確認…';
      case 'switch': return operation.changed ? `已切換 ${label(operation.provider)}。新開的對話才會用新帳號；已開著的對話請關掉重開。` : '這個帳號本來就在使用中。';
      case 'remove': return '已移除這台主機存的副本（官方帳號沒有被登出）。';
      case 'save-current': return '已存下目前的登入。';
      case 'deactivate': return operation.changed ? `已登出 ${label(operation.provider)}；登入資料仍存在這台主機，可以一鍵切回。` : '目前本來就沒有登入。';
      default: return null;
    }
  }

  // body: null reads the state, an object is an action. A quiet read (the login poll) keeps the controls usable;
  // an action waits for a read still under way instead of being dropped.
  async function request(body, { quiet = false } = {}) {
    while (inflight) { if (quiet) return; await inflight; }
    inflight = send(body, quiet);
    try { await inflight; } finally { inflight = null; }
  }
  async function send(body, quiet) {
    clearTimeout(poll);
    if (!quiet) {
      document.querySelectorAll('button,input').forEach(element => { element.disabled = true; });
      if (body) $('notice').textContent = body.action === 'login' ? '正在啟動官方登入…' : '正在處理…';
    }
    try {
      const response = await fetch(`${prefix}/api/ai-accounts`, { method: body ? 'POST' : 'GET', cache: 'no-store',
        headers: { 'Content-Type': 'application/json', 'X-AI-Accounts-Token': token }, ...(body ? { body: JSON.stringify(body) } : {}) });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error?.code || 'AI_ACCOUNTS_FAILED');
      view = result;
      const text = notice(result, body, quiet);
      if (text) $('notice').textContent = text;
    } catch (error) { $('notice').textContent = explain(/^[A-Z_0-9]+$/.test(error.message) ? error.message : 'NETWORK'); }
    finally {
      document.querySelectorAll('button,input').forEach(element => { element.disabled = false; });
      paint();
      if (view?.login && LIVE.has(view.login.phase)) poll = setTimeout(() => void request(null, { quiet: true }), 2000);
    }
  }

  $('code-form').addEventListener('submit', event => {
    event.preventDefault();
    const code = $('code').value.trim(); $('code').value = '';
    if (code) void request({ action: 'code', code });
  });
  $('flow-cancel').addEventListener('click', () => void request({ action: 'cancel' }));
  $('refresh').addEventListener('click', () => void request(null));
  $('copy').addEventListener('click', async () => {
    try { await navigator.clipboard.writeText($('device-code').textContent); $('notice').textContent = '已複製代碼。'; }
    catch {
      const range = document.createRange(); range.selectNodeContents($('device-code'));
      getSelection().removeAllRanges(); getSelection().addRange(range);
      $('notice').textContent = '請手動複製反白的代碼。';
    }
  });
  addEventListener('pagehide', () => { $('code').value = ''; });
  void request(null);
})();
