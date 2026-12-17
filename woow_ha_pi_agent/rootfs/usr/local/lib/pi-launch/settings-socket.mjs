import fs from 'node:fs';
import path from 'node:path';

// nginx proxies the HA settings pages (Omnigent, Agent Connect, AI accounts) to these Unix sockets. Its
// worker runs as `nobody`, and connecting to a Unix socket needs search permission on every
// directory of its path. Up to 0.15.32 the sockets were in the data directory, so the pages
// depended on that directory's mode: at 0700, a valid private choice, nginx got EACCES and Home
// Assistant showed 502. They now live in a directory of their own that holds nothing else.
// pi-agent-init (root, at every start) creates it for the runtime user with mode 0711: nginx can
// reach a socket it knows the name of, nobody can list the directory, and the data directory keeps
// whatever mode it has. nginx.conf names these paths; PI_HA_SETTINGS_SOCKET_DIR is for tests only.
export const SETTINGS_SOCKET_DIR = '/run/pi-agent-settings';
export const SETTINGS_SOCKET_DIR_MODE = 0o711;

const refuse = (code, message) => Object.assign(new Error(message), { code });

/** Remove a socket left by an earlier start. Anything else at that path is not ours: refuse, or with `keep`, leave it. */
function removeStale(file, { keep = false } = {}) {
  let info;
  try { info = fs.lstatSync(file); } catch (error) { if (error.code === 'ENOENT') return; throw error; }
  if (info.isSocket()) fs.unlinkSync(file);
  else if (!keep) throw refuse('EEXIST', 'Socket path occupied');
}

/**
 * Listen on the settings socket `name` and make it reachable by nginx. The directory must be a
 * real directory (not a link) owned by this process; its mode is set to 0711 if it is not. A
 * stale socket of the same name is replaced; the copy that 0.15.32 and earlier left in the data
 * directory is removed (only if it is a socket). Throws with a code when the directory is unsafe.
 */
export function listenSettingsSocket(server, name, env = process.env) {
  const dir = env.PI_HA_SETTINGS_SOCKET_DIR || SETTINGS_SOCKET_DIR;
  try { fs.mkdirSync(dir, { mode: SETTINGS_SOCKET_DIR_MODE }); } catch (error) { if (error.code !== 'EEXIST') throw error; }
  const info = fs.lstatSync(dir);
  if (!info.isDirectory()) throw refuse('ENOTDIR', 'Settings socket directory is not a directory');
  if (info.uid !== process.getuid()) throw refuse('EPERM', 'Settings socket directory has another owner');
  // umask 0077 makes a new directory 0700; nginx needs the search bit.
  if ((info.mode & 0o7777) !== SETTINGS_SOCKET_DIR_MODE) fs.chmodSync(dir, SETTINGS_SOCKET_DIR_MODE);
  const socket = path.join(dir, name);
  removeStale(socket);
  if (env.PI_CODING_AGENT_DIR) {
    try { removeStale(path.join(env.PI_CODING_AGENT_DIR, name), { keep: true }); } catch { /* best effort: nothing uses it */ }
  }
  server.listen(socket, () => fs.chmodSync(socket, 0o666));
  return socket;
}
