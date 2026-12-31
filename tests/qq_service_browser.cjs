// node tests/qq_service_browser.cjs (with Playwright and Chromium). No app URL or QQ account required.
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const readline = require('node:readline');
const { chromium } = require('playwright');

(async () => {
  const home = await fs.realpath(await fs.mkdtemp(path.join(os.tmpdir(), 'chatarchive-qq-browser-')));
  const data = path.join(home, 'app-data');
  const env = {
    HOME: home, USERPROFILE: home, TMPDIR: home, TEMP: home, TMP: home,
    PATH: process.env.PATH, LANG: 'en_US.UTF-8', CHATARCHIVE_DATA_DIR: data,
  };
  const command = process.env.PYTHON || path.resolve(__dirname, '../.venv/bin/python');
  const python = command.includes(path.sep) ? path.resolve(command) : command;
  const fixture = spawn(python, ['-I', '-B', '-u', path.join(__dirname, 'qq_service_fixture.py')], {
    env, cwd: home, stdio: ['pipe', 'pipe', 'inherit'],
  });
  const exited = once(fixture, 'exit');
  const lines = readline.createInterface({ input: fixture.stdout });
  let browser;
  const errors = [];
  try {
    const [line] = await Promise.race([once(lines, 'line'), exited.then(() => {
      throw new Error('The isolated QQ test fixture exited before startup.');
    })]);
    const { app, qce, token } = JSON.parse(line);
    for (const port of [app, qce]) assert.ok(Number.isInteger(port) && port > 0 && port !== 40653);
    const origin = 'http://127.0.0.1:' + app;
    const address = 'http://127.0.0.1:' + qce;
    browser = await chromium.launch({ env, executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
    const page = await browser.newPage({ viewport: { width: 1230, height: 850 }, reducedMotion: 'reduce' });
    page.setDefaultTimeout(9000);
    page.context().on('page', popup => popup.on('pageerror', e => errors.push(e.message)));
    page.on('pageerror', e => errors.push(e.message));
    const starts = [];
    await page.context().route('**/*', route => {
      const request = route.request();
      const url = new URL(request.url());
      if (url.protocol === 'data:') return route.continue();
      if (url.origin === origin) {
        if (request.method() === 'GET') return route.continue();
        if (['/api/component', '/api/start'].includes(url.pathname)) {
          const body = request.postDataJSON();
          if (body.address === address && body.token === token && body.output === path.join(data, 'exports')) {
            if (url.pathname === '/api/component' && body.action === 'prepare-qq') return route.continue();
            if (url.pathname === '/api/start' && body.mode === 'direct' && body.platform === 'QQ' &&
                body.messagesOnly && !body.transcribe && body.reportFlow?.mode === 'local') {
              starts.push(body);
              return route.continue();
            }
          }
        }
      }
      errors.push('Blocked unexpected request to ' + url.pathname);
      return route.abort();
    });
    await page.goto(origin + '/#export');
    await page.waitForFunction(() => window.sessionPanel && !state.busy);
    await page.click('details:has(#qq-advanced) > summary');
    await page.fill('#address', address);
    await page.fill('#token', token);
    await page.click('details:has(#qq-advanced) > summary');
    await page.check('#qq-messages-only');
    const filter = name => page.click('[data-session-filter="' + name + '"]');
    const options = page.locator('#session-options [role="option"]');
    const connect = async () => {
      const [response] = await Promise.all([page.waitForResponse(origin + '/api/component'), page.click('#connect')]);
      assert.ok(response.ok(), await response.text());
      await page.waitForSelector('#session-menu:not([hidden])');
      assert.equal(await options.count(), 4);
      assert.equal(await page.evaluate(() => selectedSession), null);
      assert.ok(await page.isDisabled('#start'));
    };
    const pick = async () => {
      await filter('friend');
      await page.fill('#session-search', '同名好友');
      assert.equal(await options.count(), 2);
      await page.keyboard.press('ArrowDown');
      assert.match(await page.innerText('#session-options .is-current'), /4888/);
      await page.keyboard.press('Enter');
      assert.match(await page.textContent('#session-button'), /4888/);
      assert.ok(await page.isHidden('#session-menu'));
      assert.ok(await page.isEnabled('#start'));
      return page.evaluate(() => payload().sessionKey);
    };
    await connect();
    await filter('recent');
    assert.equal(await options.count(), 2);
    await filter('group');
    assert.deepEqual(await options.locator('.session-name').allTextContents(), ['合成测试群']);
    await filter('all');
    for (const [width, height] of [[320, 568], [390, 844], [812, 375], [1230, 850]]) {
      await page.setViewportSize({ width, height });
      assert.ok(await page.locator('#session-menu').evaluate(el =>
        el.scrollWidth <= el.clientWidth + 1 && document.documentElement.scrollWidth <= innerWidth + 1),
        'QQ menu overflows at width ' + width);
    }
    const first = await pick();
    assert.ok(first);
    await connect();
    const current = await pick();
    assert.ok(current && first !== current);
    assert.equal(starts.length, 0, 'Selecting a conversation must not start an export');
    await page.selectOption('#flow-role', 'colleague');
    await page.selectOption('#flow-self-role', 'manager');
    const [start] = await Promise.all([page.waitForResponse(origin + '/api/start'), page.click('#start')]);
    assert.ok(start.ok(), await start.text());
    assert.equal(starts.length, 1);
    assert.equal(starts[0].session, 0);
    assert.equal(starts[0].sessionKey, current);
    await page.waitForFunction(() => !state.busy && (state.reportFlow?.phase === 'complete' ||
      state.status === 'error' || state.reportFlow?.phase === 'identity'));
    const result = await page.evaluate(() => ({
      phase: state.reportFlow?.phase, stage: state.stage, mode: state.analysisSummary?.mode,
      count: state.analysisSummary?.messageCount, role: state.analysisSummary?.selfRoleLabel,
    }));
    assert.equal(result.phase, 'complete', result.stage);
    assert.equal(result.mode, 'local');
    assert.equal(result.count, 4);
    assert.equal(result.role, '上级');
    assert.match(await page.textContent('#flow-summary'), /同事.*上级.*4 条消息/);
    const [report] = await Promise.all([page.waitForEvent('popup'), page.click('#flow-open')]);
    await report.waitForSelector('#print-report');
    assert.match(await report.innerText('body'), /同事/);
    assert.equal(new URL(report.url()).origin, origin);
    assert.deepEqual(errors, []);
    console.log('PASS: isolated QCE HTTP, pagination, recent/group/friend filters, 4 screen sizes, keyboard, reconnect, explicit export, offline report');
  } finally {
    if (errors.length) console.error(errors);
    await browser?.close();
    fixture.stdin.end();
    await exited;
    await fs.rm(home, { recursive: true, force: true });
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
