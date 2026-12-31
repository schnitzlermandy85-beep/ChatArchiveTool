'use strict';
const $ = (id) => document.getElementById(id);
const auth = document.querySelector('meta[name="archive-token"]').content;
let platform = 'QQ',
  mode = 'direct',
  selectedSession = null,
  sessionItems = [],
  state = {},
  lastLog = 0,
  toastTimer,
  closing = false,
  offlineNotified = false;
let activeView = 'export';
let screenshotPending = false, intakePending = false;
let wechatSupported = true,
  voiceAvailable = true,
  wechatMac = false;
const importFields = typeof createImportFields === 'function' ? createImportFields() : null;
function workspaceBusy() {
  return !!state.busy || analysis.pending || screenshotPending || intakePending || copyPending;
}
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
  if (!response.ok) throw new Error(data.error || '请求未完成，请重试。');
  return data;
}
function toast(message) {
  $('toast').textContent = message;
  $('toast').hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ($('toast').hidden = true), 5000);
}
function closeMenu() {
  $('session-menu').hidden = true;
  $('session-button').setAttribute('aria-expanded', 'false');
}
function selectSession(item) {
  selectedSession = item.index;
  flowUI?.prepareNext();
  $('session-button').querySelector('span').textContent = item.kind + ' · ' + item.name;
  $('session-button').classList.add('has-value');
  closeMenu();
  refreshReadiness();
  $('session-button').focus();
}
function renderSessions() {
  const query = $('session-search').value.trim().toLowerCase();
  const items = sessionItems.filter((c) => (c.name + ' ' + c.kind).toLowerCase().includes(query));
  $('session-options').replaceChildren();
  for (const item of items) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'session-option';
    button.setAttribute('role', 'option');
    button.setAttribute('aria-selected', String(selectedSession === item.index));
    const kind = document.createElement('span');
    kind.className = 'session-kind';
    kind.textContent = item.kind;
    const name = document.createElement('span');
    name.className = 'session-name';
    name.textContent = item.name;
    button.append(kind, name);
    button.addEventListener('click', () => selectSession(item));
    $('session-options').append(button);
  }
  if (!items.length) {
    const p = document.createElement('p');
    p.className = 'menu-empty';
    p.textContent = '没有匹配的好友或群聊';
    $('session-options').append(p);
  }
  $('session-total').textContent = items.length + ' 个会话';
}
function updatePlatform() {
  if (platform === 'WeChat' && !wechatSupported && !wechatMac && mode === 'direct') {
    mode = 'import';
    updateMode();
  }
  document.querySelectorAll('[data-platform]').forEach((button) => {
    const active = button.dataset.platform === platform;
    button.classList.toggle('selected', active);
    button.setAttribute('aria-pressed', String(active));
  });
  $('wechat-native-guide').hidden = platform !== 'WeChat' || !wechatMac || mode !== 'import';
  $('source-badge').textContent = platform === 'QQ' ? 'QQ' : '微信';
  $('source-badge').classList.toggle('wechat-badge', platform === 'WeChat');
  $('qq-fields').hidden = platform !== 'QQ';
  $('wechat-fields').hidden = platform !== 'WeChat';
  $('qq-advanced').hidden = platform !== 'QQ';
  $('wechat-advanced').hidden = platform !== 'WeChat';
  $('media-field').hidden = platform !== 'QQ';
  $('source').placeholder = platform === 'QQ' ? '选择 QCE 消息文件或目录' : '选择微信聊天导出文件或目录';
  $('import-hint').textContent =
    platform === 'QQ'
      ? '支持 QQChatExporter 的 JSON、JSONL、消息 ZIP 或分块导出目录。'
      : '支持聊天记录 TXT、微信分享的 ZIP 或 chat_full_parsed.json 所在目录。手机官方传输到电脑微信的记录无法直接导入。';
  updateMode();
}
function officialWechat() {
  return platform === 'WeChat' && wechatMac && mode === 'direct';
}
function updateMode() {
  const official = officialWechat();
  $('wechat-official-guide').hidden = !official;
  $('export-save-card').hidden = official;
  $('export-footer').hidden = official;
  $('export-result-column').hidden = official;
  $('export-view').classList.toggle('official-layout', official);
  document.querySelector('[data-mode="direct"]').textContent =
    platform === 'WeChat' && wechatMac ? '微信官方导出' : '直接导出';
  document.querySelectorAll('[data-mode]').forEach((button) => {
    const active = button.dataset.mode === mode;
    button.classList.toggle('active', active);
    button.setAttribute('aria-pressed', String(active));
  });
  $('wechat-native-guide').hidden = platform !== 'WeChat' || !wechatMac || mode !== 'import';
  $('direct-fields').hidden = mode !== 'direct' || official;
  $('import-fields').hidden = mode !== 'import';
  document.querySelector('.source-card>.advanced').hidden = mode !== 'direct' || official;
  refreshReadiness();
  closeMenu();
}
function ready() {
  if (officialWechat()) return false;
  if (!$('output').value.trim()) return false;
  if (mode === 'import') return !!$('source').value.trim() && !importFields?.pending;
  return platform === 'QQ' ? selectedSession !== null : !!$('keyword').value.trim() && !!state.wechatReady;
}
function refreshReadiness() {
  const busy = workspaceBusy();
  $('intake-start').disabled = busy || !!importFields?.pending;
  $('try-demo').hidden = !demoArchive || !['export', 'analysis'].includes(activeView);
  $('try-demo').disabled = busy;
  $('start').querySelector('span').textContent = busy
    ? '正在处理…'
    : mode === 'import'
      ? '开始整合'
      : '开始导出';
  $('stop').hidden = !state.busy || (!state.localIO && ['connect', 'analyze'].includes(state.operation));
  $('stop').disabled = state.status === 'stopping';
  document.querySelectorAll('[data-platform],[data-mode]').forEach((b) => (b.disabled = busy));
  document
    .querySelectorAll('#export-form input,#export-form .browse,#export-form .text-button,#install')
    .forEach((el) => (el.disabled = busy));
  importFields?.refresh(busy);
  $('export-save-card').classList.toggle('direct-messages-only', platform === 'QQ' && mode === 'direct' && $('qq-messages-only').checked);
  renderCopyActions();
  $('start').disabled = busy || !ready();
  $('install').disabled =
    wechatMac || busy || !wechatSupported || (wechatMac && !!state.wechatPreflight?.blocked);
  document.querySelectorAll('[data-component]').forEach((b) => (b.disabled = busy));
  $('install-qq').disabled = busy || state.qceInstallSupported === false;
  $('start-qq').disabled = busy || !state.qceInstalled;
  document.querySelector('[data-mode="direct"]').disabled =
    busy || (platform === 'WeChat' && !wechatSupported && !wechatMac);
  $('enable-wechat-share').disabled = busy;
  $('transcribe').disabled = busy || !voiceAvailable;
  document.querySelectorAll('[data-help]').forEach((b) => (b.disabled = false));
  $('connect').disabled = busy;
  $('connect').classList.toggle('spinning', busy && state.operation === 'connect');
  $('connect').querySelector('span').textContent =
    busy && state.operation === 'connect' ? '连接中' : sessionItems.length ? '刷新' : '准备并连接 QQ';
  $('session-button').disabled = busy || !sessionItems.length;
  $('ready-hint').textContent = copyPending || state.localIO === 'save-text' ? '正在另存聊天记录'
    : intakePending || state.localIO === 'intake' ? '正在本机识别文件'
    : state.localIO === 'participants' ? '正在读取微信昵称'
    : busy
    ? state.status === 'stopping'
      ? '正在安全结束当前任务'
      : state.operation === 'analyze' || analysis.pending
        ? '正在处理关系分析，请稍候'
        : '正在创建档案，请稍候'
    : mode === 'import'
      ? importFields?.hint() || '请选择消息文件或导出目录'
      : ready()
        ? '设置已就绪，可以开始'
        : platform === 'QQ'
          ? '连接 QQ 并选择会话后即可开始'
          : state.wechatReady
            ? '填写好友或群名后即可开始'
            : wechatMac
              ? '请按手机与电脑微信的提示传输记录'
              : '在来源设置中安装微信组件';
  refreshAnalysisReadiness();
  flowUI?.render();
}
function renderLogs(logs) {
  if (!logs.length) return;
  const last = logs[logs.length - 1].id;
  if (last === lastLog) return;
  lastLog = last;
  const bottom = $('log-list').scrollTop + $('log-list').clientHeight >= $('log-list').scrollHeight - 35;
  $('log-list').replaceChildren();
  for (const log of logs) {
    const row = document.createElement('div');
    row.className = 'log-row';
    const time = document.createElement('time');
    time.textContent = log.time;
    const text = document.createElement('span');
    text.textContent = log.text;
    row.append(time, text);
    $('log-list').append(row);
  }
  $('log-count').textContent = logs.length;
  if (bottom) $('log-list').scrollTop = $('log-list').scrollHeight;
}
function renderComponents(data) {
  if (data.wechatMac !== undefined) wechatMac = !!data.wechatMac;
  if (data.wechatSupported !== undefined) wechatSupported = !!data.wechatSupported;
  $('app-version').textContent = data.appVersion || 'dev';
  $('wechat-native-guide').hidden = platform !== 'WeChat' || !wechatMac || mode !== 'import';
  document.querySelectorAll('.mac-only').forEach((el) => (el.hidden = !wechatMac));
  $('qq-component-status').textContent = data.qceInstalled
    ? 'QQ 导出组件已安装'
    : '尚未安装内置 QQ 导出组件；也可连接已有本机服务';
  $('wechat-ready').textContent =
    data.wechatPreflight?.blocked && !data.wechatReady
      ? data.wechatPreflight.title
      : !wechatSupported
        ? '请选择微信官方导出指引或整合已有文件'
        : data.wechatReady
          ? '微信读取配置已就绪；可检查连接或开始导出'
          : wechatMac
            ? data.wechatInstalled
              ? '组件已安装，请连接已登录微信'
              : '请先安装微信 Mac 导出组件'
            : '首次使用需要安装微信组件';
  $('wechat-platform-hint').textContent = wechatMac
    ? 'Mac 使用微信官方传输，在电脑微信中查看记录。'
    : '适配 Windows 微信 4.1.12+；手机记录需先迁移或同步到电脑。';
  if (data.desktopOS === 'darwin')
    $('qq-inline-hint').textContent = data.qceInstallSupported
      ? '先退出桌面 QQ（⌘Q）。连接会创建并重新签名独立运行副本，与桌面 QQ 共享本机数据。'
      : 'Intel Mac 请连接自建本机 QCE 或导入文件。';
  if (data.desktopOS === 'darwin')
    $('qq-setup-hint').textContent = data.qceInstallSupported
      ? '先完全退出桌面 QQ（⌘Q），再点“准备并连接 QQ”并扫码，好友列表会自动加载。组件会创建独立运行副本并重新签名，与桌面 QQ 共享本机数据；导出期间不要同时打开桌面 QQ。'
      : 'Intel Mac 暂无 QCE 原生安装包；可连接自行部署并共享导出目录的本机 QCE 服务，或导入已有文件。';
}
function renderState(data) {
  state = data;
  sessionItems = data.sessions || [];
  $('connection-label').textContent = data.connection || '未连接';
  $('connection-label').classList.toggle('connected', sessionItems.length > 0);
  renderComponents(data);
  const status = data.operation === 'analyze' ? (data.result ? 'complete' : 'ready') : data.status || 'ready';
  const labels = {
    ready: '待创建',
    running: '处理中',
    stopping: '正在停止',
    complete: '已完成',
    error: '未完成',
    stopped: '已停止',
    connected: '已连接',
    installed: '已就绪',
  };
  $('status-badge').textContent = labels[status] || '待创建';
  $('status-badge').className = 'status-badge ' + status;
  const idle = ['ready', 'connected', 'installed'].includes(status) && !data.result;
  $('empty-art').hidden = !idle;
  $('result-symbol').hidden = idle;
  $('result-symbol').className = 'result-symbol ' + status;
  $('status-title').textContent =
    status === 'running'
      ? data.operation === 'connect'
        ? '正在连接 QQ'
        : data.operation === 'install'
          ? '正在准备微信组件'
          : data.operation === 'component'
            ? '正在处理导出组件'
            : '正在创建聊天档案'
      : status === 'complete'
        ? '聊天档案已保存'
        : status === 'error'
          ? '这次处理未完成'
          : status === 'stopping'
            ? '正在结束当前任务'
            : status === 'stopped'
              ? '任务已停止'
              : data.result
                ? '上次档案已保存'
                : '等待导出';
  $('stage').textContent =
    data.operation === 'analyze'
      ? data.result
        ? '原始聊天档案已保存，可以随时回看。'
        : '选择会话并导出后，可在这里浏览档案或继续分析。'
      : status === 'ready' && data.operation !== 'component'
        ? '选择会话并导出后，可在这里浏览档案或继续分析。'
        : data.stage;
  const showProgress = data.operation !== 'analyze' && (!!data.busy || status === 'complete');
  $('task-progress').hidden = !showProgress;
  if (data.progress === null || data.progress === undefined) {
    $('progress').removeAttribute('value');
    $('progress-label').textContent = '处理中';
  } else {
    $('progress').value = data.progress;
    $('progress-label').textContent = Math.round(data.progress) + '%';
  }
  $('message-count').textContent =
    data.messageCount === null || data.messageCount === undefined ? '—' : data.messageCount.toLocaleString();
  $('voice-count').textContent =
    data.voiceCount === null || data.voiceCount === undefined ? '—' : data.voiceCount.toLocaleString();
  for (const id of ['open-archive', 'open-folder', 'nav-archive']) $(id).disabled = !data.result;
  $('result-notes').hidden = true;
  if (status === 'complete' && data.summary) {
    const voices = data.summary.voiceTranscription || {};
    const notes = Object.entries(voices)
      .filter(([k, v]) => k !== '完成' && v)
      .map(([k, v]) => `${v} 条语音${k}`);
    const missing = Object.entries(data.summary.media || {})
      .filter(([k]) => k.startsWith('missing_'))
      .reduce((n, [k, v]) => n + v, 0);
    if (missing) notes.push(`${missing} 个媒体引用缺失`);
    notes.push(...(data.summary.warnings || []));
    if (notes.length) {
      $('result-notes').textContent = notes.join(' · ');
      $('result-notes').hidden = false;
    }
  }
  $('after-export-analysis').hidden = !data.result || data.summary?.analysisEligible === false;
  $('analyze-export').disabled = workspaceBusy();
  renderAnalysisState(data);
  renderLogs(data.logs || []);
  refreshReadiness();
}
function payload() {
  if (mode === 'import') {
    const media = platform === 'QQ' ? $('media').value.trim() : '';
    const confirmedSelf = importFields?.confirmedSelf();
    const confirmedGroup = importFields?.confirmedGroup();
    return {
      platform,
      mode,
      source: $('source').value.trim(),
      media,
      ...(confirmedSelf ? { confirmedSelf } : {}),
      ...(confirmedGroup ? {confirmedGroup} : {}),
      output: $('output').value,
      model: $('model').value,
      transcribe: (platform !== 'QQ' || !!media) && $('transcribe').checked,
    };
  }
  return {
    platform,
    mode,
    ...(platform === 'QQ' ? {
      session: selectedSession,
      address: $('address').value,
      token: $('token').value,
      roaming: $('roaming').checked,
      messagesOnly: $('qq-messages-only').checked,
    } : { keyword: $('keyword').value, dbDir: $('db-dir').value }),
    begin: $('begin').value,
    end: $('end').value,
    output: $('output').value,
    model: $('model').value,
    transcribe: !(platform === 'QQ' && $('qq-messages-only').checked) && $('transcribe').checked,
  };
}
async function action(name, body = {}) {
  try {
    await api(name, body);
    renderState(await api('state'));
    return true;
  } catch (e) {
    toast(e.message);
    return false;
  }
}
function openArchive() {
  if (state.result) window.open('/archive/index.html', '_blank', 'noopener');
}
function filterHelp() {
  const query = $('help-search').value.trim().toLowerCase();
  let count = 0;
  document.querySelectorAll('[data-help-topic]').forEach((topic) => {
    const visible = !query || topic.textContent.toLowerCase().includes(query);
    topic.hidden = !visible;
    if (visible) count++;
  });
  $('help-empty').hidden = count > 0 || !query;
}
function openHelp(topic = 'start') {
  $('help-search').value = '';
  filterHelp();
  showView('help');
  const section = $(
    'help-' +
      ([
        'start',
        'qq',
        'wechat',
        'screenshots',
        'permissions',
        'terminal',
        'api',
        'files',
        'trouble',
      ].includes(topic)
        ? topic
        : 'start'),
  );
  section.scrollIntoView({ behavior: scrollBehavior(), block: 'start' });
  section.focus({ preventScroll: true });
}
async function connectQQ() {
  selectedSession = null;
  $('session-button').querySelector('span').textContent = '连接后选择好友或群聊';
  $('session-button').classList.remove('has-value');
  // Existing/custom local services remain usable without an installed bundle.
  await action('component', { ...payload(), action: 'prepare-qq' });
}
['nav-export', 'tab-export'].forEach((id) => $(id).addEventListener('click', () => showView('export')));
['nav-analysis', 'tab-analysis'].forEach((id) => $(id).addEventListener('click', () => showView('analysis')));
$('analyze-export').addEventListener('click', async () => {
  if (flowUI) return flowUI.review('local');
  if (workspaceBusy() || !state.analysisArchive) return;
  showView('analysis');
  // A new export can legitimately reuse the previous folder.
  $('analysis-archive').value = state.analysisArchive;
  invalidateAnalysisArchive();
  await inspectAnalysisArchive();
});
$('analysis-archive').addEventListener('input', () => {
  invalidateAnalysisArchive();
  refreshReadiness();
});
async function browseAnalysis(kind) {
  if (workspaceBusy()) return;
  analysis.pending = true;
  refreshReadiness();
  try {
    const data = await api('browse', { kind, category: 'messages' });
    if (data.path) {
      $('analysis-archive').value = data.path;
      invalidateAnalysisArchive();
    }
  } catch (error) {
    analysisError(error.message);
  } finally {
    analysis.pending = false;
    refreshReadiness();
  }
}
$('analysis-browse').addEventListener('click', () => browseAnalysis('folder'));
$('analysis-browse-file').addEventListener('click', () => browseAnalysis('file'));
$('analysis-load').addEventListener('click', inspectAnalysisArchive);
document
  .querySelectorAll('[data-analysis-mode]')
  .forEach((button) =>
    button.addEventListener('click', () => updateAnalysisMode(button.dataset.analysisMode)),
  );
