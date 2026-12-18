'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync, execFileSync } = require('node:child_process');
const { seedAdminEmail } = require('./admin-email.cjs');

const EMAIL = 'first.admin+ha@example.test';
const OTHER = 'second.admin@example.test';
const SECRET = 'fixture-credential-must-not-appear';
const MARKER = '.admin-email-seeded';

function fixture(t, create = true) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'omb-admin-email-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const dataDir = path.join(root, 'state');
  if (create) fs.mkdirSync(dataDir, { mode: 0o700 });
  return {
    root, dataDir,
    config: path.join(dataDir, 'config.json'),
    marker: path.join(dataDir, MARKER),
    seed: (email = EMAIL) => seedAdminEmail({ dataDir, email }),
  };
}

function writeConfig(f, value) {
  const text = JSON.stringify(value, null, 2) + '\n';
  fs.writeFileSync(f.config, text, { mode: 0o600 });
  return text;
}

function readConfig(f) {
  return JSON.parse(fs.readFileSync(f.config, 'utf8'));
}

function rejectsSafely(fn, code) {
  assert.throws(fn, error => {
    assert.equal(error.code, `ERR_ADMIN_EMAIL_${code}`);
    assert.equal(error.cause, undefined);
    const printable = error.stack + JSON.stringify(error);
    for (const secret of [EMAIL, OTHER, SECRET]) assert.equal(printable.includes(secret), false);
    return true;
  });
}

function assertFiles(f, names) {
  assert.deepEqual(fs.readdirSync(f.dataDir).sort(), [...names].sort());
}

test('require has no writes, logging, env changes or network side effects', t => {
  const f = fixture(t);
  const child = spawnSync(process.execPath, ['-e', `
    const assert = require('node:assert/strict');
    const before = { ...process.env };
    const net = require('node:net');
    const tls = require('node:tls');
    net.connect = net.createConnection = tls.connect = () => { throw new Error('unexpected network call'); };
    const { seedAdminEmail } = require(process.env.ADMIN_SEED_MODULE);
    assert.deepEqual({ ...process.env }, before);
    assert.deepEqual(require('node:fs').readdirSync(process.env.ADMIN_SEED_DIR), []);
    assert.equal(seedAdminEmail({ dataDir: process.env.ADMIN_SEED_DIR, email: null }).status, 'empty-email');
    assert.deepEqual({ ...process.env }, before);
    assert.deepEqual(require('node:fs').readdirSync(process.env.ADMIN_SEED_DIR), []);
    assert.equal(seedAdminEmail({ dataDir: process.env.ADMIN_SEED_DIR, email: process.env.ADMIN_SEED_EMAIL }).status, 'seeded');
    assert.deepEqual({ ...process.env }, before);
    for (const email of [process.env.ADMIN_SEED_EMAIL + '\\r\\n', '@example.test']) {
      assert.throws(() => seedAdminEmail({ dataDir: process.env.ADMIN_SEED_DIR, email }));
    }
  `], {
    encoding: 'utf8', timeout: 10000,
    env: { ...process.env, ADMIN_SEED_MODULE: require.resolve('./admin-email.cjs'),
      ADMIN_SEED_DIR: f.dataDir, ADMIN_SEED_EMAIL: EMAIL, OMB_SIGNIN_EMAILS: OTHER },
  });
  assert.equal(child.error, undefined);
  assert.equal(child.status, 0);
  assert.equal(child.stdout, '');
  assert.equal(child.stderr, '');
  assert.deepEqual(readConfig(f), { signIn: { admins: [EMAIL] } });
});

for (const [label, email] of [['undefined', undefined], ['null', null], ['empty string', ''], ['spaces', '   ']]) {
  test(`${label} email creates no directory, config or marker; later input can seed`, t => {
    const f = fixture(t, false);
    assert.deepEqual(seedAdminEmail({ dataDir: f.dataDir, email }), { status: 'empty-email' });
    assert.equal(fs.existsSync(f.dataDir), false);
    assert.deepEqual(f.seed(), { status: 'seeded' });
    assert.deepEqual(readConfig(f).signIn.admins, [EMAIL]);
  });
}

