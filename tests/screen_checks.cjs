// Run inside sessions_browser's isolated HTTP fixture. Only the AX helper
// is synthetic. The seam check, ticket rotation and undo use the real API.
'use strict';

const assert = require('node:assert/strict');
const path = require('node:path');

async function change(p, action, count) {
  const [response] = await Promise.all([
    p.waitForResponse(r => r.url().endsWith('/api/sessions/' + action)),
    p.click('#sessions-' + action),
  ]);
  const payload = response.request().postDataJSON();
  assert.deepEqual(Object.keys(payload), ['ticket']);
  assert.ok(response.ok());
  const review = await response.json();
  assert.notEqual(review.ticket, payload.ticket);
  assert.equal(review.count, count);
  assert.doesNotMatch(JSON.stringify(review), /都发到邮箱|十点给你/);
  await p.waitForFunction(n => document.querySelector('#sessions-more-note').textContent.includes('合计 ' + n + ' 条'), count);
  await p.waitForSelector('#sessions-extend:enabled');
}

async function privateReview(p, {out, size, fits, clientCalls}) {
  const at = clientCalls.length;
  const oldPath = await p.getAttribute('#sessions-save-location', 'title');
  assert.equal(await p.locator('#sessions-more').evaluate(e => e.open), false);
  await p.selectOption('#sessions-self', '0');
  await p.selectOption('#client-role', 'colleague');
  await p.selectOption('#client-self-role', 'manager');
  await p.press('#sessions-more summary', 'Enter');
  assert.ok(await p.isHidden('#sessions-undo'));
  await p.click('#sessions-example-toggle');
  assert.equal(await p.getAttribute('#sessions-example-toggle', 'aria-expanded'), 'true');
  assert.equal(await p.locator('#sessions-example').evaluate(e => e.getAnimations({subtree:true}).length), 0);
  for (const width of [320, 390, size.width]) {
    await p.setViewportSize({width, height:width === size.width ? size.height : 580});
    await fits();
    const pairs = await p.locator('.overlap-row b').evaluateAll(items => items.map(e => e.getBoundingClientRect().left));
    assert.deepEqual(pairs.slice(0, 2), pairs.slice(2));
  }
  await p.emulateMedia({reducedMotion:'no-preference'});
  await p.click('#sessions-example-toggle');
  await p.click('#sessions-example-toggle');
  assert.equal(await p.locator('.overlap-row + .overlap-row b').first().evaluate(e => getComputedStyle(e).animationName),'earlier-rows');
  await p.emulateMedia({reducedMotion:'reduce'});
  if (out) await p.locator('.session-range').screenshot({path:path.join(out, 'overlap.png')});
  assert.deepEqual(clientCalls.slice(at), []);
  await change(p, 'extend', 23);
  assert.equal(await p.getAttribute('#sessions-example-toggle', 'aria-expanded'), 'false');
  assert.match(await p.innerText('#sessions-coverage'), /2 屏.*重叠 3 条.*跳过 4 次/);
  assert.ok(await p.isHidden('#sessions-repeat'));
  // The earlier speaker is now first. Keep the chosen person's name.
  assert.equal(await p.inputValue('#sessions-self'), '1');
  assert.match(await p.textContent('#sessions-self option:checked'), /^阿岚/);
  assert.equal(await p.inputValue('#client-self-role'), 'manager');
  await change(p, 'extend', 30);
  assert.equal(await p.inputValue('#sessions-self'), '0');
  assert.match(await p.innerText('#sessions-more-note'), /新增 7 条，重叠 3 条/);
  if (out) await p.locator('#sessions-dialog').screenshot({path:path.join(out, 'more.png')});
  for (const width of [320, 390, 768]) {
    await p.setViewportSize({width, height:width === 320 ? 568 : 680});
    await p.emulateMedia({colorScheme:width === 390 ? 'dark' : 'light'});
    await fits();
    assert.ok(await p.isEnabled('#sessions-undo'));
  }
  await p.click('#sessions-extend');
  await p.waitForSelector('#sessions-more-note.warning');
  assert.match(await p.innerText('#sessions-more-note'), /已保留原选段/);
  assert.match(await p.innerText('#sessions-coverage'), /30 条文字.*3 屏.*重叠 6 条/);
  assert.equal(await p.getAttribute('#sessions-save-location','title'), oldPath);
  assert.equal(await p.inputValue('#client-self-role'), 'manager');
  assert.ok(await p.isEnabled('#sessions-start'));
  await p.setViewportSize(size);
  await change(p, 'undo', 23);
  await change(p, 'undo', 16);
  assert.ok(await p.isVisible('#sessions-repeat'));
  assert.ok(await p.isHidden('#sessions-undo'));
  assert.equal(await p.inputValue('#sessions-self'), '0');
  assert.deepEqual(clientCalls.slice(at), ['extend', 'extend', 'extend', 'undo', 'undo']);
}

