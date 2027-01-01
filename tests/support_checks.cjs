// Use the page of a synthetic Mac session, after the fixture's not_running
// response. Never touch a person's clipboard, window, environment or logs.
const assert = require('node:assert/strict');
const path = require('node:path');

module.exports = async function checkSupport(page, out) {
  const requests = [];
  const count = request => {
    const route = new URL(request.url()).pathname;
    if (route !== '/api/state' && route !== '/api/pending') requests.push(route);
  };
  page.on('request', count);
  const original = page.viewportSize();
  try {
    await page.evaluate(() => {
      window.copies = [];
      Object.defineProperty(navigator,'clipboard',{configurable:true, value:{
        writeText: async text => window.copies.push(text),
      }});
      document.getElementById('analysis-key').value = 'PRIVATE_CREDENTIAL';
    });
    await page.click('#nav-help');
    await page.click('#support-open');
    const read = () => page.inputValue('#support-preview');
    const text = await read();
    assert.match(text,/ChatArchiveTool v[0-9]+\.[0-9]+\.[0-9]+/);
    assert.match(text,/客户端未打开 \(not_running\)/);
    assert.doesNotMatch(text,/PRIVATE_|MacChatTest|小禾|127\.0\.0\.1/);
    assert.ok(await page.isVisible('#support-tip'));
    if (out) await page.locator('#support-dialog').screenshot({path:path.join(out,'support.png')});
    const arbitrary = await page.evaluate(() => {
      const hidden = '/Users/PRIVATE_NAME/PRIVATE_CHAT.txt';
      const config = {appVersion:hidden,desktopOS:'__proto__',token:hidden,output:hidden,
        address:'http://127.0.0.1',macSessions:hidden, screenshotAvailable:hidden, voiceAvailable:hidden};
      const current = {status:hidden, operation:'toString',stage:hidden, logs:[hidden], summary:{name:hidden}};
      return supportSnapshot(config,current).text;
    });
    assert.doesNotMatch(arbitrary,/PRIVATE_|Users|127\.0\.0\.1|__proto__|toString/);
    assert.match(arbitrary,/版本未知/);
    const windowIssue = await page.evaluate(() => {
      rememberSessionIssue('ambiguous_window');
      const snapshot = supportSnapshot({}, {});
      rememberSessionIssue('not_running');
      return snapshot;
    });
    assert.match(windowIssue.tip,/只保留客户端主窗口/);
    assert.match(windowIssue.text,/无法核对原窗口/);
    assert.equal(await page.evaluate(()=>window.copies.length),0);
    await page.click('#support-copy');
    await page.getByText('已复制到剪贴板',{exact:true}).waitFor();
    assert.deepEqual(await page.evaluate(()=>window.copies),[text]);
    await page.click('#support-refresh');
    assert.equal(await read(), text);
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>!document.getElementById('support-preview').value);
    await page.click('#nav-logs');
    await page.click('#support-logs');
    await page.setViewportSize({width:320,height:568});
    await page.emulateMedia({colorScheme:'dark'});
    assert.ok(await page.locator('#support-dialog').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    await page.evaluate(()=>{navigator.clipboard.writeText = async () => { throw new Error('denied'); };});
    await page.click('#support-copy');
    await page.getByText(/请手动复制/).waitFor();
    assert.ok(await page.locator('#support-preview').evaluate(
      el=>document.activeElement===el && el.selectionStart===0 && el.selectionEnd===el.value.length));
    await page.click('#support-close');
    assert.ok(await page.isVisible('#logs-dialog'));
    await page.keyboard.press('Escape');
    assert.ok(await page.isHidden('#logs-dialog'));
    assert.deepEqual(requests,[]);
  } finally {
    page.off('request',count);
    await page.setViewportSize(original);
    await page.emulateMedia({colorScheme:'light'});
    await page.evaluate(()=>{
      document.getElementById('analysis-key').value = '';
      delete navigator.clipboard;
      delete window.copies;
    });
    await page.click('#nav-export');
  }
};