test('empty email leaves existing config and absent marker alone', t => {
  const f = fixture(t);
  const before = writeConfig(f, { signIn: { admins: [OTHER] }, openai: { key: SECRET } });
  assert.equal(f.seed(null).status, 'empty-email');
  assert.equal(fs.readFileSync(f.config, 'utf8'), before);
  assertFiles(f, ['config.json']);
});

test('missing config seeds one normalized admin with private owned files', t => {
  const f = fixture(t);
  assert.deepEqual(f.seed('  First.Admin+HA@Example.Test  '), { status: 'seeded' });
  assert.deepEqual(readConfig(f), { signIn: { admins: [EMAIL] } });
  assert.deepEqual(JSON.parse(fs.readFileSync(f.marker, 'utf8')), { version: 1, complete: true });
  for (const file of [f.config, f.marker]) {
    assert.equal(fs.statSync(file).mode & 0o777, 0o600);
    assert.equal(fs.statSync(file).uid, process.getuid());
  }
  assert.equal(fs.readFileSync(f.marker, 'utf8').includes(EMAIL), false);
  assertFiles(f, ['config.json', MARKER]);
});

for (const signIn of [undefined, {}, { members: ['Member@Example.test', '@members.example.test'] },
  { admins: [], members: [], future: { preserve: true } }]) {
  test(`seed preserves other settings with signIn shape ${JSON.stringify(Object.keys(signIn || {}))}`, t => {
    const f = fixture(t);
    const config = { language: 'zh-TW', openai: { key: SECRET }, future: { nested: [1, false, null] } };
    if (signIn !== undefined) config.signIn = signIn;
    writeConfig(f, config);
    assert.equal(f.seed().status, 'seeded');
    assert.deepEqual(readConfig(f), { ...config, signIn: { ...signIn, admins: [EMAIL] } });
  });
}

test('unknown own keys are preserved without prototype pollution', t => {
  const f = fixture(t);
  const config = JSON.parse('{"__proto__":{"polluted":true},"signIn":{"__proto__":{"nested":true},"members":[]}}');
  writeConfig(f, config);
  assert.equal(f.seed().status, 'seeded');
  assert.deepEqual(readConfig(f), { ...config, signIn: { ...config.signIn, admins: [EMAIL] } });
  assert.equal({}.polluted, undefined);
});

test('a UTF-8 BOM is accepted as in the pinned upstream JSON parser', t => {
  const f = fixture(t);
  fs.writeFileSync(f.config, '\ufeff' + JSON.stringify({ signIn: { members: [] }, language: 'zh-TW' }));
  assert.equal(f.seed().status, 'seeded');
  assert.deepEqual(readConfig(f), { signIn: { members: [], admins: [EMAIL] }, language: 'zh-TW' });
});

for (const admins of [[OTHER], [OTHER, '@example.test'], ['']]) {
  test(`existing admin list of length ${admins.length} is byte-for-byte preserved and marked`, t => {
    const f = fixture(t);
    const before = writeConfig(f, { signIn: { admins, members: ['@members.example.test'] }, api: { key: SECRET } });
    fs.chmodSync(f.config, 0o640);
    const original = fs.statSync(f.config);
    assert.deepEqual(f.seed(), { status: 'existing-admins' });
    assert.equal(fs.readFileSync(f.config, 'utf8'), before);
    assert.equal(fs.statSync(f.config).ino, original.ino);
    assert.equal(fs.statSync(f.config).mode & 0o777, 0o640);
    assert.equal(fs.statSync(f.marker).mode & 0o777, 0o600);
    writeConfig(f, { signIn: { admins: [], members: ['@members.example.test'] } });
    assert.equal(f.seed().status, 'already-processed');
    assert.deepEqual(readConfig(f).signIn.admins, []);
  });
}