[
  'analysis-self',
  'analysis-begin',
  'analysis-end',
  'analysis-endpoint',
  'analysis-model',
  'analysis-custom-prompt',
].forEach((id) => $(id).addEventListener('input', invalidateAnalysisPreview));
document
  .querySelectorAll('input[name="relationship"]')
  .forEach((input) => input.addEventListener('change', invalidateAnalysisPreview));
$('analysis-deepseek').addEventListener('click', () => {
  $('analysis-endpoint').value = 'https://api.deepseek.com';
  invalidateAnalysisPreview();
  $('analysis-endpoint').focus();
});
$('analysis-consent').addEventListener('change', refreshAnalysisReadiness);
$('analysis-form').addEventListener('submit', (event) => {
  event.preventDefault();
  prepareAnalysis();
});
$('analysis-ai-start').addEventListener('click', async () => {
  if (workspaceBusy() || !$('analysis-consent').checked) return;
  analysis.pending = true;
  analysisError('');
  refreshReadiness();
  try {
    await startPreparedAnalysis();
  } catch (error) {
    analysisError(error.message);
  } finally {
    analysis.pending = false;
    refreshReadiness();
  }
});
$('analysis-open-report').addEventListener('click', () => {
  if (state.analysisResult) window.open('/analysis/report.html', '_blank', 'noopener');
});
$('analysis-stop').addEventListener('click', () => action('stop'));
document.querySelectorAll('[data-platform]').forEach((button) =>
  button.addEventListener('click', () => {
    platform = button.dataset.platform;
    if (platform === 'WeChat' && wechatMac) mode = 'import';
    updatePlatform();
  }),
);
document.querySelectorAll('[data-mode]').forEach((button) =>
  button.addEventListener('click', () => {
    mode = button.dataset.mode;
    updateMode();
  }),
);
$('session-button').addEventListener('click', () => {
  const opening = $('session-menu').hidden;
  $('session-menu').hidden = !opening;
  $('session-button').setAttribute('aria-expanded', String(opening));
  if (opening) {
    $('session-search').value = '';
    renderSessions();
    $('session-search').focus();
  }
});
$('session-search').addEventListener('input', renderSessions);
$('session-picker').addEventListener('keydown', (event) => {
  if (event.key === 'Escape') {
    closeMenu();
    $('session-button').focus();
  }
  if (['ArrowDown', 'ArrowUp'].includes(event.key) && !$('session-menu').hidden) {
    event.preventDefault();
    const buttons = [...$('session-options').querySelectorAll('button')];
    const current = buttons.indexOf(document.activeElement);
    const next = event.key === 'ArrowDown' ? current + 1 : current - 1;
    buttons[(next + buttons.length) % buttons.length]?.focus();
  }
  if (event.key === 'Enter' && document.activeElement === $('session-search')) {
    $('session-options').querySelector('button')?.click();
    event.preventDefault();
  }
});
document.addEventListener('click', (event) => {
  if (!$('session-picker').contains(event.target)) closeMenu();
});
$('connect').addEventListener('click', connectQQ);
$('clear-dates').addEventListener('click', () => {
  $('begin').value = '';
  $('end').value = '';
});
['keyword', 'media', 'output'].forEach((id) => $(id).addEventListener('input', refreshReadiness));
$('source').addEventListener('input', () => {
  importFields?.reset(null);
  refreshReadiness();
});
document.querySelectorAll('[data-browse]').forEach((button) =>
  button.addEventListener('click', async () => {
    button.disabled = true;
    const originPlatform = platform;
    try {
      const data = await api('browse', { kind: button.dataset.kind, category: button.dataset.category });
      if (['source', 'media'].includes(button.dataset.browse) && originPlatform !== platform) return;
      if (data.path) {
        if (button.dataset.browse === 'source' && window.receiveChatFile) {
          await window.receiveChatFile(data.path, true);
          return;
        }
        $(button.dataset.browse).value = data.path;
        flowUI?.prepareNext();
        if (button.dataset.browse === 'source') importFields?.reset();
      }
    } catch (e) {
      toast(e.message);
    } finally {
      button.disabled = workspaceBusy();
      refreshReadiness();
    }
  }),
);
$('export-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  if (!ready() || workspaceBusy()) return;
  if ($('begin').value && $('end').value && $('begin').value > $('end').value && mode === 'direct') {
    toast('开始日期不能晚于结束日期');
    $('begin').focus();
    return;
  }
  if (flowUI?.requestIdentity()) return;
  if (await action('start', { ...payload(), ...flowUI?.plan() }) && activeView === 'export' && window.matchMedia?.('(max-width: 800px)').matches)
    $('export-result-column').scrollIntoView({ behavior: scrollBehavior(), block: 'start' });
});
$('stop').addEventListener('click', () => action('stop'));
$('install').addEventListener('click', () => action('install'));
document
  .querySelectorAll('[data-component]')
  .forEach((button) =>
    button.addEventListener('click', () =>
      action('component', { ...payload(), action: button.dataset.component }),
    ),
  );
