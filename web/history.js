'use strict';

// Address the chosen bookmark directly. A newer report can become current
// while this dialog is open, so never substitute the latest report route.
function openHistoryReport(id) {
  window.open('/history/' + encodeURIComponent(id) + '/report.html', '_blank', 'noopener');
}

// Only the index and monthly aggregates are requested here. The report itself
// is opened by an explicit click, in a separate, authenticated browser view.
function openHistory() {
  if (document.getElementById('history-dialog')) return;
  const dialog = document.createElement('dialog');
  dialog.id = 'history-dialog';
  dialog.setAttribute('aria-labelledby', 'history-title');
  dialog.setAttribute('aria-describedby', 'history-privacy');
  // Keep this template static. Report names and data always use textContent.
  dialog.innerHTML = `
    <header class="dialog-heading">
      <div>
        <h2 id="history-title">历史报告</h2>
        <p id="history-privacy">索引和别名仅存本机，移除记录不删除原报告。</p>
      </div>
      <button id="history-close" type="button" class="close-dialog" aria-label="关闭历史报告" autofocus>×</button>
    </header>
    <p id="history-notice" role="status" hidden></p>
    <div id="history-empty" role="status">
      <svg aria-hidden="true"><use href="#i-book"/></svg>
      <h3 id="history-empty-title">正在读取本机索引…</h3>
      <p id="history-empty-copy"></p>
      <button type="button" id="history-retry" class="button secondary small" hidden>重新读取</button>
      <button type="button" id="history-reset" class="button plain small" hidden>清空索引</button>
    </div>
    <div id="history-workspace" hidden>
      <section class="history-sidebar" aria-labelledby="history-count">
        <div class="history-row">
          <h3 id="history-count" aria-live="polite" aria-atomic="true"></h3>
          <button id="history-clear" type="button" class="text-button">清空索引</button>
        </div>
        <div class="history-search" role="search">
          <svg aria-hidden="true"><use href="#i-search"/></svg>
          <input type="search" id="history-search" aria-label="搜索本机报告" aria-controls="history-list"
            aria-describedby="history-search-tip" aria-keyshortcuts="Control+f Meta+f"
            autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false"
            placeholder="别名、视角、生成日期" enterkeyhint="search">
          <button type="button" id="history-search-clear" aria-label="清除搜索" title="清除搜索 (Esc)" hidden>×</button>
        </div>
        <p id="history-search-tip"></p>
        <div id="history-list" role="group" aria-label="本机报告列表"></div>
      </section>
      <div id="history-prompt" hidden>
        <svg aria-hidden="true"><use href="#i-search"/></svg>
        <h3 id="history-prompt-title"></h3>
        <p id="history-prompt-copy"></p>
        <button type="button" id="history-show-all" class="button secondary small">查看全部报告</button>
      </div>
      <section id="history-detail" aria-labelledby="history-name">
        <div class="history-row">
          <div>
            <div class="history-naming">
              <h3 id="history-name"></h3>
              <button id="history-alias-edit" class="text-button" type="button"
                aria-controls="history-alias-form" aria-expanded="false">添加别名</button>
            </div>
            <p id="history-info"></p>
          </div>
          <div class="history-actions">
            <button id="history-forget" type="button" class="button plain small">移除记录</button>
            <button id="history-open" type="button" class="button primary small">
              打开报告<svg aria-hidden="true"><use href="#i-export"/></svg>
            </button>
          </div>
        </div>
        <form id="history-alias-form" hidden>
          <label for="history-alias">本机别名</label>
          <input id="history-alias" type="text" autocomplete="off" autocorrect="off" spellcheck="false"
            aria-describedby="history-alias-note" placeholder="例如，春季项目复盘" required>
          <p id="history-alias-note">最多 40 个字符。别名不会写入原报告，也不会发送给 AI。</p>
          <div class="history-alias-actions">
            <button id="history-alias-delete" type="button" class="text-button" hidden>删除别名</button>
            <button id="history-alias-cancel" type="button" class="button plain small">取消</button>
            <button id="history-alias-save" type="submit" class="button primary small">保存别名</button>
          </div>
        </form>
        <div class="history-compare">
          <label for="history-other">对比报告</label><select id="history-other" title="从全部可用报告中选择"></select>
        </div>
        <p id="history-overlap" role="status" hidden></p>
        <div id="history-loading" role="status"></div>
        <button type="button" class="text-button" id="history-reload" hidden>重试</button>
        <div id="history-results" hidden>
          <div class="history-row">
            <select id="history-metric" aria-label="月度图表指标">
              <option value="messageCount">每月消息量</option>
              <option value="activeDays">活跃天数</option>
            </select>
            <div class="history-month-picker">
              <button type="button" id="history-prev" aria-label="上一个有记录的月份"><svg aria-hidden="true"><use href="#i-chevron"/></svg></button>
              <select id="history-month" aria-label="查看月份"></select>
              <button type="button" id="history-next" aria-label="下一个有记录的月份"><svg aria-hidden="true"><use href="#i-chevron"/></svg></button>
            </div>
          </div>
          <div id="history-chart" role="group"></div>
          <div id="history-breakdown" aria-live="polite" aria-atomic="true"></div>
        </div>
        <div id="history-notes"></div>
      </section>
    </div>`;
  document.body.append(dialog);

  const modes = { local: '离线分析', ai: 'AI 分析', local_fallback: '离线回退' };
  const tones = { positive: '正向', negative: '负向', mixed: '混合', unmarked: '未标记' };
  const scopes = {
    selected_messages_only: '仅选中的消息',
    visible_messages_only: '仅当前可见消息',
    screenshots_only: '仅截图记录',
    partial: '档案不完整',
    complete: '档案标记为完整',
    unverified: '完整性未经核验',
    unknown: '完整性未知',
  };
  const platform = (item) => ({ QQ: 'QQ', WeChat: '微信' }[item.platform] || '');
  const origin = (report) => (platform(report) || '本机档案') + ' · ' + (scopes[report.historyCompleteness] || scopes.unknown);
  const count = (n) => n.toLocaleString('zh-CN');
  const timestamp = (entry) => entry.generatedAt.replace('T', ' ').slice(0, 19);
  const title = (entry) => entry.label + ' · ' + (modes[entry.mode] || '关系报告');
  let entries = [], cards = [], current, series, months;
  let revision = 0;
  let updating = false;
  const month = $('history-month');
  const metric = $('history-metric');
  for (const [key, label] of Object.entries(tones)) metric.append(new Option(label + '占比', key));
  const other = $('history-other');
  const list = $('history-list');
  const search = $('history-search');
  const clearSearch = $('history-search-clear');
  const clearIndex = $('history-clear');
  const detail = $('history-detail');
  const notice = $('history-notice');
  const alias = $('history-alias');
  const edit = $('history-alias-edit');
  const aliasForm = $('history-alias-form');

  function editAlias(editing) {
    edit.setAttribute('aria-expanded', String(editing));
    aliasForm.hidden = !editing;
    alias.value = editing ? current.alias || '' : '';
    alias.setCustomValidity('');
    $('history-alias-delete').hidden = !current.alias;
    if (editing) {
      notice.hidden = true;
      alias.focus();
      alias.select();
    }
  }

  function node(tag, className, text) {
    const item = document.createElement(tag);
    if (className) item.className = className;
    if (text != null) item.textContent = text;
    return item;
  }

  // SVG geometry works under the workspace's no-inline-styles policy.
  function svg(tag, attributes) {
    const item = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [key, value] of Object.entries(attributes)) item.setAttribute(key, value);
    return item;
  }

  function breakdown(report, index) {
    const panel = node('div', 'history-sample');
    const role = index ? '对比' : '当前';
    const row = report.rows.get(month.value);
    const heading = node('h4');
    heading.append(node('span', 'history-key history-series-' + index, role), node('span', '', report.alias || report.label));
    panel.append(heading, node('p', 'history-origin', origin(report)));
    if (!row) {
      panel.append(node('p', 'history-muted', '这份报告没有该月数据'));
      return panel;
    }
    const totals = node('div', 'history-totals');
    totals.append(node('strong', '', count(row.messageCount)), node('span', '', '条消息'));
    totals.append(node('span', '', row.activeDays == null ? '· 活跃天数未知' : '· 活跃 ' + count(row.activeDays) + ' 天'));
    panel.append(totals);
    if (!row.textCount || !row.counts) {
      const empty = row.textCount === 0 ? '当月没有可分析文字' : '该月缺少情感统计';
      panel.append(node('p', 'history-muted', report.label === '群聊' ? '群聊不统计成员情感' : empty));
      return panel;
    }
    const stack = svg('svg', { viewBox: '0 0 100 1', preserveAspectRatio: 'none', 'aria-hidden': true });
    const legend = node('div', 'history-legend');
    let start = 0;
    for (const [key, label] of Object.entries(tones)) {
      const n = row.counts[key];
      const percent = (100 * n) / row.textCount;
      stack.append(svg('rect', { x: start, width: percent, height: 1, class: 'history-' + key }));
      start += percent;
      const line = node('div');
      line.append(node('i', 'history-' + key), node('span', '', label),
        node('b', '', count(n)), node('span', 'history-muted', percent.toFixed(1) + '%'));
      legend.append(line);
    }
    panel.append(node('p', 'history-muted', '情感占比以 ' + count(row.textCount) + ' 条有效文字为分母'), stack, legend);
    return panel;
  }

  function drawMonth() {
    const selected = month.selectedIndex;
    $('history-prev').disabled = selected <= 0;
    $('history-next').disabled = selected >= months.length - 1;
    const chart = $('history-chart');
    // Keep a stable scale across both reports and all pages of six months.
    const page = Math.max(0, Math.min(Math.floor(selected / 6) * 6, months.length - 6));
    const unit = { messageCount: ' 条', activeDays: ' 天' }[metric.value];
    const peak = unit ? Math.max(1, ...series.map((s) => s.peaks[metric.value])) : 100;
    const heading = metric.selectedOptions[0].textContent;
    chart.setAttribute('aria-label', heading + '，选择月份可查看详细数据');
    const columns = months.slice(page, page + 6).map((key) => {
      const button = node('button', 'history-column');
      button.type = 'button';
      button.setAttribute('aria-pressed', String(key === month.value));
      const bars = svg('svg', { viewBox: '0 0 40 64', preserveAspectRatio: 'none', 'aria-hidden': true });
      const labels = [key];
      series.forEach((report, index) => {
        const row = report.rows.get(key);
        const value = unit ? row?.[metric.value] : row?.textCount ? 100 * row.counts[metric.value] / row.textCount : null;
        const description = value == null ? '无数据' : unit ? count(value) + unit : heading + ' ' + value.toFixed(1) + '%';
        labels.push((index ? '对比 ' : '当前 ') + description);
        if (value == null) return;
        const height = (64 * value) / peak;
        bars.append(svg('rect', { x: series.length === 1 ? 9 : index * 22 + 1, y: 64 - height,
          width: series.length === 1 ? 22 : 16, height, rx: 2, class: 'history-series-' + index }));
      });
      button.title = labels.join(' · ');
      button.setAttribute('aria-label', button.title);
      button.append(bars, node('span', '', key.slice(2).replace('-', '.')));
      button.onclick = () => {
        month.value = key;
        drawMonth();
        chart.querySelector('[aria-pressed=true]').focus({ preventScroll: true });
      };
      return button;
    });
    chart.replaceChildren(...columns);
    $('history-breakdown').replaceChildren(...series.map(breakdown));
  }

  async function compare() {
    const request = ++revision;
    const status = $('history-loading');
    $('history-results').hidden = true;
    $('history-reload').hidden = true;
    $('history-notes').replaceChildren();
    const overlap = $('history-overlap');
    overlap.hidden = true;
    month.disabled = true;
    status.textContent = current.available ? '正在读取逐月统计…' : '原报告不可用，文件可能已经移动。';
    if (!current.available) return;
    const body = { id: current.id };
    if (other.value) body.otherId = other.value;
    try {
      const result = await api('history/compare', body);
      if (request !== revision || !dialog.open) return;
      series = result.series.map((s) => ({
        label: s.label, alias: s.alias, platform: s.platform, historyCompleteness: s.historyCompleteness,
        rows: new Map(s.monthly.map((row) => [row.month, row])),
        hasSentiment: s.monthly.some((row) => row.textCount > 0),
        peaks: {
          messageCount: s.monthly.reduce((max, row) => Math.max(max, row.messageCount), 0),
          activeDays: s.monthly.reduce((max, row) => Math.max(max, row.activeDays || 0), 0),
        },
      }));
      if (result.overlap) {
        const { status, start, end, days } = result.overlap;
        overlap.textContent = status === 'overlap'
          ? '样本期重叠 ' + count(days) + ' 天 · ' + (start === end ? start : start + ' 至 ' + end)
          : status === 'disjoint' ? '两份报告的样本期没有重叠' : '样本日期缺失，无法判断是否重叠';
        overlap.hidden = false;
      }
      $('history-notes').replaceChildren(...result.limitations.map((text) => node('p', '', text)));
      months = [...new Set(series.flatMap((s) => [...s.rows.keys()]))].sort();
      status.textContent = months.length ? '' : '报告中没有逐月统计，仍可打开原报告。';
      if (!months.length) {
        month.replaceChildren();
        $('history-notes').prepend(...series.map((s) => node('p', '', (s.alias || s.label) + ' · ' + origin(s))));
        return;
      }
      const previous = month.value;
      const options = document.createDocumentFragment();
      for (const key of months) options.append(new Option(key, key));
      month.replaceChildren(options);
      month.value = months.includes(previous) ? previous : months[months.length - 1];
      month.disabled = false;
      const hasSentiment = series.some((s) => s.hasSentiment);
      const hasDays = series.some((s) => s.peaks.activeDays);
      metric.disabled = !hasSentiment && !hasDays;
      for (const option of metric.options) {
        if (option.value === 'activeDays') option.disabled = !hasDays;
        else if (option.value !== 'messageCount') option.disabled = !hasSentiment;
      }
      if (metric.selectedOptions[0]?.disabled) metric.value = 'messageCount';
      drawMonth();
      $('history-results').hidden = false;
    } catch (error) {
      if (request !== revision || !dialog.open) return;
      status.textContent = error.message;
      $('history-reload').hidden = false;
    }
  }

  function select(entry, preserve = false) {
    current = entry;
    detail.hidden = false;
    $('history-prompt').hidden = true;
    editAlias(false);
    edit.textContent = entry.alias ? '编辑别名' : '添加别名';
    notice.hidden = true;
    for (const button of list.children) button.setAttribute('aria-pressed', String(button.dataset.id === entry.id));
    $('history-name').textContent = entry.alias || title(entry);
    $('history-info').textContent = (entry.alias ? title(entry) + ' · ' : '') +
      count(entry.messageCount) + ' 条消息 · 活跃 ' + count(entry.activeDays) + ' 天';
    $('history-open').disabled = !entry.available;
    const choices = entries.filter((item) => item.id !== entry.id && item.available);
    const selected = other.value;
    other.replaceChildren(new Option('仅查看当前报告', ''), ...choices.map((item) =>
      new Option((item.alias || title(item)) + ' · ' + timestamp(item), item.id)));
    other.parentElement.hidden = !entry.available || !choices.length;
    if (preserve && choices.some((item) => item.id === selected)) other.value = selected;
    if (!preserve) {
      month.replaceChildren();
      metric.value = 'messageCount';
    }
    detail.scrollTop = 0;
    compare();
  }

  // Build this once from the local index. Typing never loads a report or sends search terms.
  const fold = (text) => text.normalize('NFKC').toLowerCase();
  function indexCard(item) {
    const button = node('button', 'history-entry');
    button.type = 'button';
    button.dataset.id = item.id;
    const source = platform(item);
    const generated = timestamp(item);
    const date = generated.slice(0, 10);
    const [year, mm, dd] = date.split('-');
    const words = [item.alias, title(item).replace(/\s+/g, ''), generated, date.replaceAll('-', ''),
      date.replaceAll('-', '/'), date.replaceAll('-', '.'), year + '年' + Number(mm) + '月' + Number(dd) + '日',
      year + '年' + mm + '月' + dd + '日',
      source, source && item.platform];
    if (item.alias) button.append(node('strong', '', item.alias));
    button.append(node(item.alias ? 'span' : 'strong', '', title(item)),
      node('span', '', (source ? source + ' · ' : '') + generated + ' 生成'),
      node('span', '', item.start && item.end ? item.start + ' 至 ' + item.end : '日期范围未知'));
    if (!item.available) button.append(node('span', 'history-lost', '文件不可用'));
    button.onclick = () => select(item);
    return { button, text: fold(words.join('\n')) };
  }

  function filterList() {
    const terms = fold(search.value).trim().split(/\s+/).filter(Boolean);
    const matches = cards.filter((card) => terms.every((term) => card.text.includes(term)));
    const filtering = !!search.value;
    clearIndex.hidden = filtering;
    clearIndex.disabled = filtering;
    clearSearch.hidden = !filtering;
    $('history-count').textContent = filtering ? '匹配 ' + count(matches.length) + ' / ' + count(cards.length)
      : '本机报告 · ' + count(cards.length);
    list.replaceChildren(...matches.map((card) => card.button));
    list.hidden = !matches.length;
    // Preserve the exact comparison while it still belongs to the selected row.
    // If the row drops out, wait for an explicit choice instead of opening another report.
    const selected = matches.find(({ button }) => button.dataset.id === current?.id);
    for (const card of matches) card.button.setAttribute('aria-pressed', String(card === selected));
    detail.hidden = !selected;
    $('history-prompt').hidden = !!selected;
    if (selected) return selected.button.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    list.scrollTop = list.scrollLeft = 0;
    $('history-prompt-title').textContent = matches.length ? '选择一份报告' : '没有匹配的报告';
    $('history-prompt-copy').textContent = matches.length ? '点选列表中的报告，或在搜索框按回车查看第一份。'
      : '试试更短的别名、视角或生成日期。搜索范围仅限本机索引。';
    $('history-show-all').hidden = !!matches.length;
  }

  function resetSearch() {
    search.value = '';
    notice.hidden = true;
    filterList();
    search.focus();
  }

  function searchKeys(event) {
    if (event.isComposing || event.defaultPrevented || updating || !entries.length) return;
    if ((event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === 'f') {
      event.preventDefault();
      search.focus();
      search.select();
      return;
    }
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    if (event.key === 'Escape' && search.value) {
      event.preventDefault();
      resetSearch();
      return;
    }
    const target = event.target;
    if (target === search && event.key === 'Enter') {
      event.preventDefault();
      const first = list.firstElementChild;
      if (first && first.dataset.id !== current?.id) first.click();
      first?.focus();
      return;
    }
    let next;
    if (target === search && event.key === 'ArrowDown') next = list.firstElementChild;
    if (target.parentElement === list) {
      if (event.key === 'ArrowDown' || event.key === 'ArrowRight') next = target.nextElementSibling;
      if (event.key === 'ArrowUp' || event.key === 'ArrowLeft') next = target.previousElementSibling || search;
      if (event.key === 'Home') next = list.firstElementChild;
      if (event.key === 'End') next = list.lastElementChild;
    }
    if (next) {
      event.preventDefault();
      next.focus();
    }
  }

  function render(items, preserve = false) {
    entries = items;
    cards = items.map(indexCard);
    $('history-workspace').hidden = !items.length;
    $('history-empty').hidden = !!items.length;
    list.replaceChildren();
    if (!items.length) {
      current = null;
      detail.hidden = true;
      $('history-empty-title').textContent = '暂无历史报告';
      $('history-empty-copy').textContent = '生成一份关系报告后，就可以在这里回看和对比。';
      return;
    }
    const example = items.find(platform) || items[0];
    const terms = [platform(example) || example.label.split(' · ')[0], example.mode === 'ai' ? 'AI' : '离线'];
    $('history-search-tip').textContent = '用空格组合关键词，如「' + terms.join(' ') + '」';
    const previous = items.find((e) => e.id === current?.id);
    current = previous || (search.value ? null : items.find((e) => e.available) || items[0]);
    if (current) select(current, preserve);
    filterList();
  }

  async function load(action, value) {
    if (updating) return;
    const clear = action === 'clear';
    const rename = action === 'alias';
    if (clear && search.value) return;
    if (action && !clear && (!current || detail.hidden)) return;
    if (action && !rename && !confirm((clear ? '清空本机的全部报告索引？' : '从本机索引移除这份报告？') +
        '\n原报告和聊天档案都会保留。')) return;
    updating = true;
    notice.hidden = true;
    $('history-retry').hidden = true;
    $('history-reset').hidden = true;
    $('history-empty-title').textContent = '正在读取本机索引…';
    $('history-empty-copy').textContent = '';
    $('history-workspace').inert = true;
    try {
      const body = action && !clear ? { id: current.id } : {};
      if (rename) body.alias = value;
      const data = action ? await api('history/' + action, body) : await api('history');
      if (!dialog.open) return;
      revision++;
      render(data.entries, rename);
      if (action) {
        notice.textContent = rename ? (value ? '别名已保存在本机。' : '已删除本机别名。')
          : clear ? '索引已清空，原报告已保留。' : '记录已移除，原报告已保留。';
        notice.hidden = false;
        $('history-workspace').inert = false;
        (detail.hidden && entries.length ? search : rename ? edit : $('history-close')).focus();
      }
    } catch (error) {
      if (!dialog.open) return toast(error.message);
      if (!entries.length) {
        $('history-empty-title').textContent = '暂时无法读取历史报告';
        $('history-empty-copy').textContent = error.message;
        $('history-retry').hidden = false;
        $('history-reset').hidden = false;
      } else {
        notice.textContent = error.message;
        notice.hidden = false;
      }
    } finally {
      updating = false;
      if (dialog.open) $('history-workspace').inert = false;
    }
  }

  $('history-prev').onclick = () => { month.selectedIndex--; drawMonth(); };
  $('history-next').onclick = () => { month.selectedIndex++; drawMonth(); };
  month.onchange = drawMonth;
  metric.onchange = drawMonth;
  other.onchange = compare;
  $('history-reload').onclick = compare;
  $('history-retry').onclick = () => load();
  $('history-reset').onclick = () => load('clear');
  dialog.addEventListener('keydown', searchKeys);
  search.oninput = () => { notice.hidden = true; filterList(); };
  clearSearch.onclick = resetSearch;
  $('history-show-all').onclick = resetSearch;
  clearIndex.onclick = () => load('clear');
  $('history-forget').onclick = () => load('forget');
  edit.onclick = () => editAlias(aliasForm.hidden);
  $('history-alias-cancel').onclick = () => { editAlias(false); edit.focus(); };
  aliasForm.onkeydown = (event) => {
    if (event.key !== 'Escape' || event.isComposing) return;
    event.preventDefault();
    $('history-alias-cancel').click();
  };
  alias.oninput = () => alias.setCustomValidity('');
  aliasForm.onsubmit = (event) => {
    event.preventDefault();
    const value = alias.value.normalize('NFC').trim();
    if (!value || Array.from(value).length > 40) {
      alias.setCustomValidity('别名请使用 1 至 40 个可见字符。');
      alias.reportValidity();
      return;
    }
    load('alias', value);
  };
  $('history-alias-delete').onclick = () => load('alias', '');
  $('history-open').onclick = () => openHistoryReport(current.id);
  $('history-close').onclick = () => dialog.close();
  dialog.onclick = (event) => { if (event.target === dialog) dialog.close(); };
  dialog.onclose = () => {
    revision++;
    dialog.remove();
  };
  dialog.showModal();
  return load();
}