async function groupReview(p) {
  await p.click('#sessions-more summary');
  await change(p, 'extend', 23);
  assert.ok(await p.isChecked('#sessions-group'));
  assert.ok(await p.isHidden('#sessions-identify'));
  await p.click('#sessions-more summary');
  assert.ok(await p.isEnabled('#sessions-start'));
}

async function oneSpeaker(p) {
  await p.getByRole('button',{name:/仅单方发言/}).click();
  await p.waitForSelector('#sessions-peer');
  assert.ok(await p.isVisible('#sessions-extend'));
  assert.ok(await p.isHidden('#sessions-is-group'));
  assert.ok(await p.isDisabled('#sessions-start'));
  await change(p, 'extend', 23);
  assert.ok(await p.isHidden('#sessions-peer'));
  assert.ok(await p.isVisible('#sessions-is-group'));
  assert.ok(await p.isVisible('#sessions-self'));
  assert.equal(await p.inputValue('#sessions-self'), '');
  assert.ok(await p.isDisabled('#sessions-start'));
  await p.selectOption('#sessions-self','1');
  assert.ok(await p.isEnabled('#sessions-start'));
  await change(p, 'undo', 16);
  assert.ok(await p.isVisible('#sessions-peer'));
  assert.ok(await p.isDisabled('#sessions-start'));
  assert.equal(await p.locator('#sessions-self option').count(),0);
}

async function interrupted(p, {origin, openReview, cleared, clearRequests, clientCalls}) {
  const route = origin + '/api/sessions/extend';
  const trigger = async () => {
    await p.click('#sessions-more summary');
    await p.click('#sessions-extend');
  };
  // A different browser window can invalidate the ticket while the UI is
  // still open. Expiring an extension must never switch to a new chat.
  const old = await openReview();
  await p.evaluate(scope => api('sessions/clear', scope), old);
  let start = clientCalls.length;
  await trigger();
  await cleared();
  assert.deepEqual(clientCalls.slice(start), ['extend', 'clear']);
  await p.keyboard.press('Escape');

  // A malformed success must not leave either identity available for export.
  await openReview();
  await p.selectOption('#sessions-self', '1');
  await p.route(route, async call => {
    const response = await call.fetch();
    const data = await response.json();
    await call.fulfill({response, json:{...data, name:'另一合成会话'}});
  }, {times:1});
  await trigger();
  await p.getByText(/无法核对更新后的会话/).waitFor();
  await p.waitForSelector('#sessions-retry:enabled');
  assert.equal(await p.locator('#sessions-self option').count(), 0);
  assert.ok(await p.isHidden('#sessions-review'));
  await p.keyboard.press('Escape');

  // Late successful response after closing must clear only its own listing.
  const abandoned = await openReview();
  let resume, received;
  const gate = new Promise(resolve => { resume=resolve; });
  const waiting = new Promise(resolve => { received=resolve; });
  await p.route(route, async call => {
    const response = await call.fetch();
    received();
    await gate;
    await call.fulfill({response});
  }, {times:1});
  start = clientCalls.length;
  await trigger();
  await waiting;
  assert.ok(await p.isDisabled('#sessions-start'));
  await p.click('#sessions-close');
  const next = await p.evaluate(() => api('sessions/list', {platform:'WeChat'}));
  resume();
  await p.waitForSelector('#client-qq:enabled');
  assert.deepEqual(clearRequests.at(-1), abandoned);
  assert.deepEqual(clientCalls.slice(start), ['extend', 'list', 'clear']);
  assert.equal(await p.textContent('#sessions-more-note'), '');
  assert.equal(await p.textContent('#sessions-contact'), '');
  assert.ok(await p.isHidden('#sessions-dialog'));
  const count = await p.evaluate(async ({sessions,listingId}) => {
    const data = await api('sessions/read',{platform:'WeChat', id:sessions[0].id});
    await api('sessions/clear',{listingId});
    return data.count;
  }, next);
  assert.equal(count, 16);
}

module.exports = {change, privateReview, groupReview, oneSpeaker, interrupted};
