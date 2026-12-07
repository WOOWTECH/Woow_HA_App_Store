// Build-time check, run as UID/GID 1000 (setpriv) right after the Paseo runtime is copied into the final image.
//
// Agent Connect runs as the runtime user. At every start it chmods the runtime directory to 0700 and replaces the
// receipt <release>/.pi-paseo-runtime.json (plugin src/state.mjs privateDirectory/atomicJson). chmod is refused
// (EPERM) for anyone but the owner, so exactly two kinds of directory must belong to 1000: the runtime directory
// and each release directory directly below releases/. Nothing else may: every other entry stays root-owned and
// not writable by 1000, so the runtime's code cannot be swapped by the runtime user.
//
// usage: node assert-paseo-runtime-owner.mjs <runtimeDir> [<more root-owned trees that must stay read-only>...]
import fs from 'node:fs';
import path from 'node:path';

const RUNTIME_UID = 1000;

/** @returns {string[]} problems; empty when the layout is as required. */
export function check(runtimeDir, { lstat = fs.lstatSync, readdir = fs.readdirSync, access = fs.accessSync, rootOwnedTrees = [], uid = process.getuid() } = {}) {
  const problems = [];
  const writable = file => { try { access(file, fs.constants.W_OK); return true; } catch { return false; } };
  const owned = new Set([runtimeDir]);
  const releases = path.join(runtimeDir, 'releases');
  let names = [];
  try { names = readdir(releases); } catch { problems.push(`missing ${releases}`); }
  const releaseDirs = names.map(name => path.join(releases, name)).filter(file => lstat(file).isDirectory());
  if (!releaseDirs.length) problems.push(`no release directory below ${releases}`);
  for (const file of releaseDirs) owned.add(file);
  const walk = file => {
    const stat = lstat(file);
    if (owned.has(file)) {
      if (!stat.isDirectory()) problems.push(`not a directory: ${file}`);
      if (stat.uid !== RUNTIME_UID) problems.push(`not owned by ${RUNTIME_UID}: ${file}`);
      if (uid === RUNTIME_UID && !writable(file)) problems.push(`not writable by ${RUNTIME_UID}: ${file}`);
    } else {
      if (stat.uid !== 0) problems.push(`must stay root-owned: ${file}`);
      // A symlink's own mode is always 0777 on Linux and grants nothing (the runtime has 21 under node_modules/.bin):
      // only its owner and the directory it sits in decide who may replace it, and both are checked.
      if (!stat.isSymbolicLink() && stat.mode & 0o002) problems.push(`world-writable: ${file}`);
      if (!stat.isSymbolicLink() && stat.gid === RUNTIME_UID && stat.mode & 0o020) problems.push(`writable by the runtime group: ${file}`);
      if (!stat.isSymbolicLink() && uid === RUNTIME_UID && writable(file)) problems.push(`writable by ${RUNTIME_UID}: ${file}`);
    }
    if (stat.isDirectory()) for (const name of readdir(file)) walk(path.join(file, name));
  };
  walk(runtimeDir);
  for (const tree of rootOwnedTrees) {
    const visit = file => {
      const stat = lstat(file);
      if (stat.uid !== 0) problems.push(`must stay root-owned: ${file}`);
      if (!stat.isSymbolicLink() && uid === RUNTIME_UID && writable(file)) problems.push(`writable by ${RUNTIME_UID}: ${file}`);
      if (stat.isDirectory()) for (const name of readdir(file)) visit(path.join(file, name));
    };
    visit(tree);
  }
  return problems;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  if (process.getuid() !== RUNTIME_UID || process.getgid() !== RUNTIME_UID) { console.error(`run as ${RUNTIME_UID}:${RUNTIME_UID}`); process.exit(2); }
  const [runtimeDir, ...trees] = process.argv.slice(2);
  const problems = check(runtimeDir, { rootOwnedTrees: trees });
  if (problems.length) { for (const problem of problems.slice(0, 20)) console.error(problem); process.exit(1); }
  // The real operation: a chmod to the mode a directory already has, which only the owner may do.
  const releaseDirs = fs.readdirSync(path.join(runtimeDir, 'releases')).map(name => path.join(runtimeDir, 'releases', name)).filter(dir => fs.lstatSync(dir).isDirectory());
  for (const dir of [runtimeDir, ...releaseDirs]) fs.chmodSync(dir, fs.lstatSync(dir).mode & 0o7777);
  console.log(`PASS uid=${process.getuid()} may chmod the runtime and release directories; every other entry is root-owned and read-only`);
}
