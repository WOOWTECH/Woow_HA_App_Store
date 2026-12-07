// Installed-image seam "agent-connect-pair": the add-on's own Agent Connect settings bridge, as the Paseo launcher
// builds it (registration, lifecycle, the same server and bridge modules, the same runtime-directory choice), on a
// unix socket of a throwaway data directory. verify.py drives it over HTTP as the browser does. Run as UID 1000.
// usage: node paseo-bridge.mjs <socket>
import fs from 'node:fs';
import { seed, startLifecycle, findPlugin, BUNDLE } from '/usr/local/lib/pi-paseo-ha/lifecycle.mjs';
import { chooseRuntimeDir } from '/usr/local/lib/pi-paseo-ha/runtime-dir.mjs';
import { createServer } from '/usr/local/lib/pi-paseo-ha/server.mjs';

if (process.getuid() !== 1000) { console.error('paseo-bridge: run as the runtime user'); process.exit(78); }
const socket = process.argv[2];
process.env.PI_PASEO_RUNTIME_DIR ||= await chooseRuntimeDir({ home: process.env.HOME, pluginRoot: async () => (await findPlugin())?.root ?? BUNDLE });
seed();
const stop = await startLifecycle();
const server = createServer();
try { fs.unlinkSync(socket); } catch {}
server.listen(socket, () => fs.chmodSync(socket, 0o600));
const down = async () => { server.close(); server.closeAllConnections(); try { await stop(); } catch {} process.exit(0); };
process.on('SIGTERM', down); process.on('SIGINT', down);
