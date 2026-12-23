// Saved Claude Code and Codex logins for this host ("AI 帳號" settings page).
//
// Each CLI keeps one active login in its own files. This store keeps copies of any number of
// logins and swaps one in on request; it never runs a CLI's logout (that would revoke the
// login on the provider's side) and never reads or writes another host.
//
//   Claude Code: <CLAUDE_CONFIG_DIR or ~/.claude>/.credentials.json  key claudeAiOauth (tokens)
//                <CLAUDE_CONFIG_DIR>/.claude.json or ~/.claude.json  key oauthAccount (who)
//                Only these two keys are swapped: MCP logins and every other setting stay.
//   Codex:       <CODEX_HOME or ~/.codex>/auth.json                   the whole file
//
// Saved copies: <PI_CODING_AGENT_DIR>/ai-accounts/<provider>/<16 hex id>/ (0700, files 0600):
// meta.json (id, key, email, plan, dates) and the provider's data. Before a switch the active
// login is copied back first, because the CLIs rotate their tokens; an active login that is not
// saved yet is saved, so a switch never loses it. Writes are atomic (temporary file + rename).
// Errors carry a code only; no token, email or path is ever put in an error message.
//
// Options for a host whose active login files may be links (createAccountStore):
//   linkPolicy 'follow' (default): a link is written through, as the CLIs do.
//   linkPolicy 'contain' with containRoot: a link whose file lies outside containRoot is replaced by a
//              regular file in its place; the file it named is never written, renamed or removed. A
//              folder on the way that lies outside containRoot is refused (STORE_UNSAFE).
//   claudeCredentials: where Claude Code keeps its tokens when that is not .credentials.json (the macOS
//              login keychain): { read(file), write(file, value), remove(file), modified(file), stamp(file),
//              discard(file) }, each given the .credentials.json path the CLI would use otherwise.
import fs from 'node:fs';
import path from 'node:path';
import { createHash, randomBytes } from 'node:crypto';

export const PROVIDERS = Object.freeze(['claude', 'codex']);
export const LABELS = Object.freeze({ claude: 'Claude Code', codex: 'Codex' });
const ID = /^[a-f0-9]{16}$/;
const CREDENTIAL_LIMIT = 1024 * 1024;
const CONFIG_LIMIT = 64 * 1024 * 1024;
// Environment variables that make a CLI use another login than its files (names only, never values).
const OVERRIDES = { claude: ['CLAUDE_CODE_OAUTH_TOKEN', 'ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN'], codex: [] };
const PLANS = { free: 'Free', plus: 'Plus', pro: 'Pro', max: 'Max', team: 'Team', business: 'Business', enterprise: 'Enterprise', edu: 'Edu' };

export const fail = code => Object.assign(new Error(code), { code });
// Codes only: an error message can carry paths.
export const logCode = error => [error?.code, error?.name].find(value => typeof value === 'string' && /^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(value)) || 'unknown';
const READ_CODES = new Set(['CREDENTIALS_INVALID', 'CONFIG_INVALID', 'STORE_UNSAFE']);
const digest = value => createHash('sha256').update(String(value)).digest('hex').slice(0, 32);
const text = (value, max = 254) => typeof value === 'string' && value && value.length <= max && !/[\x00-\x1f\x7f]/.test(value) ? value : null;
function plan(value) {
  if (typeof value !== 'string' || !/^[A-Za-z0-9_ -]{1,32}$/.test(value)) return null;
  return PLANS[value.toLowerCase()] || value;
}

/** The files each CLI reads its login from, for this environment. */
export function activePaths(provider, env = process.env) {
  const home = env.HOME || '/data/pi-agent/home';
  if (provider === 'claude') {
    const dir = env.CLAUDE_CONFIG_DIR || path.join(home, '.claude');
    return { credentials: path.join(dir, '.credentials.json'),
      config: env.CLAUDE_CONFIG_DIR ? path.join(env.CLAUDE_CONFIG_DIR, '.claude.json') : path.join(home, '.claude.json') };
  }
  if (provider === 'codex') return { auth: path.join(env.CODEX_HOME || path.join(home, '.codex'), 'auth.json') };
  throw fail('INVALID_PROVIDER');
}

