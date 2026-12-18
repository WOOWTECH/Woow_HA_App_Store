'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { randomUUID } = require('node:crypto');
const { TextDecoder } = require('node:util');

const CONFIG = 'config.json';
const MARKER = '.admin-email-seeded';
const COMPLETE = '{"version":1,"complete":true}\n';
const { O_RDONLY, O_WRONLY, O_CREAT, O_EXCL, O_NOFOLLOW, O_NONBLOCK, O_DIRECTORY } = fs.constants;
const MESSAGES = {
  EMAIL: 'admin email seed: supply one plain email address',
  DIRECTORY: 'admin email seed: an absolute Linux data directory is required',
  CONFIG: 'admin email seed: invalid configuration; repair it before retrying',
  MARKER: 'admin email seed: invalid completion marker; inspect it before retrying',
  UNSAFE: 'admin email seed: state must be regular files without links',
  CHANGED: 'admin email seed: state changed during initialization; retry before starting the app',
  IO: 'admin email seed: filesystem operation failed; retry before starting the app',
};

class SeedError extends Error {
  constructor(reason) {
    super(MESSAGES[reason]);
    this.code = `ERR_ADMIN_EMAIL_${reason}`;
  }
}

function normalizeEmail(value) {
  if (value === undefined || value === null) return '';
  // Reject controls before trimming: even a trailing newline must not become valid.
  if (typeof value !== 'string' || /[^\x20-\x7e]/.test(value)) throw new SeedError('EMAIL');
  const email = value.trim().toLowerCase();
  if (!email) return '';
  const parts = email.split('@');
  if (parts.length !== 2 || email.length > 254) throw new SeedError('EMAIL');
  const [local, domain] = parts;
  const atom = /^[a-z0-9!#$%&'+/=?^_`{|}~-]+(?:\.[a-z0-9!#$%&'+/=?^_`{|}~-]+)*$/;
  const labels = domain.split('.');
  if (local.length > 64 || !atom.test(local) || labels.length < 2 ||
      !labels.every(label => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label)) ||
      !/^(?:[a-z]{2,63}|xn--[a-z0-9-]+)$/.test(labels.at(-1))) {
    throw new SeedError('EMAIL');
  }
  return email;
}

function descriptorPath(fd, name) {
  return `/proc/self/fd/${fd}/${name}`;
}

function openDataDirectory(dataDir) {
  if (process.platform !== 'linux' || typeof dataDir !== 'string' || !path.isAbsolute(dataDir) ||
      dataDir.includes('\0') || dataDir.split('/').includes('..')) throw new SeedError('DIRECTORY');
  const flags = O_RDONLY | O_DIRECTORY | O_NOFOLLOW;
  let fd = fs.openSync('/', flags);
  try {
    // Linux procfs anchors each lookup to an opened directory (Node has no openat).
    // O_NOFOLLOW on every component also rejects symlinked ancestors and swaps.
    for (const part of dataDir.split('/').filter(part => part && part !== '.')) {
      const nextPath = descriptorPath(fd, part);
      let next;
      try {
        next = fs.openSync(nextPath, flags);
      } catch (error) {
        if (error.code !== 'ENOENT') throw error;
        fs.mkdirSync(nextPath, { mode: 0o700 });
        fs.fsyncSync(fd);
        next = fs.openSync(nextPath, flags);
      }
      const previous = fd;
      fd = next;
      fs.closeSync(previous);
    }
    return fd;
  } catch (error) {
    fs.closeSync(fd);
    throw error;
  }
}

function fileStat(file) {
  try {
    const stat = fs.lstatSync(file, { bigint: true });
    if (!stat.isFile() || stat.nlink !== 1n) throw new SeedError('UNSAFE');
    return stat;
  } catch (error) {
    if (error.code === 'ENOENT') return null;
    throw error;
  }
}

function sameFile(a, b) {
  return a === null || b === null ? a === b :
    a.dev === b.dev && a.ino === b.ino && a.size === b.size && a.nlink === b.nlink &&
    a.mtimeNs === b.mtimeNs && a.ctimeNs === b.ctimeNs;
}

function assertUnchanged(file, expected) {
  if (!sameFile(fileStat(file), expected)) throw new SeedError('CHANGED');
}

