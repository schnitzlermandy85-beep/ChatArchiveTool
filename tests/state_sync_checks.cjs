// A simulated clock makes visibility transitions and request ordering
// deterministic. No setTimeout sleeps or active server are needed.
const assert = require('node:assert/strict');

module.exports = async function checkStateSync(createStateSync) {
  const page = {hidden:false};
  let timer = null, state = {busy:false}, read = async () => state;
  const outages = [];
  const clock = {
    setTimeout(callback, delay) {
      assert.equal(timer,null,'second background timer');
      timer = {callback,delay};
      return timer;
    },
    clearTimeout(handle) { if (timer === handle) timer = null; },
  };
  const poller = createStateSync({
    read:()=>read(), current:()=>state, apply:snapshot=>{state=snapshot;poller.changed();},
    disconnected:first=>outages.push(first),
  },clock,page);
  poller.changed();
  await poller.visibilityChanged();
  assert.equal(timer,null);
  await poller.start();
  assert.equal(timer.delay,3500);
  state = {busy:true};
  poller.changed();
  assert.equal(timer.delay,450);
  page.hidden = true;
  poller.visibilityChanged();
  assert.equal(timer.delay,1200);
  read = async ()=>({busy:false});
  await timer.callback();
  assert.equal(timer.delay,15000);

  let release, reads = 0;
  read = ()=>{reads++;return new Promise(resolve=>{release=resolve});};
  page.hidden = false;
  const first = poller.visibilityChanged();
  await poller.visibilityChanged();
  assert.equal(reads,1);
  assert.equal(timer,null);
  release({busy:false});
  await first;
  assert.equal(timer.delay,3500);
  read = async ()=>{throw new Error('offline')};
  await timer.callback();
  assert.equal(timer.delay,2500);
  await timer.callback();
  assert.deepEqual(outages,[true,false]);
  read = async ()=>({busy:false});
  await timer.callback();
  assert.equal(timer.delay,3500);
  read = async ()=>{state = {busy:true}; throw new Error('late error')};
  await timer.callback();
  assert.deepEqual(outages,[true,false]);
  assert.equal(timer.delay,450);
  read = ()=>new Promise(resolve=>{release=resolve;});
  const obsolete = timer.callback();
  poller.stop();
  read = async ()=>({busy:true,job:'fresh'});
  await poller.start();
  release({busy:false,job:'old'});
  await obsolete;
  assert.equal(state.job,'fresh');
  assert.equal(timer.delay,450);
  poller.stop();
  assert.equal(timer,null);
};
