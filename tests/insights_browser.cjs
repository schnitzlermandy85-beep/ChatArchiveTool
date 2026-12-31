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
    await entry.click();
    await p.waitForFunction(()=>document.querySelectorAll('#history-chart button').length===2);
    await p.selectOption('#history-other',{index:1});
    await p.waitForFunction(()=>document.querySelectorAll('#history-breakdown .history-sample').length===2);
    assert.equal(await p.locator('#history-month option').count(),3);
    await snap('compare-months','#history-dialog');
    const [old] = await Promise.all([p.waitForEvent('popup'),p.click('#history-open')]);
    await old.waitForSelector('#print-report');
    assert.match(await old.innerText('body'), /上级/);
    await old.close();
    await p.setViewportSize({width:320,height:568});
    assert.ok(await p.evaluate(()=>[document.documentElement,document.querySelector('#history-dialog')]
      .every(el=>el.scrollWidth<=el.clientWidth+1)));
    await p.click('#history-close');
    await p.setViewportSize({width:1240,height:900});
    const saved = await p.evaluate(()=>state.analysisArchive);
    await p.click('#nav-analysis');
    await p.fill('#analysis-archive',saved);
    await p.click('#analysis-load');
    await p.waitForSelector('#analysis-prepare:enabled');
    assert.ok(await p.isHidden('#analysis-options'));
    assert.match(await p.innerText('#analysis-prepare'),/群聊/);
    await p.click('#analysis-prepare');
    await p.waitForFunction(()=>!state.busy && state.operation==='analyze' && state.analysisSummary?.memberCount===3);
    assert.deepEqual(errors,[]);
    console.log('PASS: file drops, self-role handoff, local excerpts, WeChat group confirmation, private group report and monthly history');
  } finally {
    await browser.close();
    await fs.rm(dir,{recursive:true,force:true});
  }
})().catch(e=>{console.error(e);process.exitCode=1});
