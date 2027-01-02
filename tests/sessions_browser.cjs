// Launch an isolated Python app with a synthetic window. Never request OS permissions.
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const fs = require('node:fs/promises');
const { createInterface } = require('node:readline');
const path = require('node:path');
const { chromium } = require('playwright');
const screens = require('./screen_checks.cjs');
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
    const output = path.join(dir,'另选目录');
    const clientCalls = [], clearRequests = [];
    let directoryPicks = 0, starts = 0;
    p.on('request', req => {
      const u = new URL(req.url());
      if (u.origin !== origin || !u.pathname.startsWith('/api/sessions/')) return;
      clientCalls.push(u.pathname.split('/').pop());
      if (u.pathname === '/api/sessions/clear') clearRequests.push(req.postDataJSON());
    });
    await fs.mkdir(folder);
    const records = ['你好','你几点到？','下午两点','好的'].map((text,i)=>({
      id:String(i),timestamp:1790820000+i*100,sender:{uid:'id'+(i%2),name:['阿岚','小禾'][i%2]},
      content:{elements:[{type:'text',data:{text}}]},
    }));
    const first = path.join(folder, '01', '工作交接.json');
    const second = path.join(folder, '02', '工作交接.json');
    for (const [index, file] of [first, second].entries()) {
      await fs.mkdir(path.dirname(file));
      await fs.writeFile(file, JSON.stringify({chatInfo:{type:'private'}, messages:index ? records : records.slice(0,2)}));
      const modified = new Date(2026, 9 + index, 10, 15, 30);
      await fs.utimes(file, modified, modified);
    }
    await fs.writeFile(path.join(folder,'聊天记录.txt'),'·小禾\n2026年10月8日 08:30\n你好\n\n·阿岚\n2026年10月8日 09:00\n下午见');
    await p.context().route('**/*',route=>{
      const req=route.request(), u=new URL(req.url());
      if(u.origin!==origin){errors.push('External request');return route.abort()}
      if(u.pathname==='/api/start') starts++;
      if(u.pathname==='/api/browse'){
        const target=req.postDataJSON().category==='output'?output:(++directoryPicks === 1 ? folder : '');
        return route.fulfill({json:{path:target}});
      }
      return route.continue();
    });
    await p.goto(origin);
    await p.waitForSelector('#tour-wechat');
    assert.deepEqual(clientCalls, []);
    assert.ok(await p.isHidden('#connect'));
    assert.equal(await p.innerText('#tour-read-status'), '已选择');
    assert.ok(await p.isVisible('.tour-window-demo'));
    const animation = () => p.locator('.tour-window-demo').evaluate(el=>getComputedStyle(el).animationName);
    assert.equal(await animation(),'none');
    await p.setViewportSize({width:320,height:568});
    await fits();
    await p.emulateMedia({reducedMotion:'no-preference'});
    assert.equal(await animation(),'tour-arrive');
    await p.emulateMedia({reducedMotion:'reduce'});
    await p.setViewportSize(size);
    assert.deepEqual(clientCalls, []);
    await frame('routes','在新手教程里直接选微信或 QQ 会话。','#tour-wechat');
    await p.click('#tour-wechat');
    await p.getByText('请先打开微信',{exact:false}).first().waitFor();
    assert.deepEqual(clientCalls, ['status']);
    await p.keyboard.press('Escape');
    await p.waitForSelector('#client-wechat:enabled');
    await require('./support_checks.cjs')(p, out);
    assert.deepEqual(clientCalls, ['status']); // A status-only picker owns no listing.
    for (const width of [320,390,768,820,961,1100,1440]) {
      await p.setViewportSize({width,height:width===320?568:810});
      await p.emulateMedia({colorScheme:width%2?'dark':'light'});
      await fits();
      for (const selector of ['#client-wechat','#client-qq','#folder-list','#intake-start']) {
        const box = await p.locator(selector).boundingBox();
        assert.ok(box?.height >= 44 && box.x + box.width <= width);
      }
      assert.ok(await p.isHidden('#export-save-card'));
      assert.ok(await p.isHidden('#start'));
    }
    await p.setViewportSize(size);
    await p.emulateMedia({colorScheme:'light'});
    // A slow OS dialog must not let another entry replace the reviewed output.
    await p.click('#source-settings');
    const originalOutput = await p.inputValue('#output');
    let release;
    const pause = new Promise(resolve=>{release=resolve});
    await p.route('**/api/browse', async route=>{
      await pause;
      return route.fulfill({json:{path:output}});
    },{times:1});
    await Promise.all([p.waitForRequest(origin+'/api/browse'), p.click('[data-browse="output"]')]);
    assert.ok(await p.isDisabled('#intake-start'));
    assert.ok(await p.isDisabled('#source-back'));
    await p.click('#nav-analysis');
    release();
    await p.waitForFunction(()=>!workspaceBusy());
    assert.equal(await p.inputValue('#output'), originalOutput);
    await p.click('#nav-export');
    await p.click('#source-back');
    await p.click('#export-guide');
    await p.click('#guide-wechat');
    await p.click('#route-wechat-visible');
    await p.waitForSelector('#sessions-request');
    await frame('permission','先登录电脑微信。仅在需要读取窗口时授权。','#sessions-request');
    await p.click('#sessions-request');
    await p.waitForSelector('#sessions-request',{state:'hidden'});
    await p.click('#sessions-retry');
    await p.waitForSelector('#sessions-items button');
    await frame('list','只列出客户端允许读取的会话。','#sessions-items');
    await require('./current_session_checks.cjs')(p, {origin, size, fits, out, clientCalls});
    const beforeFilter = clientCalls.length;
    await p.click('[data-kind-filter="群聊"]');
    assert.equal(await p.locator('#sessions-items button').count(),1);
    await p.fill('#sessions-search','不存在');
    await p.click('#sessions-reset');
    await p.press('#sessions-search','ArrowDown');
    await p.keyboard.press('End');
    assert.match(await p.evaluate(()=>document.activeElement.textContent),/无可核对消息/);
    await p.keyboard.press('Home');
    await p.keyboard.press('ArrowUp');
    assert.equal(await p.evaluate(()=>document.activeElement.id),'sessions-search');
    assert.deepEqual(clientCalls.slice(beforeFilter),[]);
    await p.getByRole('button',{name:/无可核对消息/}).click();
    await p.waitForSelector('#sessions-note.warning');
    assert.match(await p.textContent('#sessions-note'),/核对发送者/);
    // Reject an unwanted selection without asking the client to enumerate again.
    await p.click('[data-kind-filter="私聊"]');
    await p.fill('#sessions-search','微信 私聊');
    await p.getByRole('button',{name:/周五交稿/}).click();
    await p.selectOption('#sessions-self','1');
    await p.selectOption('#client-role','colleague');
    await p.selectOption('#client-self-role','manager');
    const beforeBack = clientCalls.length;
    await p.setViewportSize({width:320,height:568});
    await fits();
    await p.click('#sessions-back');
    await p.waitForSelector('#sessions-choices');
    assert.deepEqual(clientCalls.slice(beforeBack),['discard']);
    assert.equal(await p.inputValue('#sessions-search'),'微信 私聊');
    assert.equal(await p.getAttribute('[data-kind-filter="私聊"]','aria-pressed'),'true');
    assert.ok(await p.locator('#sessions-search').evaluate(el=>document.activeElement===el));
    assert.equal(await p.textContent('#sessions-contact'),'');
    assert.equal(await p.locator('#sessions-self option').count(),0);
    assert.equal(await p.locator('#sessions-items button').count(),3);
    await fits();
    await p.setViewportSize(size);
    await p.fill('#sessions-search','微信 私聊 小禾');
    await p.click('#sessions-retry');
    await p.waitForSelector('#sessions-choices');
    assert.equal(await p.inputValue('#sessions-search'),'微信 私聊 小禾');
    assert.equal(await p.locator('#sessions-items button').count(),1);
    await frame('search','按名称和类型查找。选中后，客户端会切到这段对话。','#sessions-search');
    await p.press('#sessions-search','Enter');
    await p.waitForSelector('#sessions-review');
    assert.equal(await p.isDisabled('#sessions-start'),true);
    assert.ok(await p.isHidden('#sessions-repeat'));
    assert.equal(await p.textContent('#sessions-contact'),'小禾');
    assert.match(await p.textContent('#sessions-range'),/2026-12-1[01] .+ 至 .+本机时间，精确到分钟/);
    assert.match(await p.textContent('#sessions-coverage'),/16 条文字.*跳过 2 项/);
    assert.equal(await p.inputValue('#client-role'),'friend');
    assert.equal(await p.inputValue('#client-self-role'),'');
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
    const firstSnapshot = await p.evaluate(()=>state);
    assert.match(await p.textContent('#flow-summary'),/上级/);
    await frame('done','生成后可直接打开报告，也能回看本机依据。','#flow-open');
    const [report]=await Promise.all([p.waitForEvent('popup'),p.click('#flow-open')]);
    await report.waitForSelector('#print-report');
    assert.equal(new URL(report.url()).pathname,'/history/'+firstSnapshot.analysisHistoryId+'/report.html');
    const body=await report.locator('body').innerText();
    assert.match(body,/可见/);
    assert.doesNotMatch(body,/阿岚|小禾/);
    assert.equal(await report.locator('.calendar-year').count(),0);
    assert.match(await report.locator('.excerpt-pair').innerText(),/换人后首条/);
    assert.deepEqual(await report.locator('.excerpt-value').allTextContents(),['1','0','7','8','0','0']);
    for (const width of [320, 390, 800, 1320]) {
      await report.setViewportSize({width, height:size.height});
      assert.ok(await report.locator('.excerpt-chart').evaluate(chart =>
        chart.scrollWidth <= chart.clientWidth + 1 && document.documentElement.scrollWidth <= innerWidth + 1));
    }
    await frame('report','报告注明采集范围，选段无法代表完整历史。',null,report);
    await frame('print','需要纸质版本时，打印并保存为 PDF。','#print-report',report);
    await report.close();
    if(out)await fs.writeFile(path.join(out,'steps.json'),JSON.stringify(steps));
    // Reopening an identical selection should not write a new archive or carry
    // over the identity, and the link must point to a specific history item.
    const archiveBefore = await p.evaluate(()=>state.analysisArchive);
    const beforeRepeat = clientCalls.length;
    await p.click('#client-wechat');
    await p.getByRole('button',{name:/小禾/}).click();
    await p.waitForSelector('#sessions-repeat');
    assert.match(await p.innerText('#sessions-existing'), /同事.*上级/);
    assert.equal(await p.inputValue('#sessions-self'), '');
    assert.ok(await p.isDisabled('#sessions-start'));
    if(out)await p.locator('#sessions-dialog').screenshot({path:path.join(out,'repeat.png')});
    const [existing]=await Promise.all([p.waitForEvent('popup'),p.click('#sessions-open-previous')]);
    await existing.waitForSelector('#print-report');
    assert.match(new URL(existing.url()).pathname,/^\/history\/[a-f0-9]+\/report\.html$/);
    assert.match(await existing.innerText('body'),/同事/);
    await existing.close();
    assert.deepEqual(clientCalls.slice(beforeRepeat),['status','list','read']);
    assert.equal(await p.evaluate(()=>state.analysisArchive),archiveBefore);
    await screens.privateReview(p, {out, size, fits, clientCalls});
    await p.click('#sessions-back');
    await p.getByRole('button',{name:/周五交稿/}).click();
    await p.waitForSelector('#sessions-review');
    assert.ok(await p.isHidden('#sessions-repeat'));
    await p.keyboard.press('Escape');
    await p.click('#client-qq');
    await p.getByText(/2 个名称重复或无法核对的会话已隐藏/).waitFor();
    const [currentQQ] = await Promise.all([p.waitForRequest(origin+'/api/sessions/read'),
      p.locator('#sessions-items .session-current').click()]);
    assert.equal(currentQQ.postDataJSON().currentOnly, true);
    assert.equal(await p.inputValue('#sessions-search'),'');
    assert.equal(await p.getAttribute('[data-kind-filter=""]','aria-pressed'),'true');
    await p.waitForSelector('#sessions-review');
    assert.ok(await p.isDisabled('#sessions-start'));
    await p.check('#sessions-group');
    await p.click('#sessions-location');
    await p.waitForFunction(expected=>document.getElementById('output').value===expected,output);
    const beforeGroupBack=clientCalls.length;
    await p.click('#sessions-back');
    assert.equal(await p.locator('#sessions-items .session-current').count(), 0);
    await p.getByRole('button',{name:/读书分享会/}).click();
    await p.waitForSelector('#sessions-review');
    assert.deepEqual(clientCalls.slice(beforeGroupBack),['discard','read']);
    assert.equal(await p.isChecked('#sessions-group'),false);
    assert.ok(await p.isDisabled('#sessions-start'));
    assert.ok((await p.textContent('#sessions-save-location')).includes(output));
    // A stale background field must not change what was shown in the modal.
    await p.evaluate(path=>{document.getElementById('output').value=path},originalOutput);
    await p.check('#sessions-group');
    await screens.groupReview(p);
    await p.click('#sessions-start');
    await p.waitForFunction(()=>state.reportFlow?.phase==='complete' && state.reportFlow?.relationship==='group');
    await p.evaluate(old=>renderState(old),firstSnapshot);
    assert.equal(await p.evaluate(()=>state.reportFlow.relationship),'group');
    assert.match(await p.textContent('#flow-summary'),/3 位发言者/);
    assert.equal(await p.evaluate(()=>state.summary.visibleScreenCount), 2);
    assert.equal(await p.evaluate(()=>state.summary.messageCount), 23);
    assert.equal(await fs.realpath(path.dirname(await p.evaluate(()=>state.analysisArchive))),await fs.realpath(output));
    const activeList = p.waitForResponse(origin+'/api/sessions/list');
    await p.click('#client-qq');
    await p.waitForSelector('#sessions-items button');
    await p.fill('#sessions-search','小禾');
    await p.click('[data-kind-filter="私聊"]');
    await p.press('#sessions-search','Enter');
    await p.waitForSelector('#sessions-review');
    await p.selectOption('#sessions-self','1');
    const {listingId} = await (await activeList).json();
    await p.evaluate(listingId=>api('sessions/clear', {listingId}), listingId);
    const beforeExpiry = clientCalls.length;
    await p.click('#sessions-start');
    await p.getByText(/选段已过期/).waitFor();
    assert.deepEqual(clientCalls.slice(beforeExpiry),['export','status','list']);
    assert.ok(await p.isHidden('#sessions-review'));
    assert.equal(await p.inputValue('#sessions-search'),'小禾');
    assert.equal(await p.getAttribute('[data-kind-filter="私聊"]','aria-pressed'),'true');
    assert.equal(await p.locator('#sessions-items button').count(),1);
    assert.equal(await p.locator('#sessions-self option').count(),0);
    assert.equal(await p.evaluate(()=>state.reportFlow.relationship),'group');
    await p.press('#sessions-search','Escape');
    assert.equal(await p.inputValue('#sessions-search'),'');
    assert.equal(await p.locator('#sessions-items button').count(),5);
    await screens.oneSpeaker(p);
    await p.keyboard.press('Escape');
    await p.waitForSelector('#sessions-dialog',{state:'hidden'});
    // An existing regular file cannot receive an archive. Retain the choice
    // and allow correcting the destination without reading the client again.
    await p.evaluate(path=>{document.getElementById('output').value=path},first);
    await p.click('#client-wechat');
    await p.getByRole('button',{name:/周五交稿/}).click();
    await p.waitForSelector('#sessions-review');
    await p.selectOption('#sessions-self','1');
    await p.click('#sessions-more summary');
    await screens.change(p,'extend',23);
    await screens.change(p,'extend',30);
    await p.click('#sessions-more summary');
    const beforeCorrection = clientCalls.length;
    await p.click('#sessions-start');
    await p.getByText(/保存位置不可用/).waitFor();
    assert.ok(await p.isVisible('#sessions-review'));
    assert.equal(await p.inputValue('#sessions-self'),'1');
    await p.click('#sessions-location');
    await p.waitForFunction(expected=>document.getElementById('sessions-save-location').title===expected,output);
    assert.ok(await p.isEnabled('#sessions-start'));
    await p.click('#sessions-start');
    await p.waitForFunction(()=>state.reportFlow?.phase==='complete' && state.reportFlow?.relationship==='friend');
    assert.deepEqual(clientCalls.slice(beforeCorrection),['export','export']);
    assert.equal(await p.evaluate(()=>state.summary.messageCount), 30);
    const [combined]=await Promise.all([p.waitForEvent('popup'),p.click('#flow-open')]);
    await combined.waitForSelector('#print-report');
    assert.match(await combined.innerText('body'), /手动选取 3 屏，已去掉 6 条重叠记录/);
    if (out) {
      const response = await combined.request.get(combined.url());
      assert.ok(response.ok());
      const html = await response.text();
      assert.doesNotMatch(html, /小禾|阿岚|127\.0\.0\.1|\/Users\//);
      await fs.writeFile(path.join(out,'multiscreen.html'), html);
    }
    await combined.close();
    await p.click('#folder-list');
    await p.waitForSelector('#sessions-items button');
    assert.equal(await p.locator('#sessions-items button').count(),3);
    assert.match(await p.innerText('#sessions-count'), /修改时间不代表聊天日期/);
    await p.fill('#sessions-search','工作交接');
    await p.press('#sessions-search','Enter');
    assert.ok(await p.isVisible('#sessions-choices'));
    assert.equal(await p.locator('#sessions-items button').count(),2);
    assert.match(await p.innerText('#sessions-items'), /批次 01.*[\s\S]*批次 02/);
    assert.doesNotMatch(await p.innerText('#sessions-items'), /MacChatTest|阿岚|你好/);
    if (out) await p.locator('#sessions-dialog').screenshot({path:path.join(out,'folder.png')});
    await p.setViewportSize({width:320,height:568});
    await fits();
    await p.click('[data-kind-filter="私聊"]');
    await p.fill('#sessions-search','工作 批次０２ 2026-11');
    assert.equal(await p.locator('#sessions-items button').count(),1);
    assert.match(await p.innerText('#sessions-items'), /4 条/);
    await p.click('#sessions-folders');  // Cancelling the replacement keeps the current list.
    await p.waitForSelector('#sessions-search:enabled');
    assert.equal(directoryPicks, 2);
    assert.equal(await p.inputValue('#sessions-search'),'工作 批次０２ 2026-11');
    const beforeRescan = clientCalls.length;
    await p.click('#sessions-retry');
    await p.waitForSelector('#sessions-items button');
    assert.deepEqual(clientCalls.slice(beforeRescan),['folder']);
    assert.equal(directoryPicks, 2);
    assert.equal(await p.getAttribute('[data-kind-filter="私聊"]','aria-pressed'),'true');
    assert.equal(await p.locator('#sessions-items button').count(),1);
    await p.setViewportSize(size);
    const resolved = p.waitForResponse(origin+'/api/sessions/resolve');
    const inspected = p.waitForRequest(origin+'/api/intake/inspect');
    await p.press('#sessions-search','Enter');
    await p.waitForFunction(path=>document.getElementById('source').value===path,await fs.realpath(second));
    assert.deepEqual(clearRequests.at(-1), {folder:true});
    const {sourceReview} = await (await resolved).json();
    assert.ok(sourceReview);
    assert.equal((await inspected).postDataJSON().sourceReview, sourceReview);
    assert.ok(await p.isVisible('#source-editor'));
    await p.setViewportSize({width:320,height:568});
    await p.waitForSelector('#source-reselect:enabled');
    await fits();
    await p.click('#source-reselect');
    await p.waitForSelector('#sessions-items button');
    assert.equal(await p.locator('#sessions-items button').count(), 3);
    assert.equal(directoryPicks, 2);
    await p.click('#sessions-close');
    await p.waitForSelector('#source-reselect:enabled');
    assert.equal(await p.inputValue('#source'), await fs.realpath(second));

    // A newly added archive uses the analysis form. Its folder shortcut
    // belongs to that selection and can navigate back to a different import.
    const previousFolder = await p.evaluate(()=>state.analysisArchive);
    const added = path.join(folder,'新档案');
    await fs.mkdir(added);
    for (const file of ['manifest.json','messages.jsonl'])
      await fs.copyFile(path.join(previousFolder,file), path.join(added,file));
    await p.click('#source-reselect');
    await p.waitForSelector('#sessions-items button');
    await p.fill('#sessions-search', '统一档案');
    assert.equal(await p.locator('#sessions-items button').count(),1);
    await p.press('#sessions-search','Enter');
    await p.waitForSelector('#analysis-loaded');
    assert.equal(await p.inputValue('#analysis-archive'), await fs.realpath(added));
    await p.click('#analysis-archive-reselect');
    await p.waitForSelector('#sessions-items button');
    await fits();
    await p.click('#sessions-close');
    await p.waitForSelector('#analysis-archive-reselect:enabled');
    assert.equal(directoryPicks, 2);
    await p.fill('#analysis-archive', 'manual-edit');
    assert.ok(await p.isHidden('#analysis-archive-reselect'));
    await p.evaluate(()=>showView('export'));
    await p.waitForSelector('#source-reselect:enabled');
    assert.equal(await p.inputValue('#source'), await fs.realpath(second));

    // Same path, new source. Refuse the old selection and recover without
    // asking the operating system to pick the same directory again.
    await fs.appendFile(second,'\n');
    const staleSource = p.waitForResponse(origin+'/api/start');
    await p.click('#start');
    const refused = await staleSource;
    assert.equal(refused.status(), 400);
    assert.match((await refused.json()).error, /重新扫描/);
    assert.equal(refused.request().postDataJSON().sourceReview, sourceReview);
    await p.click('#source-reselect');
    await p.waitForSelector('#sessions-items button');
    assert.equal(directoryPicks, 2);
    await p.fill('#sessions-search','工作 4 条');
    assert.equal(await p.locator('#sessions-items button').count(),1);
    const reselected = p.waitForResponse(origin+'/api/sessions/resolve');
    await p.press('#sessions-search','Enter');
    const fresh = await (await reselected).json();
    assert.notEqual(fresh.sourceReview, sourceReview);
    await p.waitForFunction(key => window.currentSourceReview(document.getElementById('source').value,'source') === key, fresh.sourceReview);
    await p.setViewportSize(size);
    const submitted = p.waitForRequest(origin+'/api/start');
    await p.click('#start');
    await p.waitForSelector('#flow-people button');
    assert.equal((await submitted).postDataJSON().sourceReview, fresh.sourceReview);
    assert.equal(starts,2);
    const waitingJob = await p.evaluate(()=>state.reportFlow.id);
    assert.ok(await p.isDisabled('#start'));
    await p.press('#source','Enter');
    await p.evaluate(()=>document.getElementById('export-form').requestSubmit());
    await p.evaluate(()=>api('state').then(renderState));
    assert.equal(starts,2);
    assert.equal(await p.evaluate(()=>state.reportFlow.id),waitingJob);
    assert.ok(await p.isVisible('#flow-people'));
    await p.click('#source-back');
    assert.ok(await p.isDisabled('#start'));
    await p.evaluate(()=>document.getElementById('export-form').requestSubmit());
    assert.equal(starts,2);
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
    const beforeSwitch = clientCalls.length;
    await p.click('#source-settings');
    await p.waitForSelector('#connect');
    await p.click('#source-back');
    assert.ok(await p.isVisible('#client-wechat'));
    assert.ok(await p.isHidden('#connect'));
    assert.ok(await p.isVisible('#flow-open'));
    assert.deepEqual(clientCalls.slice(beforeSwitch),[]);
    async function shorten(command, seconds) {
      await p.route(origin+'/api/sessions/'+command, async route => {
        const response = await route.fetch();
        const data = await response.json();
        assert.equal(data.expiresInSeconds, 600);
        await route.fulfill({response, json:{...data, expiresInSeconds:seconds}});
      }, {times:1});
    }
    async function openReview() {
      const listed = p.waitForResponse(origin+'/api/sessions/list');
      await p.click('#client-qq');
      await p.getByRole('button',{name:/周五交稿/}).click();
      await p.waitForSelector('#sessions-review');
      const {listingId} = await (await listed).json();
      assert.match(listingId, /^[a-zA-Z0-9_-]{27}$/);
      return {listingId};
    }
    async function cleared() {
      await p.getByText(/会话选择已过期/).waitFor();
      await p.waitForSelector('#sessions-retry:enabled');
      assert.equal(await p.inputValue('#sessions-search'),'');
      assert.equal(await p.locator('#sessions-items button, #sessions-self option').count(),0);
      assert.equal(await p.textContent('#sessions-contact'),'');
      assert.equal(await p.textContent('#sessions-existing'),'');
      assert.ok(await p.isHidden('#sessions-review'));
      assert.ok(await p.isDisabled('#sessions-start'));
    }
    // A timer clears the list without a click. A suspended tab must also
    // notice an elapsed deadline before another client request is allowed.
    await shorten('list', 1);
    const beforeTimer = clientCalls.length;
    await p.click('#client-qq');
    await p.waitForSelector('#sessions-items button');
    await cleared();
    assert.deepEqual(clientCalls.slice(beforeTimer), ['status','list','clear']);
    await p.keyboard.press('Escape');
    await shorten('read', 10);
    const reviewed = await openReview();
    await p.selectOption('#sessions-self','1');
    const beforeWake = clientCalls.length;
    await p.evaluate(() => {
      const now = Date.now;
      try {
        Date.now = () => now() + 11000;
        document.dispatchEvent(new Event('visibilitychange'));
      } finally { Date.now = now; }
    });
    await cleared();
    assert.deepEqual(clientCalls.slice(beforeWake), ['clear']);
    assert.deepEqual(clearRequests.at(-1), reviewed);
    await p.keyboard.press('Escape');
    await screens.interrupted(p, {origin, openReview, cleared, clearRequests, clientCalls});

    // Discard before checking permissions or opening a folder chooser. Neither
    // of these paths will obtain a replacement listing to invalidate the old one.
    const revoked = await openReview();
    await p.route(origin+'/api/sessions/status', route =>
      route.fulfill({json:{ok:true, running:true, trusted:false}}), {times:1});
    const beforeDenied = clientCalls.length;
    await p.click('#sessions-retry');
    await p.waitForSelector('#sessions-request');
    assert.deepEqual(clientCalls.slice(beforeDenied), ['discard','clear','status']);
    assert.deepEqual(clearRequests.at(-1), revoked);
    assert.equal(await p.textContent('#sessions-contact'),'');
    await p.keyboard.press('Escape');
    const switched = await openReview();
    const beforeFolder = clientCalls.length;
    await p.click('#sessions-folders'); // Simulated chooser returns no path.
    await p.waitForSelector('#sessions-dialog',{state:'hidden'});
    await p.waitForSelector('#client-qq:enabled');
    assert.deepEqual(clientCalls.slice(beforeFolder), ['discard','clear']);
    assert.deepEqual(clearRequests.at(-1), switched);

    // Close while the backend has issued a list but its response is delayed.
    // Cleanup must use the late response's own ID, never the newest global list.
    let resumeList, gotList;
    const blocked = new Promise(resolve=>{resumeList=resolve});
    const late = new Promise(resolve=>{gotList=resolve});
    await p.route(origin+'/api/sessions/list', async route => {
      const response = await route.fetch();
      gotList(await response.json());
      await blocked;
      await route.fulfill({response});
    }, {times:1});
    await p.click('#client-wechat');
    const stale = await late;
    await p.click('#sessions-close');
    const newer = await p.evaluate(()=>api('sessions/list',{platform:'QQ'}));
    resumeList();
    await p.waitForSelector('#client-wechat:enabled');
    assert.deepEqual(clearRequests.at(-1), {listingId:stale.listingId});
    assert.equal(await p.locator('#sessions-items button').count(),0);
    assert.ok(await p.evaluate(async ({listingId,sessions}) => {
      const review = await api('sessions/read',{platform:'QQ',id:sessions[0].id});
      await api('sessions/clear',{listingId});
      return review.ok;
    }, newer));
    assert.ok(clearRequests.every(body=>Object.keys(body).length === 1 && (body.folder === true || body.listingId)));
    await p.click('#client-wechat');
    await p.waitForSelector('#sessions-items button');
    assert.match(await p.innerText('#sessions-title'),/微信/);
    await p.keyboard.press('Escape');
    await p.click('#client-qq');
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
    console.log('PASS: simulated Mac quick picker, permission states, safe support summary, keyboard filtering, coverage, private + group reports, duplicate batches, rescan, resume, reviewed OCR');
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