/** undefined: no file. null: present but not a JSON object. Symbolic links are followed (the CLIs follow them too). */
function readJson(file, limit = CREDENTIAL_LIMIT) {
  let raw;
  try {
    const info = fs.statSync(file);
    if (!info.isFile()) return null;
    if (info.size > limit) throw fail('CREDENTIALS_INVALID');
    raw = fs.readFileSync(file, 'utf8');
  } catch (error) { if (error.code === 'ENOENT' || error.code === 'ENOTDIR') return undefined; throw error; }
  try { const value = JSON.parse(raw); return value && typeof value === 'object' && !Array.isArray(value) ? value : null; } catch { return null; }
}

/** A file in the store: never through a link. */
function readOwn(file) {
  let fd;
  try { fd = fs.openSync(file, fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW); }
  catch (error) { if (error.code === 'ENOENT') return undefined; if (error.code === 'ELOOP') throw fail('STORE_UNSAFE'); throw error; }
  try {
    const info = fs.fstatSync(fd);
    if (!info.isFile() || info.size > CREDENTIAL_LIMIT) throw fail('STORE_UNSAFE');
    const value = JSON.parse(fs.readFileSync(fd, 'utf8'));
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw fail('STORE_UNSAFE');
    return value;
  } catch (error) { if (error instanceof SyntaxError) throw fail('STORE_UNSAFE'); throw error; }
  finally { fs.closeSync(fd); }
}

/** The file a path finally names: a link (to any depth, even dangling) is written through, as the CLIs do. */
function target(file) {
  let current = file;
  for (let depth = 0; depth < 16; depth++) {
    let info;
    try { info = fs.lstatSync(current); } catch (error) { if (error.code === 'ENOENT') return current; throw error; }
    if (!info.isSymbolicLink()) {
      if (!info.isFile()) throw fail('CREDENTIALS_INVALID');
      return current;
    }
    current = path.resolve(path.dirname(current), fs.readlinkSync(current));
  }
  throw fail('CREDENTIALS_INVALID');
}

/** 'contain': where a write may go. A path whose real file is inside root is written as 'follow' writes it;
 * a link that leaves root is replaced by a regular file in its place (its own folder must be inside root). */
function contained(file, root) {
  // The real path of a folder, or of the nearest one that exists followed by the names still to be made.
  const real = value => {
    try { return fs.realpathSync(value); } catch (error) { if (error.code !== 'ENOENT') throw error; }
    const parent = path.dirname(value);
    if (parent === value) return null;
    const base = real(parent);
    return base === null ? null : path.join(base, path.basename(value));
  };
  const base = real(root);
  const inside = value => value !== null && base !== null && (value === base || value.startsWith(base.endsWith(path.sep) ? base : base + path.sep));
  const resolved = target(file);
  if (inside(real(path.dirname(resolved)))) return resolved;
  if (!inside(real(path.dirname(file)))) throw fail('STORE_UNSAFE');
  return file;
}

function writeAtomic(file, content, mode = 0o600) {
  const temporary = path.join(path.dirname(file), `.${path.basename(file)}.${process.pid}.${randomBytes(6).toString('hex')}.tmp`);
  const fd = fs.openSync(temporary, fs.constants.O_WRONLY | fs.constants.O_CREAT | fs.constants.O_EXCL | fs.constants.O_NOFOLLOW, mode);
  try {
    try { fs.writeFileSync(fd, content); fs.fsyncSync(fd); fs.fchmodSync(fd, mode); } finally { fs.closeSync(fd); }
    fs.renameSync(temporary, file);
  } catch (error) { try { fs.unlinkSync(temporary); } catch {} throw error; }
}
const json = value => `${JSON.stringify(value, null, 2)}\n`;
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

function decodeJwt(token) {
  const part = typeof token === 'string' ? token.split('.')[1] : null;
  if (!part || part.length > 32768) return null;
  try { const value = JSON.parse(Buffer.from(part, 'base64url').toString('utf8')); return value && typeof value === 'object' ? value : null; } catch { return null; }
}

