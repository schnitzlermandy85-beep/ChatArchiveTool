'use strict';

// Only numeric anchor positions and choice codes survive closing the dialog.
// The same excerpt can support two observations, each with its own judgment.
const reviewEvidenceAnchor = (() => {
  const marks = new Map();
  let owner, watcher;
  function reset() {
    marks.clear();
    owner = null;
    clearInterval(watcher);
  }
  window.addEventListener('pagehide', reset);
  return (ticket, anchor, choice) => {
    if (owner && owner !== ticket) reset();
    if (choice !== undefined) {
      if (marks.get(anchor) === choice) marks.delete(anchor);
      else marks.set(anchor, choice);
      if (!marks.size) reset();
      else if (!owner) {
        owner = ticket;
        // The report can also change while the evidence dialog is closed.
        watcher = setInterval(() => {
          if (!state.evidenceAvailable || owner !== state.evidenceId) reset();
        }, 500);
      }
    }
    let pending = 0;
    for (const value of marks.values()) if (value !== 0) pending++;
    return { selected: marks.get(anchor), marked: marks.size, pending };
  };
})();

// Only this explicit action fetches excerpts. Keep them out of global state,
// navigation, the history pane and the report's print/export path.
async function openEvidence() {
  const ticket = state.evidenceId;
  if ($('evidence-dialog')) return;
  if (!ticket || !state.evidenceAvailable || state.busy) {
    toast('当前报告没有可回看的片段。');
    return;
  }

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function button(id, label, className) {
    const control = element('button', className, label);
    control.id = id;
    control.type = 'button';
    return control;
  }
  const dialog = element('dialog');
  dialog.id = 'evidence-dialog';
  dialog.setAttribute('aria-labelledby', 'evidence-title');
  dialog.setAttribute('aria-describedby', 'evidence-note');
  const header = element('header', 'evidence-head');
  const title = element('h2', '', '查看依据');
  title.id = 'evidence-title';
  const close = button('evidence-close', '×', 'close-dialog');
  close.setAttribute('aria-label', '关闭并清除显示的片段');
  const note = element('p', '', '脱敏片段仍可能含私人信息。标记仅在本页有效，刷新或切换报告后清除。');
  note.id = 'evidence-note';
  header.append(title, element('span', 'evidence-local', '仅本机'), close, note);

  const tools = element('div', 'evidence-tools');
  tools.hidden = true;
  const select = element('select');
  select.id = 'evidence-group';
  select.setAttribute('aria-label', '选择互动观察或双方画像');
  const prev = button('evidence-prev', '上一条', 'button small secondary');
  const next = button('evidence-next', '下一条', 'button small secondary');
  const counter = element('span', 'evidence-counter');
  counter.setAttribute('role', 'status');
  tools.append(select, prev, counter, next);

  const list = element('ol', 'evidence-list');
  list.id = 'evidence-messages';
  list.tabIndex = 0;
  list.setAttribute('aria-label', '关联消息及同一会话段的前后文');
  const footer = element('footer');
  const review = element('div', 'evidence-review');
  review.hidden = true;
  const progress = element('div', 'evidence-progress');
  progress.setAttribute('role', 'status');
  const marked = element('span');
  const pending = element('strong');
  pending.id = 'evidence-pending';
  pending.title = '标记为「可能误读」或「信息不足」的条目';
  progress.append(marked, pending);
  const choices = element('div', 'evidence-choices');
  choices.setAttribute('role', 'group');
  choices.setAttribute('aria-label', '标记当前依据，再次点击同一项可撤销');
  const controls = ['符合', '可能误读', '信息不足'].map((label, index) => {
    const control = button('evidence-mark-' + index, label, 'evidence-mark');
    control.title = '再次点击可撤销';
    control.addEventListener('click', () => updateReview(index));
    choices.append(control);
    return control;
  });
  review.append(progress, choices);
  const explanation = element('p', 'evidence-explanation', '正在读取本机片段…');
  footer.append(review, explanation);
  dialog.append(header, tools, list, footer);
  document.body.append(dialog);

  let data = null;
  let position = 0;
  let disposed = false;
  function current() {
    return !disposed && !document.hidden && state.evidenceAvailable && state.evidenceId === ticket;
  }
  function clear() {
    if (disposed) return;
    disposed = true;
    data = null;
    list.replaceChildren();
    select.replaceChildren();
    clearInterval(watcher);
    window.removeEventListener('pagehide', clear);
    window.removeEventListener('popstate', clear);
    document.removeEventListener('visibilitychange', check);
    if (dialog.open && dialog.close) dialog.close();
    dialog.remove();
  }
  function check() {
    if (!current()) clear();
  }
  const watcher = setInterval(check, 500);
  window.addEventListener('pagehide', clear);
  window.addEventListener('popstate', clear);
  document.addEventListener('visibilitychange', check);
  close.addEventListener('click', clear);
  dialog.addEventListener('close', clear);
  dialog.addEventListener('cancel', clear);
  dialog.addEventListener('click', (event) => {
    if (event.target === dialog) clear();
  });

  function updateReview(choice) {
    if (!current()) return clear();
    const anchor = select.value + '/' + position;
    const status = reviewEvidenceAnchor(ticket, anchor, choice);
    controls.forEach((control, i) => control.setAttribute('aria-pressed', String(status.selected === i)));
    const total = data.groups.reduce((sum, group) => sum + group.anchors.length, 0);
    marked.textContent = '已标记 ' + status.marked + ' / ' + total;
    pending.textContent = '待复核 ' + status.pending;
    pending.classList.toggle('flagged', status.pending > 0);
  }

  function show(index) {
    if (!current()) return clear();
    const group = data.groups[select.value];
    const focus = group.anchors[index];
    if (!focus) return;
    position = index;
    prev.disabled = position === 0;
    next.disabled = position === group.anchors.length - 1;
    counter.textContent = '关联消息 ' + (position + 1) + ' / ' + group.anchors.length;
    const rows = document.createDocumentFragment();
    let highlighted;
    for (let i = focus.start; i <= focus.end; i++) {
      const message = data.messages[i];
      const row = element('li', 'evidence-row');
      const line = element('div', 'evidence-meta');
      line.append(element('strong', '', message.speaker), element('time', '', message.time));
      if (i === focus.at) {
        highlighted = row;
        row.setAttribute('aria-current', 'true');
        line.append(element('span', '', data.ai ? '引用' : '示例'));
      }
      const body = element('p', message.mediaOnly ? 'evidence-media' : '',
        message.mediaOnly ? '此条没有可用文字' : message.text);
      body.dir = 'auto';
      row.append(line, body);
      if (message.clipped) row.append(element('small', '', '长消息仅展示开头'));
      rows.append(row);
    }
    list.replaceChildren(rows);
    updateReview();
    explanation.textContent = [
      data.minutePrecision ? '北京时间，精确到分钟。' : '北京时间。',
      '同一会话段内前后各取至多两条。',
      group.total > group.anchors.length ? '本项仅列前四条引用。' : '',
      data.ai ? '引用用于核对语境，不能证明 AI 的解释正确。' : '统计依据为所选记录，示例仅供核对语境。',
      '再次点选可撤销标记。',
    ].join('');
    // Scroll inside the dialog only. For a long quote keep its beginning visible.
    const middle = Math.max(0, (list.clientHeight - highlighted.offsetHeight) / 2);
    list.scrollTop = highlighted.offsetTop - middle;
  }
  select.addEventListener('change', () => show(0));
  prev.addEventListener('click', () => show(position - 1));
  next.addEventListener('click', () => show(position + 1));

  try {
    if (dialog.showModal) dialog.showModal();
    else {
      dialog.setAttribute('open', '');
      close.focus();
      dialog.addEventListener('keydown', (event) => {
        if (event.key === 'Escape') clear();
      });
    }
    const response = await api('analysis/evidence', { id: ticket });
    if (!current() || !dialog.hasAttribute('open')) return clear();
    if (!response.groups?.length || !response.messages?.length) throw new Error();
    data = response;
    for (const [kind, label] of [['finding', '互动观察'], ['portrait', '双方画像']]) {
      const section = element('optgroup');
      section.label = label;
      data.groups.forEach((group, index) => {
        if (group.kind !== kind) return;
        const option = element('option', '', group.number + '　' + group.title);
        option.value = String(index);
        section.append(option);
      });
      if (section.childElementCount) select.append(section);
    }
    tools.hidden = false;
    review.hidden = false;
    show(0);
  } catch {
    if (!disposed) {
      clear();
      toast('当前片段已不可用，请检查报告是否已切换。');
    }
  }
}
