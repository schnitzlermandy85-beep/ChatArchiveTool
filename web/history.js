'use strict';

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
        <p id="history-privacy">索引仅存本机，移除记录不删除原报告。</p>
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
          <h3 id="history-count"></h3>
          <button id="history-clear" type="button" class="text-button">清空索引</button>
        </div>
        <div id="history-list"></div>
      </section>
      <section id="history-detail" aria-labelledby="history-name">
        <div class="history-row">
          <div><h3 id="history-name"></h3><p id="history-info"></p></div>
          <div class="history-actions">
            <button id="history-forget" type="button" class="button plain small">移除记录</button>
            <button id="history-open" type="button" class="button primary small">
              打开报告<svg aria-hidden="true"><use href="#i-export"/></svg>
            </button>
          </div>
        </div>
        <div class="history-compare">
          <label for="history-other">对比报告</label><select id="history-other"></select>
        </div>
        <div id="history-loading" role="status"></div>
        <button type="button" class="text-button" id="history-reload" hidden>重试</button>
        <div id="history-results" hidden>
          <div class="history-row">
            <select id="history-metric" aria-label="月度图表指标">
              <option value="messageCount">每月消息量</option>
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
  const count = (n) => n.toLocaleString('zh-CN');
  const timestamp = (entry) => entry.generatedAt.replace('T', ' ').slice(0, 19);
  const title = (entry) => entry.label + ' · ' + (modes[entry.mode] || '关系报告');
  let entries = [], current, series, months;
  let revision = 0;
  let updating = false;
  const month = $('history-month');
  const metric = $('history-metric');
  for (const [key, label] of Object.entries(tones)) metric.append(new Option(label + '占比', key));
  const other = $('history-other');
  const list = $('history-list');
  const detail = $('history-detail');
  const notice = $('history-notice');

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
    heading.append(node('span', 'history-key history-series-' + index, role), node('span', '', report.label));
    panel.append(heading);
    if (!row) {
      panel.append(node('p', 'history-muted', '这份报告没有该月数据'));
      return panel;
    }
    const totals = node('div', 'history-totals');
    totals.append(node('strong', '', count(row.messageCount)), node('span', '', '条消息'));
    if (row.textCount != null) totals.append(node('span', '', '· 文字 ' + count(row.textCount) + ' 条'));
    panel.append(totals);
    if (!row.textCount || !row.counts) {
      const empty = row.textCount === 0 ? '当月没有可分析文字' : '该月缺少情感统计';
      panel.append(node('p', 'history-muted', report.label === '群聊' ? '群聊报告只统计消息量' : empty));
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
    panel.append(stack, legend);
    return panel;
  }

  function drawMonth() {
    const selected = month.selectedIndex;
    $('history-prev').disabled = selected <= 0;
    $('history-next').disabled = selected >= months.length - 1;
    const chart = $('history-chart');
    // Keep a stable scale across both reports and all pages of six months.
    const page = Math.max(0, Math.min(Math.floor(selected / 6) * 6, months.length - 6));
    const volume = metric.value === 'messageCount';
    const peak = volume ? Math.max(1, ...series.map((s) => s.peak)) : 100;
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
        const value = volume ? row?.messageCount : row?.textCount ? 100 * row.counts[metric.value] / row.textCount : null;
        const description = value == null ? '无数据' : volume ? count(value) + ' 条' : heading + ' ' + value.toFixed(1) + '%';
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
    month.disabled = true;
    status.textContent = current.available ? '正在读取逐月统计…' : '原报告不可用，文件可能已经移动。';
    if (!current.available) return;
    const body = { id: current.id };
    if (other.value) body.otherId = other.value;
    try {
      const result = await api('history/compare', body);
      if (request !== revision || !dialog.open) return;
      series = result.series.map((s) => ({
        label: s.label,
        rows: new Map(s.monthly.map((row) => [row.month, row])),
        hasSentiment: s.monthly.some((row) => row.textCount > 0),
        peak: s.monthly.reduce((max, row) => Math.max(max, row.messageCount), 0),
      }));
      months = [...new Set(series.flatMap((s) => [...s.rows.keys()]))].sort();
      status.textContent = months.length ? '' : '报告中没有逐月统计，仍可打开原报告。';
      if (!months.length) {
        month.replaceChildren();
        return;
      }
      const previous = month.value;
      const options = document.createDocumentFragment();
      for (const key of months) options.append(new Option(key, key));
      month.replaceChildren(options);
      month.value = months.includes(previous) ? previous : months[months.length - 1];
      month.disabled = false;
      metric.disabled = !series.some((s) => s.hasSentiment);
      if (metric.disabled) metric.value = 'messageCount';
      drawMonth();
      $('history-results').hidden = false;
      $('history-notes').replaceChildren(...result.limitations.map((text) => node('p', '', text)));
    } catch (error) {
      if (request !== revision || !dialog.open) return;
      status.textContent = error.message;
      $('history-reload').hidden = false;
    }
  }

  function select(entry) {
    current = entry;
    for (const button of list.children) button.setAttribute('aria-pressed', String(button.dataset.id === entry.id));
    $('history-name').textContent = title(entry);
    $('history-info').textContent = count(entry.messageCount) + ' 条消息 · 活跃 ' + count(entry.activeDays) + ' 天';
    $('history-open').disabled = !entry.available;
    const choices = entries.filter((item) => item.id !== entry.id && item.available);
    other.replaceChildren(new Option('仅查看当前报告', ''), ...choices.map((item) =>
      new Option(title(item) + ' · ' + timestamp(item), item.id)));
    other.parentElement.hidden = !entry.available || !choices.length;
    month.replaceChildren();
    metric.value = 'messageCount';
    detail.scrollTop = 0;
    compare();
  }

  function render(items) {
    entries = items;
    $('history-workspace').hidden = !items.length;
    $('history-empty').hidden = !!items.length;
    list.replaceChildren();
    if (!items.length) {
      $('history-empty-title').textContent = '暂无历史报告';
      $('history-empty-copy').textContent = '生成一份关系报告后，就可以在这里回看和对比。';
      return;
    }
    $('history-count').textContent = '本机报告 · ' + count(items.length);
    for (const item of items) {
      const button = node('button', 'history-entry');
      button.type = 'button';
      button.dataset.id = item.id;
      button.append(node('strong', '', title(item)), node('span', '', timestamp(item) + ' 生成'),
        node('span', '', item.start && item.end ? item.start + ' 至 ' + item.end : '日期范围未知'));
      if (!item.available) button.append(node('span', 'history-lost', '文件不可用'));
      button.onclick = () => select(item);
      list.append(button);
    }
    select(items.find((e) => e.id === current?.id) || items.find((e) => e.available) || items[0]);
  }

  async function load(action) {
    if (updating) return;
    const clear = action === 'clear';
    if (action && !confirm((clear ? '清空本机的全部报告索引？' : '从本机索引移除这份报告？') +
        '\n原报告和聊天档案都会保留。')) return;
    updating = true;
    notice.hidden = true;
    $('history-retry').hidden = true;
    $('history-reset').hidden = true;
    $('history-empty-title').textContent = '正在读取本机索引…';
    $('history-empty-copy').textContent = '';
    $('history-workspace').inert = true;
    try {
      const data = action ? await api('history/' + action, clear ? {} : { id: current.id }) : await api('history');
      if (!dialog.open) return;
      revision++;
      render(data.entries);
      if (action) {
        notice.textContent = clear ? '索引已清空，原报告已保留。' : '记录已移除，原报告已保留。';
        notice.hidden = false;
        $('history-close').focus();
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
  $('history-clear').onclick = () => load('clear');
  $('history-forget').onclick = () => load('forget');
  $('history-open').onclick = () => window.open('/history/' + encodeURIComponent(current.id) + '/report.html', '_blank', 'noopener');
  $('history-close').onclick = () => dialog.close();
  dialog.onclick = (event) => { if (event.target === dialog) dialog.close(); };
  dialog.onclose = () => {
    revision++;
    dialog.remove();
  };
  dialog.showModal();
  return load();
}
