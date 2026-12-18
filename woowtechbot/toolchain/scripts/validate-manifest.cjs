'use strict';
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const root = path.resolve(process.argv[2]);
const manifest = fs.readFileSync(path.join(root, 'SHA256SUMS'), 'utf8');
const entries = new Map();
for (const line of manifest.trimEnd().split('\n')) {
  const m = /^([0-9a-f]{64})  ([A-Za-z0-9_./+@=-]+)$/.exec(line);
  if (!m || m[2] === 'SHA256SUMS' || path.posix.isAbsolute(m[2]) || path.posix.normalize(m[2]) !== m[2] || m[2].split('/').includes('..') || entries.has(m[2])) throw Error(`Invalid manifest entry: ${line}`);
  entries.set(m[2], m[1]);
}
function walk(dir, prefix = '') {
  for (const e of fs.readdirSync(dir, {withFileTypes:true})) {
    const rel = prefix ? `${prefix}/${e.name}` : e.name;
    if (e.isSymbolicLink()) throw Error(`Symlink: ${rel}`);
    if (e.isDirectory()) walk(path.join(dir,e.name),rel);
    else if (e.isFile() && rel !== 'SHA256SUMS') {
      const hash = crypto.createHash('sha256').update(fs.readFileSync(path.join(dir,e.name))).digest('hex');
      if (entries.get(rel) !== hash) throw Error(`Unlisted or mismatched file: ${rel}`);
      entries.delete(rel);
    } else if (!e.isFile()) throw Error(`Invalid entry: ${rel}`);
  }
}
walk(root);
if (entries.size) throw Error(`Missing files: ${[...entries.keys()].join(', ')}`);
console.log('Vendor manifest verified');
