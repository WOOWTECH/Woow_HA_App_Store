import fs from 'node:fs';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

// At trace and debug VS Code logs whole environments (server start, every new
// terminal) and, in the terminal process, everything typed and printed. In the
// HA add-on the environment holds the Anthropic API key, the env_vars values and
// the Supervisor token; in the podman package (and the PaaS image built on it)
// the extra environment variables and the platform's API keys and Git token.
// Keep the messages but log variable names only; the terminal process, whose
// trace and debug lines are terminal content, stops writing those two levels. An OAuth token request, which carries the client
// secret, is logged with its field names only. At trace with VSCODE_TRACE_STORAGE
// set, the settings database logs every SQL statement with its values filled in
// and every item it writes; the statement and the item names stay, the values
// go. The process arguments are logged without password, hashed-password and
// github-auth. Strings are from code-server 4.151.0 (the same files on
// amd64 and arm64). A new version has to be reviewed for new lines.
export const VERSION = '4.151.0';
const shellEnvironment = (log, env, raw, result) => [
  [`${log}.trace("getUnixShellEnvironment#env",${env})`, `${log}.trace("getUnixShellEnvironment#env",Object.keys(${env}))`],
  [`${log}.trace("getUnixShellEnvironment#raw",${raw})`, `${log}.trace("getUnixShellEnvironment#raw",${raw}.length)`],
  [`${log}.trace("getUnixShellEnvironment#result",${result})`, `${log}.trace("getUnixShellEnvironment#result",Object.keys(${result}))`],
];
export const EDITS = {
  'server-main.js': [
    ...shellEnvironment('r', 'a', 'A', 'ie'),
    ['this._logService.trace("baseEnv",s)', 'this._logService.trace("baseEnv",Object.keys(s))'],
    ['this._logService.debug("Terminal process launching on remote agent",{shellLaunchConfig:o,initialCwd:g,cols:n.cols,rows:n.rows,env:I})',
     'this._logService.debug("Terminal process launching on remote agent",{shellLaunchConfig:{...o,env:Object.keys(o.env??{})},initialCwd:g,cols:n.cols,rows:n.rows,env:Object.keys(I)})'],
    ['startParams env: ${JSON.stringify(p.env)}`', 'startParams env: ${JSON.stringify(Object.keys(p.env??{}))}`'],
    // New in 1.151: SQLite's trace event is the statement with its bound values
    // filled in. Of the statements this database runs, only INSERT carries values.
    ['this.logger.isTracing&&s.db.on("trace",a=>this.logger.trace(`[storage ${this.name}] Trace (event): ${a}`))',
     'this.logger.isTracing&&s.db.on("trace",a=>this.logger.trace(`[storage ${this.name}] Trace (event): ${String(a).split(" VALUES ")[0]}`))'],
    // Same switch (trace and VSCODE_TRACE_STORAGE): the items to write, keys and
    // values (cU prints a Map as key => value). Keep the keys only.
    ['this.logger.trace(`[storage ${this.name}] updateItems(): insert(${e.insert?cU(e.insert):"0"}), delete(${e.delete?dU(e.delete):"0"})`)',
     'this.logger.trace(`[storage ${this.name}] updateItems(): insert(${e.insert?dU(new Set(e.insert.keys())):"0"}), delete(${e.delete?dU(e.delete):"0"})`)'],
    // The server's trace "process arguments:" line: code-server passes its own
    // arguments on, github-auth (from GITHUB_TOKEN) among them; upstream masks only
    // the connection tokens. This copy is used for that log line only.
    ['function wS(r){let t={...r};return typeof t["connection-token"]',
     'function wS(r){let t={...r};for(let k of["password","hashed-password","github-auth"])typeof t[k]<"u"&&(t[k]="<redacted>");return typeof t["connection-token"]'],
  ],
  'vs/platform/terminal/node/ptyHostMain.js': [
    ['trace(e,...t){this.logger.trace(e,...t)}debug(e,...t){this.logger.debug(e,...t)}', 'trace(){}debug(){}'],
  ],
  'vs/workbench/api/node/extensionHostProcess.js': [
    ...shellEnvironment('r', 'a', 'P', 'Z'),
    // OAuth sign-in, e.g. to an MCP server: the code, its verifier and the client secret.
    ['this._logger.trace(`Token request body: ${o.toString()}`)', 'this._logger.trace(`Token request body: ${[...o.keys()].join(" ")}`)'],
  ],
  'vs/platform/agentHost/node/agentHostMain.js': shellEnvironment('r', 'a', 'b', 'T'),
};

export function patch(name, source) {
  for (const [original, patched] of EDITS[name]) {
    const found = source.split(original).length - 1;
    if (found !== 1) throw new Error(`${name}: expected once, found ${found} times: ${original}`);
    source = source.replace(original, () => patched);
  }
  return source;
}

// realpath: started through a symlink, the plain comparison is false and nothing would be patched.
if (process.argv[1] && import.meta.url === pathToFileURL(fs.realpathSync(process.argv[1])).href) {
  const root = process.argv[2];
  if (!root) throw new Error('Pass the code-server directory');
  const { version } = JSON.parse(fs.readFileSync(join(root, 'package.json'), 'utf8'));
  if (version !== VERSION) throw new Error(`code-server ${version}: review its trace and debug lines, this patch is for ${VERSION}`);
  const path = name => join(root, 'lib/vscode/out', name);
  // All files are checked before the first one is written.
  const results = Object.keys(EDITS).map(name => [name, patch(name, fs.readFileSync(path(name), 'utf8'))]);
  for (const [name, source] of results) fs.writeFileSync(path(name), source);
  console.log('code-server logs environment variable names only; no terminal content');
}
