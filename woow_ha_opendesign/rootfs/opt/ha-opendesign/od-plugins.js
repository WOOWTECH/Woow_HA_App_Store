/* OpenDesign plugin navigation. Keep this independent of each app's runtime.
 * Never derive links from query strings, referrers, tokens or console output. */
(() => {
  'use strict';
  const script = document.currentScript;
  if (!script || document.getElementById('od-plugin-nav')) return;
  const source = new URL(script.src);
  const suffix = '/_woow/od-plugins.js';
  if (source.origin !== location.origin || !source.pathname.endsWith(suffix)) return;
  const base = source.pathname.slice(0, -suffix.length);
  if (base && !/^\/api\/hassio_ingress\/[A-Za-z0-9_-]{16,128}$/.test(base)) return;
  if (!location.pathname.startsWith(base + '/')) return;
  const currentPath = location.pathname.slice(base.length);
  const terminal = script.dataset.console || '/console';
  if (!/^\/[\w-]+(?:\/[\w-]+)*$/.test(terminal)) return;
  const disabled = new Set((script.dataset.disabled || '').split(/\s+/));
  const routes = {
    home: '/', plugins: '/plugins', terminal: terminal + '/', mcp: '/mcp-admin/',
    paseo: '/paseo/setup/', omnigent: '/settings/omnigent',
  };
  const active = currentPath === routes.terminal ? 'terminal'
    : /^\/mcp-admin\/(?:overview|backend|tools|access|diagnostics)?$/.test(currentPath) ? 'mcp'
    : /^\/paseo\/setup\/?$/.test(currentPath) ? 'paseo' : 'omnigent';
  const native = active === 'omnigent';
  // The OD shell can navigate into Settings from any native entry route.
  // Standalone assets and previews must never match.
  if (native && !/^\/(?:(?:index[.]html|onboarding|tasks|automations|library|integrations|community|drafts|all-projects|members|board|workspace-settings)\/?|settings(?:\/omnigent)?\/?|(?:plugins|marketplace|design-systems|brands|collab-demo)(?:\/[^/]+)?\/?|projects(?:\/[^/]+(?:\/conversations\/[^/]+)?(?:\/files\/.+)?)?\/?)?$/.test(currentPath)) return;
  let language = navigator.language;
  try { language = localStorage.getItem('open-design:locale') || language; } catch { /* private storage */ }
  const en = !language?.toLowerCase().startsWith('zh');
  const tr = (zh, english) => en ? english : zh;
  const labels = { home: tr('返回首頁','Back to home'), plugins: tr('所有外掛','All plugins'),
    terminal: 'Terminal', mcp: 'MCP Server', paseo: 'Agent Connect', omnigent: 'Omnigent' };
  const title = tr('外掛','Plugins');
  const paths = {
    house:'M3 10 12 3l9 7v11H3z M12 21v-8',
    home:'M19 12H5m7 7-7-7 7-7', plugins:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
    terminal:'M4 5h16v14H4z M8 9l3 3-3 3m5 0h3',
    mcp:'M3 4h18v6H3zM3 14h18v6H3zM7 7h.1M7 17h.1',
    paseo:'M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l2-2',
    omnigent:'M19 12a7 7 0 1 1-14 0 7 7 0 1 1 14 0M12 2v5m0 10v5M2 12h5m10 0h5M12 12h.01',
    copy:'M9 9h11v12H9z M15 6V3H4v12h2',
    clear:'M3 15 14 4a2 2 0 0 1 3 0l4 4a2 2 0 0 1 0 3L11 21H8l-5-5z M8 10l7 7M10 21h11',
    expand:'M4 10V4h6m4 0h6v6m0 4v6h-6m-4 0H4v-6',
    menu:'M3 5h18v14H3z M9 5v14', close:'M6 6l12 12M6 18 18 6',
  };
  function tag(name, attrs, ...children) {
    const el = document.createElement(name);
    for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
    el.append(...children);
    return el;
  }
  function icon(name) {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('aria-hidden','true');
    svg.setAttribute('viewBox','0 0 24 24');
    const path = document.createElementNS(ns, 'path');
    path.setAttribute('d', paths[name]);
    svg.append(path);
    return svg;
  }
  function link(key) {
    const a = tag('a', { href:base + routes[key], 'data-od-target':key }, icon(key), labels[key]);
    if (key === active) {
      a.setAttribute('aria-current', 'page');
      // Keep any unsaved inputs or running terminal intact on a repeated click.
      a.addEventListener('click', event => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        if (drawer.open) drawer.close();
      });
    }
    if (disabled.has(key)) {
      a.removeAttribute('href');
      a.setAttribute('aria-disabled','true');
      a.append(tag('small', {}, tr('未啟用','Off')));
    }
    // Navigating away terminates ttyd's interactive session.
    if (active === 'terminal') {
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
      a.title = tr('在新分頁開啟，保留終端連線','Open in new tab to keep the terminal connected');
    }
    return a;
  }
  const nav = tag('nav',{id:'od-plugin-nav','aria-label':title},link('home'),
    ...['terminal','mcp','paseo','omnigent'].map(link),link('plugins'));
  const opener = tag('button',{type:'button',id:'od-plugin-menu','aria-expanded':'false',
    'aria-label':tr('切換外掛','Switch plugins'),'aria-controls':'od-plugin-drawer'},icon('menu'),labels[active]);
  const close = tag('button',{type:'button','aria-label':tr('關閉','Close')},icon('close'));
  const drawer = tag('dialog',{id:'od-plugin-drawer','aria-label':title},close);
  const holder = tag('div',{id:'od-plugin-shell','data-view':active});
  // ttyd ships without a viewport on some builds. Otherwise a phone uses a
  // desktop-width layout and scales down the terminal, controls and drawer.
  if (active === 'terminal' && !document.head.querySelector('meta[name="viewport" i]')) {
    document.head.append(tag('meta', {name:'viewport', content:'width=device-width, initial-scale=1, interactive-widget=resizes-content'}));
  }
  const small = matchMedia('(max-width: 800px), (max-width: 960px) and (max-height: 500px)');
  function layout() {
    if (small.matches) {
      holder.replaceChildren(opener);
      drawer.append(nav);
    } else {
      if (drawer.open) drawer.close();
      holder.replaceChildren(nav);
    }
    if (active === 'terminal') window.dispatchEvent(new Event('resize'));
  }
  opener.onclick = () => { drawer.showModal(); opener.setAttribute('aria-expanded','true'); close.focus(); };
  close.onclick = () => drawer.close();
  // Escape must close only this layer, not OD's underlying settings page.
  drawer.addEventListener('keydown', event => {
    if (event.key !== 'Escape') return;
    event.stopPropagation();
    event.preventDefault();
    drawer.close();
  });
  drawer.addEventListener('close', () => opener.setAttribute('aria-expanded','false'));
  drawer.addEventListener('click', event => {
    if (event.target === drawer && event.clientX > drawer.getBoundingClientRect().right) drawer.close();
  });
  small.addEventListener('change',layout);
  layout();
  // The bridge owns sign-in state. Only decorate its existing public labels,
  // including refreshes. Unknown or changed copy must never imply authorization.
  function decorateAccounts() {
    const tones = new Map([
      ['已確認帳號授權', 'verified'], ['需要官方登入', 'login'],
      ['目前無法使用', 'unavailable'], ['工具可用；帳號授權待確認', 'pending'],
    ]);
    for (const badge of document.querySelectorAll('.provider-list :is(#provider-claude,#provider-codex,#provider-pi)')) {
      const update = () => { badge.dataset.odAccount = tones.get(badge.textContent.trim()) || 'unknown'; };
      update();
      new MutationObserver(update).observe(badge, {childList:true, characterData:true, subtree:true});
    }
  }
  function mountTerminalTools(term) {
    const state = tag('span', {class:'od-connection',role:'status'});
    const feedback = tag('span', {class:'od-feedback',role:'status'});
    const bar = tag('section', {id:'od-terminal-tools','aria-label':tr('終端機工具列','Terminal tools')},
      tag('strong',{},icon('terminal'),'Terminal'),state,feedback);
    const labels = {
      waiting: tr('連線中','Connecting'), ready: tr('已連線','Connected'),
      retry: tr('重新連線中','Reconnecting'), closed: tr('已中斷','Disconnected'),
    };
    function setState(value) {
      if (state.dataset.state === value) return;
      state.dataset.state = value;
      state.textContent = labels[value];
    }
    let timer;
    function notify(message) {
      clearTimeout(timer);
      feedback.textContent = message;
      timer = setTimeout(() => { feedback.textContent = ''; }, 2400);
    }
    function action(path, handler) {
      const button = tag('button', {type:'button'}, icon(path), tag('span',{}));
      button.onclick = handler;
      bar.append(button);
      return label => {
        button.setAttribute('aria-label',label);
        button.title = label;
        button.lastChild.textContent = label;
      };
    }

    // Observe the bundled ttyd client without replacing WebSocket or inspecting
    // command text. Its reconnect overlay is a direct child outside the terminal grid.
    const statusOverlay = () => term.element.querySelector(':scope > div:not([class])')?.textContent;
    function observeState() {
      const text = statusOverlay();
      if (text === 'Connection Closed' || text === 'Press ⏎ to Reconnect') setState('closed');
      else if (text === 'Reconnecting...') setState('retry');
      else if (text === 'Reconnected') setState('ready');
    }
    const activeBuffer = term.buffer.active;
    setState(activeBuffer.cursorX || activeBuffer.cursorY ? 'ready' : 'waiting');
    observeState();
    const connection = new MutationObserver(changes => {
      if (changes.some(({target}) => target === term.element || target.parentElement === term.element)) observeState();
    });
    connection.observe(term.element, {childList:true, subtree:true});
    term.onWriteParsed(() => {
      if (state.dataset.state === 'waiting' || state.dataset.state === 'retry') setState('ready');
    });

    function visibleText() {
      const b = term.buffer.active;
      let result = '';
      for (let i = 0; i < term.rows; i++) {
        const line = b.getLine(b.viewportY + i);
        if (!line) break;
        if (i && !line.isWrapped) result += '\n';
        result += line.translateToString(true);
      }
      return result.trimEnd();
    }
    const labelCopy = action('copy', async () => {
      const text = term.getSelection() || visibleText();
      if (!text) return notify(tr('畫面沒有文字','No visible text'));
      try {
        await navigator.clipboard.writeText(text);
        notify(tr('已複製','Copied'));
      } catch {
        notify(tr('無法複製，請允許剪貼簿存取','Clipboard access denied'));
      }
    });
    function selectionChanged() {
      labelCopy(term.hasSelection() ? tr('複製選取','Copy selection') : tr('複製畫面','Copy view'));
    }
    term.onSelectionChange(selectionChanged);
    selectionChanged();
    action('clear', () => {
      term.clearSelection();
      term.clear();
      term.focus();
      notify(tr('已清除畫面','View cleared'));
    })(tr('清除畫面','Clear view'));

    function focusMode(on) {
      document.body.toggleAttribute('data-od-expanded', on);
      labelFull(on ? tr('退出全螢幕','Exit fullscreen') : tr('全螢幕','Fullscreen'));
      requestAnimationFrame(() => term.fit?.());
    }
    const labelFull = action('expand', async () => {
      if (document.fullscreenElement) {
        try { await document.exitFullscreen(); }
        catch { notify(tr('請按 Esc 退出全螢幕','Press Esc to exit fullscreen')); }
      } else if (document.body.hasAttribute('data-od-expanded')) {
        focusMode(false);
      } else {
        try { await document.documentElement.requestFullscreen(); }
        catch { focusMode(true); notify(tr('已展開至視窗大小','Expanded to window')); }
      }
    });
    document.addEventListener('fullscreenchange', () => focusMode(!!document.fullscreenElement));
    document.addEventListener('keydown', event => {
      if (event.key === 'Escape' && !document.fullscreenElement && document.body.hasAttribute('data-od-expanded')) {
        event.preventDefault();
        event.stopPropagation();
        focusMode(false);
      }
    }, true);
    holder.after(bar);
    focusMode(false);
  }
  if (!native) {
    document.body.dataset.odPlugin = active;
    const home = tag('a', {id:'od-home', href:base + '/', 'aria-label':tr('首頁','Home')}, icon('house'));
    if (active === 'terminal') {
      home.target = '_blank';
      home.rel = 'noopener noreferrer';
    }
    document.body.prepend(home, holder);
    if (active === 'paseo') decorateAccounts();
    document.body.append(drawer);
    if (active === 'terminal') {
      // ttyd can create xterm after this deferred script has executed.
      const mount = () => {
        const term = window.term;
        if (!term?.element?.isConnected || !term.onWriteParsed) return;
        ready.disconnect();
        mountTerminalTools(term);
      };
      const ready = new MutationObserver(mount);
      ready.observe(document.body, {childList:true, subtree:true});
      mount();
    }
    return;
  }
  // Reuse the native settings column. React owns every original settings control.
  function syncSettings() {
    const sidebar = document.querySelector('.settings-page-shell #settings-sidebar');
    const selected = sidebar?.querySelector('[data-testid="settings-nav-omnigent"].active');
    if (!selected) {
      if (drawer.open) drawer.close();
      holder.remove();
      drawer.remove();
    } else if (holder.parentElement !== sidebar) {
      sidebar.prepend(holder);
      document.body.append(drawer);
      sidebar.scrollTop = sidebar.scrollLeft = 0;
    }
  }
  const observer = new MutationObserver(changes => {
    if (changes.some(c => c.type === 'attributes'
        ? c.target.matches('[data-testid="settings-nav-omnigent"]')
        : [...c.addedNodes,...c.removedNodes].some(n => n.nodeType === 1 &&
          (n.matches('#settings-sidebar,[data-testid="settings-nav-omnigent"]') || n.querySelector('#settings-sidebar,[data-testid="settings-nav-omnigent"]'))))) syncSettings();
  });
  observer.observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['class']});
  syncSettings();
})();
