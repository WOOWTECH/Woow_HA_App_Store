// Pi Web 0.12.0 is published as compiled Next.js output, not TSX sources.
// Source mapping: npm gitHead e8d91efdcedf2a37a2ca0a31c2a6df9c30a4eb93,
// components/SettingsPanel.tsx and lib/settings-navigation.ts.
// Patch React's section list/renderer in BOTH client and SSR bundles. Never
// mutate React-owned DOM or guess a hashed filename. Unknown builds fail closed
// before either file is written, even if the npm version is unchanged.
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { createHash } from 'node:crypto';
import { spawnSync } from 'node:child_process';
import { pathToFileURL } from 'node:url';

const marker = '\n/* woow-ha-omnigent-agent-connect-ai-accounts-settings-v6 */\n';
const sections = '["general","models","skills","agents","plugins","mcp"]';
const expanded = '["general","models","skills","agents","plugins","mcp","omnigent","paseo","aiaccounts"]';
const prefix = '(typeof window==="undefined"?"":window.__INGRESS_PATH__||"")';
// nginx also rewrites quoted "/icons/" in JavaScript. Keep this literal split
// so the compiled client does not receive the ingress prefix twice.
const iconBase = prefix + '+"/icon"+"s/catppuccin"';
const frame = '(0,r.jsx)("iframe",{title:"Omnigent",src:' + prefix + '+"/omnigent?embedded=1",style:{display:"block",width:"100%",height:"100%",border:0},referrerPolicy:"no-referrer"})';
const paseoFrame = frame.replaceAll("Omnigent", "Agent Connect").replace("/omnigent?", "/paseo/setup?");
// "AI 帳號" as a JavaScript escape: the compiled chunks stay plain ASCII.
const aiLabel = '"AI \\u5e33\\u865f"';
const aiFrame = frame.replace('title:"Omnigent"', 'title:' + aiLabel).replace('"/omnigent?', '"/ai-accounts?');
const tabs = '{id:"omnigent",label:"Omnigent"},{id:"paseo",label:"Agent Connect"},{id:"aiaccounts",label:' + aiLabel + '}';
// Native tabs are a fixed 96px; "Agent Connect" is wider than that and spilled over its neighbours.
// Only that tab sizes to its label (never narrower than a native tab). `item` is the minified map variable.
const wideTab = item => 'style:' + item + '.id==="paseo"?{flex:"0 0 auto",width:"auto",minWidth:96,padding:"0 10px"}:void 0,';
const specs = {
  client: {
    sha256: '69f2e92ee016995fdcc656595004d038f4752497b09fa52611285489439b804b',
    replacements: [
      ['"/icons/catppuccin"', iconBase],
      [sections, expanded],
      ['{id:"mcp",label:h("settings.mcp")}', '{id:"mcp",label:h("settings.mcp")},' + tabs],
      ['className:"settings-section-tab",disabled:i,', 'className:"settings-section-tab",' + wideTab('e') + 'disabled:i,'],
      ['k("mcp",(0,r.jsx)(mb,{embedded:!0,cwd:t,trust:d,onTrustProject:u,onProjectTrustChanged:p,onClose:s},t??""))',
        'k("mcp",(0,r.jsx)(mb,{embedded:!0,cwd:t,trust:d,onTrustProject:u,onProjectTrustChanged:p,onClose:s},t??"")),f==="omnigent"&&k("omnigent",' + frame + '),f==="paseo"&&k("paseo",' + paseoFrame + '),f==="aiaccounts"&&k("aiaccounts",' + aiFrame + ')'],
    ],
  },
  server: {
    sha256: 'dcf22caa709bed7fdee4badfc833c8ed5665761faa802b6c1303d979805efe00',
    replacements: [
      ['"/icons/catppuccin"', iconBase],
      [sections, expanded],
      ['{id:"mcp",label:k("settings.mcp")}', '{id:"mcp",label:k("settings.mcp")},' + tabs],
      ['className:"settings-section-tab",disabled:d,', 'className:"settings-section-tab",' + wideTab('b') + 'disabled:d,'],
      ['u("mcp",(0,r.jsx)(yy,{embedded:!0,cwd:a,trust:h,onTrustProject:i,onProjectTrustChanged:j,onClose:d},a??""))',
        'u("mcp",(0,r.jsx)(yy,{embedded:!0,cwd:a,trust:h,onTrustProject:i,onProjectTrustChanged:j,onClose:d},a??"")),l==="omnigent"&&u("omnigent",' + frame + '),l==="paseo"&&u("paseo",' + paseoFrame + '),l==="aiaccounts"&&u("aiaccounts",' + aiFrame + ')'],
    ],
  },
};
// References include the pre-rendered HTML and RSC, not just the JS manifest.
// Keep the hash width unchanged so length-prefixed flight content stays valid.
const oldName = 'page-b58764b9052b96e6.js';
const references = [
  ['index.html', 'd0d41efb3e02cc720d21564186b4aec585176b024d7c38c27464fdbce62a1fa2'],
  ['_global-error/page_client-reference-manifest.js', 'e5696510be8e0dda7c547b91780281e22aa763a721c587de7fb35a8b105693a2'],
  ['_not-found/page_client-reference-manifest.js', '48ed5fddb486977d94ca7f2c97e54fc39d00f40b384bc056120ea1c5645b640e'],
  ['login/page_client-reference-manifest.js', 'd7511d312b35c401eeb071805c639ae179423a1cc1e1e7212e59ff8364fbbbd9'],
  ['page_client-reference-manifest.js', '9c3fe947b1a58d00874805fe41e10d8e25272591d642d906ce3c54ce7efb9430'],
  ['index.segments/__PAGE__.segment.rsc', '685743b5ca9aa93cbc3155ebd546dc479b6ab8dd343d49400a3f3e1670a4b5f6'],
  ['index.segments/_full.segment.rsc', 'a073fa1e399c5b414f8eb4fb3e666a8d66b568947830f4fbfbfa9472f7b31dc0'],
  ['index.rsc', 'a073fa1e399c5b414f8eb4fb3e666a8d66b568947830f4fbfbfa9472f7b31dc0'],
];
// Read-only view for patches/print-compiled-settings-pins.mjs, which reports every
// build-derived value above after a Pi Web, lockfile or build-root change.
export const COMPILED_PIN_TABLE = Object.freeze({ specs, oldName, references });
const hash = text => createHash('sha256').update(text).digest('hex');
function replaceOnce(text, from, to) {
  if (text.split(from).length !== 2) throw new Error('Omnigent settings: expected exactly one source anchor');
  return text.replace(from, to);
}
function transform(source, spec) {
  if (source.endsWith(marker)) {
    let original = source.slice(0, -marker.length);
    for (const [from, to] of [...spec.replacements].reverse()) original = replaceOnce(original, to, from);
    if (hash(original) !== spec.sha256) throw new Error('Omnigent settings: patched artifact has changed');
    return source;
  }
  const actualHash = hash(source);
  if (actualHash !== spec.sha256) throw new Error(`Omnigent settings: unsupported compiled artifact (expected ${spec.sha256}, got ${actualHash}); revalidate the Pi Web build`);
  for (const [from, to] of spec.replacements) source = replaceOnce(source, from, to);
  return source + marker;
}

