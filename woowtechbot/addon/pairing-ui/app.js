(() => {
  'use strict';

  const byId = (id) => document.getElementById(id);
  const kinds = ['browser', 'phone'];
  const portalBase = new URL('./', window.location.href);
  const appRoot = new URL('../', portalBase);
  const parentHelp = '無法取得 Home Assistant 登入狀態。請先登入同一台 HA，再從 HA 側邊欄開啟 woowtechbot。';
  const emptyPairing = () => ({ state: 'none', pairing: null, loaded: false, reading: false, busy: '' });
  const pending = { browser: emptyPairing(), phone: emptyPairing() };
  const requests = new Set();
  let service = null;
  let connection = 'checking';
  let failureMessage = '';
  let screen = 'settings';
  let generation = 0;
  let pollTimer;

  class DisplayError extends Error {}

  function clearRequests() {
    clearTimeout(pollTimer);
    for (const controller of requests) controller.abort();
    requests.clear();
  }

  // Read the parent's current auth object for EVERY request. Never retain an HA
  // access token in application state, DOM, logs, storage, or a static asset URL.
  async function freshAccessToken(signal) {
    try {
      if (window.parent === window || window.parent.location.origin !== window.location.origin) {
        throw new Error();
      }
      const auth = window.parent.document.querySelector('home-assistant')?.hass?.auth;
      if (!auth) throw new Error();
      if (auth.expired === true) {
        if (typeof auth.refreshAccessToken !== 'function') throw new Error();
        await auth.refreshAccessToken();
      }
      if (signal.aborted) throw new Error();
      const token = auth.data?.access_token;
      if (typeof token !== 'string' || !token) throw new Error();
      return token;
    } catch {
      throw new DisplayError(parentHelp);
    }
  }

  async function api(path, method = 'GET', body) {
    const controller = new AbortController();
    requests.add(controller);
    let timeout;
    try {
      return await Promise.race([
        (async () => {
          const token = await freshAccessToken(controller.signal);
          const headers = { 'X-Woow-HA-Authorization': `Bearer ${token}`, 'X-Woow-Action': 'pairing', Accept: 'application/json' };
          if (body !== undefined) headers['Content-Type'] = 'application/json';
          const response = await fetch(new URL(path, portalBase), {
            method, headers, credentials: 'same-origin', cache: 'no-store', redirect: 'error',
            signal: controller.signal, ...(body === undefined ? {} : { body: JSON.stringify(body) }),
          });
          const result = response.status === 204 ? null : await response.json().catch(() => null);
          if (!response.ok) {
            const defaults = {
              401: 'Home Assistant 登入已失效，請重新登入後從 HA 側邊欄開啟。',
              403: '你目前沒有管理此配對入口的權限，請使用 HA 管理員帳號。',
              503: '配對服務暫時無法使用，請稍後重新檢查。',
            };
            throw new DisplayError(typeof result?.error === 'string' && result.error.trim()
              ? result.error : defaults[response.status] || '操作暫時無法完成，請稍後重新檢查。');
          }
          return result;
        })(),
        new Promise((resolve, reject) => {
          timeout = setTimeout(() => {
            reject(new DisplayError('連線逾時，請確認 Home Assistant 與外掛服務後重新檢查。'));
            controller.abort();
          }, 15000);
        }),
      ]);
    } finally {
      clearTimeout(timeout);
      requests.delete(controller);
    }
  }

  function httpUrl(value, sameOrigin = false) {
    if (typeof value !== 'string' || !value.trim()) throw new DisplayError('服務回傳的配對連結無效，請重新檢查。');
    let url;
    try { url = new URL(value, portalBase); } catch { throw new DisplayError('服務回傳的配對連結無效，請重新檢查。'); }
    if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password ||
        (sameOrigin && (url.origin !== appRoot.origin || !url.pathname.startsWith(appRoot.pathname)))) {
      throw new DisplayError('服務回傳的配對連結無效，請重新檢查。');
    }
    return url.href;
  }

  function httpOrigin(value) {
    // httpUrl also accepts relative links for browser ingress navigation.
    // A phone's public address must never resolve against that HA base URL.
    if (typeof value !== 'string' || !/^https?:\/\//i.test(value)) {
      throw new DisplayError('手機伺服器網址必須是完整的 HTTP(S) origin，請重新檢查設定。');
    }
    const url = new URL(httpUrl(value));
    if (url.pathname !== '/' || url.search || url.hash) {
      throw new DisplayError('手機伺服器網址不可包含路徑、查詢或錨點，請重新檢查設定。');
    }
    return url.origin;
  }

  function parsePairing(result, kind) {
    if (!result || !['active', 'used_or_expired', 'none'].includes(result.state)) {
      throw new DisplayError('暫時無法確認配對狀態，請重新檢查。');
    }
    if (result.state !== 'active') return { state: result.state, pairing: null };
    const value = result.pairing;
    const expiresAt = typeof value?.expiresAt === 'number' ? value.expiresAt : Date.parse(value?.expiresAt);
    if (!value || value.kind !== kind || typeof value.id !== 'string' || !value.id ||
        typeof value.code !== 'string' || !value.code || !Number.isFinite(expiresAt)) {
      throw new DisplayError('服務回傳的配對資料不完整，請重新檢查。');
    }
    if (expiresAt <= Date.now()) return { state: 'expired', pairing: null };
    const pairing = { id: value.id, expiresAt };
    if (kind === 'browser') {
      pairing.code = value.code;
      pairing.url = httpUrl(value.url, true);
      pairing.copyUrl = value.externalUrl == null ? pairing.url : httpUrl(value.externalUrl);
      pairing.hasExternalUrl = value.externalUrl != null;
    } else {
      let invite;
      try { invite = new URL(value.inviteUrl); } catch { throw new DisplayError('手機 App 配對連結無效，請重新檢查。'); }
      if (invite.protocol !== 'openmausbot:' || invite.hostname !== 'pair' ||
          !['', '/'].includes(invite.pathname) || invite.username || invite.password) {
        throw new DisplayError('手機 App 配對連結無效，請重新檢查。');
      }
      // Use the configured public service, never an address embedded in an invite.
      pairing.serverUrl = service.publicUrl;
      // The server groups its 12-character code with display-only separators.
      const code = value.code.replace(/[\s-]/g, '').toUpperCase();
      if (!/^[23456789ABCDEFGHJKLMNPQRSTUVWXYZ]{12}$/.test(code)) {
        throw new DisplayError('手機 App 配對碼格式無效，請重新檢查。');
      }
      pairing.code = code;
      pairing.inviteUrl = invite.href;
      pairing.qrSvg = typeof value.qrSvg === 'string' ? value.qrSvg : '';
    }
    return { state: 'active', pairing };
  }

  const phoneReady = () => Boolean(service?.publicUrl);
  const allowed = (kind) => connection === 'ready' && (kind !== 'phone' || phoneReady());
  const isActive = (kind) => allowed(kind) && pending[kind].state === 'active' &&
    pending[kind].pairing?.expiresAt > Date.now() && !pending[kind].busy;

  function setLink(element, href) {
    if (href) {
      element.href = href;
      element.removeAttribute('aria-disabled');
      element.removeAttribute('tabindex');
    } else {
      element.removeAttribute('href');
      element.setAttribute('aria-disabled', 'true');
      element.setAttribute('tabindex', '-1');
    }
  }

  function renderKind(kind) {
    const item = pending[kind];
    const active = isActive(kind);
    const ready = allowed(kind);
    let text = '尚未產生配對。按下方按鈕，為你自己的裝置產生一次性入口。';
    let badge = '尚未產生';
    if (!ready) {
      text = connection !== 'ready' ? '請先完成 Home Assistant 身分驗證，再進行配對。' : '設定手機可連線的網址後，就能產生手機配對。';
      badge = '等待設定';
    } else if (item.busy) {
      text = item.busy === 'create' ? '正在產生新的配對入口，請稍候。' : '正在取消這次配對，請稍候。';
      badge = '處理中';
    } else if (!item.loaded) {
      text = '正在確認你是否有尚未使用的配對。';
      badge = '確認中';
    } else if (active) {
      text = '配對已準備好。請在到期前使用，完成後此入口即失效。';
      badge = '等待配對';
    } else if (item.state === 'expired') {
      text = '這次配對已到期，配對碼與連結已停用。需要時可重新產生。';
      badge = '已到期';
    } else if (item.state === 'used_or_expired') {
      text = '這次配對已使用或失效。若已完成配對，可按「開啟 woowtechbot」繼續使用。';
      badge = '已使用或失效';
    } else if (item.state === 'cancelled') {
      text = '已取消這次待用配對，已登入的裝置不受影響。';
      badge = '已取消';
    }
    const stateText = byId(`${kind}-state`);
    if (stateText.textContent !== text) stateText.textContent = text;
    byId(`${kind}-badge`).textContent = badge;
    byId(`${kind}-badge`).classList.toggle('is-active', active);
    byId(`${kind}-card`).setAttribute('aria-busy', String(Boolean(item.busy || item.reading)));
    byId(`${kind}-secret`).hidden = !active;
    const generate = byId(`${kind}-generate`);
    generate.disabled = !ready || !item.loaded || Boolean(item.busy || item.reading);
    generate.textContent = item.busy === 'create' ? '產生中…' : active || ['expired', 'used_or_expired'].includes(item.state)
      ? '重新產生配對' : kind === 'browser' ? '產生配對碼' : '產生手機配對';
    generate.classList.toggle('button-primary', !active);
    const cancel = byId(`${kind}-cancel`);
    cancel.hidden = !active && item.busy !== 'cancel';
    cancel.disabled = !active || Boolean(item.reading);
    cancel.textContent = item.busy === 'cancel' ? '取消中…' : '取消這次配對';
    const pairing = active ? item.pairing : null;
    if (kind === 'browser') {
      byId('browser-code').value = pairing?.code || '';
      setLink(byId('browser-open'), pairing?.url);
      byId('copy-code').disabled = !active;
      byId('copy-link').disabled = !active;
      byId('browser-link-help').textContent = !pairing ? '' : pairing.hasExternalUrl
        ? '複製連結使用對外服務網址；「開啟並配對」會留在目前的 HA 入口。'
        : '複製的 HA 連結需先登入同一台 HA；也可複製配對碼。';
    } else {
      byId('phone-address').value = pairing?.serverUrl || '';
      byId('phone-code').value = pairing?.code || '';
      byId('copy-phone-address').disabled = !active;
      byId('copy-phone-code').disabled = !active;
      setLink(byId('phone-open'), pairing?.inviteUrl);
      const image = byId('phone-qr');
      // SVG stays in an image context, never innerHTML or an inline SVG tree.
      const source = pairing?.qrSvg ? `data:image/svg+xml;charset=utf-8,${encodeURIComponent(pairing.qrSvg)}` : '';
      if (source && image.getAttribute('src') !== source) {
        image.hidden = false;
        byId('qr-fallback').hidden = true;
        image.src = source;
      } else if (!source) {
        image.removeAttribute('src');
        image.hidden = true;
        byId('qr-fallback').hidden = !active;
      }
    }
    const expiry = byId(`${kind}-expiry`);
    expiry.textContent = pairing ? new Date(pairing.expiresAt).toLocaleTimeString('zh-TW', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }) : '';
    if (pairing) expiry.dateTime = new Date(pairing.expiresAt).toISOString();
    else expiry.removeAttribute('datetime');
    if (!active) byId(`${kind}-countdown`).textContent = '';
  }

  // Optional features that are switched on but whose options are missing or malformed
  // ("XX 未啟用：…"). Fixed text from the add-on; shown with textContent only.
  function optionNotices(value) {
    if (!Array.isArray(value)) return [];
    return value.slice(0, 16).filter((item) => typeof item?.feature === 'string' && typeof item?.reason === 'string')
      .map((item) => `${item.feature.slice(0, 80)} 未啟用：${item.reason.slice(0, 200)}`);
  }

  function render() {
    const ready = connection === 'ready';
    byId('connection').hidden = ready;
    byId('connection').classList.toggle('is-error', connection === 'failed');
    byId('connection-title').textContent = connection === 'failed' ? '目前無法使用配對入口' : '正在確認 Home Assistant 身分';
    byId('connection-message').textContent = connection === 'failed' ? failureMessage : '請稍候，正在讀取服務狀態。';
    byId('retry').hidden = connection !== 'failed';
    byId('retry').disabled = connection === 'checking';
    const unavailable = connection === 'failed' ? '無法確認' : '確認中';
    byId('admin-status').textContent = ready ? service.adminEmailConfigured ? '已設定初始化信箱' : '未填（從此頁配對的 HA 管理員就是管理員）' : unavailable;
    const notices = ready ? service.notices : [];
    byId('notices-card').hidden = !notices.length;
    byId('notices-list').textContent = notices.join('\n');
    byId('email-status').textContent = ready ? service.emailReady ? '已設定寄信連線' : '尚未設定寄信連線' : unavailable;
    byId('email-help').textContent = ready ? service.emailReady
      ? '寄信連線已設定，請在 woowtechbot 登入頁申請驗證碼；寄送結果以實際收信為準。'
      : 'Email 登入服務尚未就緒。你仍可使用一次性裝置配對。' : '確認服務狀態後，這裡會顯示 Email 登入服務是否就緒。';
    byId('phone-summary').textContent = ready ? phoneReady()
      ? '手機連線網址已設定，可以前往手機 App 配對。'
      : '手機配對尚未開放：請先在 HA 外掛設定填入手機可連線的 public_url。' : '確認服務狀態後，這裡會顯示手機連線設定。';
    for (const button of document.querySelectorAll('[data-open]')) button.disabled = !allowed(button.dataset.open);
    byId('phone-setup').hidden = !ready || phoneReady();
    byId('check-settings').disabled = !ready;
    for (const kind of kinds) renderKind(kind);
    updateCountdowns();
  }

  function fail(error, cycle) {
    if (cycle !== generation) return;
    generation++;
    clearRequests();
    connection = 'failed';
    service = null;
    failureMessage = error instanceof DisplayError ? error.message : '連線暫時中斷，配對資訊已隱藏。請確認服務後重新檢查。';
    for (const kind of kinds) pending[kind] = emptyPairing();
    byId('feedback').textContent = '';
    render();
  }

  async function readPairing(kind, cycle = generation) {
    const item = pending[kind];
    if (!allowed(kind) || item.busy || item.reading || document.hidden) return;
    item.reading = true;
    renderKind(kind);
    try {
      const result = await api(`./api/pairing?kind=${kind}`);
      if (cycle !== generation) return;
      Object.assign(item, parsePairing(result, kind), { loaded: true });
    } catch (error) {
      fail(error, cycle);
    } finally {
      if (cycle === generation) {
        item.reading = false;
        renderKind(kind);
        updateCountdowns();
      }
    }
  }

  function schedulePoll() {
    clearTimeout(pollTimer);
    if (document.hidden || connection !== 'ready' || !kinds.some(isActive)) return;
    pollTimer = setTimeout(async () => {
      if (document.hidden || connection !== 'ready') return;
      updateCountdowns();
      await Promise.all(kinds.filter(isActive).map((kind) => readPairing(kind)));
      schedulePoll();
    }, 4000);
  }

  async function connect() {
    const cycle = ++generation;
    clearRequests();
    connection = 'checking';
    service = null;
    for (const kind of kinds) pending[kind] = emptyPairing();
    byId('feedback').textContent = '';
    render();
    try {
      const result = await api('./api/status');
      if (cycle !== generation) return;
      if (!result || typeof result.adminEmailConfigured !== 'boolean' || typeof result.emailReady !== 'boolean' ||
          (result.publicUrl != null && typeof result.publicUrl !== 'string')) {
        throw new DisplayError('服務狀態尚未就緒，請稍後重新檢查。');
      }
      // seedStatus may be structured. Do not expose it or an administrator email.
      const publicUrl = result.publicUrl?.trim() || '';
      service = { adminEmailConfigured: result.adminEmailConfigured, emailReady: result.emailReady,
        publicUrl: publicUrl ? httpOrigin(publicUrl) : '', notices: optionNotices(result.notices) };
      connection = 'ready';
      render();
      await Promise.all(kinds.map((kind) => readPairing(kind, cycle)));
      if (cycle === generation) schedulePoll();
    } catch (error) {
      fail(error, cycle);
    }
  }

  async function changePairing(kind, method) {
    updateCountdowns();
    const item = pending[kind];
    if (!allowed(kind) || item.busy || item.reading || !item.loaded || (method === 'DELETE' && !isActive(kind))) return;
    const cycle = generation;
    item.busy = method === 'POST' ? 'create' : 'cancel';
    item.pairing = null;
    byId('feedback').textContent = '';
    renderKind(kind);
    try {
      const result = await api(method === 'POST' ? './api/pairing' : `./api/pairing?kind=${kind}`, method, method === 'POST' ? { kind } : undefined);
      if (cycle !== generation) return;
      Object.assign(item, method === 'DELETE' ? { state: 'cancelled', pairing: null } : parsePairing(result, kind));
      byId('feedback').textContent = method === 'DELETE' ? '已取消待用配對；已登入的裝置維持登入。' : '已產生一次性配對，請在到期前完成。';
    } catch (error) {
      fail(error, cycle);
    } finally {
      if (cycle === generation) {
        item.busy = '';
        renderKind(kind);
        updateCountdowns();
        schedulePoll();
      }
    }
  }

  function updateCountdowns() {
    for (const kind of kinds) {
      const item = pending[kind];
      if (!item.pairing || item.state !== 'active') continue;
      const remaining = item.pairing.expiresAt - Date.now();
      if (remaining <= 0) {
        item.pairing = null;
        item.state = 'expired';
        byId('feedback').textContent = '';
        renderKind(kind);
      } else {
        const seconds = Math.ceil(remaining / 1000);
        byId(`${kind}-countdown`).textContent = `剩餘 ${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`;
      }
    }
  }

  async function copyBrowser(type) {
    updateCountdowns();
    if (!isActive('browser')) return;
    const pairing = pending.browser.pairing;
    const cycle = generation;
    try {
      if (!navigator.clipboard?.writeText) throw new Error();
      await navigator.clipboard.writeText(type === 'code' ? pairing.code : pairing.copyUrl);
      if (cycle === generation && pending.browser.pairing === pairing) {
        byId('feedback').textContent = type === 'code' ? '已複製配對碼，請只在你自己的裝置使用。' : '已複製一次性配對連結，請在到期前使用。';
      }
    } catch {
      if (cycle !== generation || !isActive('browser')) return;
      if (type === 'code') {
        byId('browser-code').focus();
        byId('browser-code').select();
      }
      byId('feedback').textContent = type === 'code' ? '瀏覽器未允許自動複製，已選取配對碼，請手動複製。' : '瀏覽器未允許複製連結。請使用「開啟並配對」，或複製配對碼。';
    }
  }

  async function copyPhone(type) {
    updateCountdowns();
    if (!isActive('phone')) return;
    const pairing = pending.phone.pairing;
    const cycle = generation;
    const field = byId(type === 'code' ? 'phone-code' : 'phone-address');
    const label = type === 'code' ? '配對碼' : '伺服器網址';
    try {
      if (!navigator.clipboard?.writeText) throw new Error();
      await navigator.clipboard.writeText(type === 'code' ? pairing.code : pairing.serverUrl);
      if (cycle === generation && pending.phone.pairing === pairing && isActive('phone')) {
        byId('feedback').textContent = `已複製${label}，請填入你自己手機的對應欄位。`;
      }
    } catch {
      if (cycle !== generation || pending.phone.pairing !== pairing || !isActive('phone')) return;
      field.focus();
      field.select();
      byId('feedback').textContent = `瀏覽器未允許自動複製，已選取${label}，請手動複製。`;
    }
  }

  function showScreen(name) {
    if (!['settings', ...kinds].includes(name)) return;
    screen = name;
    for (const panel of document.querySelectorAll('[data-panel]')) panel.hidden = panel.dataset.panel !== screen;
    for (const button of document.querySelectorAll('[data-screen]')) {
      if (button.dataset.screen === screen) button.setAttribute('aria-current', 'page');
      else button.removeAttribute('aria-current');
    }
    byId('feedback').textContent = '';
    byId(`heading-${screen}`).focus();
    if (kinds.includes(screen)) readPairing(screen).then(schedulePoll);
  }

  byId('open-app').href = appRoot.href;
  for (const button of document.querySelectorAll('[data-screen], [data-open]')) {
    button.addEventListener('click', () => showScreen(button.dataset.screen || button.dataset.open));
  }
  for (const kind of kinds) {
    byId(`${kind}-generate`).addEventListener('click', () => changePairing(kind, 'POST'));
    byId(`${kind}-cancel`).addEventListener('click', () => changePairing(kind, 'DELETE'));
    byId(`${kind}-open`).addEventListener('click', (event) => {
      updateCountdowns();
      if (!isActive(kind) || byId(`${kind}-open`).getAttribute('aria-disabled') === 'true') event.preventDefault();
    });
  }
  byId('copy-code').addEventListener('click', () => copyBrowser('code'));
  byId('copy-link').addEventListener('click', () => copyBrowser('link'));
  byId('copy-phone-address').addEventListener('click', () => copyPhone('address'));
  byId('copy-phone-code').addEventListener('click', () => copyPhone('code'));
  byId('retry').addEventListener('click', connect);
  byId('check-settings').addEventListener('click', connect);
  byId('phone-qr').addEventListener('error', () => {
    byId('phone-qr').hidden = true;
    byId('qr-fallback').hidden = !isActive('phone');
  });
  document.addEventListener('visibilitychange', () => {
    clearTimeout(pollTimer);
    updateCountdowns();
    if (!document.hidden && connection !== 'failed') connect();
  });
  window.addEventListener('pagehide', () => {
    generation++;
    clearRequests();
    connection = 'checking';
    service = null;
    for (const kind of kinds) pending[kind] = emptyPairing();
    byId('feedback').textContent = '';
    render();
  });
  window.addEventListener('pageshow', (event) => { if (event.persisted) connect(); });
  setInterval(() => { if (!document.hidden) updateCountdowns(); }, 1000);
  connect();
})();
