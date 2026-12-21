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
  } else {
    const text = JSON.stringify(env), raw = /#raw/.test(code);
    // r / i are the logger; the other one-letter names are the environment or the shell's raw output.
    const names = { r: logger, i: logger, s: env, F: env, b: env, k: text, I: text, w: raw ? text : env, o, g: '/', n: { cols: 80, rows: 24 } };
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