['open-archive', 'nav-archive'].forEach((id) => $(id).addEventListener('click', openArchive));
$('open-folder').addEventListener('click', () => action('open-folder'));
for (const format of ['txt', 'csv'])
  $('save-' + format).addEventListener('click', () => saveChatCopy(format));
['nav-logs', 'show-logs', 'analysis-show-logs'].forEach((id) => $(id).addEventListener('click', showLogs));
$('close-logs').addEventListener('click', () => closeLogs());
$('logs-dialog').addEventListener('click', (event) => {
  if (event.target === $('logs-dialog')) closeLogs();
});
$('exit').addEventListener('click', async () => {
  if (state.busy && !confirm('退出会停止当前任务，并等待临时缓存清理。确定退出？')) return;
  closing = true;
  try {
    await api('shutdown', {});
    $('closed-overlay').hidden = false;
  } catch (e) {
    closing = false;
    toast(e.message);
  }
});
for (const id of ['nav-history','mobile-history','flow-history'])
  $(id).addEventListener('click', () => openHistory());
for (const id of ['flow-evidence','analysis-evidence'])
  $(id).addEventListener('click', () => openEvidence());
$('analysis-folder').addEventListener('click', () => action('analysis/open-folder'));
$('try-demo').addEventListener('click', () => {
  if (!confirmDemoSwitch()) return;
  if (activeView === 'export' && flowUI) {
    selectRelationship($('flow-role').value);
    setSelfRole('analysis', selectedSelfRole('flow'));
  }
  loadDemo();
});
document
  .querySelectorAll('[data-focus]')
  .forEach((button) => button.addEventListener('click', () => addFocus(button.dataset.focus)));