test('restarts, changed options and cleared/removed admins never reseed', t => {
  const f = fixture(t);
  f.seed();
  const marker = fs.readFileSync(f.marker);
  const markerStat = fs.statSync(f.marker);
  for (const value of [{ signIn: { admins: [OTHER], members: ['member@example.test'] } },
    { signIn: { admins: [], members: [] } }, { signIn: { members: [] } }, {}]) {
    const before = writeConfig(f, value);
    assert.deepEqual(f.seed(OTHER), { status: 'already-processed' });
    assert.equal(fs.readFileSync(f.config, 'utf8'), before);
  }
  assert.deepEqual(fs.readFileSync(f.marker), marker);
  assert.equal(fs.statSync(f.marker).mtimeMs, markerStat.mtimeMs);
  fs.unlinkSync(f.config);
  assert.equal(f.seed(OTHER).status, 'already-processed');
  assert.equal(fs.existsSync(f.config), false);
  fs.writeFileSync(f.config, 'broken config ' + SECRET);
  assert.equal(f.seed(OTHER).status, 'already-processed');
  assert.equal(fs.readFileSync(f.config, 'utf8'), 'broken config ' + SECRET);
});

test('invalid email is rejected without filesystem changes', t => {
  const f = fixture(t, false);
  const invalid = [true, 42, {}, [], ['one@example.test'], '@example.test', '*@example.test',
    'one@*.example.test', 'one@example.*', 'one@example.test,two@example.test',
    'one@example.test;two@example.test', 'one@example.test two@example.test',
    'Name <one@example.test>', '"one"@example.test', '.one@example.test', 'one.@example.test',
    'one..two@example.test', 'one@@example.test', 'one@localhost', 'one@127.0.0.1', 'one@[::1]',
    'one@-example.test', 'one@example-.test', 'one@example..test', 'one@example.test.',
    'one@exam_ple.test', 'one@' + 'a'.repeat(64) + '.test', 'a'.repeat(65) + '@example.test',
    'a@' + ('a'.repeat(63) + '.').repeat(4) + 'test', '用戶@example.test', 'one@範例.test',
    EMAIL + '\r\nBcc: ' + OTHER, EMAIL + '\n', '\n' + EMAIL, '\t' + EMAIL, EMAIL + '\t',
    EMAIL + '\0', EMAIL + '\x7f', EMAIL + '\u2028', '\r\n', '\t'];
  for (const email of invalid) {
    rejectsSafely(() => seedAdminEmail({ dataDir: f.dataDir, email }), 'EMAIL');
    assert.equal(fs.existsSync(f.dataDir), false);
  }
});

test('nonempty input remains strict after completion', t => {
  const f = fixture(t);
  f.seed();
  const before = fs.readFileSync(f.config);
  rejectsSafely(() => f.seed('@example.test'), 'EMAIL');
  assert.deepEqual(fs.readFileSync(f.config), before);
});

const invalidConfigs = [
  ['truncated JSON', '{"apiKey":"' + SECRET + '"'], ['empty file', ''],
  ['null root', 'null'], ['array root', '[]'], ['scalar root', '42'],
  ['null signIn', '{"signIn":null}'], ['array signIn', '{"signIn":[]}'],
  ['string signIn', '{"signIn":"bad"}'], ['null admins', '{"signIn":{"admins":null}}'],
  ['string admins', '{"signIn":{"admins":"' + OTHER + '"}}'],
  ['non-string admin', '{"signIn":{"admins":[null]}}'],
  ['object admins', '{"signIn":{"admins":{}}}'], ['invalid members', '{"signIn":{"members":[42]}}'],
  ['null members', '{"signIn":{"members":null}}'],
  ['too many admins', JSON.stringify({ signIn: { admins: Array(501).fill(OTHER) } })],
  ['too many members', JSON.stringify({ signIn: { members: Array(5001).fill(OTHER) } })],
  ['overlong stored entry', JSON.stringify({ signIn: { members: ['a'.repeat(321)] } })],
  ['invalid UTF-8', Buffer.from([123, 34, 120, 34, 58, 34, 255, 34, 125])],
];
for (const [label, contents] of invalidConfigs) {
  test(`${label} refuses to overwrite or mark; repair allows retry`, t => {
    const f = fixture(t);
    fs.writeFileSync(f.config, contents);
    const before = fs.readFileSync(f.config);
    rejectsSafely(() => f.seed(), 'CONFIG');
    assert.deepEqual(fs.readFileSync(f.config), before);
    assertFiles(f, ['config.json']);
    writeConfig(f, { signIn: { members: [] } });
    assert.equal(f.seed().status, 'seeded');
  });
}

