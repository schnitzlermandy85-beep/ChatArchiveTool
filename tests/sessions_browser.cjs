// Launch an isolated Python app with a synthetic window. Never request OS permissions.
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const fs = require('node:fs/promises');
const { createInterface } = require('node:readline');
const path = require('node:path');
const { chromium } = require('playwright');
const out = process.env.CHATARCHIVE_SCREENSHOTS;
const steps = [];
const size = { width:1320, height:902 };

(async () => {
  const browser = await chromium.launch({ executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
  const child = spawn(process.env.PYTHON || 'python3', [path.join(__dirname,'sessions_fixture.py')],
    {stdio:['ignore','pipe','inherit']});
  const p = await browser.newPage({ viewport:size, reducedMotion:'reduce' });
  const errors = [];
  p.on('pageerror', e=>errors.push(e.message));
  p.setDefaultTimeout(8000);
  const frame = async (name,caption,selector,page=p) => {
    if (!out) return;
    await page.evaluate(()=>document.fonts.ready);
    const natural = selector ? await page.locator(selector).boundingBox() : null;
    await page.screenshot({path:path.join(out,name+'.png')});
    steps.push({name,caption,natural});
  };
  async function fits() {
    assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1 &&
      [...document.querySelectorAll('dialog[open]')].every(d=>d.scrollWidth<=d.clientWidth+1)));
  }
  let base;
  try {
    const line = await createInterface({input:child.stdout})[Symbol.asyncIterator]().next();
    const {origin,dir} = JSON.parse(line.value);
    base = origin;
    assert.equal(new URL(origin).hostname,'127.0.0.1');
    const folder = path.join(dir,'来源');
    await fs.mkdir(folder);
    const records = ['你好','你几点到？','下午两点','好的'].map((text,i)=>({
      id:String(i),timestamp:1790820000+i*100,sender:{uid:'id'+(i%2),name:['阿岚','小禾'][i%2]},
      content:{elements:[{type:'text',data:{text}}]},
    }));
    await fs.writeFile(path.join(folder,'工作交接.json'),JSON.stringify({chatInfo:{type:'private'},messages:records}));
    await fs.writeFile(path.join(folder,'聊天记录.txt'),'·小禾\n2026年10月8日 08:30\n你好\n\n·阿岚\n2026年10月8日 09:00\n下午见');
    await p.context().route('**/*',route=>{
      const req=route.request(), u=new URL(req.url());
      if(u.origin!==origin){errors.push('External request');return route.abort()}
      if(u.pathname==='/api/browse')return route.fulfill({json:{path:folder}});
      return route.continue();
    });
    await p.goto(origin);
    await p.click('#tour-wechat');
    await frame('routes','第一次使用，选择从当前微信窗口开始。','#route-wechat-visible');
    await p.click('#route-wechat-visible');
    await p.getByText('请先打开微信',{exact:false}).first().waitFor();
    await p.click('#sessions-retry');
    await p.waitForSelector('#sessions-request');
    await frame('permission','先登录电脑微信。仅在需要读取窗口时授权。','#sessions-request');
    await p.click('#sessions-request');
    await p.waitForSelector('#sessions-request',{state:'hidden'});
    await p.click('#sessions-retry');
    await p.waitForSelector('#sessions-items button');
    await frame('list','只列出客户端允许读取的会话。','#sessions-items');
    await p.getByRole('button',{name:/无可核对消息/}).click();
    await p.waitForSelector('#sessions-note.warning');
    assert.match(await p.textContent('#sessions-note'),/核对发送者/);
    await p.fill('#sessions-search','微信 私聊 小禾');
    await frame('search','按名称和类型查找。选中后，客户端会切到这段对话。','#sessions-search');
    await p.press('#sessions-search','Enter');
    await p.waitForSelector('#sessions-review');
    assert.equal(await p.isDisabled('#sessions-start'),true);
    await frame('counts','先看范围。这次只读到 16 条文字，另有 2 项跳过。','#sessions-coverage');
    await p.setViewportSize({width:320,height:568});
    await fits();
    await p.setViewportSize(size);
    await p.selectOption('#sessions-self','0');
    await frame('self','核对哪位是你。若是群聊，改选同一个群聊。','#sessions-identify');
    await p.selectOption('#client-role','colleague');
    await p.selectOption('#client-self-role','manager');
    assert.match(await p.textContent('#client-self-role-hint'),/我是上级/);
    await frame('role','选择同事和上级，报告会关注分工与交接。','#sessions-private');
    if(out)await p.locator('#sessions-dialog').screenshot({path:path.join(out,'mac-session.png')});
    await frame('confirm','确认后保存档案，离线分析会自动开始。','#sessions-start');
    await p.click('#sessions-start');
    await p.waitForSelector('#flow-open');
    await p.waitForFunction(()=>state.reportFlow?.phase==='complete' && state.summary?.historyCompleteness==='visible_messages_only');
    assert.match(await p.textContent('#flow-summary'),/上级/);
    await frame('done','生成后可直接打开报告，也能回看本机依据。','#flow-open');
    const [report]=await Promise.all([p.waitForEvent('popup'),p.click('#flow-open')]);
    await report.waitForSelector('#print-report');
    const body=await report.locator('body').innerText();
    assert.match(body,/可见/);
    assert.doesNotMatch(body,/阿岚|小禾/);
    await frame('report','报告注明采集范围，选段无法代表完整历史。',null,report);
    await frame('print','需要纸质版本时，打印并保存为 PDF。','#print-report',report);
    await report.close();
    if(out)await fs.writeFile(path.join(out,'steps.json'),JSON.stringify(steps));
    await p.click('[data-platform="QQ"]');
    await p.click('#client-list');
    await p.getByRole('button',{name:/读书分享会/}).click();
    await p.waitForSelector('#sessions-review');
    assert.ok(await p.isDisabled('#sessions-start'));
    await p.check('#sessions-group');
    await p.click('#sessions-start');
    await p.waitForFunction(()=>state.reportFlow?.phase==='complete' && state.reportFlow?.relationship==='group');
    assert.match(await p.textContent('#flow-summary'),/3 位发言者/);
    await p.click('#client-list');
    await p.waitForSelector('#sessions-items button');
    await p.keyboard.press('Escape');
    await p.click('#folder-list');
    await p.waitForSelector('#sessions-items button');
    assert.equal(await p.locator('#sessions-items button').count(),2);
    if(out)await p.screenshot({path:path.join(out,'folder.png')});
    await p.fill('#sessions-search','工作交接');
    await p.press('#sessions-search','Enter');
    await p.waitForFunction(()=>document.getElementById('source').value.endsWith('工作交接.json'));
    await p.click('#start');
    await p.waitForSelector('#flow-people button');
    await p.click('#pending-save');
    await p.waitForSelector('#pending-banner');
    await p.reload();
    await p.waitForSelector('#pending-restore');
    p.once('dialog',d=>d.accept());
    await p.click('#pending-restore');
    await p.waitForSelector('#pending-restore',{state:'hidden'});
    await p.locator('#flow-people button').first().click();
    await p.waitForFunction(()=>state.reportFlow?.phase==='complete' && state.messageCount===4);
    await p.waitForSelector('#pending-banner',{state:'hidden'});
    await fits();
    await p.click('[data-platform="QQ"]');
    await p.click('#client-list');
    await p.click('#sessions-shots'); await p.waitForSelector('#shot-capture');
    assert.equal(await p.inputValue('#shot-platform'),'QQ');
    await p.click('#shot-capture');
    await p.getByText(/未添加截图/).waitFor();
    assert.ok(await p.isHidden('#shot-review'));
    await p.click('#shot-capture');
    await p.waitForSelector('#shot-rows textarea');
    assert.equal(await p.locator('#shot-rows textarea').count(),2);
    await p.click('#shot-capture');
    await p.getByText(/未添加截图/).waitFor();
    assert.equal(await p.locator('#shot-rows textarea').count(),2);
    const dates=p.locator('#shot-rows [type="datetime-local"]');
    await dates.first().fill('2026-12-02T08:11');
    await dates.last().fill('2026-12-02T08:12');
    await p.check('#shot-confirm');
    await p.click('#shot-export');
    await p.waitForFunction(()=>state.reportFlow?.phase==='complete' && state.summary?.historyCompleteness==='screenshots_only');
    assert.equal(await p.evaluate(()=>state.summary.platform),'QQ');
    await p.click('#nav-screenshots');
    p.once('dialog',d=>d.accept());
    await p.click('#shot-discard');
    await p.waitForSelector('#shot-review',{state:'hidden'});
    assert.deepEqual(errors,[]);
    console.log('PASS: simulated Mac permissions, client selection, private + group reports, folder, saved identity, resume, reviewed selection OCR');
  } catch (e) {
    if(out)await p.screenshot({path:path.join(out,'failed.png')});
    console.error(errors);
    throw e;
  } finally {
    if(base)await p.evaluate(()=>api('shutdown',{})).catch(()=>{});
    await browser.close();
    if(child.exitCode===null)child.kill();
  }
})().catch(e=>{console.error(e);process.exitCode=1});
