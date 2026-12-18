'use strict';

// The server's name in the sign-in page title and the phone apps, as on PaaS. Without it the app
// falls back to the container hostname (local-woowtechbot on HA). The Podman edition passes its
// own WTB_SERVER_NAME through as OMB_SERVER_NAME, which wins.
const DEFAULT_SERVER_NAME = 'woowtechbot';
const MAX_SERVER_NAME = 64;

function serverName(env) {
  return (env.OMB_SERVER_NAME || '').trim() || DEFAULT_SERVER_NAME;
}

function printable(value) {
  return [...value].every(character => {
    const code = character.charCodeAt(0);
    return code >= 32 && code !== 127;
  });
}

function validTimeZone(zone) {
  if (!/^[A-Za-z0-9_+-]+(?:\/[A-Za-z0-9_+-]+)*$/.test(zone)) return false;
  try {
    new Intl.DateTimeFormat('en-US', { timeZone: zone });
    return true;
  } catch {
    return false;
  }
}

// The HA options that become the upstream server's environment, the same settings as PaaS
// (bot.serverName, bot.turnsMaxRunning, timezone) and the Podman edition (WTB_SERVER_NAME,
// WTB_TURNS_MAX_RUNNING, TZ). supervisor.cjs adds the result to launcher.cjs's environment, and
// launcher.cjs hands it to the server: OMB_SERVER_NAME through serverName() above, the others
// with the rest of its environment.
//
// - server_name -> OMB_SERVER_NAME. Empty keeps the default name above.
// - turns_max_running (1-64) -> OMB_TURNS_MAX_RUNNING. Empty keeps OpenMausBot's own "auto".
// - timezone (IANA name) -> TZ. Supervisor always sets TZ to Home Assistant's time zone, so an
//   empty option keeps that and a set one replaces it.
//
// An OMB_SERVER_NAME or OMB_TURNS_MAX_RUNNING that an edition already put in the environment wins,
// as for the name above. A value that is not valid is left out with a warning; it never stops the
// add-on, because none of these settings protects anything.
function serverOptionsEnv(env, options) {
  const out = {};
  const warnings = [];
  const name = typeof options.server_name === 'string' ? options.server_name.trim() : '';
  if (name && !(env.OMB_SERVER_NAME || '').trim()) {
    if (name.length <= MAX_SERVER_NAME && printable(name)) out.OMB_SERVER_NAME = name;
    else warnings.push(`server_name must be at most ${MAX_SERVER_NAME} printable characters; using ${DEFAULT_SERVER_NAME}`);
  }
  const turns = options.turns_max_running;
  if (turns !== undefined && turns !== null && turns !== '' && !String(env.OMB_TURNS_MAX_RUNNING || '').trim()) {
    const count = Number(turns);
    if (Number.isInteger(count) && count >= 1 && count <= 64) out.OMB_TURNS_MAX_RUNNING = String(count);
    else warnings.push('turns_max_running must be a whole number from 1 to 64; the server sizes it itself (auto)');
  }
  const zone = typeof options.timezone === 'string' ? options.timezone.trim() : '';
  if (zone) {
    if (validTimeZone(zone)) out.TZ = zone;
    else warnings.push(`timezone "${zone}" is not a time zone name such as Asia/Taipei; keeping Home Assistant's time zone`);
  }
  return { env: out, warnings };
}

module.exports = { DEFAULT_SERVER_NAME, serverName, serverOptionsEnv };
