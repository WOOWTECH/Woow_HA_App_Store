'use strict';
// Test transport only. Real Core auth is verified separately by check-ha-admin-live.py.
const { createHash } = require('node:crypto');
const ADMIN = 'fixture-admin-token-00000000000000000000';
const MEMBER = 'fixture-member-token-0000000000000000000';

function upgrade(req, socket) {
  const accept = createHash('sha1').update(req.headers['sec-websocket-key'] + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest('base64');
  socket.write('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ' + accept + '\r\n\r\n');
  const send = value => {
    const data = Buffer.from(JSON.stringify(value));
    const header = data.length < 126 ? Buffer.from([0x81, data.length]) : Buffer.from([0x81, 126, data.length >> 8, data.length & 255]);
    socket.write(Buffer.concat([header, data]));
  };
  let input = Buffer.alloc(0), role;
  socket.on('error', () => socket.destroy());
  socket.on('data', bytes => {
    input = Buffer.concat([input, bytes]);
    if (input.length > 16384) return socket.destroy();
    while (input.length >= 2) {
      const opcode = input[0] & 15;
      if (opcode === 8) { socket.end(Buffer.from([0x88, 0])); return; }
      if (opcode !== 1 || !(input[1] & 128)) return socket.destroy();
      let length = input[1] & 127, offset = 2;
      if (length === 127) return socket.destroy();
      if (length === 126) { if (input.length < 4) return; length = input.readUInt16BE(2); offset = 4; }
      if (input.length < offset + 4 + length) return;
      const mask = input.subarray(offset, offset + 4);
      const data = Buffer.from(input.subarray(offset + 4, offset + 4 + length));
      for (let n = 0; n < data.length; n++) data[n] ^= mask[n % 4];
      input = input.subarray(offset + 4 + length);
      let message; try { message = JSON.parse(data); } catch { return socket.destroy(); }
      if (message.type === 'auth') {
        role = message.access_token === ADMIN ? 'admin' : message.access_token === MEMBER ? 'member' : null;
        send({ type: role ? 'auth_ok' : 'auth_invalid', ha_version: 'fixture' });
      } else if (role && message.type === 'auth/current_user') {
        send({ id: message.id, type: 'result', success: true, result: { id: role, is_admin: role === 'admin' } });
      } else socket.destroy();
    }
  });
  send({ type: 'auth_required', ha_version: 'fixture' });
}

const dashboard = `<home-assistant></home-assistant><script>
document.querySelector('home-assistant').hass={auth:{expired:false,data:{access_token:'${ADMIN}'},refreshAccessToken:async()=>{}}};
</script>`;
module.exports = { upgrade, dashboard };