test('a damaged completion marker never authorizes reseeding', t => {
  const f = fixture(t);
  const before = writeConfig(f, { signIn: { admins: [] } });
  for (const contents of ['', 'broken ' + SECRET, '{"version":2,"complete":true}\n']) {
    fs.writeFileSync(f.marker, contents, { mode: 0o600 });
    rejectsSafely(() => f.seed(), 'MARKER');
    assert.equal(fs.readFileSync(f.config, 'utf8'), before);
    assert.equal(fs.readFileSync(f.marker, 'utf8'), contents);
  }
});

for (const targetName of ['config.json', MARKER]) {
  for (const kind of ['symlink', 'dangling symlink', 'hardlink', 'directory', 'fifo']) {
    test(`${targetName} as ${kind} is rejected without touching its target`, t => {
      const f = fixture(t);
      const victim = path.join(f.root, 'victim');
      const entry = path.join(f.dataDir, targetName);
      fs.writeFileSync(victim, SECRET);
      if (kind === 'symlink') fs.symlinkSync(victim, entry);
      if (kind === 'dangling symlink') fs.symlinkSync(path.join(f.root, 'missing'), entry);
      if (kind === 'hardlink') fs.linkSync(victim, entry);
      if (kind === 'directory') fs.mkdirSync(entry);
      if (kind === 'fifo') execFileSync('mkfifo', [entry]);
      rejectsSafely(() => f.seed(), 'UNSAFE');
      assert.equal(fs.readFileSync(victim, 'utf8'), SECRET);
      assert.equal(fs.existsSync(path.join(f.root, 'missing')), false);
      assertFiles(f, [targetName]);
    });
  }
}

for (const kind of ['data directory', 'ancestor', 'dangling directory']) {
  test(`symlinked ${kind} is never followed`, t => {
    const f = fixture(t, false);
    const outside = path.join(f.root, 'outside');
    fs.mkdirSync(outside);
    fs.symlinkSync(kind === 'dangling directory' ? path.join(f.root, 'missing') : outside, f.dataDir);
    const dataDir = kind === 'ancestor' ? path.join(f.dataDir, 'nested') : f.dataDir;
    rejectsSafely(() => seedAdminEmail({ dataDir, email: EMAIL }), 'IO');
    assert.deepEqual(fs.readdirSync(outside), []);
    assert.equal(fs.existsSync(path.join(f.root, 'missing')), false);
    assert.equal(fs.lstatSync(f.dataDir).isSymbolicLink(), true);
  });
}

test('relative, NUL and parent-traversing directory paths are rejected', () => {
  for (const dataDir of [undefined, null, 1, '', 'relative', '/tmp/../tmp/state', '/tmp/\0state']) {
    rejectsSafely(() => seedAdminEmail({ dataDir, email: EMAIL }), 'DIRECTORY');
  }
});

test('directory descriptors withstand an ancestor being replaced by a symlink', t => {
  const f = fixture(t);
  writeConfig(f, { signIn: { members: [] } });
  const saved = path.join(f.root, 'saved');
  const outside = path.join(f.root, 'outside');
  fs.mkdirSync(outside);
  const open = fs.openSync;
  let swapped = false;
  t.mock.method(fs, 'openSync', function(file, ...args) {
    if (!swapped && typeof file === 'string' && path.basename(file) === 'config.json') {
      swapped = true;
      fs.renameSync(f.dataDir, saved);
      fs.symlinkSync(outside, f.dataDir);
    }
    return open.call(this, file, ...args);
  });
  assert.equal(f.seed().status, 'seeded');
  assert.equal(swapped, true);
  assert.deepEqual(fs.readdirSync(outside), []);
  assert.deepEqual(JSON.parse(fs.readFileSync(path.join(saved, 'config.json'), 'utf8')).signIn.admins, [EMAIL]);
});

