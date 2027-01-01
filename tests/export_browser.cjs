// Optional. Use an isolated app.py --no-browser session, as for ui_browser.cjs.
// The service must share a filesystem with Node. Only synthetic files are opened.
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const os = require('node:os');
const { chromium } = require('playwright');
const url = new URL(process.argv[2]);
assert.equal(url.hostname, '127.0.0.1');
const out = process.env.CHATARCHIVE_SCREENSHOTS;
(async () => {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'archive-ui-'));
  const p = await browser.newPage({ viewport: { width: 1230, height: 850 }, reducedMotion: 'reduce' });
  const errors = [];
  p.on('pageerror', e => errors.push(e.message));
  await p.context().route('**/*', route => {
    const { protocol, origin } = new URL(route.request().url());
    if (protocol === 'data:' || origin === url.origin) return route.continue();
    errors.push('unexpected origin');
    return route.abort();
  });
  const snap = async (name, selector) => {
    if (out) await p.locator(selector).screenshot({ path: path.join(out, name + '.png') });
  };
  const checkSize = async () => {
    assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    assert.ok(await p.evaluate(() => [...document.querySelectorAll('dialog[open]')].every(d => d.scrollWidth <= d.clientWidth + 1)));
  };
  const start = async (platform, count) => {
    const [response] = await Promise.all([p.waitForResponse(url.origin + '/api/start'), p.click('#start')]);
    assert.ok(response.ok(), await response.text());
    const data = response.request().postDataJSON();
    assert.equal(data.platform, platform);
    assert.equal(data.mode, 'import');
    assert.ok(!('token' in data));
    await p.waitForFunction(([name, n]) => state.status === 'complete' && !state.busy &&
      state.summary?.platform === name && state.messageCount === n, [platform, count]);
    assert.deepEqual(data.reportFlow, {mode:'local', includeGroups:true, relationship:platform === 'QQ' ? 'colleague' : 'parent_child'});
    if (platform === 'QQ') {
      assert.equal(await p.evaluate(() => state.analysisResult), false);
      await p.waitForSelector('#flow-identity');
      await snap('flow-identity', '#flow-card');
      await p.setViewportSize({ width: 320, height: 568 });
      await checkSize();
      await p.reload();
      await p.waitForSelector('#flow-people button');
      const [resume] = await Promise.all([
        p.waitForResponse(url.origin + '/api/report-flow/resume'), p.locator('#flow-people button').nth(1).click()
      ]);
      assert.ok(resume.ok(), await resume.text());
      await p.waitForFunction(() => state.reportFlow?.phase === 'complete' && !state.busy);
      await checkSize();
      await p.setViewportSize({ width: 1230, height: 850 });
    }
    assert.equal(await p.evaluate(() => state.reportFlow.phase), 'complete');
    assert.equal(await p.evaluate(() => state.analysisSummary.mode), 'local');
    const label = platform === 'QQ' ? '同事' : '亲子';
    assert.equal(await p.evaluate(() => state.analysisSummary.relationshipLabel), label);
    await snap(platform + '-auto-report', '#flow-card');
    const [report] = await Promise.all([p.waitForEvent('popup'), p.click('#flow-open')]);
    await report.waitForSelector('#print-report');
    assert.ok((await report.locator('body').innerText()).includes(label));
    await report.close();
    const actual = await p.evaluate(() => state.analysisArchive);
    assert.equal(path.resolve(await fs.realpath(path.dirname(actual))), path.resolve(await fs.realpath(dir)));
    for (const fmt of ['txt', 'csv']) {
      const [response] = await Promise.all([p.waitForResponse(url.origin + '/api/archive/save-text'), p.click('#save-' + fmt)]);
      assert.ok(response.ok(), await response.text());
      const saved = await response.json();
      assert.equal(saved.count, count);
      const copy = await fs.readFile(path.join(actual, saved.filename), 'utf8');
      assert.ok(copy.includes('你好'));
    }
    return data;
  };
  try {
    p.setDefaultTimeout(6500);
    const qq = path.join(dir, 'quick.json');
    const wx = path.join(dir, '聊天记录.txt');
    const rows = ['你好', '谢谢你', '周末一起去公园吗？', '好啊'].map((text, i) => ({
      id: String(i), timestamp: 1790820000 + i * 100, sender: { uid: 'id' + (i % 2), name: '测试' + (i % 2) },
      content: { elements: [{ type: 'text', data: { text } }] },
    }));
    await fs.writeFile(qq, JSON.stringify({ chatInfo: { type: 'private' }, messages: rows }));
    await fs.writeFile(wx, '·小禾\n2026年10月8日 08:30\n你好\n\n·阿岚\n2026年10月8日 09:00\n谢谢你\n\n·小禾\n2026年10月8日 09:10\n晚点见');
    await p.goto(url.origin + '/#help');
    await p.waitForFunction(() => document.querySelector('#app-version').textContent.startsWith('v'));
    await p.click('#tour-replay');
    await p.click('#tour-export');
    await snap('qq-routes', '#export-chooser');
    await p.click('#route-qq-connect');
    assert.ok(await p.isVisible('#connect'));
    await p.check('#qq-messages-only');
    assert.equal(await p.evaluate(() => payload().messagesOnly), true);
    assert.ok(await p.isHidden('#voice-hint'));
    await p.click('#export-guide');
    await p.click('#route-qq-file');
    await p.fill('#source', qq);
    await p.fill('#output', dir);
    await p.selectOption('#flow-role', 'colleague');
    await snap('flow-ready', '#flow-card');
    assert.equal((await start('QQ', 4)).media, '');
    await p.click('#flow-ai');
    await p.waitForSelector('#analysis-loaded');
    assert.equal(await p.inputValue('#analysis-role'), 'colleague');
    assert.match(await p.textContent('#analysis-self option:checked'), /测试1/);
    assert.ok(await p.isVisible('#analysis-ai-settings'));
    assert.ok(await p.isHidden('#analysis-preview'));
    await p.click('#nav-help');
    await p.click('#tour-replay');
    await p.click('#tour-wechat');
    await snap('wechat-routes', '#export-chooser');
    await p.setViewportSize({ width: 320, height: 568 });
    await checkSize();
    await p.click('#route-wechat-file');
    assert.equal(await p.inputValue('#source'), '');
    await p.fill('#source', wx);
    await p.fill('#output', dir);
    await p.selectOption('#flow-role', 'parent_child');
    const [names] = await Promise.all([p.waitForResponse(url.origin + '/api/wechat/participants'), p.click('#start')]);
    assert.ok(names.ok());
    await p.waitForSelector('#wechat-identities');
    await p.check('#wechat-self-1');
    await p.check('#wechat-private');
    await p.check('#wechat-group');
    assert.ok(await p.isHidden('#wechat-identities'));
    assert.ok(await p.isHidden('#flow-lens'));
    assert.ok(!await p.isChecked('#wechat-private'));
    await p.uncheck('#wechat-group');
    await p.check('#wechat-self-2');
    assert.ok(!(await p.isChecked('#wechat-private')));
    await p.check('#wechat-private');
    await checkSize();
    await p.setViewportSize({ width: 1230, height: 850 });
    await snap('wechat-identity', '#wechat-identity');
    assert.equal(await p.inputValue('#flow-role'), 'parent_child');
    const payload = await start('WeChat', 3);
    assert.equal(payload.confirmedSelf.name, '阿岚');
    await p.click('#flow-adjust');
    await p.waitForSelector('#analysis-loaded');
    assert.match(await p.textContent('#analysis-self option:checked'), /阿岚/);
    assert.equal(await p.inputValue('#analysis-role'), 'parent_child');
    await p.selectOption('#analysis-role', 'classmate');
    const route = url.origin + '/api/analysis/start';
    let release, entered;
    const held = new Promise(resolve => { release = resolve; });
    const requested = new Promise(resolve => { entered = resolve; });
    await p.route(route, async request => {
      entered();
      await held;
      await request.continue();
    }, {times:1});
    const response = p.waitForResponse(route);
    await p.click('#analysis-prepare');
    await requested;
    try {
      for (const id of ['analysis-open-report', 'analysis-folder', 'analysis-evidence', 'open-archive'])
        assert.ok(await p.isDisabled('#' + id), id);
    } finally {
      release();
    }
    const started = await response;
    assert.ok(started.ok(), await started.text());
    await p.waitForSelector('#analysis-open-report:enabled');
    assert.match(await p.textContent('#analysis-report-meta'), /3 条消息/);
    assert.match(await p.textContent('#analysis-report-meta'), /同学/);
    await p.waitForFunction(() => !state.busy && state.analysisSummary?.relationshipLabel === '同学');
    assert.deepEqual(errors, []);
    console.log('PASS: both export routes, QQ resume after reload, automatic WeChat report, TXT/CSV, narrow layout, role change and AI handoff');
  } finally {
    await browser.close();
    await fs.rm(dir, { recursive: true, force: true });
  }
})().catch(e => { console.error(e); process.exitCode = 1; });
