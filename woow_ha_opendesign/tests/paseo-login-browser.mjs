// Use the add-on's pinned Playwright client. All page traffic goes to the
// test nginx via send(). No external navigation, credentials or system clipboard.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const { chromium } = createRequire(new URL('../runtime/package.json', import.meta.url))('playwright-core');

export async function checkQuickLogin({ origin, prefix, headers, send, loginCalls }) {
  const browser = await chromium.launch({
    executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,
    args: ['--disable-dev-shm-usage', '--disable-background-networking'],
  });
  try {
    const page = await browser.newPage({ isMobile: true, hasTouch: true, viewport: { width: 320, height: 640 } });
    page.setDefaultTimeout(5000);
    let blocked = 0;
    page.on('pageerror', () => blocked++);
    await page.addInitScript(() => {
      Object.defineProperty(navigator, 'clipboard', {
        value: { writeText: async text => { window.fixtureCopied = text === 'UI-FIXTURE'; } },
      });
    });
    await page.route('**/*', async route => {
      const request = route.request();
      const url = new URL(request.url());
      if (url.origin !== origin || !url.pathname.startsWith(prefix + '/') || url.search) {
        blocked++;
        return route.abort();
      }
      const incoming = await request.allHeaders();
      const forwarded = { ...headers };
      for (const name of ['origin', 'referer', 'sec-fetch-site', 'content-type']) {
        if (incoming[name]) forwarded[name] = incoming[name];
      }
      const response = await send(url.pathname.slice(prefix.length), forwarded, request.postData());
      const outgoing = { ...response.headers };
      for (const name of ['content-length', 'transfer-encoding', 'connection']) delete outgoing[name];
      await route.fulfill({ status: response.status, headers: outgoing, body: response.text });
    });
    const el = selector => page.locator(selector);
    const fits = async () => {
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      assert.equal(await el('.sign-in :is(button,input,.button-link):visible').evaluateAll(elements =>
        elements.every(el => {
          const rect = el.getBoundingClientRect();
          return rect.left >= 0 && rect.right <= innerWidth && rect.height >= 44;
        })), true, 'all visible login controls must fit and be touch-sized');
    };
    await page.goto(origin + prefix + '/paseo/setup/');
    await el('#provider-claude[data-od-account="login"]').waitFor();
    assert.deepEqual(await el('[data-od-account]').evaluateAll(nodes =>
      nodes.map(n => [n.id, n.dataset.odAccount])), [
      ['provider-claude', 'login'], ['provider-codex', 'pending'], ['provider-pi', 'unknown'],
    ]);
    assert.equal(await el('.sign-in [data-od-account]').count(), 0);
    assert.equal(await el('#models').isDisabled(), true);
    assert.equal(await el('a.ha-return').isVisible(), true);
    await el('#od-plugin-menu').click();
    for (const [key, path] of Object.entries({
      terminal: '/console/', mcp: '/mcp-admin/', paseo: '/paseo/setup/', omnigent: '/settings/omnigent',
    })) {
      assert.equal(await el(`#od-plugin-drawer [data-od-target="${key}"]`).getAttribute('href'), prefix + path);
    }
    await el('#od-plugin-drawer [aria-current]').click();
    await el('#od-plugin-drawer').waitFor({ state: 'hidden' });
    await fits();
    await el('#login-claude').click();
    await el('#login-code-input').waitFor();
    assert.equal(await el('#login-codex').isDisabled(), true);
    assert.equal(await el('#login-link').getAttribute('referrerpolicy'), 'no-referrer');
    assert.equal(await el('#login-link').getAttribute('rel'), 'noopener noreferrer');
    assert.equal(await el('#login-code-input').evaluate(input => getComputedStyle(input).fontSize), '16px');
    await fits();
    await el('#login-code-input').fill('fixture');
    await el('#login-submit').click();
    await el('#account-claude[data-tone="success"]').waitFor();
    assert.equal(await el('#login-code-input').inputValue(), '');
    await el('#login-codex').click();
    await el('#login-reauth').waitFor();
    assert.equal(await el('#login-code').isHidden(), true);
    assert.equal(loginCalls.some(([, , confirmed]) => confirmed), false);
    await el('#login-reauth').click();
    await el('#login-copy').click();
    assert.equal(await page.evaluate(() => window.fixtureCopied), true);
    assert.equal(await el('#login-code-input').isHidden(), true);
    await fits();
    await page.setViewportSize({ width: 390, height: 844 });
    await fits();
    await el('#login-cancel').click();
    await el('#login-code').waitFor({ state: 'hidden' });
    assert.equal(await el('#login-code').textContent(), '');
    assert.equal(await el('#login-link').getAttribute('href'), null);
    assert.deepEqual(loginCalls.filter(([, step]) => step !== 'status'), [
      ['claude', 'start', false], ['claude', 'complete', false],
      ['codex', 'start', false], ['codex', 'start', true], ['codex', 'cancel', false],
    ]);
    // A phone rotated to landscape should keep the drawer and touch-sized controls.
    for (const [width, height] of [[844, 390], [960, 500]]) {
      await page.setViewportSize({ width, height });
      await el('#od-plugin-menu').waitFor();
      assert.equal(await el('#provider').evaluate(node => getComputedStyle(node).fontSize), '16px');
      await fits();
    }
    await page.setViewportSize({ width: 1100, height: 800 });
    await el('#od-plugin-shell #od-plugin-nav').waitFor();
    assert.equal(blocked, 0, 'no off-prefix requests or script errors');
  } finally {
    await browser.close();
  }
}
