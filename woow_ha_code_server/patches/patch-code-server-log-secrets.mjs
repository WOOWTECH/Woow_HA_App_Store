import fs from 'node:fs';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

// At trace and debug VS Code logs whole environments (server start, every new
// terminal) and, in the terminal process, everything typed and printed. In this
// add-on the environment holds the Anthropic API key, the env_vars values and
// the Supervisor token. Keep the messages but log variable names only; the
// terminal process, whose trace and debug lines are terminal content, stops
// writing those two levels. An OAuth token request, which carries the client
// secret, is logged with its field names only. Strings are from code-server 4.139.1 (the same
// files on amd64 and arm64). A new version has to be reviewed for new lines.
export const VERSION = '4.139.1';
const shellEnvironment = (log, env, raw, result) => [
  [`${log}.trace("getUnixShellEnvironment#env",${env})`, `${log}.trace("getUnixShellEnvironment#env",Object.keys(${env}))`],
  [`${log}.trace("getUnixShellEnvironment#raw",${raw})`, `${log}.trace("getUnixShellEnvironment#raw",${raw}.length)`],
  [`${log}.trace("getUnixShellEnvironment#result",${result})`, `${log}.trace("getUnixShellEnvironment#result",Object.keys(${result}))`],
];
export const EDITS = {
  'server-main.js': [
    ...shellEnvironment('r', 's', 'k', 'F'),
    ['this._logService.trace("baseEnv",s)', 'this._logService.trace("baseEnv",Object.keys(s))'],
    ['this._logService.debug("Terminal process launching on remote agent",{shellLaunchConfig:o,initialCwd:g,cols:n.cols,rows:n.rows,env:b})',
     'this._logService.debug("Terminal process launching on remote agent",{shellLaunchConfig:{...o,env:Object.keys(o.env??{})},initialCwd:g,cols:n.cols,rows:n.rows,env:Object.keys(b)})'],
    ['startParams env: ${JSON.stringify(p.env)}`', 'startParams env: ${JSON.stringify(Object.keys(p.env??{}))}`'],
  ],
  'vs/platform/terminal/node/ptyHostMain.js': [
    ['trace(e,...t){this.logger.trace(e,...t)}debug(e,...t){this.logger.debug(e,...t)}', 'trace(){}debug(){}'],
  ],
  'vs/workbench/api/node/extensionHostProcess.js': [
    ...shellEnvironment('i', 's', 'w', 'F'),
    // OAuth sign-in, e.g. to an MCP server: the code, its verifier and the client secret.
    ['this._logger.trace(`Token request body: ${o.toString()}`)', 'this._logger.trace(`Token request body: ${[...o.keys()].join(" ")}`)'],
  ],
  'vs/platform/agentHost/node/agentHostMain.js': shellEnvironment('r', 's', 'I', 'w'),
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
