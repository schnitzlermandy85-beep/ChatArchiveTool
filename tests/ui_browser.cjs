// Optional integration check: PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH can select a local Chromium.
// Start app.py --no-browser with a temporary CHATARCHIVE_DATA_DIR and pass its loopback URL.
const assert = require('node:assert/strict');
const { readFile } = require('node:fs/promises');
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
async function tourStep(page, number) {
  const dialog = page.locator(`#onboarding[open][data-step="${number}"]`);
  await dialog.waitFor();
  assert.ok(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth + 1), 'Tour overflows at step ' + number);
  await save(page, 'onboarding' + number);
}
async function firstVisit(page) {
  // Isolate only the first config read. The preference write and the reload
  // both use the real test server, even when rerunning with the same data dir.
  const configURL = new URL('/api/config', url).href;
  await page.route('**/api/config', async (route) => {
    if (route.request().url() !== configURL) return route.fallback();
    const response = await route.fetch({ maxRedirects: 0 });
    const config = await response.json();
    if (config.onboardingSeen === true) {
      const headers = response.headers();
      delete headers['content-length']; // Let Playwright recalculate for the changed JSON.
      return route.fulfill({ response, headers, json: { ...config, onboardingSeen: false } });
    }
    return route.fulfill({ response });
  }, { times: 1 });
  await page.goto(url.href);
  assert.ok(await page.evaluate(() => matchMedia('(prefers-reduced-motion: reduce)').matches));
  await tourStep(page, 1);
  assert.ok(await page.isHidden('#tour-repeat'));
  assert.equal(await page.locator('#tour-source').evaluate(el => el.getAnimations({ subtree: true }).length), 0);
  await page.click('#tour-next');
  await page.waitForSelector('#onboarding[open][data-step="2"]');
  await page.click('#tour-back');
  await page.waitForSelector('#onboarding[open][data-step="1"]');
  const [finish] = await Promise.all([
    page.waitForResponse(new URL('/api/onboarding/finish', url).href),
    page.click('#tour-skip'),
  ]);
  assert.equal(finish.request().method(), 'POST');
  assert.deepEqual(finish.request().postDataJSON(), {});
  assert.ok(finish.ok());
  await page.waitForSelector('#onboarding[open]', { state: 'detached' });
  const [config] = await Promise.all([page.waitForResponse(configURL), page.reload()]);
  assert.equal((await config.json()).onboardingSeen, true);
  await page.waitForSelector('#try-demo');
  // The dialog is initialized only after the first status poll renders.
  await page.waitForFunction(() => !document.getElementById('app-version').textContent.startsWith('连接中'));
  assert.equal(await page.locator('#onboarding[open]').count(), 0);
}
async function checkTourLayout(page) {
  const original = page.viewportSize();
  const draft = 'example-draft.jsonl';
  await page.fill('#analysis-archive', draft);
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await page.click('#nav-help');
  await page.click('#tour-replay');
  const motion = () => page.locator('#tour-source').evaluate(el =>
    el.getAnimations({ subtree: true }).find(a => a.animationName === 'tour-click')?.playState);
  assert.equal(await motion(), 'running');
  await page.locator('#tour-source').evaluate(el => el.getAnimations({ subtree: true }).forEach(a => a.finish()));
  await page.click('#tour-repeat');
  assert.equal(await motion(), 'running');
  for (const step of [1, 2, 3]) {
    if (step > 1) await page.click('#tour-next');
    await page.locator('.tour-stage').evaluate(el => el.getAnimations({ subtree: true }).forEach(a => a.finish()));
    for (const [width, height] of [[320, 568], [390, 844], [400, 420], [660, 370], [812, 375]]) {
      await page.setViewportSize({ width, height });
      const layout = await page.locator('#onboarding[open]').evaluate(el => {
        const stage = el.querySelector('.tour-stage');
        const mini = el.querySelector('.tour-mini');
        return {
          fits: el.scrollWidth <= el.clientWidth + 1 && el.getBoundingClientRect().height <= innerHeight,
          choicesFit: mini.offsetHeight <= stage.offsetHeight,
        };
      });
      assert.ok(layout.fits && layout.choicesFit, 'Tour layout at ' + width + ' × ' + height + ', step ' + step);
      if (out && (width === 390 || width === 660)) await save(page, 'tour-dark-' + width + '-' + step);
    }
    await page.setViewportSize(original);
    if (step === 2) await page.selectOption('#tour-self', 'other');
  }
  page.once('dialog', d => d.dismiss());
  await page.click('#tour-demo');
  assert.ok(await page.isVisible('#onboarding[open]'));
  await page.keyboard.press('Escape');
  await page.waitForSelector('#onboarding[open]', { state: 'detached' });
  assert.equal(await page.inputValue('#analysis-archive'), draft);
  await page.click('#nav-analysis');
  page.once('dialog', d => d.dismiss());
  await page.click('#try-demo');
  assert.equal(await page.inputValue('#analysis-archive'), draft);
  await page.fill('#analysis-archive', '');
  await page.emulateMedia({ reducedMotion: 'reduce' });
}
async function runDemo(page, action, relationship, label) {
  // Waiting for a new analysis prevents a previous run's summary from
  // satisfying the result checks when the same server is used repeatedly.
  const [prepare, start] = await Promise.all([
    page.waitForResponse(new URL('/api/analysis/prepare', url).href),
    page.waitForResponse(new URL('/api/analysis/start', url).href),
    page.click(action),
  ]);
  assert.ok(prepare.ok() && start.ok(), 'Local demo failed to start');
  const request = prepare.request().postDataJSON();
  assert.equal(request.relationship, relationship);
  assert.equal(request.mode, 'local');
  assert.equal(start.request().postDataJSON().mode, 'local');
  await page.locator('#analysis-report-meta').filter({ hasText: label }).waitFor();
  await page.waitForSelector('#expression-summary');
}
async function replayTour(page) {
  await page.click('#nav-help');
  await page.click('#tour-replay');
  await page.waitForSelector('#onboarding[open][data-step="1"]');
  await page.click('#tour-next');
  await page.waitForSelector('#onboarding[open][data-step="2"]');
  assert.equal(await page.inputValue('#tour-self'), 'self');
  await page.selectOption('#tour-self', 'other');
  const family = 'input[name="tour-relationship"][value="family"]';
  await page.click('label:has(' + family + ')');
  assert.ok(await page.isChecked(family));
  assert.equal(await page.inputValue('#tour-role'), 'family');
  assert.equal(await page.locator('#tour-role option').count(), 12);
  await page.selectOption('#tour-role', 'mentor');
  await tourStep(page, 2);
  await page.click('#tour-next');
  await tourStep(page, 3);
  await runDemo(page, '#tour-demo', 'mentor', '师生');
  assert.equal(await page.inputValue('#analysis-role'), 'mentor');
  await page.waitForSelector('#onboarding[open]', { state: 'detached' });
  assert.equal(await page.inputValue('#analysis-self'), 'demo-other');
  await page.click('#demo-own');
  assert.equal(await page.inputValue('#analysis-archive'), '');
  assert.ok(await page.isDisabled('#analysis-self'));
  assert.ok(await page.isHidden('#demo-own'));
  await page.click('label:has(input[name="relationship"][value="friend"])');
}
async function downloadFrom(report, selector) {
  const [download] = await Promise.all([report.waitForEvent('download'), report.click(selector)]);
  const bytes = await readFile(await download.path());
  return { name: download.suggestedFilename(), text: new TextDecoder('utf-8', { fatal: true }).decode(bytes) };
}
async function checkMethodFigure(report) {
  const original = '#method-figure svg#method-svg';
  const dialog = '#method-dialog[open]';
  await report.waitForSelector(original);
  await report.click('#method-tools');
  await report.waitForSelector(dialog);
  await save(report, 'paperbanana');
  const svg = await downloadFrom(report, '#method-download');
  assert.match(svg.name, /\.svg$/i);
  assert.ok(await report.evaluate((text) => {
    const root = new DOMParser().parseFromString(text, 'image/svg+xml').documentElement;
    return root.localName === 'svg' && root.namespaceURI === 'http://www.w3.org/2000/svg';
  }, svg.text));
  const prompt = await downloadFrom(report, '#method-export');
  assert.equal(prompt.name, 'paperbanana-method.txt');
  assert.match(prompt.text, /脱敏/);
  assert.doesNotMatch(prompt.text, /1,?724|合成参与者|\d{4}[-./年]\d{1,2}|(?:file:\/\/|\/(?:Users|home|private|tmp)\/|[A-Za-z]:\\)|messages\.jsonl/i);

  // A PNG extension and MIME type alone must not be enough to apply an image.
  await report.setInputFiles('#method-import', {
    name: 'broken.png', mimeType: 'image/png', buffer: Buffer.from('not a PNG'),
  });
  await report.waitForSelector('#method-error');
  assert.ok((await report.textContent('#method-error')).trim());
  assert.ok(await report.isDisabled('#method-apply'));
  assert.ok(await report.isHidden('#method-custom'));
  const png = await report.evaluate(() => {
    const canvas = document.createElement('canvas');
    canvas.width = 840;
    canvas.height = 360;
    const context = canvas.getContext('2d');
    context.fillStyle = '#176a5f';
    context.fillRect(0, 0, canvas.width, canvas.height);
    return canvas.toDataURL('image/png').split(',')[1];
  });
  await report.setInputFiles('#method-import', {
    name: 'diagram.png', mimeType: 'image/png', buffer: Buffer.from(png, 'base64'),
  });
  await report.waitForSelector('img#method-preview');
  assert.ok(await report.isHidden('#method-custom'));
  await report.click('#method-apply');
  await report.waitForSelector(dialog, { state: 'hidden' });
  await report.waitForSelector('img#method-custom');
  assert.ok(await report.isHidden(original));
  assert.deepEqual(await report.locator('#method-custom').evaluate(async (img) => {
    await img.decode();
    return [img.naturalWidth, img.naturalHeight];
  }), [840, 360]);
  const illustrated = await downloadFrom(report, '#method-save');
  assert.equal(illustrated.name, 'report-illustrated.html');
  assert.ok(!illustrated.text.includes('diagram.png'));
  const copy = await report.context().newPage();
  await copy.setContent(illustrated.text);
  await copy.waitForSelector('#method-custom');
  assert.ok(await copy.isHidden('#method-original'));
  assert.equal(await copy.locator('#method-custom').evaluate(img => img.naturalWidth), 840);
  assert.equal(await copy.locator('#figure-3').textContent(), await report.locator('#figure-3').textContent());
  await copy.click('#method-tools');
  await copy.click('#method-reset');
  await copy.waitForSelector(original);
  await copy.close();
  await report.click('#method-tools');
  await report.click('#method-reset');
  await report.waitForSelector(dialog, { state: 'hidden' });
  await report.waitForSelector(original);
  assert.ok(await report.isHidden('#method-custom'));
}
(async () => {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
  try {
    const context = await browser.newContext({
      viewport: { width: 1366, height: 900 },
      reducedMotion: 'reduce',
      colorScheme: 'light',
    });
    const page = await context.newPage();
    page.setDefaultTimeout(5500);
    const errors = [];
    page.on('pageerror', (e) => {
      console.error(e);
      errors.push(e.message);
    });
    await page.context().route('**/*', (route) => {
      const resource = new URL(route.request().url());
      if (resource.protocol !== 'data:' && resource.origin !== url.origin) {
        errors.push('Unexpected origin');
        return route.abort();
      }
      return route.continue();
    });
    await firstVisit(page);
    await save(page, 'export');
    await page.click('#nav-analysis');
    await save(page, 'analysis');
    await page.click('#theme');
    await save(page, 'dark');
    await checkTourLayout(page);
    await page.click('#theme');
    await replayTour(page);
    await runDemo(page, '#try-demo', 'friend', '朋友');
    assert.equal(await page.inputValue('#analysis-self'), 'demo-self');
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
    report.setDefaultTimeout(5500);
    report.on('pageerror', (e) => errors.push(e.message));
    await report.waitForSelector('#print-report');
    assert.ok((await report.locator('body').innerText()).includes('示例'));
    if (out)
      await report.pdf({
        path: path.join(out, 'example.pdf'),
        preferCSSPageSize: true,
        printBackground: true,
      });
    await save(report, 'paper');
    await checkMethodFigure(report);
    await page.click('[data-analysis-mode="ai"]');
    await page.fill('#analysis-model', 'mock');
    await page.fill('#analysis-endpoint', 'http://127.0.0.1:8000/v1');
    await page.click('[data-focus="repair"]');
    await page.click('#analysis-prepare');
    await page.waitForSelector('#analysis-consent');
    assert.ok(await page.isDisabled('#analysis-ai-start'));
    await page.check('#analysis-consent');
    assert.ok(await page.isEnabled('#analysis-ai-start'));
    await page.selectOption('#analysis-role', 'client');
    assert.ok(await page.isHidden('#analysis-preview'));
    assert.ok(!(await page.isChecked('#analysis-consent')));
    await page.click('#analysis-prepare');
    await page.waitForSelector('#analysis-consent');
    await page.check('#analysis-consent');
    await page.selectOption('#analysis-role', 'dating');
    assert.ok(await page.isHidden('#analysis-preview'));
    assert.ok(!(await page.isChecked('#analysis-consent')));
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
      if (width === 320 || width === 390) {
        await report.click('#method-tools');
        await report.click('#method-dialog summary');
        assert.ok(await report.locator('#method-dialog').evaluate(el => el.scrollWidth <= el.clientWidth + 1));
        await report.keyboard.press('Escape');
      }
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
      'PASS: first-run tour, persisted skip and replay, mentor and friend demos, method SVG, PaperBanana export/import/reset, preview consent reset, help, dark mode, eight viewport sizes, no external requests',
    );
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
