import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { EDITS, VERSION, patch } from '../patches/patch-code-server-log-secrets.mjs';

const script = fileURLToPath(new URL('../patches/patch-code-server-log-secrets.mjs', import.meta.url));
const SECRET = 'made-up-secret';
const files = Object.keys(EDITS);
const source = name => EDITS[name].map(([original]) => original).join(';\n');

// Runs one logging statement of the bundle with an environment holding SECRET
// and returns what reaches the logger.
function logged(code) {
  const lines = [];
  const logger = Object.fromEntries(['trace', 'debug'].map(l => [l, (...a) => lines.push(JSON.stringify(a))]));
  const env = { MY_ENDPOINT: SECRET }, o = { executable: '/bin/sh', env: { FROM_EXTENSION: SECRET } };
  if (code.startsWith('trace(')) {
    const service = new (new Function(`return class{constructor(l){this.logger=l}${code}}`)())(logger);
    service.trace('node-pty.IPty#write', SECRET);
    service.debug('CommandDetectionCapability#setCommandLine', SECRET);
  } else if (code.includes('Token request body')) {
    new Function('o', code).call({ _logger: logger }, new URLSearchParams({ MY_ENDPOINT: SECRET, client_secret: SECRET }));
  } else if (code.startsWith('startParams')) {
    logger.trace(new Function('p', `return \`${code}`)({ env }));
  } else if (code.includes('updateItems()')) {
    // The bundle's own Map and Set printers, as in code-server 4.151.0.
    const printers = 'function cU(r){let t=[];return r.forEach((e,n)=>{t.push(`${n} => ${e}`)}),`Map(${r.size}) {${t.join(", ")}}`}function dU(r){let t=[];return r.forEach(e=>{t.push(e)}),`Set(${r.size}) {${t.join(", ")}}`}';
    const e = { insert: new Map([['MY_ENDPOINT', SECRET]]), delete: new Set(['old-key']) };
    new Function('e', `${printers};${code}`).call({ logger, name: 'application' }, e);
  } else if (code.startsWith('function wS(')) {
    // The rest of the function, as in code-server 4.151.0, then the arguments the server logs.
    const rest = '<"u"&&(t["connection-token"]="<redacted>"),typeof t["agent-host-bridge-connection-token"]<"u"&&(t["agent-host-bridge-connection-token"]="<redacted>"),t}';
    const args = { MY_ENDPOINT: '/config', password: SECRET, 'hashed-password': SECRET, 'github-auth': SECRET, 'connection-token': SECRET };
    logger.trace('process arguments:', new Function(`${code}${rest};return wS`)()(args));
  } else if (code.includes('Trace (event)')) {
    // What SQLite reports for VS Code's prepared INSERT: the bound values filled in.
    const sql = `INSERT INTO ItemTable VALUES ('MY_ENDPOINT','${SECRET}') ON CONFLICT (key) DO UPDATE SET value = excluded.value WHERE value != excluded.value`;
    const s = { db: { on: (event, listener) => event === 'trace' && listener(sql) } };
    new Function('s', code).call({ logger: { ...logger, isTracing: true }, name: 'application' }, s);
  } else {
    const text = JSON.stringify(env);
    // r is the logger; A / P / b are the shell's raw output; the other short names are environments.
    const names = { r: logger, a: env, s: env, I: env, ie: env, Z: env, T: env, A: text, P: text, b: text, o, g: '/', n: { cols: 80, rows: 24 } };
    new Function(...Object.keys(names), code).call({ _logService: logger }, ...Object.values(names));
    assert.deepEqual(o.env, { FROM_EXTENSION: SECRET }, 'the launch config itself must not change');
  }
  return lines.join('\n');
}