/** Who a login belongs to. `key` tells saved logins apart; the token itself only when nothing else does. */
// A token counts only when it is a non-empty string: Claude Code can leave a login file whose tokens are blank
// (`claude auth status` then reports no login), and such a file must not be shown, saved or switched to as a login.
const filled = value => typeof value === 'string' && value.length > 0;
export function identify(provider, data) {
  if (provider === 'claude') {
    const oauth = data?.credentials?.claudeAiOauth;
    if (!oauth || typeof oauth !== 'object' || (!filled(oauth.refreshToken) && !filled(oauth.accessToken))) return null;
    const account = data.account?.oauthAccount && typeof data.account.oauthAccount === 'object' ? data.account.oauthAccount : null;
    const uuid = text(account?.accountUuid, 128), organization = text(account?.organizationUuid, 128);
    return { key: uuid ? `account:${uuid}:${organization || ''}` : `token:${digest(oauth.refreshToken || oauth.accessToken)}`,
      email: text(account?.emailAddress), plan: plan(oauth.subscriptionType), organization: text(account?.organizationName, 200) };
  }
  const auth = data?.auth;
  if (!auth || typeof auth !== 'object') return null;
  const tokens = auth.tokens && typeof auth.tokens === 'object' ? auth.tokens : null;
  if (tokens && (filled(tokens.refresh_token) || filled(tokens.access_token))) {
    const raw = typeof tokens.id_token === 'string' ? tokens.id_token : tokens.id_token?.raw_jwt;
    const claims = decodeJwt(raw) || {};
    const info = claims['https://api.openai.com/auth'] && typeof claims['https://api.openai.com/auth'] === 'object' ? claims['https://api.openai.com/auth'] : {};
    const email = text(claims.email) || text(claims['https://api.openai.com/profile']?.email);
    const account = text(info.chatgpt_account_id, 128) || text(tokens.account_id, 128);
    const user = text(info.chatgpt_user_id, 128) || text(info.user_id, 128) || text(claims.sub, 128);
    return { key: account || user || email ? `chatgpt:${account || ''}:${user || email || ''}` : `token:${digest(tokens.refresh_token || tokens.access_token)}`,
      email, plan: plan(info.chatgpt_plan_type), organization: null };
  }
  if (typeof auth.OPENAI_API_KEY === 'string' && auth.OPENAI_API_KEY) return { key: `apikey:${digest(auth.OPENAI_API_KEY)}`, email: null, plan: 'API key', organization: null };
  return null;
}