export function patchSettings(root) {
  const meta = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
  if (meta.name !== '@agegr/pi-web' || meta.version !== '0.12.0') throw new Error('Omnigent settings requires @agegr/pi-web 0.12.0');
  const chunks = path.join(root, '.next/static/chunks');
  const candidates = fs.readdirSync(chunks, { recursive: true })
    .filter(file => file.endsWith('.js'))
    .map(file => path.join(chunks, file))
    .filter(file => fs.readFileSync(file, 'utf8').includes('className:"settings-section-tabs"'));
  if (candidates.length !== 1) throw new Error('Omnigent settings: expected one client SettingsPanel');
  const targets = [[candidates[0], specs.client], [path.join(root, '.next/server/app/page.js'), specs.server]];
  const planned = targets.map(([file, spec]) => {
    if (!fs.lstatSync(file).isFile()) throw new Error('Omnigent settings: target must be a regular file');
    const before = fs.readFileSync(file, 'utf8');
    return { file, before, after: transform(before, spec) };
  });
  const newName = `page-${hash(planned[0].after).slice(0, 16)}.js`;
  const alreadyPatched = path.basename(planned[0].file) === newName;
  if (!alreadyPatched && path.basename(planned[0].file) !== oldName) throw new Error('Unexpected client artifact name');
  for (const [relative, checksum] of references) {
    const file = path.join(root, '.next/server/app', relative);
    if (!fs.lstatSync(file).isFile()) throw new Error('Settings reference must be a regular file');
    const before = fs.readFileSync(file, 'utf8');
    const original = alreadyPatched ? before.replaceAll(newName, oldName) : before;
    const actualHash = hash(original);
    if (actualHash !== checksum) throw new Error(`Omnigent settings: incompatible asset reference ${relative} (expected ${checksum}, got ${actualHash})`);
    planned.push({ file, before, after: original.replaceAll(oldName, newName) });
  }
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'ha-settings-syntax-'));
  try {
    for (const [index, item] of planned.entries()) {
      if (!item.file.endsWith('.js')) continue;
      const file = path.join(temporary, `${index}.js`); fs.writeFileSync(file, item.after);
      const check = spawnSync(process.execPath, ['--check', file], { encoding: 'utf8' });
      if (check.status !== 0) throw new Error(`Omnigent settings syntax preflight failed: ${check.stderr}`);
    }
  } finally { fs.rmSync(temporary, { recursive: true, force: true }); }
  // Both compatibility and syntax preflights succeeded. This runs only while
  // building the image, before Next.js starts; partial output is never served.
  for (const { file, before, after } of planned) if (before !== after) fs.writeFileSync(file, after);
  const newFile = path.join(path.dirname(planned[0].file), newName);
  if (!alreadyPatched) fs.renameSync(planned[0].file, newFile);
  planned[0].file = newFile;
  return planned.map(({ file, before, after }) => ({ file: path.relative(root, file), changed: before !== after, sha256: hash(after) }));
}
if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  if (!process.argv[2]) throw new Error('Usage: node patch-omnigent-settings.mjs /path/to/@agegr/pi-web');
  console.log(JSON.stringify(patchSettings(path.resolve(process.argv[2])), null, 2));
}