if (document.documentElement) setupWorkspace();

async function poll() {
  if (closing) return;
  try {
    renderState(await api('state'));
    offlineNotified = false;
  } catch (e) {
    $('app-version').textContent = '连接中断';
    if (!offlineNotified) {
      toast('工具连接已断开，请重新打开 ChatArchiveTool。');
      offlineNotified = true;
    }
    $('start').disabled = true;
    $('status-badge').textContent = '已断开';
  } finally {
    if (!closing) setTimeout(poll, 700);
  }
}
(async () => {
  try {
    const config = await api('config');
    demoArchive = config.demoArchive || '';
    state = { ...state, ...config };
    renderComponents(config);
    wechatSupported = config.wechatSupported !== false;
    voiceAvailable = config.voiceAvailable !== false;
    if (!voiceAvailable) {
      $('transcribe').checked = false;
      $('voice-hint').textContent =
        '已有转写自动复用，原始语音保留。新语音转写需使用源码版安装可选语音依赖。';
    }
    $('output').value = config.output;
    $('model').value = config.model;
    $('address').value = config.address;
    $('token').placeholder = config.tokenDetected ? '已自动读取本机令牌；无需填写' : '请输入 QCE 访问令牌';
    state.wechatReady = config.wechatReady;
    updatePlatform();
    updateMode();
    setupRoles(config);
    setupReportFlow(config);
    await poll();
    const openExport = setupExportRoutes(config);
    if (typeof setupOnboarding === 'function') setupOnboarding(config, openExport);
    if (typeof setupIntake === 'function') setupIntake();
  } catch (e) {
    toast(e.message);
  }
})();

