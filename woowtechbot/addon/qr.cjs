'use strict';
const QRCode = require('./vendor/qrcode-terminal/vendor/QRCode');
const levels = require('./vendor/qrcode-terminal/vendor/QRCode/QRErrorCorrectLevel');

// Local encoding only: pairing credentials must never reach a QR web service.
function qrSvg(value) {
  if (typeof value !== 'string' || value.length > 2048) throw new Error('invalid QR value');
  const qr = new QRCode(-1, levels.M);
  qr.addData(value); qr.make();
  const n = qr.getModuleCount();
  const segments = [];
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
    if (qr.isDark(y, x)) segments.push(`M${x+4} ${y+4}h1v1h-1z`);
  }
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${n+8} ${n+8}" shape-rendering="crispEdges"><path fill="#fff" d="M0 0h${n+8}v${n+8}H0z"/><path fill="#000" d="${segments.join('')}"/></svg>`;
}
module.exports = { qrSvg };
