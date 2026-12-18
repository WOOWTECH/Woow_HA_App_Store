'use strict';

class AccessError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

// Verify the browser's short-lived HA token at the configured HA Core. Ingress
// visibility and X-Remote-User-* headers are not an administrator proof.
function verifyHaAdmin(origin, token, { WebSocketImpl = globalThis.WebSocket, timeoutMs = 8000 } = {}) {
  if (typeof token !== 'string' || !/^[A-Za-z0-9._~-]{20,8192}$/.test(token)) {
    return Promise.reject(new AccessError(401, '請從 Home Assistant 側邊欄開啟，並重新確認登入狀態。'));
  }
  const url = new URL('/api/websocket', origin);
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
  return new Promise((resolve, reject) => {
    const ws = new WebSocketImpl(url.href);
    let done = false;
    let phase = 'hello';
    const finish = (error, user) => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      ws.close();
      if (error) reject(error); else resolve(user);
    };
    const unavailable = () => finish(new AccessError(503, '暫時無法向 Home Assistant 確認身分，請稍後重試。'));
    const timer = setTimeout(unavailable, timeoutMs);
    ws.addEventListener('error', unavailable);
    ws.addEventListener('close', () => { if (!done) unavailable(); });
    ws.addEventListener('message', event => {
      try {
        if (typeof event.data !== 'string' || event.data.length > 65536) return unavailable();
        const message = JSON.parse(event.data);
        if (message.type === 'auth_invalid') return finish(new AccessError(401, 'HA 登入已失效，請重新登入。'));
        if (phase === 'hello' && message.type === 'auth_required') {
          phase = 'auth'; ws.send(JSON.stringify({ type: 'auth', access_token: token }));
        } else if (phase === 'auth' && message.type === 'auth_ok') {
          phase = 'user'; ws.send(JSON.stringify({ id: 1, type: 'auth/current_user' }));
        } else if (phase === 'user' && message.type === 'result' && message.id === 1) {
          const user = message.result;
          if (!message.success || typeof user?.id !== 'string' || !user.id || user.is_admin !== true) {
            return finish(new AccessError(403, '只有 Home Assistant 管理員可以產生管理員配對碼。'));
          }
          finish(null, { id: user.id });
        } else unavailable();
      } catch { unavailable(); }
    });
  });
}

module.exports = { AccessError, verifyHaAdmin };
