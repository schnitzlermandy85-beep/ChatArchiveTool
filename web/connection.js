'use strict';

// Only talk to the local HTTP bridge for the current launch.
const auth = document.querySelector('meta[name="archive-token"]').content;
async function api(path, body) {
  const options = { headers: { 'X-Archive-Token': auth } };
  if (body !== undefined) {
    options.method = 'POST';
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  const response = await fetch('/api/' + path, options);
  let data;
  try {
    data = await response.json();
  } catch {
    throw new Error('工具连接已断开，请重新启动。');
  }
  if (!response.ok) {
    const error = new Error(data.error || '请求未完成，请重试。');
    error.code = data.code;
    throw error;
  }
  return data;
}

// Background tabs do not need the same rate as a live export. Explicit
// requests still refresh immediately, then call changed() to reset this timer.
function createStateSync({read, current, apply, disconnected}, clock = globalThis, page = document) {
  let active = false, generation = 0, pending = false, failed = false, timer;
  function changed() {
    if (!active || pending) return;
    clock.clearTimeout(timer);
    const busy = current().busy;
    const delay = page.hidden ? (busy ? 1200 : 15000) : failed ? 2500 : busy ? 450 : 3500;
    timer = clock.setTimeout(poll, delay);
  }
  async function poll() {
    if (!active || pending) return;
    clock.clearTimeout(timer);
    const before = current(), request = generation;
    pending = true;
    try {
      const snapshot = await read();
      if (request === generation) {
        failed = false;
        apply(snapshot);
      }
    } catch {
      // A late error cannot replace a more recent successful action.
      if (request === generation && before === current()) {
        disconnected(!failed);
        failed = true;
      }
    } finally {
      if (request === generation) {
        pending = false;
        changed();
      }
    }
  }
  function start() {
    active = true;
    return poll();
  }
  function stop() {
    generation++;
    active = pending = false;
    clock.clearTimeout(timer);
  }
  function visibilityChanged() {
    return page.hidden ? changed() : poll();
  }
  return {start, stop, changed, visibilityChanged};
}
