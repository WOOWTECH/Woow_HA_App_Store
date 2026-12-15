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
  const labels = { home: tr('回到工作區','Workspace'), plugins: tr('所有外掛','All plugins'),
    terminal: 'Terminal', mcp: 'MCP Server', paseo: 'Agent Connect', omnigent: 'Omnigent' };
  const title = tr('外掛','Plugins');
  const paths = {
    home:'M19 12H5m7 7-7-7 7-7', plugins:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
    terminal:'M4 5h16v14H4z M8 9l3 3-3 3m5 0h3',
    mcp:'M3 4h18v6H3zM3 14h18v6H3zM7 7h.1M7 17h.1',
    paseo:'M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l2-2',
    omnigent:'M19 12a7 7 0 1 1-14 0 7 7 0 1 1 14 0M12 2v5m0 10v5M2 12h5m10 0h5M12 12h.01',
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
    tag('div',{class:'od-group'},title),...['terminal','mcp','paseo','omnigent'].map(link),link('plugins'));
  const opener = tag('button',{type:'button',id:'od-plugin-menu','aria-expanded':'false',
    'aria-label':tr('切換外掛','Switch plugins'),'aria-controls':'od-plugin-drawer'},icon('menu'),labels[active]);
  const close = tag('button',{type:'button','aria-label':tr('關閉','Close')},icon('close'));
  const drawer = tag('dialog',{id:'od-plugin-drawer','aria-label':title},close);
  const holder = tag('div',{id:'od-plugin-shell','data-view':active});
  const small = matchMedia('(max-width: 800px)');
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
  if (!native) {
    document.body.dataset.odPlugin = active;
    document.body.prepend(holder);
    document.body.append(drawer);
    if (active === 'terminal') window.dispatchEvent(new Event('resize'));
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