export function createAccountStore({ env = process.env, root = path.join(env.PI_CODING_AGENT_DIR || path.join(env.HOME || '/data/pi-agent/home', '.pi-agent'), 'ai-accounts'),
  now = () => new Date(), stableMs = 2000, linkPolicy = 'follow', containRoot = null, claudeCredentials = null } = {}) {
  if (!['follow', 'contain'].includes(linkPolicy) || (linkPolicy === 'contain' && (typeof containRoot !== 'string' || !path.isAbsolute(containRoot)))) throw fail('INVALID_INPUT');
  /** The file a write of an active login goes to (see linkPolicy above). */
  const writable = file => linkPolicy === 'contain' ? contained(file, containRoot) : target(file);
  const readCredentials = file => claudeCredentials ? claudeCredentials.read(file) : readJson(file);
  const uid = typeof process.getuid === 'function' ? process.getuid() : null;
  const provider = name => { if (!PROVIDERS.includes(name)) throw fail('INVALID_PROVIDER'); return name; };
  const checkDirectory = dir => {
    const info = fs.lstatSync(dir);
    if (!info.isDirectory() || (uid !== null && info.uid !== uid)) throw fail('STORE_UNSAFE');
    if ((info.mode & 0o077) !== 0) fs.chmodSync(dir, 0o700);
  };
  /** The store directory, created only when something is saved. */
  function directory(...parts) {
    let dir = root;
    for (const part of ['', ...parts]) {
      if (part) dir = path.join(dir, part);
      try { fs.mkdirSync(dir, { mode: 0o700, recursive: !part }); } catch (error) { if (error.code !== 'EEXIST') throw error; }
      checkDirectory(dir);
    }
    return dir;
  }
  const exists = dir => { try { fs.lstatSync(dir); return true; } catch (error) { if (error.code === 'ENOENT') return false; throw error; } };
  let observed = null;

  // Which saved copy the active Claude Code login belongs to. Claude Code keeps the tokens
  // (.credentials.json) apart from the name of the account (~/.claude.json oauthAccount), refreshes the
  // tokens on its own, and a Claude Code process still running as the previous account can write that
  // account's name back after a switch. So the name alone never decides where tokens are saved:
  //   1. tokens this store saved (recognized by a hash, never the token) belong to that copy;
  //   2. new tokens, while ~/.claude.json still names what it named when the store last looked, are the
  //      same login refreshed (the server looks every few seconds, so a refresh is seen on its own);
  //   3. otherwise new tokens are a login made elsewhere, saved under the account ~/.claude.json names.
  // Steps 2 and 3 wait until both files have been unchanged for `stableMs`, so a login being written is
  // never judged half-way; until then nothing is saved into a copy, and an action that must save the
  // active login keeps it as a separate copy without a name (never mixed into another account's copy).
  const stateFile = () => path.join(root, 'claude', 'state.json');
  const tokenHash = data => {
    const oauth = data?.credentials?.claudeAiOauth;
    const value = oauth?.refreshToken || oauth?.accessToken;
    return typeof value === 'string' && value ? digest(`claude-token:${value}`) : null;
  };
  function readState() {
    if (!exists(root)) return null;
    checkDirectory(root);
    if (!exists(path.join(root, 'claude'))) return null;
    checkDirectory(path.join(root, 'claude'));
    let value;
    try { value = readOwn(stateFile()); } catch (error) { if (error.code !== 'STORE_UNSAFE') throw error; }
    const tokens = Array.isArray(value?.tokens) ? value.tokens.filter(entry => typeof entry?.h === 'string' && typeof entry?.id === 'string') : [];
    const seen = value?.seen && typeof value.seen === 'object' && (value.seen.id === null || ID.test(value.seen.id))
      && (value.seen.config === null || typeof value.seen.config === 'string') ? { config: value.seen.config, id: value.seen.id } : null;
    return { tokens, seen };
  }
  function writeState(state) {
    const live = new Set(list('claude').map(item => item.id));
    const counts = {};
    // The last few token generations of each saved copy are enough to recognize them.
    const tokens = state.tokens.filter(entry => live.has(entry.id)).reverse()
      .filter(entry => (counts[entry.id] = (counts[entry.id] || 0) + 1) <= 4).reverse();
    writeAtomic(stateFile(), json({ version: 1, tokens, seen: state.seen && (state.seen.id === null || live.has(state.seen.id)) ? state.seen : null }));
  }
  function rememberTokens(id, data) {
    const hash = tokenHash(data);
    const state = hash && readState();
    if (!state || state.tokens.some(entry => entry.h === hash && entry.id === id)) return;
    writeState({ ...state, tokens: [...state.tokens.filter(entry => entry.h !== hash), { h: hash, id }] });
  }
  /** What ~/.claude.json named, and which copy was active, when the files last stood still. */
  function recordSeen(config, id) {
    const state = readState();
    if (!state || (state.seen?.config === config && state.seen?.id === id)) return;
    writeState({ ...state, seen: { config, id } });
  }
  const modified = file => { try { return fs.statSync(file).mtimeMs; } catch (error) { if (error.code === 'ENOENT' || error.code === 'ENOTDIR') return 0; throw error; } };

  function readActive(name) {
    const paths = activePaths(name, env);
    if (name !== 'claude') {
      const auth = readJson(paths.auth);
      const data = { auth: auth || undefined };
      const identity = identify(name, data);
      // A Codex login names its own account (in its id_token), so its key finds its copy.
      const slot = identity ? list(name).find(item => item.key === identity.key) || null : null;
      return { paths, auth, data, identity, slot, provisional: false, mismatch: false, stable: true, configName: null };
    }
    const credentials = readCredentials(paths.credentials);
    const config = readJson(paths.config, CONFIG_LIMIT);
    const tokens = credentials?.claudeAiOauth ? { claudeAiOauth: credentials.claudeAiOauth } : undefined;
    const named = config?.oauthAccount ? { oauthAccount: config.oauthAccount } : {};
    const byConfig = identify(name, { credentials: tokens, account: named });
    const base = { paths, credentials, config, configName: null, slot: null, provisional: false, mismatch: false,
      stable: now().getTime() - Math.max((claudeCredentials?.modified ?? modified)(paths.credentials), modified(paths.config)) >= stableMs };
    if (!byConfig) return { ...base, data: { credentials: tokens, account: named }, identity: null };
    const configName = byConfig.key.startsWith('account:') ? byConfig.key : null;
    const accounts = list(name);
    const state = readState();
    const hash = tokenHash({ credentials: tokens });
    const known = state?.tokens.find(entry => entry.h === hash);
    let slot = known ? accounts.find(item => item.id === known.id) : undefined;
    let certain = Boolean(slot);
    if (!slot && base.stable && state?.seen?.id && state.seen.config === configName) {
      slot = accounts.find(item => item.id === state.seen.id); certain = Boolean(slot);
    }
    if (!slot) { slot = accounts.find(item => item.key === byConfig.key); certain = base.stable; }
    slot ||= null;
    // A copy whose files were damaged is never written into: the login is then treated as not yet known.
    let saved = null;
    if (slot) try { saved = load(name, slot.id); } catch (error) { if (error.code !== 'STORE_UNSAFE') throw error; slot = null; certain = false; }
    // A copy keeps its own name unless ~/.claude.json names that same account (then its details are newer).
    const account = !slot || configName === slot.key ? named : slot.key.startsWith('account:') ? saved.data.account : {};
    const data = { credentials: tokens, account };
    const identity = slot ? { ...identify(name, data), key: slot.key } : byConfig;
    return { ...base, configName, data, identity, slot, provisional: !certain,
      mismatch: Boolean(slot && slot.key.startsWith('account:') && configName !== slot.key) };
  }

  function list(name) {
    const dir = path.join(root, name);
    // The store itself first: a link in its place is refused, never followed.
    if (!exists(root)) return [];
    checkDirectory(root);
    if (!exists(dir)) return [];
    checkDirectory(dir);
    const accounts = [];
    for (const id of fs.readdirSync(dir).filter(entry => ID.test(entry))) {
      const folder = path.join(dir, id);
      const info = fs.lstatSync(folder);
      // Only this process's own folders count; a folder a save did not finish (no meta.json) is not an account.
      if (!info.isDirectory() || (uid !== null && info.uid !== uid)) continue;
      let meta;
      try { meta = readOwn(path.join(folder, 'meta.json')); } catch (error) { if (error.code === 'STORE_UNSAFE') continue; throw error; }
      if (!meta || meta.id !== id || meta.provider !== name || typeof meta.key !== 'string') continue;
      accounts.push({ ...meta, folder });
    }
    return accounts.sort((a, b) => String(a.savedAt).localeCompare(String(b.savedAt)) || a.id.localeCompare(b.id));
  }
  function load(name, id) {
    if (typeof id !== 'string' || !ID.test(id)) throw fail('INVALID_INPUT');
    const account = list(name).find(item => item.id === id);
    if (!account) throw fail('ACCOUNT_NOT_FOUND');
    const data = name === 'claude'
      ? { credentials: readOwn(path.join(account.folder, 'credentials.json')), account: readOwn(path.join(account.folder, 'account.json')) || {} }
      : { auth: readOwn(path.join(account.folder, 'auth.json')) };
    const identity = identify(name, data);
    // A Claude Code copy without a name keeps its key while its tokens are refreshed; any other copy must still be who it was saved as.
    const nameless = name === 'claude' && account.key.startsWith('token:');
    if (!identity || (nameless ? !identity.key.startsWith('token:') : identity.key !== account.key)) throw fail('STORE_UNSAFE');
    return { ...account, data };
  }
  const files = (name, data) => name === 'claude' ? [['credentials.json', data.credentials], ['account.json', data.account || {}]] : [['auth.json', data.auth]];

  /** Write a login into a saved copy when it changed. */
  function refresh(name, existing, identity, data) {
    const current = load(name, existing.id);
    const before = files(name, current.data);
    const changed = files(name, data).some(([, value], index) => !same(value, before[index][1]));
    const details = { email: identity.email, plan: identity.plan, organization: identity.organization };
    if (changed || !same(details, { email: existing.email, plan: existing.plan, organization: existing.organization })) {
      for (const [file, value] of files(name, data)) writeAtomic(path.join(existing.folder, file), json(value));
      const { folder, ...meta } = existing;
      writeAtomic(path.join(existing.folder, 'meta.json'), json({ ...meta, ...details, updatedAt: now().toISOString() }));
    }
    if (name === 'claude') rememberTokens(existing.id, data);
    return existing.id;
  }
  /** Save a new login, or refresh the saved copy with the same key. Returns its id. */
  function upsert(name, identity, data) {
    const existing = list(name).find(item => item.key === identity.key);
    if (existing) return refresh(name, existing, identity, data);
    const stamp = now().toISOString();
    const parent = directory(name);
    let id, folder;
    for (;;) {
      id = randomBytes(8).toString('hex'); folder = path.join(parent, id);
      try { fs.mkdirSync(folder, { mode: 0o700 }); break; } catch (error) { if (error.code !== 'EEXIST') throw error; }
    }
    for (const [file, value] of files(name, data)) writeAtomic(path.join(folder, file), json(value));
    // meta.json last: a folder without it is never listed as an account.
    writeAtomic(path.join(folder, 'meta.json'), json({ version: 1, id, provider: name, key: identity.key, email: identity.email,
      plan: identity.plan, organization: identity.organization, savedAt: stamp, updatedAt: stamp }));
    if (name === 'claude') rememberTokens(id, data);
    return id;
  }
  /** Keep the active login: in its own copy, or (not yet known whose it is) as a separate copy without a name. */
  function save(name, active) {
    if (active.slot && !active.provisional) return refresh(name, active.slot, active.identity, active.data);
    if (!active.provisional) return upsert(name, active.identity, active.data);
    const data = { credentials: active.data.credentials, account: {} };
    return upsert(name, identify(name, data), data);
  }
  /** Look at the active login: refresh its copy when it is certain whose it is, and remember what was seen. */
  function observeActive(name) {
    const active = readActive(name);
    if (active.slot && !active.provisional) refresh(name, active.slot, active.identity, active.data);
    if (name === 'claude' && active.stable && !active.provisional) recordSeen(active.configName, active.slot?.id ?? null);
    return active;
  }

  function writeActive(name, data) {
    const paths = activePaths(name, env);
    if (name === 'claude') {
      const config = readJson(paths.config, CONFIG_LIMIT);
      if (config === null) throw fail('CONFIG_INVALID');
      const credentialsFile = claudeCredentials ? paths.credentials : writable(paths.credentials), configFile = writable(paths.config);
      const credentials = readCredentials(credentialsFile);
      if (!claudeCredentials) fs.mkdirSync(path.dirname(credentialsFile), { recursive: true, mode: 0o700 });
      // A credentials file Claude Code cannot read either is kept aside (same folder, same mode), not dropped.
      const aside = credentials === null && !claudeCredentials ? `${credentialsFile}.unreadable-${now().getTime()}` : null;
      if (aside) fs.renameSync(credentialsFile, aside);
      const next = { ...(credentials || {}), claudeAiOauth: data.credentials.claudeAiOauth };
      if (claudeCredentials) claudeCredentials.write(credentialsFile, next); else writeAtomic(credentialsFile, json(next));
      try {
        const next = { ...(config || {}) };
        if (data.account?.oauthAccount) next.oauthAccount = data.account.oauthAccount; else delete next.oauthAccount;
        let mode = 0o600;
        try { mode = fs.statSync(configFile).mode & 0o777; } catch (error) { if (error.code !== 'ENOENT') throw error; }
        fs.mkdirSync(path.dirname(configFile), { recursive: true, mode: 0o700 });
        writeAtomic(configFile, json(next), mode);
      } catch (error) {
        // The account name could not be written: put the previous tokens back, so the two files still agree.
        try {
          if (claudeCredentials) { if (credentials) claudeCredentials.write(credentialsFile, credentials); else claudeCredentials.remove(credentialsFile); }
          else if (aside) fs.renameSync(aside, credentialsFile);
          else if (credentials) writeAtomic(credentialsFile, json(credentials));
          else fs.rmSync(credentialsFile, { force: true });
        } catch {}
        throw error;
      }
      return;
    }
    const file = writable(paths.auth);
    fs.mkdirSync(path.dirname(file), { recursive: true, mode: 0o700 });
    writeAtomic(file, json(data.auth));
  }

  function summary(name, bins) {
    const active = observeActive(name);
    const accounts = list(name);
    const activeId = active.slot?.id ?? null;
    let available = false;
    try { fs.accessSync(bins?.[name] || '', fs.constants.X_OK); available = true; } catch {}
    return { key: name, label: LABELS[name], available, envOverride: OVERRIDES[name].filter(variable => env[variable]),
      active: active.identity ? { saved: Boolean(activeId), id: activeId, email: active.identity.email, plan: active.identity.plan, organization: active.identity.organization } : null,
      accounts: accounts.map(item => ({ id: item.id, email: item.email ?? null, plan: item.plan ?? null, organization: item.organization ?? null,
        active: item.id === activeId, savedAt: item.savedAt, updatedAt: item.updatedAt })) };
  }

  /** After the active files were written: they must name the chosen copy (another writer may have raced us).
   * What was written is remembered at once: a refresh of the new login before the next look is the new login's. */
  function verifyActive(name, chosen) {
    const after = readActive(name);
    if (after.slot?.id !== chosen.id || after.mismatch) throw fail('SWITCH_FAILED');
    if (name === 'claude') recordSeen(after.configName, chosen.id);
  }

  function activate(name, id, { fresh = false } = {}) {
    provider(name);
    const chosen = load(name, id);
    const active = readActive(name);
    if (active.slot?.id === chosen.id && !fresh) {
      // Claude Code is writing its login files right now: whose they are is decided once they settle.
      if (active.provisional) return { id, changed: false };
      refresh(name, active.slot, active.identity, active.data);
      if (!active.mismatch) return { id, changed: false };
      // Already signed in with these tokens, but ~/.claude.json names another account: name this one again.
      writeActive(name, active.data);
      verifyActive(name, chosen);
      return { id, changed: true };
    }
    // The login being replaced is kept first (a new login of the same copy replaces it instead).
    if (active.identity && !(fresh && active.slot?.id === chosen.id)) save(name, active);
    if (name === 'claude') rememberTokens(chosen.id, chosen.data);
    writeActive(name, chosen.data);
    verifyActive(name, chosen);
    return { id, changed: true };
  }

  return {
    root,
    /** One entry per CLI. A CLI whose files cannot be read reports a code and does not hide the other. */
    status: bins => PROVIDERS.map(name => {
      try { return summary(name, bins); }
      catch (error) {
        const code = READ_CODES.has(error?.code) ? error.code : 'READ_FAILED';
        if (code === 'READ_FAILED') console.error(`AI accounts: ${LABELS[name]} status unavailable (${logCode(error)}).`);
        return { key: name, label: LABELS[name], available: false, envOverride: [], active: null, accounts: [], error: code };
      }
    }),
    activate,
    /** Save the active login (or refresh its copy). */
    saveActive(name) {
      provider(name);
      const active = readActive(name);
      if (!active.identity) throw fail('CREDENTIALS_MISSING');
      return { id: save(name, active) };
    },
    /** Delete a saved copy. The login itself stays valid at the provider (removing never revokes it). */
    remove(name, id) {
      provider(name);
      if (typeof id !== 'string' || !ID.test(id)) throw fail('INVALID_INPUT');
      // Found by its record only, so a copy whose files were damaged can still be removed.
      const chosen = list(name).find(item => item.id === id);
      if (!chosen) throw fail('ACCOUNT_NOT_FOUND');
      if (readActive(name).slot?.id === chosen.id) throw fail('ACCOUNT_ACTIVE');
      fs.rmSync(chosen.folder, { recursive: true, force: true });
      return { id };
    },
    /** Sign this host's CLI out without revoking anything: the login is saved first, so it can be switched back. */
    deactivate(name) {
      provider(name);
      const active = readActive(name);
      if (!active.identity) return { id: null, changed: false };
      const id = save(name, active);
      if (name === 'claude') {
        const rest = { ...(active.credentials || {}) }; delete rest.claudeAiOauth;
        if (claudeCredentials) { if (Object.keys(rest).length) claudeCredentials.write(active.paths.credentials, rest); else claudeCredentials.remove(active.paths.credentials); }
        else {
          const credentialsFile = writable(active.paths.credentials);
          if (Object.keys(rest).length) writeAtomic(credentialsFile, json(rest)); else fs.rmSync(credentialsFile, { force: true });
        }
        if (active.config && 'oauthAccount' in active.config) {
          const configFile = writable(active.paths.config);
          const next = { ...active.config }; delete next.oauthAccount;
          writeAtomic(configFile, json(next), fs.statSync(configFile).mode & 0o777);
        }
      } else fs.rmSync(writable(active.paths.auth), { force: true });
      if (readActive(name).identity) throw fail('SWITCH_FAILED');
      if (name === 'claude') recordSeen(null, null);
      return { id, changed: true };
    },
    /** Called every few seconds: a refreshed Claude Code login is tied to its copy as soon as its files settle. */
    observe() {
      if (!exists(root) || !exists(path.join(root, 'claude'))) return false;
      const paths = activePaths('claude', env);
      const stamp = [paths.credentials, paths.config].map(file => {
        if (claudeCredentials && file === paths.credentials) { try { return claudeCredentials.stamp(file); } catch { return '-'; } }
        try { const info = fs.statSync(file); return `${info.ino}:${info.size}:${info.mtimeMs}`; } catch { return '-'; }
      }).join('|');
      if (stamp === observed) return false;
      if (observeActive('claude').stable) observed = stamp;
      return true;
    },
    /** A finished login in its own folder: save it (a known account gets fresh tokens) and make it active. */
    importLogin(name, folder) {
      provider(name);
      let data;
      try {
        data = name === 'claude'
          ? (() => { const credentials = readCredentials(path.join(folder, '.credentials.json')); const config = readJson(path.join(folder, '.claude.json'), CONFIG_LIMIT);
            return { credentials: credentials?.claudeAiOauth ? { claudeAiOauth: credentials.claudeAiOauth } : undefined, account: config?.oauthAccount ? { oauthAccount: config.oauthAccount } : {} }; })()
          : { auth: readJson(path.join(folder, 'auth.json')) || undefined };
      } finally {
        // A login run's own keychain item goes with its folder, read or not.
        if (name === 'claude') claudeCredentials?.discard?.(path.join(folder, '.credentials.json'));
      }
      const identity = identify(name, data);
      if (!identity) throw fail('CREDENTIALS_MISSING');
      const id = upsert(name, identity, data);
      activate(name, id, { fresh: true });
      return { id, email: identity.email, plan: identity.plan };
    },
    /** A private folder for one login run, inside the store (same filesystem, never world-readable). */
    loginFolder() { return fs.mkdtempSync(path.join(directory(), '.login-')); },
    /** Login folders left by an earlier run that stopped mid-login. */
    cleanLoginFolders() {
      if (!exists(root)) return 0;
      checkDirectory(root);
      let removed = 0;
      for (const entry of fs.readdirSync(root)) {
        if (!/^\.login-[A-Za-z0-9]{6}$/.test(entry)) continue;
        const info = fs.lstatSync(path.join(root, entry));
        if (!info.isDirectory() || (uid !== null && info.uid !== uid)) continue;
        fs.rmSync(path.join(root, entry), { recursive: true, force: true }); removed++;
      }
      return removed;
    },
  };
}
