// The AI accounts page in a real browser behind a front proxy that strips the HA Ingress
// prefix the way Supervisor does. The CLIs are stand-ins (tests/ai-accounts-fixtures.mjs) and
// the official sites are answered locally, so nothing leaves this machine. Run with a
// preinstalled Playwright package and browser:
//   PLAYWRIGHT_MODULE=/absolute/path/index.mjs CHROMIUM_EXECUTABLE=/path/chrome node tests/ai-accounts-browser.mjs
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { once } from 'node:events';
import { pathToFileURL } from 'node:url';
import { createAccountsServer } from '../rootfs/usr/local/lib/pi-ai-accounts-ha/server.mjs';
import { installFakeClis } from './ai-accounts-fixtures.mjs';

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE ? pathToFileURL(process.env.PLAYWRIGHT_MODULE).href : 'playwright');
const prefix = '/api/hassio_ingress/aiaccountsbrowserfixture01';
const evidence = process.env.EVIDENCE_DIR;
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE, headless: true, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
const results = [];
try {
  for (const viewport of [{ width: 1365, height: 900 }, { width: 390, height: 844 }]) {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ai-accounts-browser-'));
    const home = path.join(dir, 'home'), agent = path.join(dir, 'agent'), control = path.join(dir, 'control'), logs = path.join(dir, 'cli-log');
    for (const folder of [home, agent, control, logs]) fs.mkdirSync(folder, { recursive: true });
    const accounts = createAccountsServer({ env: { PATH: process.env.PATH, HOME: home, PI_CODING_AGENT_DIR: agent, FAKE_LOG_DIR: logs, FAKE_CONTROL: control },
      directory: path.resolve(import.meta.dirname, '../rootfs/usr/local/share/pi-ai-accounts-ha'), bins: installFakeClis(path.join(dir, 'bin')) });
    accounts.server.listen(0, '127.0.0.1'); await once(accounts.server, 'listening');
    const escaped = [];
    const ingress = http.createServer((req, res) => {
      if (!req.url.startsWith(prefix + '/')) { escaped.push(req.url); res.writeHead(404); res.end(); return; }
      const upstream = http.request({ hostname: '127.0.0.1', port: accounts.server.address().port, path: req.url.slice(prefix.length), method: req.method,
        headers: { ...req.headers, 'x-ingress-path': prefix } }, response => { res.writeHead(response.statusCode, response.headers); response.pipe(res); });
      req.pipe(upstream);
    });
    ingress.listen(0, '127.0.0.1'); await once(ingress, 'listening');
    const base = `http://127.0.0.1:${ingress.address().port}${prefix}`;
    const context = await browser.newContext({ viewport, locale: 'zh-TW' });
    const official = [];
    // The official sites are answered here: the test never reaches the network.
    await context.route(/^https:\/\/(claude\.ai|auth\.openai\.com)\//, route => {
      official.push(new URL(route.request().url()).origin); return route.fulfill({ status: 200, contentType: 'text/html', body: '<!doctype html><title>official site fixture</title>' });
    });
    const page = await context.newPage();
    const errors = []; page.on('pageerror', error => errors.push(error.message));
    const notice = page.locator('#notice');
    const card = name => page.locator('section.provider').filter({ has: page.getByRole('heading', { name, exact: true }) });
    try {
      await page.goto(`${base}/ai-accounts`);
      await notice.filter({ hasText: '還沒有任何登入' }).waitFor();
      assert.deepEqual(await page.locator('section.provider h2').allTextContents(), ['Claude Code', 'Codex']);
      assert.equal(await page.locator('#flow').isHidden(), true);

      // Claude Code: the official link opens in a new tab; a wrong code is refused and the same login asks again.
      const claudeLogin = async (who, { wrongFirst = false } = {}) => {
        await card('Claude Code').getByRole('button', { name: /登入/ }).first().click();
        await page.locator('#code-form').waitFor({ state: 'visible' });
        const link = page.locator('#flow-link');
        assert.equal(await link.getAttribute('href'), 'https://claude.ai/oauth/authorize?abc=1&state=xyz');
        assert.equal(await link.getAttribute('target'), '_blank'); assert.match(await link.getAttribute('rel'), /noopener/);
        assert.equal(await link.textContent(), '開啟 Claude 登入頁');
        const [tab] = await Promise.all([context.waitForEvent('page'), link.click()]);
        await tab.waitForLoadState('domcontentloaded'); await tab.close();
        if (wrongFirst) {
          await page.locator('#code').fill('WRONG-CODE#state'); await page.getByRole('button', { name: '送出授權碼' }).click();
          await page.locator('#flow-hint').filter({ hasText: '授權碼不對或已過期' }).waitFor();
          assert.equal(await page.locator('#code').inputValue(), '', 'the code field is cleared after sending');
        }
        await page.locator('#code').fill(`GOOD-${who}#state`); await page.getByRole('button', { name: '送出授權碼' }).click();
        await notice.filter({ hasText: `已登入 Claude Code：${who.toLowerCase()}@example.test` }).waitFor();
        await page.locator('#flow').waitFor({ state: 'hidden' });
      };
      await claudeLogin('A', { wrongFirst: true });
      assert.match(await card('Claude Code').locator('.current').textContent(), /目前使用：a@example\.test（Max） · Org A/);
      await page.screenshot({ path: evidence ? path.join(evidence, `ai-accounts-claude-${viewport.width}.png`) : path.join(dir, 'shot.png'), fullPage: true });
      await claudeLogin('B');
      const rows = card('Claude Code').locator('.accounts li');
      assert.equal(await rows.count(), 2);
      assert.equal(await rows.filter({ hasText: 'b@example.test' }).locator('.badge').textContent(), '使用中');
      await rows.filter({ hasText: 'a@example.test' }).getByRole('button', { name: '切換' }).click();
      await notice.filter({ hasText: '已切換 Claude Code' }).waitFor();
      assert.match(await notice.textContent(), /新開的對話才會用新帳號/);
      assert.equal(await rows.filter({ hasText: 'a@example.test' }).locator('.badge').count(), 1);
      // Removing asks first; a dismissed question changes nothing.
      page.once('dialog', dialog => dialog.dismiss());
      await rows.filter({ hasText: 'b@example.test' }).getByRole('button', { name: '移除' }).click();
      await page.waitForTimeout(200);
      assert.equal(await rows.count(), 2);
      page.once('dialog', dialog => { assert.match(dialog.message(), /不會登出官方帳號/); return dialog.accept(); });
      await rows.filter({ hasText: 'b@example.test' }).getByRole('button', { name: '移除' }).click();
      await notice.filter({ hasText: '已移除' }).waitFor();
      assert.equal(await rows.count(), 1);

      // Codex: the device code is shown large, and the page follows the login by itself.
      await card('Codex').getByRole('button', { name: '登入' }).click();
      await page.locator('#device-code').filter({ hasText: 'ABCD-12345' }).waitFor();
      assert.equal(await page.locator('#flow-link').getAttribute('href'), 'https://auth.openai.com/codex/device');
      assert.equal(await page.locator('#code-form').isHidden(), true, 'no code field for a device login');
      assert.equal(await card('Claude Code').getByRole('button', { name: /登入/ }).first().isDisabled(), true, 'one login at a time');
      await page.screenshot({ path: evidence ? path.join(evidence, `ai-accounts-codex-${viewport.width}.png`) : path.join(dir, 'shot.png'), fullPage: true });
      fs.writeFileSync(path.join(control, 'approve-Y'), '');
      await notice.filter({ hasText: '已登入 Codex：y@example.test（Plus）' }).waitFor({ timeout: 15000 });
      page.once('dialog', dialog => dialog.accept());
      await card('Codex').getByRole('button', { name: '登出（保留存檔）' }).click();
      await notice.filter({ hasText: '已登出 Codex' }).waitFor();
      assert.equal(await card('Codex').locator('.current').textContent(), '目前沒有登入。');
      assert.equal(await card('Codex').locator('.accounts li').count(), 1, 'the signed-out login stays saved');

      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false, 'no sideways scrolling');
      assert.deepEqual(errors, []); assert.deepEqual(escaped, []);
      assert.deepEqual([...new Set(official)].sort(), ['https://claude.ai']);
      results.push({ viewport, claudeLogins: 2, switched: true, removed: true, codexDeviceLogin: true, signedOut: true });
    } finally {
      await context.close();
      accounts.close(); ingress.close();
      fs.rmSync(dir, { recursive: true, force: true });
    }
  }
  if (evidence) fs.writeFileSync(path.join(evidence, 'ai-accounts-browser-receipt.json'), JSON.stringify({ results }, null, 2));
  console.log('PASS AI accounts page: Claude Code code login (a wrong code asked again), Codex device login, switch, remove with confirmation, sign-out keeps the copy, desktop and phone.');
} finally {
  await browser.close();
}
