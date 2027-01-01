'use strict';

// Search and keyboard navigation operate on the current, in-memory list only.
// File batches are hints for choosing one export, never a message deduplication key.
function createSessionList(select) {
  const list = $('sessions-items');
  const search = $('sessions-search');
  const filters = [...document.querySelectorAll('[data-kind-filter]')];
  const reset = $('sessions-reset');
  const limit = 200;
  const normalize = value => value.normalize('NFKC').toLowerCase();
  const platformName = {WeChat: '微信', QQ: 'QQ'};
  let rows = [], kind = '', truncated = false, folder = false;

  function sizeText(bytes) {
    if (!Number.isSafeInteger(bytes) || bytes < 0) return '';
    if (bytes < 1024) return bytes + ' B';
    if (bytes < 1024 ** 2) return (bytes / 1024).toFixed(1) + ' KB';
    return (bytes / 1024 ** 2).toFixed(1) + ' MB';
  }
  function countText(item) {
    return Number.isInteger(item.count) ? item.count.toLocaleString() + ' 条' : '';
  }
  function option(item) {
    const button = document.createElement('button');
    button.type = 'button';
    const name = document.createElement('bdi');
    name.textContent = item.name;
    const line = document.createElement('span');
    line.className = 'session-name-row';
    line.append(name);
    const info = document.createElement('small');
    const platform = platformName[item.platform];
    const format = item.format || '';
    info.textContent = [platform && !format.startsWith(platform) ? platform : '', format, item.kind,
      countText(item)].filter(Boolean).join(' · ');
    button.append(line, info);
    if (item.duplicateCount > 1) {
      const badge = document.createElement('span');
      badge.className = 'session-batch';
      badge.textContent = item.batchLabel;
      line.append(badge);
      const file = document.createElement('small');
      file.className = 'session-file';
      file.textContent = [item.duplicateCount + ' 份同名', item.modifiedAt && '文件修改于 ' + item.modifiedAt,
        sizeText(item.sizeBytes)].filter(Boolean).join(' · ');
      button.append(file);
    }
    button.onclick = () => select(item);
    return button;
  }
  function draw() {
    const words = normalize(search.value.trim()).split(/\s+/);
    const shown = rows.filter(row => (!kind || row.item.kind === kind) && words.every(word => row.terms.includes(word)));
    for (const button of filters)
      button.setAttribute('aria-pressed', String(button.dataset.kindFilter === kind));
    list.replaceChildren(...shown.slice(0, limit).map(row => option(row.item)));
    list.scrollTop = 0;
    const note = [shown.length ? shown.length + (folder ? ' 份记录' : ' 个会话') : '没有匹配的会话'];
    if (shown.length > limit) note.push('仅显示前 200 个，请搜索');
    if (truncated) note.push(folder ? '扫描已达上限，请缩小文件夹范围' : '仅列出部分会话');
    if (folder && shown.some(row => row.item.duplicateCount > 1))
      note.push('批次仅区分同名文件，修改时间不代表聊天日期。');
    $('sessions-count').textContent = note.join(' · ');
    reset.hidden = !search.value && !kind;
  }
  function clear(keepFilter = false) {
    rows = [];
    if (!keepFilter) {
      search.value = '';
      kind = '';
    }
    list.replaceChildren();
    $('sessions-count').textContent = '';
  }
  function populate(data, isFolder) {
    folder = isFolder;
    truncated = !!data.truncated;
    rows = data.sessions.map(item => ({
      item,
      terms: normalize([item.name, item.kind, platformName[item.platform], item.platform,
        item.format, item.batchLabel, item.batchLabel?.replace(/\s/g, ''), item.modifiedAt,
        countText(item), Number.isInteger(item.count) ? item.count + '条' : '',
        item.duplicateCount > 1 ? sizeText(item.sizeBytes) : ''].join(' ')),
    }));
    search.placeholder = folder ? '搜索会话、平台、批次或修改日期' : '搜索会话名或类型';
    for (const button of filters) {
      const filter = button.dataset.kindFilter;
      button.hidden = !!filter && !rows.some(row => row.item.kind === filter);
    }
    if (kind && !rows.some(row => row.item.kind === kind)) kind = '';
    draw();
  }

  search.oninput = draw;
  reset.onclick = () => {
    search.value = kind = '';
    draw();
    search.focus();
  };
  for (const button of filters) button.onclick = () => {
    kind = button.dataset.kindFilter;
    draw();
  };
  search.onkeydown = event => {
    if (event.isComposing || event.keyCode === 229) return;
    if (event.key === 'Escape' && (search.value || kind)) {
      event.preventDefault();
      event.stopPropagation();
      reset.click();
      return;
    }
    if (!['Enter','ArrowDown','ArrowUp'].includes(event.key)) return;
    event.preventDefault();
    const first = list.firstElementChild;
    if (event.key === 'Enter' && list.childElementCount === 1) first?.click();
    else if (event.key === 'ArrowUp') list.lastElementChild?.focus();
    else first?.focus();
  };
  list.onkeydown = event => {
    const current = event.target.closest('button');
    if (!current || event.isComposing) return;
    const destinations = {
      ArrowDown: current.nextElementSibling,
      ArrowUp: current.previousElementSibling || search,
      Home: list.firstElementChild,
      End: list.lastElementChild,
    };
    if (Object.hasOwn(destinations, event.key)) {
      event.preventDefault();
      destinations[event.key]?.focus();
    }
  };
  return {populate, clear};
}
