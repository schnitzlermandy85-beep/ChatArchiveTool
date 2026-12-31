// Run with Playwright and an optional PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH.
// Synthetic excerpts only. No real archive, local server or network is needed.
const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require('playwright');
const asset = (name) => path.join(__dirname, '..', 'web', name);

async function run() {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
  try {
    const page = await browser.newPage({ reducedMotion: 'reduce' });
    page.setDefaultTimeout(3500);
    const errors = [];
    page.on('pageerror', (error) => errors.push(error.message));
    await page.setContent('<html lang="zh-CN"><body><button id="open">查看依据</button></body></html>');
    for (const file of ['style.css', 'evidence.css']) await page.addStyleTag({ path: asset(file) });
    await page.addScriptTag({ path: asset('evidence.js') });
    await page.evaluate(() => {
      window.$ = (id) => document.getElementById(id);
      window.state = { evidenceId: 'session-only', evidenceAvailable: true };
      window.calls = [];
      window.toast = (message) => (window.notice = message);
      const fake = {
        groups: [
          { kind: 'finding', number: '3.1', title: '任务交接与分工', total: 2,
            anchors: [{ at: 1, start: 0, end: 2 }, { at: 4, start: 3, end: 4 }] },
          { kind: 'portrait', number: '4.2', title: '对方的表达', total: 1, anchors: [{ at: 2, start: 1, end: 2 }] },
        ],
        messages: ['明天方便交接吗？', '可以，资料整理完后发给你。', '我负责核对表格。', '',
          '<img src=x onerror=alert(1)>' + 'W'.repeat(320)].map((text, i) => ({
            speaker: i % 2 ? '本人' : '对方', time: '2026-12-31 11:0' + i, text, clipped: i === 4, mediaOnly: !text,
          })),
        minutePrecision: true,
      };
      window.api = (route, body) => {
        calls.push([route, body]);
        if (window.deferRequest) return new Promise((resolve) => (window.reply = () => resolve(fake)));
        return Promise.resolve(fake);
      };
      $('open').onclick = openEvidence;
    });
    assert.deepEqual(await page.evaluate(() => calls), []);
    const dialog = page.locator('#evidence-dialog');
    const selected = page.locator('#evidence-messages li[aria-current]');
    for (const [width, height] of [[1100, 770], [390, 844], [320, 568], [680, 340]]) {
      await page.setViewportSize({ width, height });
      await page.evaluate((dark) => (document.documentElement.dataset.theme = dark ? 'dark' : 'light'), width < 500);
      await page.click('#open');
      await selected.waitFor();
      assert.match(await selected.textContent(), /资料整理完/);
      assert.equal(await page.locator('#evidence-prev').isDisabled(), true);
      if (process.env.CHATARCHIVE_SCREENSHOTS) {
        await page.screenshot({ path: path.join(process.env.CHATARCHIVE_SCREENSHOTS, 'evidence-' + width + '.png') });
      }
      await page.click('#evidence-next');
      assert.match(await selected.textContent(), /<img src=x/);
      assert.equal(await dialog.locator('img').count(), 0);
      assert.equal(await page.locator('#evidence-next').isDisabled(), true);
      assert.ok(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
      assert.ok(await page.locator('#evidence-messages').evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
      await page.selectOption('#evidence-group', '1');
      assert.match(await selected.textContent(), /我负责核对表格/);
      await page.keyboard.press('Escape');
      await dialog.waitFor({ state: 'detached' });
      assert.doesNotMatch(await page.content(), /资料整理完/);
    }
    await page.click('#open');
    await selected.waitFor();
    await page.evaluate(() => (state.evidenceId = 'replacement'));
    await dialog.waitFor({ state: 'detached' });
    await page.evaluate(() => {
      state.evidenceId = 'session-only';
      window.deferRequest = true;
    });
    await page.click('#open');
    await page.click('#evidence-close');
    await page.evaluate(() => reply());
    assert.equal(await dialog.count(), 0);
    assert.doesNotMatch(await page.content(), /资料整理完/);
    assert.equal(page.url(), 'about:blank');
    for (const request of await page.evaluate(() => calls)) {
      assert.deepEqual(request, ['analysis/evidence', { id: 'session-only' }]);
    }
    assert.deepEqual(errors, []);
    console.log('PASS: evidence context, mobile/dark layouts, safe text, close, stale and late responses');
  } finally {
    await browser.close();
  }
}
run().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