for (const name of files) for (const [original, patched] of EDITS[name]) {
  test(`${name}: ${original.slice(0, 70)}`, () => {
    assert.ok(logged(original).includes(SECRET), 'the unpatched line must show the leak');
    const after = logged(patched);
    assert.ok(!after.includes(SECRET));
    if (/#raw/.test(patched)) assert.match(after, /\d+/);
    else if (name.endsWith('ptyHostMain.js')) assert.equal(after, '');
    else if (patched.includes('Trace (event)')) assert.ok(after.includes('INSERT INTO ItemTable'), 'the statement stays in the log');
    else assert.ok(after.includes('MY_ENDPOINT'), 'variable names stay in the log');
  });
}

test('a missing or repeated line is refused', () => {
  for (const name of files) {
    const text = source(name);
    assert.notEqual(patch(name, text), text);
    assert.throws(() => patch(name, patch(name, text)), /found 0 times/);
    assert.throws(() => patch(name, text + text), /found 2 times/);
    for (const [original] of EDITS[name]) assert.throws(() => patch(name, text.replace(original, () => '')), /found 0 times/);
  }
});

function tree(directory, version = VERSION) {
  fs.writeFileSync(join(directory, 'package.json'), JSON.stringify({ version }));
  for (const name of files) {
    const path = join(directory, 'lib/vscode/out', name);
    fs.mkdirSync(dirname(path), { recursive: true });
    fs.writeFileSync(path, source(name));
  }
  return name => fs.readFileSync(join(directory, 'lib/vscode/out', name), 'utf8');
}

test('the command patches every file, also when started through a symlink', t => {
  const directory = fs.mkdtempSync(join(tmpdir(), 'code-server-log-'));
  t.after(() => fs.rmSync(directory, { recursive: true }));
  const read = tree(directory);
  const link = join(directory, 'link.mjs');
  fs.symlinkSync(script, link);
  const printed = execFileSync(process.execPath, [link, directory], { encoding: 'utf8' }).trim();
  for (const name of files) assert.equal(read(name), patch(name, source(name)));
  // The build greps for this exact line.
  const dockerfile = fs.readFileSync(new URL('../Dockerfile', import.meta.url), 'utf8');
  assert.ok(dockerfile.includes(`RUN node /opt/patches/patch-code-server-log-secrets.mjs /usr/local/lib/code-server \\\n  | grep -Fx '${printed}'`));
});

test('another version or one changed file fails and writes nothing', t => {
  const directory = fs.mkdtempSync(join(tmpdir(), 'code-server-log-'));
  t.after(() => fs.rmSync(directory, { recursive: true }));
  let read = tree(directory, '4.140.0');
  let run = spawnSync(process.execPath, [script, directory], { encoding: 'utf8' });
  assert.notEqual(run.status, 0);
  assert.match(run.stderr, /4\.140\.0/);
  for (const name of files) assert.equal(read(name), source(name));
  read = tree(directory);
  const last = files.at(-1);
  fs.appendFileSync(join(directory, 'lib/vscode/out', last), source(last));
  run = spawnSync(process.execPath, [script, directory], { encoding: 'utf8' });
  assert.notEqual(run.status, 0);
  for (const name of files.slice(0, -1)) assert.equal(read(name), source(name));
});

// CODE_SERVER_DIR=<unpacked release> checks the strings against the real files,
// in memory only: every line matches exactly once and the result still parses.
test('the strings match a real code-server release', { skip: !process.env.CODE_SERVER_DIR && 'set CODE_SERVER_DIR' }, () => {
  const root = process.env.CODE_SERVER_DIR;
  assert.equal(JSON.parse(fs.readFileSync(join(root, 'package.json'), 'utf8')).version, VERSION);
  for (const name of files) {
    const original = fs.readFileSync(join(root, 'lib/vscode/out', name), 'utf8');
    const patched = patch(name, original);
    assert.equal(patched.length - original.length, EDITS[name].reduce((n, [a, b]) => n + b.length - a.length, 0));
    const check = spawnSync(process.execPath, ['--check', '--input-type=module'], { input: patched, encoding: 'utf8', maxBuffer: 1 << 26 });
    assert.equal(check.status, 0, `${name} no longer parses: ${check.stderr}`);
  }
});