test('a config swapped to a symlink between lstat and open is not read', t => {
  const f = fixture(t);
  writeConfig(f, {});
  const victim = path.join(f.root, 'victim');
  fs.writeFileSync(victim, SECRET);
  const open = fs.openSync;
  let swapped = false;
  t.mock.method(fs, 'openSync', function(file, ...args) {
    if (!swapped && typeof file === 'string' && path.basename(file) === 'config.json') {
      swapped = true;
      fs.unlinkSync(f.config);
      fs.symlinkSync(victim, f.config);
    }
    return open.call(this, file, ...args);
  });
  rejectsSafely(() => f.seed(), 'IO');
  assert.equal(swapped, true);
  assert.equal(fs.readFileSync(victim, 'utf8'), SECRET);
  assertFiles(f, ['config.json']);
});

test('an exclusively-created temp file cannot follow or delete a planted symlink', t => {
  const f = fixture(t);
  const before = writeConfig(f, {});
  const victim = path.join(f.root, 'victim');
  fs.writeFileSync(victim, SECRET);
  const open = fs.openSync;
  let planted;
  t.mock.method(fs, 'openSync', function(file, flags, ...args) {
    if (!planted && typeof file === 'string' && file.endsWith('.tmp')) {
      planted = path.basename(file);
      fs.symlinkSync(victim, file);
      assert.ok(flags & fs.constants.O_EXCL);
      assert.ok(flags & fs.constants.O_NOFOLLOW);
    }
    return open.call(this, file, flags, ...args);
  });
  rejectsSafely(() => f.seed(), 'IO');
  assert.ok(planted);
  assert.equal(fs.lstatSync(path.join(f.dataDir, planted)).isSymbolicLink(), true);
  assert.equal(fs.readFileSync(victim, 'utf8'), SECRET);
  assert.equal(fs.readFileSync(f.config, 'utf8'), before);
  assertFiles(f, ['config.json', planted]);
});

test('a changed config is not overwritten at commit', t => {
  const f = fixture(t);
  writeConfig(f, {});
  const changed = JSON.stringify({ signIn: { admins: [OTHER] }, changed: true });
  const sync = fs.fsyncSync;
  let injected = false;
  t.mock.method(fs, 'fsyncSync', function(fd) {
    if (!injected && fs.fstatSync(fd).isFile()) {
      injected = true;
      fs.writeFileSync(f.config, changed);
    }
    return sync.call(this, fd);
  });
  rejectsSafely(() => f.seed(), 'CHANGED');
  assert.equal(fs.readFileSync(f.config, 'utf8'), changed);
  assertFiles(f, ['config.json']);
});

test('atomic private replacement is synced before the completion marker', t => {
  const f = fixture(t);
  const before = writeConfig(f, { openai: { key: SECRET }, signIn: { members: [] } });
  fs.chmodSync(f.config, 0o644);
  const rename = fs.renameSync;
  const sync = fs.fsyncSync;
  const events = [];
  t.mock.method(fs, 'fsyncSync', function(fd) {
    events.push(fs.fstatSync(fd).isDirectory() ? 'directory sync' : 'file sync');
    return sync.call(this, fd);
  });
  t.mock.method(fs, 'renameSync', function(from, to) {
    const name = path.basename(to);
    assert.equal(fs.statSync(from).mode & 0o777, 0o600);
    if (name === 'config.json') {
      assert.equal(fs.readFileSync(f.config, 'utf8'), before);
      assert.deepEqual(JSON.parse(fs.readFileSync(from, 'utf8')).signIn.admins, [EMAIL]);
      assert.equal(fs.existsSync(f.marker), false);
    } else {
      assert.equal(name, MARKER);
      assert.deepEqual(readConfig(f).signIn.admins, [EMAIL]);
    }
    events.push(name);
    return rename.call(this, from, to);
  });
  const umask = process.umask(0o777);
  try { assert.equal(f.seed().status, 'seeded'); } finally { process.umask(umask); }
  assert.deepEqual(events, ['file sync', 'config.json', 'directory sync', 'file sync', MARKER, 'directory sync']);
  assert.equal(fs.statSync(f.config).mode & 0o777, 0o600);
  assert.equal(fs.statSync(f.marker).mode & 0o777, 0o600);
  assertFiles(f, ['config.json', MARKER]);
});