function readState(dir, name) {
  const file = descriptorPath(dir, name);
  const stat = fileStat(file);
  if (!stat) return null;
  const fd = fs.openSync(file, O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
  try {
    const opened = fs.fstatSync(fd, { bigint: true });
    if (!opened.isFile() || !sameFile(stat, opened)) throw new SeedError('CHANGED');
    const bytes = fs.readFileSync(fd);
    if (!sameFile(opened, fs.fstatSync(fd, { bigint: true }))) throw new SeedError('CHANGED');
    assertUnchanged(file, stat);
    return { stat, bytes };
  } finally {
    fs.closeSync(fd);
  }
}

function parseConfig(state) {
  if (!state) return {};
  let config;
  try {
    config = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(state.bytes));
  } catch {
    // Parser and OS errors may quote credentials, email addresses or paths.
    throw new SeedError('CONFIG');
  }
  const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  if (!object(config)) throw new SeedError('CONFIG');
  if (Object.hasOwn(config, 'signIn')) {
    if (!object(config.signIn)) throw new SeedError('CONFIG');
    // Upstream server/config.ts (signIn): optional string arrays of at most these lengths, not env-style lists.
    for (const [list, max] of [['admins', 500], ['members', 5000]]) {
      if (!Object.hasOwn(config.signIn, list)) continue;
      const value = config.signIn[list];
      if (!Array.isArray(value) || value.length > max ||
          !value.every(entry => typeof entry === 'string' && entry.length <= 320)) throw new SeedError('CONFIG');
    }
  }
  return config;
}

function atomicWrite(dir, name, bytes, previous) {
  const target = descriptorPath(dir, name);
  const temporary = descriptorPath(dir, `.${name}.${randomUUID()}.tmp`);
  let fd;
  let owned = false;
  try {
    fd = fs.openSync(temporary, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0o600);
    owned = true;
    fs.fchmodSync(fd, 0o600);
    fs.writeFileSync(fd, bytes);
    fs.fsyncSync(fd);
    fs.closeSync(fd);
    fd = undefined;
    assertUnchanged(target, previous?.stat ?? null);
    fs.renameSync(temporary, target);
    owned = false;
    fs.fsyncSync(dir);
  } finally {
    if (fd !== undefined) {
      try { fs.closeSync(fd); } catch { /* Preserve the original, sanitized failure. */ }
    }
    if (owned) {
      try { fs.unlinkSync(temporary); } catch { /* A leftover temp still has mode 0600. */ }
    }
  }
}

/**
 * Synchronous, Linux-only startup step. Call once, after dropping to uid 1001 and
 * before starting the app; the caller MUST abort startup if this function throws.
 * No concurrent config writers are allowed during this step.
 *
 * dataDir is the absolute OMB_DATA_DIR, not its parent. Missing directories/config
 * are created. Null/undefined/space-only email is a no-op; nonempty input is validated
 * even after completion. Only plain ASCII dot-atom addresses with DNS domains are
 * accepted (no wildcards, quoted local parts, IP literals or header controls).
 *
 * Returns { status: 'empty-email' | 'already-processed' | 'existing-admins' | 'seeded' }.
 * .admin-email-seeded is private, contains no address, and survives app-side edits,
 * including removal of admins or config.json. Never remove it on an options change.
 * All errors have a fixed ERR_ADMIN_EMAIL_* code/message without input or causes.
 */
function seedAdminEmail({ dataDir, email } = {}) {
  let dir;
  try {
    const address = normalizeEmail(email);
    if (!address) return { status: 'empty-email' };
    dir = openDataDirectory(dataDir);
    const marker = readState(dir, MARKER);
    if (marker) {
      if (!marker.bytes.equals(Buffer.from(COMPLETE))) throw new SeedError('MARKER');
      return { status: 'already-processed' };
    }
    const state = readState(dir, CONFIG);
    const config = parseConfig(state);
    const existing = (config.signIn?.admins?.length ?? 0) > 0;
    if (!existing) {
      config.signIn = { ...config.signIn, admins: [address] };
      atomicWrite(dir, CONFIG, `${JSON.stringify(config, null, 2)}\n`, state);
    }
    // Persist config before completion. If marker writing fails, startup must stop;
    // retry observes the already-seeded admins and records completion without reseeding.
    // Existing admins must also be durable before the marker can become durable.
    if (existing) {
      const fd = fs.openSync(descriptorPath(dir, CONFIG), O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
      try { fs.fsyncSync(fd); } finally { fs.closeSync(fd); }
      assertUnchanged(descriptorPath(dir, CONFIG), state.stat);
      fs.fsyncSync(dir);
    }
    atomicWrite(dir, MARKER, COMPLETE, null);
    return { status: existing ? 'existing-admins' : 'seeded' };
  } catch (error) {
    if (error instanceof SeedError) throw error;
    throw new SeedError('IO');
  } finally {
    if (dir !== undefined) {
      try { fs.closeSync(dir); } catch { /* No values from OS errors may escape. */ }
    }
  }
}

module.exports = { seedAdminEmail };
