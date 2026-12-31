'use strict';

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
        // Follow the same change events as manual navigation to invalidate
        // confirmations and keep QQ paths out of the WeChat form.
        if (platform !== source) document.querySelector('[data-platform="' + source + '"]').click();
        document.querySelector('[data-mode="' + method + '"]').click();
        $('wechat-native-guide').open = id === 'wechat-share';
        if (id === 'wechat-visible' || id === 'qq-visible' || id === 'sessions-folder') {
          $(target).click();
          return;
        }
        const destination = $(target);
        destination.focus({ preventScroll: true });
        destination.scrollIntoView({ block: 'center', behavior: scrollBehavior() });
      });
      list.append(option);
    }
    if (qq) {
      add('qq-connect', 'chat', config.qceInstallSupported ? '连接 QQ，选择会话' : '连接本机 QQChatExporter',
        config.qceInstallSupported ? '准备本机组件，扫码登录后选择好友或群聊。可只导出消息。' :
          '需已有本机 QCE 服务。如果手边有导出文件，直接选下方入口。', 'direct', 'connect');
      if (config.macSessions) add('qq-visible', 'chat', '从当前 QQ 窗口选会话',
        '仅使用辅助功能读取当前可核对的文字，无需启动 QQ 导出服务。', 'direct', 'client-list');
      add('qq-file', 'folder', '我有 QQ 导出文件', '选择 QCE 的 JSON、JSONL、分块 ZIP 或文件夹。媒体包可选。', 'import', 'source');
      $('route-note').textContent = '选择入口后再确认连接。私聊按所选关系分析，群聊会生成匿名参与和回复报告。';
    } else {
      if (config.macSessions) add('wechat-visible', 'chat', '从当前微信窗口选会话',
        '授权后列出可用会话，选中后读取能核对的可见文字。只覆盖当前选段。', 'import', 'client-list');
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
      '选择一个存放多份聊天记录的文件夹，按会话名搜索。', 'import', 'folder-list');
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