for (const phase of ['config write', 'config sync', 'config rename', 'config directory sync',
  'marker write', 'marker sync', 'marker rename', 'marker directory sync']) {
  test(`failure during ${phase} preserves retry ordering and hides raw errors`, t => {
    const f = fixture(t);
    const before = writeConfig(f, { openai: { key: SECRET }, signIn: { members: ['@members.example.test'] } });
    let configCommitted = false;
    let markerCommitted = false;
    let failed = false;
    const fail = event => {
      if (event === phase && !failed) {
        failed = true;
        throw new Error(SECRET + ' ' + EMAIL);
      }
    };
    const write = fs.writeFileSync;
    const sync = fs.fsyncSync;
    const rename = fs.renameSync;
    const patches = [
      t.mock.method(fs, 'writeFileSync', function(fd, ...args) {
        const event = (configCommitted ? 'marker' : 'config') + ' write';
        if (event === phase) fs.writeSync(fd, '{"partial":');
        fail(event);
        return write.call(this, fd, ...args);
      }),
      t.mock.method(fs, 'fsyncSync', function(fd) {
        const event = fs.fstatSync(fd).isDirectory()
          ? (markerCommitted ? 'marker' : 'config') + ' directory sync'
          : (configCommitted ? 'marker' : 'config') + ' sync';
        fail(event);
        return sync.call(this, fd);
      }),
      t.mock.method(fs, 'renameSync', function(from, to) {
        const config = path.basename(to) === 'config.json';
        fail((config ? 'config' : 'marker') + ' rename');
        const result = rename.call(this, from, to);
        if (config) configCommitted = true;
        else markerCommitted = true;
        return result;
      }),
    ];
    rejectsSafely(() => f.seed(), 'IO');
    for (const patch of patches) patch.mock.restore();
    assert.equal(failed, true);
    assert.equal(fs.existsSync(f.marker), markerCommitted);
    assertFiles(f, markerCommitted ? ['config.json', MARKER] : ['config.json']);
    if (!configCommitted) assert.equal(fs.readFileSync(f.config, 'utf8'), before);
    else assert.deepEqual(readConfig(f).signIn.admins, [EMAIL]);
    const result = f.seed(OTHER);
    assert.equal(result.status, markerCommitted ? 'already-processed' : configCommitted ? 'existing-admins' : 'seeded');
    assert.deepEqual(readConfig(f).signIn.admins, [configCommitted ? EMAIL : OTHER]);
    assert.equal(readConfig(f).openai.key, SECRET);
    assert.deepEqual(readConfig(f).signIn.members, ['@members.example.test']);
    writeConfig(f, { signIn: { admins: [] } });
    assert.equal(f.seed().status, 'already-processed');
    assert.deepEqual(readConfig(f).signIn.admins, []);
  });
}

test('unreadable config and unwritable directory do not create a completion marker', { skip: process.getuid() === 0 }, t => {
  const f = fixture(t);
  const before = writeConfig(f, { signIn: { members: [] } });
  fs.chmodSync(f.config, 0o000);
  try { rejectsSafely(() => f.seed(), 'IO'); } finally { fs.chmodSync(f.config, 0o600); }
  assert.equal(fs.readFileSync(f.config, 'utf8'), before);
  assertFiles(f, ['config.json']);
  fs.chmodSync(f.dataDir, 0o500);
  try { rejectsSafely(() => f.seed(), 'IO'); } finally { fs.chmodSync(f.dataDir, 0o700); }
  assert.equal(fs.readFileSync(f.config, 'utf8'), before);
  assertFiles(f, ['config.json']);
  assert.equal(f.seed().status, 'seeded');
});
