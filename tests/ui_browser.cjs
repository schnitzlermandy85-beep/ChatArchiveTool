// Optional integration check: PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH can select a local Chromium.
// Start app.py --no-browser with a temporary CHATARCHIVE_DATA_DIR and pass its loopback URL.
const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const path = require('node:path');
const url = new URL(process.argv[2]);
assert.equal(url.hostname, '127.0.0.1');
const out = process.env.CHATARCHIVE_SCREENSHOTS;
const save = async (page, name) => {
  if (out) await page.screenshot({ path: path.join(out, name + '.png') });
};
async function fits(page, name) {
  const overflow = await page.evaluate(() => {
    if (document.documentElement.scrollWidth <= innerWidth + 1) return [];
    return Array.from(document.querySelectorAll('body *'))
      .filter((e) => e.getBoundingClientRect().right > innerWidth + 1)
      .map((e) => e.id || String(e.className))
      .slice(0, 15);
  });
  assert.deepEqual(overflow, [], name + ' overflows: ' + overflow);
}
(async () => {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
  try {
    const page = await browser.newPage({
      viewport: { width: 1366, height: 900 },
      reducedMotion: 'reduce',
      colorScheme: 'light',
    });
    page.setDefaultTimeout(5500);
    const errors = [];
    page.on('pageerror', (e) => {
      console.error(e);
      errors.push(e.message);
    });
    await page.context().route('**/*', (route) => {
      if (new URL(route.request().url()).origin !== url.origin) {
        errors.push('Unexpected origin');
        return route.abort();
      }
      return route.continue();
    });
    await page.goto(url.href);
    await page.waitForSelector('#try-demo');
    await save(page, 'export');
    await page.click('#nav-analysis');
    await save(page, 'analysis');
    await page.click('#theme');
    await save(page, 'dark');
    await page.click('#theme');
    await page.click('#try-demo');
    await page.waitForSelector('#expression-summary');
    await save(page, 'results');
    assert.ok(!(await page.inputValue('#analysis-archive')).includes('/Users/'));
    const passed = await page.locator('.expression-grid strong').allTextContents();
    assert.equal(
      passed.reduce((sum, value) => sum + Number(value.replace(/[,\s]/g, '')), 0),
      1724,
    );
    const popup = page.waitForEvent('popup');
    await page.click('#analysis-open-report');
    const report = await popup;
    await report.waitForSelector('#print-report');
    assert.ok((await report.locator('body').innerText()).includes('示例'));
    if (out)
      await report.pdf({
        path: path.join(out, 'example.pdf'),
        preferCSSPageSize: true,
        printBackground: true,
      });
    await save(report, 'paper');
    await page.click('[data-analysis-mode="ai"]');
    await page.fill('#analysis-model', 'mock');
    await page.fill('#analysis-endpoint', 'http://127.0.0.1:8000/v1');
    await page.click('[data-focus="repair"]');
    await page.click('#analysis-prepare');
    await page.waitForSelector('#analysis-consent');
    assert.ok(await page.isDisabled('#analysis-ai-start'));
    await page.check('#analysis-consent');
    assert.ok(await page.isEnabled('#analysis-ai-start'));
    await page.click('[data-focus="change"]');
    assert.ok(await page.isHidden('#analysis-preview'));
    assert.equal(await page.locator('#analysis-payload').textContent(), '');
    for (const width of [1440, 1024, 961, 900, 801, 768, 390, 320]) {
      const viewport = { width, height: width > 900 ? 760 : 844 };
      await page.setViewportSize(viewport);
      await report.setViewportSize(viewport);
      const nav = width > 960 ? '#nav-' : '#tab-';
      for (const view of ['export', 'screenshots', 'analysis', 'help']) {
        await page.click(nav + view);
        await fits(page, view + ': ' + width);
        if (width === 390 || width === 961) await save(page, view + width);
      }
      await fits(report, 'report: ' + width);
      if (width === 390) await save(report, 'paper390');
      await page.click(nav + 'export');
      await page.click('[data-platform="WeChat"]');
      await fits(page, 'WeChat: ' + width);
      await page.click('[data-mode="import"]');
      await fits(page, 'Import: ' + width);
      await page.click('[data-platform="QQ"]');
      await page.click('[data-mode="direct"]');
    }
    await page.click('#tab-screenshots');
    await page.click('#shot-help');
    assert.equal(await page.evaluate(() => document.activeElement.id), 'help-screenshots');
    await page.click('#mobile-logs');
    await page.waitForSelector('#logs-dialog[open]');
    await page.keyboard.press('Escape');
    await page.goto(url.href + '?fresh=1#open-report');
    await page.waitForSelector('#print-report');
    assert.deepEqual(errors, []);
    console.log(
      'PASS: local demo, reports, preview consent reset, help, dark mode, eight viewport sizes, no external requests',
    );
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
