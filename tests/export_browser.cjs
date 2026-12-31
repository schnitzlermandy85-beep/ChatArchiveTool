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
    assert.equal(await p.evaluate(() => state.analysisResult), false);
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
    assert.equal((await start('QQ', 4)).media, '');
    await p.click('#nav-help');
    await p.click('#tour-replay');
    await p.click('#tour-wechat');
    await snap('wechat-routes', '#export-chooser');
    await p.setViewportSize({ width: 320, height: 568 });
    await checkSize();
    await p.click('#route-wechat-file');
    assert.equal(await p.inputValue('#source'), '');
    await p.fill('#source', wx);
    await p.click('#wechat-participants');
    await p.waitForSelector('#wechat-identities');
    await p.check('#wechat-self-1');
    await p.check('#wechat-private');
    await p.check('#wechat-self-2');
    assert.ok(!(await p.isChecked('#wechat-private')));
    await p.check('#wechat-private');
    await checkSize();
    await p.setViewportSize({ width: 1230, height: 850 });
    await snap('wechat-identity', '#wechat-identity');
    const payload = await start('WeChat', 3);
    assert.equal(payload.confirmedSelf.name, '阿岚');
    await p.click('#analyze-export');
    await p.waitForSelector('#analysis-loaded');
    assert.match(await p.textContent('#analysis-self option:checked'), /阿岚/);
    const [started] = await Promise.all([p.waitForResponse(url.origin + '/api/analysis/start'), p.click('#analysis-prepare')]);
    assert.ok(started.ok(), await started.text());
    await p.waitForSelector('#analysis-open-report:enabled');
    assert.match(await p.textContent('#analysis-report-meta'), /3 条消息/);
    assert.deepEqual(errors, []);
    console.log('PASS: both export routes, QQ without media, WeChat private identity, TXT/CSV, narrow layout, offline analysis');
  } finally {
    await browser.close();
    await fs.rm(dir, { recursive: true, force: true });
  }
})().catch(e => { console.error(e); process.exitCode = 1; });