['nav-help', 'tab-help'].forEach((id) => $(id).addEventListener('click', () => showView('help')));
$('help-search').addEventListener('input', filterHelp);
document
  .querySelectorAll('[data-help]')
  .forEach((button) => button.addEventListener('click', () => openHelp(button.dataset.help)));
document
  .querySelectorAll('[data-setup]')
  .forEach((button) =>
    button.addEventListener('click', () => action('setup', { action: button.dataset.setup })),
  );
$('wechat-import-route').addEventListener('click', () => {
  mode = 'import';
  updateMode();
  toast('选择已有兼容导出文件；手机“导出到电脑”的记录请在电脑微信查看。');
});
$('help-to-export').addEventListener('click', () => showView('export'));
$('help-to-analysis').addEventListener('click', () => showView('analysis'));

$('qce-upstream-ui').addEventListener('click', () =>
  action('qce-ui', { address: $('address').value.trim(), token: $('token').value.trim() }),
);

$('enable-wechat-share').addEventListener('click', async () => {
  const button = $('enable-wechat-share');
  button.disabled = true;
  try {
    const result = await api('wechat-share', {});
    $('wechat-share-status').textContent = result.message;
  } catch (e) {
    $('wechat-share-status').textContent = e.message;
  } finally {
    button.disabled = false;
  }
});
