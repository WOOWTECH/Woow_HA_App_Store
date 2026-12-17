// Stand-in Claude Code and Codex CLIs for the AI accounts tests (tests/ai-accounts-ha.test.mjs and
// tests/ai-accounts-browser.mjs). They print what the real CLIs print and write the files the real CLIs
// write, into whatever CLAUDE_CONFIG_DIR / CODEX_HOME they are given: no network, no real login.
//   Claude Code: code `GOOD-A#state` or `GOOD-B#state` signs in A or B; anything else is refused and asked again.
//   Codex: a file `approve-Y` / `approve-Z` in $FAKE_CONTROL approves the device code for Y or Z; `deny` refuses it.
// FAKE_MODE=evil-url prints only lookalike links; FAKE_MODE=flood prints 70 kB; FAKE_MODE=split prints the link (Claude Code)
// or the code (Codex) in two writes 150 ms apart. Each run records itself in $FAKE_LOG_DIR.
import fs from 'node:fs';
import path from 'node:path';

export const jwt = payload => ['{"alg":"none"}', JSON.stringify(payload)].map(part => Buffer.from(part).toString('base64url')).join('.') + '.sig';
export const codexAuth = who => ({ OPENAI_API_KEY: null, last_refresh: '2026-12-17T00:00:00Z', tokens: {
  id_token: jwt({ email: `${who.toLowerCase()}@example.test`, 'https://api.openai.com/auth': { chatgpt_account_id: `acct-${who}`, chatgpt_user_id: `user-${who}`, chatgpt_plan_type: 'plus' } }),
  access_token: `access-codex-${who}-1`, refresh_token: `refresh-codex-${who}-1`, account_id: `acct-${who}` } });
export const claudeFiles = who => ({
  credentials: { claudeAiOauth: { accessToken: `access-${who}-1`, refreshToken: `refresh-${who}-1`, expiresAt: 4102444800000, scopes: ['user:inference'], subscriptionType: who === 'A' ? 'max' : 'pro' } },
  account: { accountUuid: `uuid-${who}`, emailAddress: `${who.toLowerCase()}@example.test`, organizationUuid: `org-${who}`, organizationName: `Org ${who}` } });

const fakeClaude = `#!/usr/bin/env node
import fs from 'node:fs'; import path from 'node:path'; import readline from 'node:readline';
const dir = process.env.CLAUDE_CONFIG_DIR;
fs.writeFileSync(path.join(process.env.FAKE_LOG_DIR, 'claude-' + process.pid + '.json'), JSON.stringify({ pid: process.pid, args: process.argv.slice(2), dir, cwd: process.cwd(),
  mode: (fs.statSync(dir).mode & 0o777).toString(8), oauthToken: process.env.CLAUDE_CODE_OAUTH_TOKEN ?? null, apiKey: process.env.ANTHROPIC_API_KEY ?? null,
  supervisorToken: process.env.SUPERVISOR_TOKEN ?? null }));
const files = ${JSON.stringify({ A: claudeFiles('A'), B: claudeFiles('B') })};
if (process.env.FAKE_MODE === 'evil-url') { console.log('Visit https://claude.ai.evil.test/oauth/authorize?x=1 or http://claude.ai/oauth/authorize?y=2'); setInterval(() => {}, 1000); }
else if (process.env.FAKE_MODE === 'flood') { process.stdout.write('x'.repeat(70000)); setInterval(() => {}, 1000); }
else {
  console.log('Opening browser to sign in…');
  const link = "If the browser didn't open, visit: \\x1b[1mhttps://claude.ai/oauth/authorize?abc=1&state=xyz\\x1b[0m\\n";
  const prompt = () => process.stdout.write('Paste code here if prompted > ');
  if (process.env.FAKE_MODE === 'split') { process.stdout.write(link.slice(0, 60)); setTimeout(() => { process.stdout.write(link.slice(60)); prompt(); }, 150); }
  else { process.stdout.write(link); prompt(); }
  readline.createInterface({ input: process.stdin }).on('line', line => {
    const match = /^GOOD-([AB])#state$/.exec(line);
    if (!match) { console.log('Invalid code.'); process.stdout.write('Paste code here if prompted > '); return; }
    const who = files[match[1]];
    fs.writeFileSync(path.join(dir, '.credentials.json'), JSON.stringify(who.credentials));
    fs.writeFileSync(path.join(dir, '.claude.json'), JSON.stringify({ numStartups: 0, oauthAccount: who.account }));
    console.log('Login successful.'); process.exit(0);
  });
}
`;
const fakeCodex = `#!/usr/bin/env node
import fs from 'node:fs'; import path from 'node:path';
const home = process.env.CODEX_HOME;
fs.writeFileSync(path.join(process.env.FAKE_LOG_DIR, 'codex-' + process.pid + '.json'), JSON.stringify({ pid: process.pid, args: process.argv.slice(2), home,
  config: fs.readFileSync(path.join(home, 'config.toml'), 'utf8'), apiKey: process.env.OPENAI_API_KEY ?? null, supervisorToken: process.env.SUPERVISOR_TOKEN ?? null }));
const auth = ${JSON.stringify({ Y: codexAuth('Y'), Z: codexAuth('Z') })};
const steps = 'Follow these steps to sign in with ChatGPT using device code authorization:\\n\\n1. Open this link in your browser and sign in to your account\\n   https://auth.openai.com/codex/device\\n\\n2. Enter this one-time code (expires in 15 minutes)\\n   ABCD-12345\\n\\nContinue only if you started this login in Codex.\\n';
if (process.env.FAKE_MODE === 'split') { const cut = steps.indexOf('ABCD-1234') + 9; process.stdout.write(steps.slice(0, cut)); setTimeout(() => process.stdout.write(steps.slice(cut)), 150); }
else process.stdout.write(steps);
setInterval(() => {
  for (const name of fs.readdirSync(process.env.FAKE_CONTROL)) {
    if (name === 'deny') { console.error('device auth failed with status 403'); process.exit(1); }
    const match = /^approve-([YZ])$/.exec(name);
    if (match) { fs.rmSync(path.join(process.env.FAKE_CONTROL, name)); fs.writeFileSync(path.join(home, 'auth.json'), JSON.stringify(auth[match[1]])); console.log('Successfully logged in'); process.exit(0); }
  }
}, 40);
`;

/** Write the two stand-ins into `bin` (0755) and return their paths. */
export function installFakeClis(bin) {
  fs.mkdirSync(bin, { recursive: true });
  fs.writeFileSync(path.join(bin, 'claude'), fakeClaude, { mode: 0o755 });
  fs.writeFileSync(path.join(bin, 'codex'), fakeCodex, { mode: 0o755 });
  return { claude: path.join(bin, 'claude'), codex: path.join(bin, 'codex') };
}
