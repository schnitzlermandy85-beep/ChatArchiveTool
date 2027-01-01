'use strict';

// The quick picker never changes the manual form's platform or submits it.
// Keep its visibility separate from the backend's last task and credentials.
let sourcePicker = null;
function setupSourcePicker(config) {
  const hasWindowPicker = !!config.macSessions;
  const view = $('export-view');
  const settings = $('source-settings');
  const back = $('source-back');
  let quick = false;
  function refresh() {
    const busy = workspaceBusy() || !!importFields?.pending;
    settings.disabled = back.disabled = $('picker-shots').disabled = busy;
    // Local picker reads and the tutorial's example are not export jobs.
    const hasTask = state.result || state.reportFlow ||
      (!state.localIO && state.operation !== 'analyze' && (state.busy || ['error','stopped'].includes(state.status)));
    const intro = quick && !hasTask;
    $('quick-report').hidden = !intro;
    $('flow-card').hidden = intro;
    $('export-media-note').hidden = quick;
  }
  function switchView(useQuick) {
    quick = hasWindowPicker && useQuick;
    view.classList.toggle('quick-start', quick);
    $('session-entries').hidden = settings.hidden = !quick;
    $('source-editor').hidden = quick;
    back.hidden = quick || !hasWindowPicker;
    settings.setAttribute('aria-expanded', String(!quick));
    if (quick && officialWechat()) mode = 'import';
    updateMode();
  }
  settings.onclick = () => {
    switchView(false);
    flowUI?.prepareNext();
    const current = document.querySelector('[data-platform][aria-pressed="true"]');
    current.focus({preventScroll:true});
    $('source-editor').scrollIntoView({block:'start',behavior:scrollBehavior()});
  };
  back.onclick = () => {
    switchView(true);
    settings.focus({preventScroll:true});
    $('source-picker').scrollIntoView({block:'start',behavior:scrollBehavior()});
  };
  $('picker-shots').hidden = !config.screenshotAvailable;
  $('picker-shots').onclick = () => showView('screenshots');
  sourcePicker = {
    get quick() { return quick; },
    edit() { if (quick) switchView(false); },
    refresh,
  };
  switchView(hasWindowPicker);
}

