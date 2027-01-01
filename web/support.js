'use strict';

// A shareable snapshot is built from closed sets, never by redacting logs.
// No probe, storage, page URL, service address, history entry or user input.
const supportIssues = new Map([
  ['not_running', ['客户端未打开', '先登录微信或 QQ，展开主窗口，再点「刷新会话」。']],
  ['permission', ['辅助功能待授权', '允许系统列出的应用使用辅助功能后，回到会话列表刷新。也可以直接导入聊天文件。']],
  ['unavailable', ['客户端会话列表不可用', '展开主窗口和会话列表，关闭客户端内的弹窗后刷新。']],
  ['stale', ['客户端列表已变化', '重新选择会话，核对名称与时间范围。']],
  ['unverified', ['无法核对会话', '在客户端打开目标会话并保持窗口不变，再试一次。']],
  ['ambiguous_window', ['无法核对原窗口', '只保留客户端主窗口，手动回到原会话后再试。']],
  ['no_messages', ['可见文字不足', '让带日期和昵称的对话显示在窗口中，或改用聊天文件。']],
  ['session_expired', ['选段已过期', '从刷新后的列表重新选择，核对身份后再保存。']],
  ['output_unavailable', ['保存位置不可用', '点「更改位置」，选择一个可以写入的文件夹。']],
]);
let lastSessionIssue = '';
function rememberSessionIssue(code) {
  lastSessionIssue = supportIssues.has(code) ? code : '';
}

function supportSnapshot(config, current) {
  const platforms = new Map([['darwin','macOS'], ['win32','Windows'], ['linux','Linux']]);
  const jobs = new Map([
    ['import','整合文件'], ['export','保存档案'], ['analyze','生成报告'], ['report','继续报告'],
    ['screenshots','处理截图'], ['connect','连接服务'], ['component','准备组件'], ['install','安装组件'],
  ]);
  const states = new Map([
    ['ready','就绪'], ['running','进行中'], ['stopping','正在停止'], ['stopped','已停止'],
    ['error','未完成'], ['complete','已完成'], ['connected','已连接'], ['installed','已安装'],
  ]);
  const version = typeof config.appVersion === 'string' && /^v?\d{1,4}\.\d{1,4}\.\d{1,4}$/.test(config.appVersion)
    ? config.appVersion : '版本未知';
  const capability = value => value === true ? '已提供' : '未提供';
  const issue = supportIssues.get(lastSessionIssue);
  const job = current.localIO ? '本机读取' : jobs.get(current.operation) || '待操作';
  const status = current.localIO ? '进行中' : states.get(current.status) || '待确认';
  const lines = [
    'ChatArchiveTool ' + version,
    '系统　' + (platforms.get(config.desktopOS) || '其他'),
    '界面　' + (window.chatArchiveDesktop === true ? 'Mac 原生窗口' : '浏览器'),
    '窗口选段　' + capability(config.macSessions),
    '截图识别　' + capability(config.screenshotAvailable),
    '本机语音转写　' + capability(config.voiceAvailable),
    '任务　' + job + ' · ' + status,
    '近期选段提示　' + (issue ? issue[0] + ' (' + lastSessionIssue + ')' : '无'),
  ];
  return {text:lines.join('\n'), tip:issue?.[1] || ''};
}

function setupSupport(config) {
  const dialog = $('support-dialog');
  const preview = $('support-preview');
  const status = $('support-status');
  const copy = $('support-copy');
  const refresh = $('support-refresh');
  let generation = 0;
  function update() {
    generation++;
    const snapshot = supportSnapshot(config, state);
    preview.value = snapshot.text;
    $('support-tip').hidden = !snapshot.tip;
    $('support-tip').textContent = snapshot.tip;
    status.textContent = '';
    copy.disabled = refresh.disabled = false;
  }
  function open() {
    update();
    if (!dialog.open) dialog.showModal();
    dialog.scrollTop = 0;
  }
  $('support-open').onclick = $('support-logs').onclick = open;
  $('support-close').onclick = () => dialog.close();
  dialog.onclose = () => {
    generation++;
    preview.value = status.textContent = $('support-tip').textContent = '';
  };
  refresh.onclick = () => { update(); status.textContent = '摘要已更新'; };
  copy.onclick = async () => {
    const revision = generation;
    copy.disabled = refresh.disabled = true;
    try {
      await navigator.clipboard.writeText(preview.value);
      if (generation === revision) status.textContent = '已复制到剪贴板';
    } catch {
      if (generation !== revision) return;
      preview.focus();
      preview.select();
      status.textContent = '已选中摘要，请手动复制';
    } finally {
      if (generation === revision) copy.disabled = refresh.disabled = false;
    }
  };
}
