'use strict';

// The review panel renders a server-issued summary. The owning sessions
// controller handles requests, expiration, platform changes and file pickers.
function createSessionReview(dialog, onChange) {
  const more = $('sessions-more');
  const extend = $('sessions-extend');
  const undo = $('sessions-undo');
  const screenNote = $('sessions-more-note');
  const example = $('sessions-example');
  const toggle = $('sessions-example-toggle');

  function showExample(show) {
    example.hidden = !show;
    toggle.setAttribute('aria-expanded', String(show));
    toggle.textContent = show ? '收起示例' : '怎么翻？';
  }
  toggle.onclick = () => {
    showExample(example.hidden);
    if (!example.hidden) example.scrollIntoView({block:'nearest', behavior:scrollBehavior()});
  };
  more.ontoggle = () => { if (!more.open) showExample(false); };

  function clear() {
    showExample(false);
    more.open = false;
    more.hidden = true;
    $('sessions-peer').hidden = true;
    screenNote.classList.remove('warning');
    $('sessions-screen-count').textContent = screenNote.textContent = '';
    $('sessions-repeat').hidden = true;
    $('sessions-existing').textContent = '';
    $('sessions-contact').textContent = $('sessions-coverage').textContent = $('sessions-range').textContent = '';
  }

  function lock(preview, busy) {
    extend.disabled = busy || preview.canExtend !== true;
    undo.disabled = busy || undo.hidden;
    const group = $('sessions-group').checked;
    const waiting = preview.awaitingPeer === true;
    $('sessions-is-group').hidden = waiting;
    $('sessions-group').disabled = busy || waiting;
    $('sessions-identify').hidden = $('sessions-private').hidden = waiting || group || preview.group;
    $('sessions-start').disabled = busy || waiting || !preview.output || (!group && (preview.group || !$('sessions-self').value));
    if (waiting) {
      $('sessions-start').textContent = '补齐双方消息后可生成报告';
      return;
    }
    const kind = group || preview.group ? '群聊' : '私聊';
    $('sessions-start').textContent = preview.matchingReport
      ? '确认' + kind + '并另存一份新报告' : '确认' + kind + '并生成离线报告';
  }

  function updateRange(data) {
    const {start, end, precision} = data.coverage;
    const last = end.slice(0,10) === start.slice(0,10) ? end.slice(11) : end;
    $('sessions-range').textContent = start + (start === end ? '' : ' 至 ' + last) +
      ' · 本机时间，精确到' + (precision === 'second' ? '秒' : '分钟');
    const screens = data.visibleScreenCount;
    more.hidden = !Number.isInteger(screens) || screens < 1;
    const multiple = !more.hidden && screens > 1;
    const coverage = ['本次可见选段', data.count+' 条文字', data.memberCount+' 位发言者'];
    if (multiple) {
      coverage.push(screens+' 屏', '累计重叠 '+data.overlapRows+' 条');
      if (data.skipped) coverage.push('累计跳过 '+data.skipped+' 次，可能含重复');
    } else if (data.skipped) coverage.push('跳过 '+data.skipped+' 项');
    $('sessions-coverage').textContent = coverage.join(' · ')+'。不含完整历史和原始附件。';
    $('sessions-screen-count').textContent = multiple ? '已选 '+screens+' 屏' : '';
    undo.hidden = !multiple;
    const limit = $('sessions-more-limit');
    limit.hidden = data.canExtend === true;
    $('sessions-more-help').hidden = !limit.hidden;
    limit.textContent = limit.hidden ? '' : data.extensionLimit || '当前选段无法继续追加。';
    $('sessions-peer').hidden = !data.awaitingPeer;
    if (data.awaitingPeer) {
      more.open = true;
      $('sessions-group').checked = false;
      if (!limit.hidden) limit.textContent = '已达到追加上限。可撤销上一屏，或回到列表重选。';
    }
    $('sessions-repeat').hidden = !data.matchingReport;
    $('sessions-existing').textContent = data.matchingReport
      ? '本次可见选段与上次相同，已有「' + data.matchingReport.label + '」报告。' : '';
  }
  function updateParticipants(data, previous) {
    const menu = $('sessions-self');
    if (data.awaitingPeer) {
      menu.replaceChildren();
      return false;
    }
    // An earlier first speaker can reorder the menu. Only retain the exact
    // same person, never an index or a new suggestion after an update.
    const name = previous?.awaitingPeer ? null : previous?.participants[menu.value]?.name;
    const conflict = name && data.participants.some(p => p.suggested && p.name !== name);
    const choices = [new Option('请选择本人','')];
    data.participants.forEach((person, i) => {
      const selected = previous ? !conflict && name === person.name : person.suggested;
      choices.push(new Option(person.name+' · '+person.count+' 条',String(i),false,selected));
    });
    menu.replaceChildren(...choices);
    return conflict;
  }

  function show(data, previous) {
    updateRange(data);
    return updateParticipants(data, previous);
  }

  function sameConversation(data, previous, client, adding) {
    if (data.scope !== 'visible' || data.name !== previous.name || data.group !== previous.group ||
        (data.platform && data.platform !== client) || !Array.isArray(data.participants)) return false;
    if (previous.group) return !data.awaitingPeer && data.participants.length === 0;
    // A manually checked group box is an export choice, not permission to
    // merge a third speaker into a private window.
    const expected = data.awaitingPeer ? 1 : 2;
    const names = new Set(data.participants.map(person => person?.name));
    if (data.memberCount !== expected || data.participants.length !== expected || names.size !== expected) return false;
    // The single visible speaker must remain part of the pair. Undo can
    // return to the one-speaker starting screen, which clears the identity.
    const [before, after] = adding ? [previous, data] : [data, previous];
    return before.participants.every(p => after.participants.some(q => q.name === p.name));
  }

  function compatible(data, previous, client, adding) {
    if (!sameConversation(data, previous, client, adding) || !data.ticket || data.ticket === previous.ticket) return false;
    const step = adding ? 1 : -1;
    const added = (data.count - previous.count) * step;
    const overlap = (data.overlapRows - previous.overlapRows) * step;
    return data.visibleScreenCount === previous.visibleScreenCount + step &&
      Number.isSafeInteger(data.count) && data.count > 0 && added > 0 &&
      Number.isSafeInteger(data.overlapRows) && data.overlapRows >= 0 && overlap >= 2;
  }

  function screenFeedback(message, warning, button, valid) {
    screenNote.classList.toggle('warning', warning);
    screenNote.textContent = message;
    requestAnimationFrame(() => {
      if (!valid()) return;
      // Disabling a focused button during a request can drop keyboard focus.
      // After the last undo or at the limit, use the remaining action.
      if (more.open && !dialog.contains(document.activeElement)) {
        const next = [button, extend, undo].find(el => !el.hidden && !el.disabled);
        (next || more.querySelector('summary')).focus({preventScroll:true});
      }
      screenNote.scrollIntoView({block:'nearest',behavior:scrollBehavior()});
    });
  }

  function begin(adding) {
    screenNote.classList.remove('warning');
    screenNote.textContent = adding ? '正在核对重叠的消息…' : '正在撤销上一屏…';
  }

  function failed(message, adding, valid) {
    screenFeedback(message || '未能更新选段，已保留原有消息。', true, adding ? extend : undo, valid);
  }

  function changed(data, previous, adding, valid) {
    showExample(false);
    const conflict = show(data, previous);
    const count = Math.abs(data.count - previous.count);
    const overlap = data.overlapRows - previous.overlapRows;
    const change = adding ? '新增 '+count+' 条，重叠 '+overlap+' 条' : '已撤销上一屏，移除 '+count+' 条';
    const hint = conflict ? ' 本人提示有冲突，私聊需重新核对身份。' : '';
    screenFeedback(change+'，合计 '+data.count+' 条。'+hint, !!conflict, adding ? extend : undo, valid);
  }

  function request(adding) {
    const button = adding ? extend : undo;
    if (!more.hidden && more.open && !button.hidden && !button.disabled) return onChange(adding);
  }
  extend.onclick = () => request(true);
  undo.onclick = () => request(false);
  return {clear, lock, show, begin, failed, compatible, changed};
}
