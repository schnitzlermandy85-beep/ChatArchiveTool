// Exercise the Mac picker through sessions_browser's synthetic loopback server.
'use strict';
const assert = require('node:assert/strict');
const path = require('node:path');

module.exports = async function currentSession(p, {origin, size, fits, out, clientCalls}) {
  const pinned = p.locator('#sessions-items button.session-current');
  const search = p.locator('#sessions-search');
  const before = clientCalls.length;
  const read = origin + '/api/sessions/read';
  assert.match(await pinned.innerText(), /已打开[\s\S]*周五交稿/);
  assert.equal(await pinned.getAttribute('aria-keyshortcuts'), 'Meta+Enter');
  for (const width of [320, 390, size.width]) {
    await p.setViewportSize({width, height:width === size.width ? size.height : 610});
    await p.mouse.move(1, 1);
    await p.emulateMedia({colorScheme:width === 390 ? 'dark' : 'light'});
    await fits();
    assert.ok(await pinned.evaluate(b => b === b.parentNode.firstElementChild && b.scrollWidth <= b.clientWidth + 1));
    if (out) await p.locator('#sessions-dialog').screenshot({path:path.join(out,'current-'+width+'.png')});
  }
  await p.click('[data-kind-filter="群聊"]');
  assert.equal(await pinned.count(), 0);
  // A single unrelated search result must not become the shortcut target.
  await search.press('Meta+Enter');
  await p.click('#sessions-reset');
  await search.fill('小禾');
  await search.press('Meta+Enter');
  await search.fill('');
  await search.press('ArrowDown');
  await p.keyboard.press('ArrowDown');
  await p.keyboard.press('Meta+Enter');
  await search.focus();
  await search.dispatchEvent('keydown', {key:'Enter', metaKey:true, isComposing:true});
  await search.dispatchEvent('keydown', {key:'Enter', metaKey:true, repeat:true});
  assert.deepEqual(clientCalls.slice(before), []);

  // Put the real, server-issued target beyond the 200-row display cap.
  await p.route(origin+'/api/sessions/list', async route => {
    const response = await route.fetch();
    const data = await response.json();
    data.sessions.unshift(...Array.from({length:200}, (_,i) => ({
      id:'unused-'+i, name:'合成会话 '+i, platform:'WeChat', kind:'私聊',
    })));
    await route.fulfill({response,json:data});
  }, {times:1});
  await p.click('#sessions-retry');
  await p.getByText(/204 个会话/).waitFor();
  assert.equal(await p.locator('#sessions-items button').count(), 200);
  assert.equal(await p.locator('#sessions-items button').filter({hasText:'周五交稿'}).count(), 1);
  assert.ok(await pinned.evaluate(b => b === b.parentNode.firstElementChild));
  const [request] = await Promise.all([p.waitForRequest(read), search.press('Meta+Enter')]);
  assert.equal(request.postDataJSON().currentOnly, true);
  await p.waitForSelector('#sessions-review');
  assert.equal(await p.textContent('#sessions-contact'), '周五交稿');
  assert.match(await p.textContent('#sessions-coverage'), /16 条文字/);
  assert.ok(await p.isDisabled('#sessions-start'));
  await p.click('#sessions-back');
  await p.waitForSelector('#sessions-choices');
  await search.press('Meta+Enter');
  assert.equal(await pinned.count(), 0);
  assert.deepEqual(clientCalls.slice(before), ['clear','status','list','read','discard']);

  // Simulate switching away between enumeration and the explicit click.
  await p.click('#sessions-retry');
  await pinned.waitFor();
  const changed = clientCalls.length;
  await p.route(read, route => route.fulfill({json:{
    ok:false, code:'unverified', error:'已切换窗口，请刷新会话。',
  }}), {times:1});
  const [click] = await Promise.all([p.waitForRequest(read), pinned.click()]);
  assert.equal(click.postDataJSON().currentOnly, true);
  await p.getByText('已切换窗口，请刷新会话。').waitFor();
  await search.press('Meta+Enter');
  assert.equal(await pinned.count(), 0);
  assert.ok(await p.isHidden('#sessions-review'));
  assert.deepEqual(clientCalls.slice(changed), ['read']);
  await p.click('#sessions-retry');
  await pinned.waitFor();
};