// Routes only change the workspace. Opening a client, connecting and exporting
// each require their own explicit action on the destination page.
function setupExportRoutes(config) {
  const guide = $('export-chooser');
  const fromQQ = $('guide-qq');
  const fromWechat = $('guide-wechat');
  function select(source) {
    const qq = source === 'QQ';
    const mac = !!config.wechatMac;
    for (const button of [fromQQ, fromWechat]) {
      const selected = (button === fromQQ) === qq;
      button.classList.toggle('selected', selected);
      button.setAttribute('aria-pressed', String(selected));
    }
    const list = $('export-routes');
    list.replaceChildren();
    function add(id, icon, title, description, method, target) {
      const option = document.createElement('button');
      option.id = 'route-' + id;
      option.type = 'button';
      option.className = 'export-option';
      const image = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      image.setAttribute('aria-hidden', 'true');
      const symbol = document.createElementNS(image.namespaceURI, 'use');
      symbol.setAttribute('href', '#i-' + icon);
      image.append(symbol);
      const label = document.createElement('span');
      const name = document.createElement('strong');
      name.textContent = title;
      const caption = document.createElement('small');
      caption.textContent = description;
      label.append(name, caption);
      option.append(image, label);
      option.addEventListener('click', () => {
        guide.close();
        if (workspaceBusy()) return toast('请等待当前任务完成。');
        if (method === 'screenshots') return showView('screenshots');
        showView('export');
        if (method === 'window') return window.sessionPanel.openWindow(source);
        if (method === 'folder') return $('folder-list').click();
        sourcePicker?.edit();
        // Follow the same change events as manual navigation to invalidate
        // confirmations and keep QQ paths out of the WeChat form.
        if (platform !== source) document.querySelector('[data-platform="' + source + '"]').click();
        document.querySelector('[data-mode="' + method + '"]').click();
        $('wechat-native-guide').open = id === 'wechat-share';
        const destination = $(target);
        destination.focus({ preventScroll: true });
        destination.scrollIntoView({ block: 'center', behavior: scrollBehavior() });
      });
      list.append(option);
    }
    if (qq) {
      if (config.macSessions) add('qq-visible', 'chat', '从当前 QQ 窗口选会话',
        '保持桌面 QQ 打开。只读取当前窗口可核对的可见文字。', 'window');
      add('qq-connect', 'chat', config.qceInstallSupported ? '连接 QQ，选择会话' : '连接本机 QQChatExporter',
        config.qceInstallSupported ? '准备本机组件，扫码登录后选择好友或群聊。可只导出消息。' :
          '需已有本机 QCE 服务。如果手边有导出文件，直接选下方入口。', 'direct', 'connect');
      add('qq-file', 'folder', '我有 QQ 导出文件', '选择 QCE 的 JSON、JSONL、分块 ZIP 或文件夹。媒体包可选。', 'import', 'source');
      $('route-note').textContent = '选择入口后再确认连接。私聊按所选关系分析，群聊会生成匿名参与和回复报告。';
    } else {
      if (config.macSessions) add('wechat-visible', 'chat', '从当前微信窗口选会话',
        '授权后列出可用会话，选中后读取能核对的可见文字。只覆盖当前选段。', 'window');
      add('wechat-file', 'folder', '导入微信记录并分析',
        '使用聊天 ZIP、TXT 或兼容 JSON。私聊核对本人，群聊确认来源。', 'import', 'source');
      if (mac && config.wechatShareBundled)
        add('wechat-share', 'export', '从 Mac 微信转发选中的消息',
          '启用分享入口。若微信提供聊天 ZIP，保存后可直接在本应用打开。', 'import', 'enable-wechat-share');
      if (mac)
        add('wechat-transfer', 'chat', '把手机记录传到电脑微信',
          '查看微信自带的传输步骤。记录留在电脑微信里，不能从这里直接读取。', 'direct', 'wechat-official-title');
      else if (config.wechatSupported)
        add('wechat-connect', 'chat', '从 Windows 微信导出',
          '进入本机组件设置，按提示准备后选择要导出的好友或群聊。', 'direct', 'keyword');
      $('route-note').textContent = '分析只使用可识别的会话内容。仅含附件的文件或微信备份无法生成聊天报告。';
    }
    add('sessions-folder', 'folder', '从已有导出目录选会话',
      '按会话、类型或批次筛选，核对同名来源的文件修改时间。', 'folder');
    if (config.screenshotAvailable)
      add('shots', 'demo', '从聊天截图开始', '在 Mac 上识别文字，核对发送者和日期后保存档案。', 'screenshots');
    guide.scrollTop = 0;
  }
  function open(source) {
    if (workspaceBusy()) return toast('请等待当前任务完成。');
    select(source);
    guide.showModal();
  }
  fromQQ.addEventListener('click', () => select('QQ'));
  fromWechat.addEventListener('click', () => select('WeChat'));
  $('export-dismiss').addEventListener('click', () => guide.close());
  $('export-guide').addEventListener('click', () => open(platform));
  $('qq-messages-only').addEventListener('change', refreshReadiness);
  return open;
}

let copyPending = false;
let copyArchive = '';
function renderCopyActions() {
  const available = !!state.result && !!state.analysisArchive;
  $('save-copy').hidden = !available;
  if (copyArchive !== state.analysisArchive || (state.busy && !state.localIO && ['export','import'].includes(state.operation))) {
    $('copy-status').hidden = true;
    copyArchive = state.analysisArchive;
  }
  $('save-txt').disabled = $('save-csv').disabled = !available || workspaceBusy();
  $('export-guide').disabled = workspaceBusy();
}
async function saveChatCopy(format) {
  if (!state.result || workspaceBusy()) return;
  const status = $('copy-status');
  copyPending = true;
  refreshReadiness();
  status.textContent = '正在保存…';
  status.hidden = false;
  try {
    const data = await api('archive/save-text', { archive: state.analysisArchive, format });
    status.textContent = '已保存 ' + data.count.toLocaleString() + ' 条 · ' + data.filename;
  } catch (error) {
    status.textContent = error.message;
  } finally {
    copyPending = false;
    refreshReadiness();
  }
}
