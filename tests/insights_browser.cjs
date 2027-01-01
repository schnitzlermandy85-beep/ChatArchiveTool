// Run against an isolated app with the same dependencies as export_browser.cjs.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const os = require('node:os');
const url = new URL(process.argv[2]);
assert.equal(url.hostname, '127.0.0.1');
const out = process.env.CHATARCHIVE_SCREENSHOTS;
(async () => {
  const browser = await chromium.launch({ executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'archive-insights-'));
  const p = await browser.newPage({viewport:{width:1240,height:900}, reducedMotion:'reduce'});
  const errors = [];
  p.setDefaultTimeout(8000);
  p.on('pageerror', e => errors.push(e.message));
  await p.context().route('**/*', route => {
    const target = new URL(route.request().url());
    if (target.origin === url.origin || target.protocol === 'data:') return route.continue();
    errors.push('unexpected network request'); return route.abort();
  });
  const snap = async (name, selector) => {
    if (out) await p.locator(selector).screenshot({path:path.join(out,name+'.png')});
  };
  async function drop(name, text) {
    await p.evaluate(([name,text])=>{
      const transfer = new DataTransfer();
      transfer.items.add(new File([text],name));
      document.dispatchEvent(new DragEvent('drop',{dataTransfer:transfer,cancelable:true,bubbles:true}));
    },[name,text]);
    await p.waitForFunction(name=>document.getElementById('intake-state').textContent.includes(name),name);
    await p.waitForSelector('#output:enabled');
    await p.fill('#output', dir);
  }
  async function start() {
    const last = await p.evaluate(()=>state.reportFlow?.id);
    const [r] = await Promise.all([p.waitForResponse(url.origin+'/api/start'), p.click('#start')]);
    assert.ok(r.ok(), await r.text());
    await p.waitForFunction(last=>!state.busy && state.reportFlow?.id !== last && state.reportFlow?.phase==='complete',last);
    return r.request().postDataJSON();
  }
  try {
    const rows = ['周四你负责交接图纸。合成小乙请联系 team@example.org','谢谢！我会先核对库存。',
      '交接进度有变化吗？','文件已经发了，明早我再跟进。'].map((text,i)=>({
      id:String(1+i), time:'2026-'+(i<2?'09':'11')+'-12T10:0'+i+':00+08:00',
      sender:{uid:'person-'+(i%2),name:i%2?'合成小乙':'合成小甲'},
      content:{elements:[{type:'text',data:{text}}]},
    }));
    await p.goto(url.origin+'/#export');
    await p.waitForFunction(()=>typeof window.receiveChatFile==='function');
    await drop('私聊记录.json', JSON.stringify({chatInfo:{chatType:1,selfUid:'person-0'},messages:rows}));
    assert.equal(await p.evaluate(()=>platform),'QQ');
    await p.selectOption('#flow-role','colleague');
    await p.selectOption('#flow-self-role','manager');
    await snap('role-manager','#flow-card');
    assert.equal((await start()).reportFlow.selfRole,'manager');
    assert.match(await p.textContent('#flow-summary'), /我是上级/);
    await p.click('#flow-evidence');
    await p.waitForSelector('#evidence-messages li[aria-current]');
    assert.doesNotMatch(await p.innerText('#evidence-dialog'), /合成小乙|合成小甲|team@example.org/);
    const review = p.locator('.evidence-choices');
    const mark = name => review.getByRole('button', {name, exact:true}).click();
    const verifyMark = async (label, pending) => {
      assert.deepEqual(await review.locator('[aria-pressed=true]').allTextContents(), label ? [label] : []);
      assert.equal(await p.textContent('#evidence-pending'), '待复核 ' + pending);
    };
    const writes = [];
    const capture = r => { if (r.method() !== 'GET') writes.push(r.url()); };
    p.on('request', capture);
    await verifyMark('',0);
    await mark('符合');
    await verifyMark('符合',0);
    await mark('可能误读');
    await verifyMark('可能误读',1);
    await mark('可能误读');
    await verifyMark('',0);
    await mark('信息不足');
    await verifyMark('信息不足',1);
    const navigateAnchor = await p.isEnabled('#evidence-next');
    if (navigateAnchor) await p.click('#evidence-next');
    else await p.selectOption('#evidence-group',{index:1});
    await verifyMark('',1);
    await mark('可能误读');
    await verifyMark('可能误读',2);
    await p.setViewportSize({width:320,height:568});
    assert.ok(await p.locator('#evidence-dialog').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    assert.ok(await review.evaluate(el=>el.getBoundingClientRect().bottom<=innerHeight));
    await snap('review-marks-narrow','#evidence-dialog');
    await p.setViewportSize({width:1240,height:900});
    p.off('request', capture);
    assert.deepEqual(writes,[]);
    await p.click('#evidence-close');
    await p.click('#flow-evidence');
    await p.waitForSelector('#evidence-messages li[aria-current]');
    await verifyMark('信息不足',2);
    await snap('review-excerpts','#evidence-dialog');
    await p.click('#evidence-close');
    await p.click('#flow-adjust');
    await p.waitForSelector('#analysis-loaded');
    assert.equal(await p.inputValue('#analysis-self-role'),'manager');
    await p.click('#nav-export');
    p.once('dialog', d=>d.accept());
    await drop('合成工作群.txt',['合成小甲','合成小乙','合成小丙'].map((who,i)=>
      '·'+who+'\n2026年10月8日 09:0'+i+'\n群内原文'+i).join('\n\n'));
    await p.waitForSelector('#wechat-group-confirm');
    assert.ok(await p.isHidden('#flow-lens'));
    assert.equal(await p.evaluate(()=>state.analysisSummary.selfRoleLabel),'上级');
    await p.check('#wechat-group');
    await snap('wechat-group','#wechat-identity');
    const request = await start();
    assert.equal(request.confirmedGroup.groupChat,true);
    assert.ok(!('selfRole' in request.reportFlow));
    assert.equal(await p.evaluate(()=>state.analysisSummary.memberCount),3);
    assert.match(await p.textContent('#flow-open'), /群聊报告/);
    for (const id of ['flow-adjust','flow-ai','flow-evidence']) assert.ok(await p.isHidden('#'+id));
    await snap('group-ready','#flow-card');
    const [group] = await Promise.all([p.waitForEvent('popup'),p.click('#flow-open')]);
    await group.waitForLoadState();
    assert.match(await group.innerText('body'), /群聊/);
    assert.doesNotMatch(await group.content(), /合成小[甲乙丙]|群内原文/);
    await group.close();
    await p.click('#flow-history');
    await p.waitForSelector('#history-results');
    const entry = p.locator('#history-list button').filter({hasText:'我是上级'}).first();
    const pairId = await entry.getAttribute('data-id');
    const groupId = await p.locator('#history-list button').filter({hasText:'群聊'}).first().getAttribute('data-id');
    const pair = p.locator('#history-list button[data-id="'+pairId+'"]');
    await entry.click();
    await p.waitForFunction(()=>document.querySelectorAll('#history-chart button').length===2);
    const originalTitle = await p.textContent('#history-name');
    assert.ok(await p.isHidden('#history-overlap'));
    await p.selectOption('#history-other', groupId);
    await p.waitForFunction(()=>document.querySelectorAll('#history-breakdown .history-sample').length===2);
    assert.equal(await p.locator('#history-month option').count(),3);
    // October falls inside the pair's date range, even though only the group was active then.
    assert.equal(await p.innerText('#history-overlap'),'样本期重叠 1 天 · 2026-10-08');
    assert.match(await p.innerText('#history-notes'),/日期重叠仅指两份样本首尾日期的交集/);
    await p.selectOption('#history-metric','activeDays');
    const samples = p.locator('#history-breakdown .history-sample');
    const activeMonth = p.locator('#history-chart button[aria-pressed=true]');
    await p.selectOption('#history-month','2026-10');
    assert.equal(await activeMonth.getAttribute('aria-label'),'2026-10 · 当前 无数据 · 对比 1 天');
    assert.match(await samples.first().innerText(),/没有该月数据/);
    assert.match(await samples.last().innerText(),/活跃 1 天[\s\S]*群聊不统计成员情感/);
    await p.selectOption('#history-month','2026-09');
    assert.equal(await activeMonth.getAttribute('aria-label'),'2026-09 · 当前 1 天 · 对比 无数据');
    assert.match(await samples.first().innerText(),/活跃 1 天[\s\S]*以 2 条有效文字为分母/);
    assert.match(await samples.last().innerText(),/没有该月数据/);
    await snap('compare-months','#history-dialog');
    const search = p.locator('#history-search');
    await search.fill('QQ 离线 上级');
    await snap('history-filter','#history-dialog');
    await search.press('Escape');

    async function changeAlias(previous, next, filteredOut = false) {
      await p.click('#history-alias-edit');
      assert.equal(await p.inputValue('#history-alias'),previous);
      assert.equal(await p.isVisible('#history-alias-delete'),!!previous);
      if (next) await p.fill('#history-alias',next);
      const [response] = await Promise.all([
        p.waitForResponse(url.origin+'/api/history/alias'),
        p.click(next ? '#history-alias-save' : '#history-alias-delete'),
      ]);
      assert.ok(response.ok(),await response.text());
      assert.deepEqual(response.request().postDataJSON(),{id:pairId,alias:next});
      const item = (await response.json()).entries.find(e=>e.id===pairId);
      assert.equal(item.alias || '',next);
      await p.waitForSelector('#history-alias-form',{state:'hidden'});
      if (filteredOut) {
        await p.waitForSelector('#history-prompt');
        assert.ok(await p.isHidden('#history-detail'));
        assert.equal(await pair.count(),0);
        await p.click('#history-show-all');
      }
      await p.waitForSelector('#history-results');
      assert.equal(await p.textContent('#history-name'),next || originalTitle);
      assert.equal(await pair.locator('strong').textContent(),next || originalTitle);
    }
    const reference = String(Date.now());
    const alias = '合成复盘 <em>秋季</em> ' + reference;
    await changeAlias('',alias);
    assert.equal(await p.locator('#history-dialog em').count(),0);
    const cards = p.locator('#history-list button');
    const total = await cards.count();
    const generated = (await pair.innerText()).match(/(\d{4}-\d{2}-\d{2}) \d\d:\d\d:\d\d 生成/)[1];
    const historyRequests = [];
    const watchHistory = r => {
      if (r.url().startsWith(url.origin+'/api/history')) historyRequests.push(r.url());
    };
    p.on('request', watchHistory);
    await p.keyboard.press('Control+f');
    assert.ok(await search.evaluate(el=>el===document.activeElement));
    await search.fill('Ｑｑ　上级 离线 '+generated+' 秋季 '+reference);
    assert.equal(await p.innerText('#history-count'),'匹配 1 / '+total);
    assert.equal(await cards.first().getAttribute('data-id'),pairId);
    assert.ok(await p.isHidden('#history-clear') && await p.isDisabled('#history-clear'));
    assert.equal(await p.inputValue('#history-other'),groupId);
    await search.fill('合成小乙');
    assert.equal(await cards.count(),0);
    assert.equal(await p.innerText('#history-count'),'匹配 0 / '+total);
    assert.match(await p.innerText('#history-prompt'),/没有匹配/);
    assert.ok(await p.isHidden('#history-detail') && await p.isHidden('#history-clear'));
    await search.press('Escape');
    assert.equal(await search.inputValue(),'');
    assert.equal(await cards.count(),total);
    assert.ok(await p.isVisible('#history-results') && await p.isEnabled('#history-clear'));
    p.off('request',watchHistory);
    assert.deepEqual(historyRequests,[]);
    assert.equal(await p.inputValue('#history-other'),groupId);
    assert.equal(await p.inputValue('#history-metric'),'activeDays');
    assert.equal(await p.inputValue('#history-month'),'2026-09');
    const [old] = await Promise.all([p.waitForEvent('popup'),p.click('#history-open')]);
    await old.waitForSelector('#print-report');
    assert.match(await old.innerText('body'), /上级/);
    assert.doesNotMatch(await old.content(),/合成复盘/);
    await old.close();
    await p.setViewportSize({width:320,height:568});
    await p.evaluate(()=>document.documentElement.dataset.theme='dark');
    await search.fill('微信 ＷｅＣｈａｔ 群聊');
    assert.ok(await p.isHidden('#history-detail'));
    assert.equal(await cards.first().getAttribute('data-id'),groupId);
    await search.press('ArrowDown');
    assert.ok(await cards.first().evaluate(el=>el===document.activeElement));
    await p.keyboard.press('ArrowUp');
    assert.ok(await search.evaluate(el=>el===document.activeElement));
    await search.press('Enter');
    await p.waitForSelector('#history-results');
    assert.match(await p.innerText('#history-name'),/群聊/);
    assert.equal(await samples.count(),1);
    assert.equal(await p.inputValue('#history-other'),'');
    await search.fill('微信 群聊');
    await snap('history-filter-narrow','#history-dialog');
    await p.click('#history-search-clear');
    assert.equal(await cards.count(),total);
    assert.equal(await p.locator('#history-list [aria-pressed=true]').getAttribute('data-id'),groupId);
    assert.ok(await p.evaluate(()=>[document.documentElement,document.querySelector('#history-dialog')]
      .every(el=>el.scrollWidth<=el.clientWidth+1)));
    await p.click('#history-close');
    await p.setViewportSize({width:1240,height:900});
    const saved = await p.evaluate(()=>state.analysisArchive);
    await p.reload();
    await p.waitForFunction(()=>typeof window.receiveChatFile==='function');
    await p.click('#nav-history');
    await p.waitForSelector('#history-results');
    assert.equal(await pair.locator('strong').textContent(),alias);
    await pair.click();
    await p.waitForSelector('#history-results');
    assert.equal(await p.textContent('#history-name'),alias);
    await search.fill(reference);
    await changeAlias(alias,'合成复盘 · 第二版',true);
    await changeAlias('合成复盘 · 第二版','');
    assert.doesNotMatch(await p.innerText('#history-dialog'),/合成复盘/);
    await search.fill('上级 QQ');
    p.once('dialog', d=>d.accept());
    const [forgotten] = await Promise.all([p.waitForResponse(url.origin+'/api/history/forget'),p.click('#history-forget')]);
    assert.deepEqual(forgotten.request().postDataJSON(),{id:pairId});
    const remaining = (await forgotten.json()).entries;
    assert.equal(remaining.length,total-1);
    assert.ok(remaining.some(item=>item.id===groupId));
    await p.waitForSelector('#history-prompt');
    assert.ok(await p.isHidden('#history-detail') && await p.isHidden('#history-clear'));
    await p.click('#history-search-clear');
    assert.equal(await pair.count(),0);
    assert.equal(await cards.count(),total-1);
    await p.click('#history-close');
    await p.click('#nav-analysis');
    await p.fill('#analysis-archive',saved);
    await p.click('#analysis-load');
    await p.waitForSelector('#analysis-prepare:enabled');
    assert.ok(await p.isHidden('#analysis-options'));
    assert.match(await p.innerText('#analysis-prepare'),/群聊/);
    await p.click('#analysis-prepare');
    await p.waitForFunction(()=>!state.busy && state.operation==='analyze' && state.analysisSummary?.memberCount===3);
    assert.deepEqual(errors,[]);
    console.log('PASS: file drops, self-role handoff, local excerpts, WeChat groups, local history search, aliases, monthly active days and sample overlap');
  } finally {
    await browser.close();
    await fs.rm(dir,{recursive:true,force:true});
  }
})().catch(e=>{console.error(e);process.exitCode=1});
