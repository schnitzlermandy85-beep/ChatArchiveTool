'use strict';

// Contact names, search terms and opaque keys live only in this page.
let qqPicker;
function closeMenu() { qqPicker?.close(); }
function beginQQConnection() { return qqPicker.begin(); }
function failQQConnection() { qqPicker.fail(); }
function syncQQSessions(data) { qqPicker.sync(data); }
function qqSessionIdentity() {
  const key = sessionItems.find(item => item.index === selectedSession)?.key;
  return key ? { sessionKey: key } : {};
}

function setupQQSessions() {
  if (qqPicker) return;
  const picker = $('session-picker');
  const button = $('session-button');
  const menu = $('session-menu');
  const search = $('session-search');
  const options = $('session-options');
  const total = $('session-total');
  const filters = document.createElement('div');
  filters.className = 'qq-filters';
  filters.setAttribute('role', 'group');
  filters.setAttribute('aria-label', '筛选会话');
  menu.insertBefore(filters, options);
  const more = document.createElement('button');
  more.type = 'button';
  more.className = 'qq-more';
  more.textContent = '显示更多';
  menu.append(more);
  button.setAttribute('aria-controls', 'session-menu');
  search.setAttribute('role', 'combobox');
  search.setAttribute('aria-controls', 'session-options');
  search.setAttribute('aria-autocomplete', 'list');
  search.setAttribute('aria-expanded', 'false');
  search.type = 'search';
  total.setAttribute('role', 'status');

  const pageSize = 60;
  const tabs = new Map();
  let filter = 'all', matches = [], cursor = -1;
  let revision = null, pending = false, previous = null;
  const fold = text => text.normalize('NFKC').toLowerCase();
  for (const [id, label] of [['all', '全部'], ['recent', '最近'], ['friend', '好友'], ['group', '群聊']]) {
    const tab = document.createElement('button');
    tab.type = 'button';
    tab.dataset.sessionFilter = id;
    tab.textContent = label;
    tab.addEventListener('click', () => {
      filter = id;
      render();
      focusSearch();
    });
    filters.append(tab);
    tabs.set(id, tab);
  }

  function focusSearch() {
    if (!window.matchMedia?.('(pointer: coarse)').matches) search.focus({ preventScroll: true });
  }
  function close() {
    menu.hidden = true;
    button.setAttribute('aria-expanded', 'false');
    search.setAttribute('aria-expanded', 'false');
    search.removeAttribute('aria-activedescendant');
    search.value = '';
    options.replaceChildren();
    matches = [];
    cursor = -1;
  }
  function open() {
    if (pending || workspaceBusy() || !sessionItems.length) return;
    filter = 'all';
    search.value = '';
    menu.hidden = false;
    button.setAttribute('aria-expanded', 'true');
    search.setAttribute('aria-expanded', 'true');
    tabs.get('recent').hidden = !sessionItems.some(item => item.recent);
    render();
    focusSearch();
    menu.scrollIntoView({ block: 'nearest' });
  }
  function setChoice(item, placeholder = '连接后选择好友或群聊') {
    selectedSession = item?.index ?? null;
    const title = item ? [item.kind, item.name, item.hint].filter(Boolean).join(' · ') : placeholder;
    button.querySelector('span').textContent = title;
    button.title = title;
    button.classList.toggle('has-value', !!item);
  }
  function choose(item) {
    if (pending || menu.hidden || workspaceBusy() || !matches.includes(item)) return;
    setChoice(item);
    close();
    flowUI?.prepareNext();
    refreshReadiness();
    button.focus();
  }
  function appendPage() {
    const start = options.children.length;
    const end = Math.min(start + pageSize, matches.length);
    for (let i = start; i < end; i++) {
      const item = matches[i];
      const option = document.createElement('button');
      option.type = 'button';
      option.tabIndex = -1;
      option.id = 'qq-option-' + i;
      option.className = 'session-option';
      option.setAttribute('role', 'option');
      option.setAttribute('aria-selected', String(item.index === selectedSession));
      option.setAttribute('aria-setsize', matches.length);
      option.setAttribute('aria-posinset', i + 1);
      for (const [part, label] of [['kind', item.kind], ['name', item.name], ['hint', item.hint]]) {
        if (!label) continue;
        const text = document.createElement(part === 'name' ? 'bdi' : 'span');
        text.className = 'session-' + part;
        text.textContent = label;
        option.append(text);
      }
      option.addEventListener('click', () => choose(item));
      options.append(option);
    }
    more.hidden = end >= matches.length;
    total.textContent = end ? (more.hidden ? '' : end + ' / ') + matches.length + ' 个会话'
      : '没有匹配的会话，请更换筛选或关键词';
  }
  function render() {
    for (const [id, tab] of tabs) tab.setAttribute('aria-pressed', String(filter === id));
    const terms = fold(search.value.trim()).split(/\s+/);
    matches = sessionItems.filter(item => (filter === 'all' ||
      (filter === 'recent' ? item.recent : filter === 'group' ? item.kind === '群聊' : item.kind === '私聊')) &&
      terms.every(term => item.searchText.includes(term)));
    cursor = -1;
    search.removeAttribute('aria-activedescendant');
    options.replaceChildren();
    options.scrollTop = 0;
    appendPage();
  }
  function highlight(index) {
    if (index < 0 || index >= matches.length) return;
    if (index === options.children.length) appendPage();
    options.children[cursor]?.classList.remove('is-current');
    cursor = index;
    const option = options.children[index];
    option.classList.add('is-current');
    search.setAttribute('aria-activedescendant', option.id);
    option.scrollIntoView({ block: 'nearest' });
  }
  more.addEventListener('click', () => {
    const next = options.children.length;
    appendPage();
    focusSearch();
    highlight(next);
  });
  button.addEventListener('click', () => menu.hidden ? open() : close());
  search.addEventListener('input', render);
  picker.addEventListener('keydown', event => {
    if (event.isComposing || event.keyCode === 229) return;
    if (event.key === 'Escape' && !menu.hidden) {
      event.preventDefault();
      close();
      button.focus();
    }
    if (event.target !== search && event.target !== button) return;
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      if (menu.hidden) open();
      if (menu.hidden) return;
      search.focus({ preventScroll: true });
      const down = event.key === 'ArrowDown';
      highlight(cursor < 0 ? (down ? 0 : options.children.length - 1) : cursor + (down ? 1 : -1));
    } else if (event.key === 'Enter' && event.target === search) {
      // A search must never fall through to the surrounding export form.
      event.preventDefault();
      if (cursor >= 0 || matches.length === 1) choose(matches[Math.max(cursor, 0)]);
      else highlight(0);
    }
  });
  function outside(event) {
    if (!menu.hidden && !picker.contains(event.target)) close();
  }
  document.addEventListener('click', outside);
  document.addEventListener('focusin', outside);

  function reset(message) {
    sessionItems = [];
    close();
    setChoice(null, message);
    refreshReadiness();
  }
  function begin() {
    if (pending || workspaceBusy()) return false;
    previous = sessionItems.find(item => item.index === selectedSession);
    pending = true;
    reset('正在读取会话…');
    return true;
  }
  function fail() {
    pending = false;
    previous = null;
    reset('请重新连接 QQ');
  }
  for (const id of ['address', 'token']) {
    $(id).addEventListener('input', () => {
      if (sessionItems.length) fail();
    });
  }
  function sync(data) {
    const next = data.sessionsRevision;
    if (!Number.isSafeInteger(next) || (revision !== null && next < revision)) return;
    if (data.busy) {
      if (!menu.hidden) close();
      return;
    }
    // A failed refresh can leave the previous list in the server snapshot.
    if (pending && (next === revision || !next)) {
      if (['error', 'stopped'].includes(data.status)) fail();
      return;
    }
    if (next === revision) return;
    revision = next;
    const auto = pending;
    const last = pending ? previous : sessionItems.find(item => item.index === selectedSession);
    pending = false;
    previous = null;
    close();
    const rows = data.sessions || [];
    const keys = new Set();
    for (const [index, item] of rows.entries()) {
      if (item.index !== index || typeof item.key !== 'string' || !item.key || keys.has(item.key)) {
        fail();
        toast('会话标识不完整，请重新连接 QQ 后再选择。');
        return;
      }
      keys.add(item.key);
    }
    sessionItems = rows.map(item => ({
      ...item,
      searchText: fold([item.name, item.hint, item.kind, item.kind === '私聊' ? '好友' : ''].join(' ')),
    }));
    // A nickname, suffix or list position can belong to another account.
    const restored = last?.key && sessionItems.find(item => item.key === last.key && item.kind === last.kind);
    setChoice(restored, sessionItems.length ? '选择好友或群聊' : '连接后选择好友或群聊');
    if (!auto || restored) return;
    if (!sessionItems.length) return toast('没有可选会话，请确认 QQ 登录后刷新。');
    // renderState re-enables form controls after processing this snapshot.
    Promise.resolve().then(() => {
      if (activeView === 'export' && platform === 'QQ' && mode === 'direct' &&
          !document.querySelector('dialog[open]') &&
          !document.activeElement?.matches?.('input, textarea, select, [contenteditable]')) open();
    });
  }
  qqPicker = { begin, fail, sync, close };
}
