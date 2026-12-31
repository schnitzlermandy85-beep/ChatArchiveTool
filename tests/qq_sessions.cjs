// Run with node tests/qq_sessions.cjs. No QQ installation, network or real chats.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

class Element {
  constructor() {
    this.handlers = {};
    this.children = [];
    this.attrs = {};
    this.dataset = {};
    this.value = '';
    this.classList = { add() {}, remove() {}, toggle() {} };
  }
  append(...items) { this.children.push(...items); }
  insertBefore(item, ref) { this.children.splice(this.children.indexOf(ref), 0, item); }
  replaceChildren(...items) { this.children = items; }
  addEventListener(name, handler) { this.handlers[name] = handler; }
  fire(name, args = {}) { this.handlers[name]({ target: this, ...args }); }
  setAttribute(name, value) { this.attrs[name] = String(value); }
  removeAttribute(name) { delete this.attrs[name]; }
  querySelector() { return this.children[0]; }
  contains(item) { return item === this || this.children.some(child => child.contains(item)); }
  scrollIntoView() {}
  focus() { document.activeElement = this; }
}
const nodes = {};
const $ = name => nodes[name] ??= new Element();
const document = Object.assign(new Element(), { createElement: () => new Element() });
const button = $('session-button'), picker = $('session-picker'), options = $('session-options');
const menu = $('session-menu'), search = $('session-search');
button.append(new Element());
picker.append(button, menu);
menu.append(search, options, $('session-total'));
menu.hidden = true;
const app = vm.createContext({
  $, document, window: {}, platform: 'QQ', mode: 'direct', activeView: 'export',
  flowUI: null, selectedSession: null, sessionItems: [], workspaceBusy: () => false,
  refreshReadiness() {}, toast() {},
});
vm.runInContext(fs.readFileSync(require.resolve('../web/qq-sessions.js'), 'utf8'), app);
app.setupQQSessions();
const tabs = menu.children[1].children;
const filter = name => tabs.find(tab => tab.dataset.sessionFilter === name);
const input = text => { search.value = text; search.fire('input'); };
const key = (key, extra = {}) => {
  let prevented = false;
  picker.fire('keydown', { target: search, key, preventDefault() { prevented = true; }, ...extra });
  return prevented;
};
const sync = (revision, sessions, extra = {}) => app.syncQQSessions({
  sessionsRevision: revision, sessions, status: 'connected', busy: false, ...extra,
});
const rows = [
  { index: 0, key: 'a', kind: '私聊', name: '小明', hint: '尾号 1234', recent: true },
  { index: 1, key: 'b', kind: '私聊', name: '小明', hint: '尾号 5678' },
  { index: 2, key: 'c', kind: '群聊', name: 'ＡＢＣ <b>测试</b>' },
];

(async () => {
  sync(0, []);
  assert.ok(app.beginQQConnection());
  assert.ok(!app.beginQQConnection());
  sync(0, [], { busy: true });
  sync(1, rows);
  await Promise.resolve();
  assert.ok(!menu.hidden);
  assert.equal(document.activeElement, search);
  assert.equal(app.selectedSession, null);
  assert.ok([...options.children, ...tabs, menu.children.at(-1)].every(item => item.type === 'button'));
  filter('recent').fire('click');
  assert.equal(options.children.length, 1);
  filter('group').fire('click');
  input('abc');
  assert.equal(options.children[0].children[1].textContent, rows[2].name);
  input('不存在');
  assert.ok(key('Enter'));
  assert.equal(app.selectedSession, null);
  filter('friend').fire('click');
  input('小明');
  assert.equal(options.children.length, 2);
  assert.ok(!key('Enter', { isComposing: true }));
  assert.ok(key('Enter')); // Ambiguous input alone cannot select either account.
  assert.equal(app.selectedSession, null);
  key('ArrowDown');
  assert.equal(search.attrs['aria-activedescendant'], 'qq-option-1');
  const stale = options.children[1];
  assert.ok(key('Enter'));
  assert.equal(app.selectedSession, 1);
  assert.equal(app.qqSessionIdentity().sessionKey, 'b');
  assert.match(button.title, /5678/);
  assert.ok(menu.hidden);

  // A changed key must clear the selection even if index, name and suffix match.
  app.beginQQConnection();
  sync(1, rows);
  assert.equal(app.sessionItems.length, 0);
  const changed = rows.map(row => ({ ...row, key: 'new-' + row.key }));
  sync(2, changed);
  await Promise.resolve();
  stale.fire('click');
  assert.equal(app.selectedSession, null);
  input('好友 ５６７８ 小明');
  key('Enter');
  assert.equal(app.qqSessionIdentity().sessionKey, 'new-b');
  app.beginQQConnection();
  sync(3, [{ ...changed[1], index: 0 }]);
  assert.equal(app.selectedSession, 0); // Unique, confirmed key moved.
  sync(2, rows);
  assert.equal(app.qqSessionIdentity().sessionKey, 'new-b');
  sync(4, [{ ...changed[1], index: 0 }, changed[1]]);
  assert.equal(app.selectedSession, null); // Ambiguous key.
  app.beginQQConnection();
  sync(4, rows, { status: 'error' });
  sync(4, rows);
  assert.equal(app.sessionItems.length, 0);

  sync(5, Array.from({ length: 132 }, (_, i) => ({ index: i, name: '群' + i, kind: '群聊', key: 'g' + i })));
  button.fire('click');
  assert.ok(filter('recent').hidden);
  assert.equal(options.children.length, 60);
  menu.children.at(-1).fire('click');
  assert.equal(options.children.length, 120);
  input('群131');
  sync(5, []);
  assert.equal(options.children.length, 1); // Polls do not erase a draft search.
  key('Escape');
  assert.equal(document.activeElement, button);
  assert.ok(menu.hidden);
  $('token').fire('input');
  sync(5, rows);
  assert.equal(app.sessionItems.length, 0);
  app.activeView = 'analysis';
  app.beginQQConnection();
  sync(6, rows);
  await Promise.resolve();
  assert.ok(menu.hidden); // A completed login must not interrupt another page.
  sync(7, [{ ...rows[0], key: '' }]);
  assert.equal(app.sessionItems.length, 0);
  console.log('PASS: QQ session filters, search, paging, keyboard, reconnect and stale selection guards');
})().catch(error => { console.error(error); process.exitCode = 1; });
