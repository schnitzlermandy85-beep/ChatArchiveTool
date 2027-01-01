'use strict';
let demoArchive = '';
const exampleLabel = '合成示例 / 双人对话';
function archiveSource() {
  const value = $('analysis-archive').value.trim();
  return value === exampleLabel && demoArchive ? demoArchive : value;
}
const analysis = {
  inspection: null,
  sourcePath: '',
  previewId: null,
  preview: null,
  mode: 'local',
  pending: false,
};
function analysisError(message) {
  const box = $('analysis-error');
  if (message && box.textContent !== message && activeView === 'analysis') toast(message);
  box.textContent = message || '';
  box.hidden = !message;
}
function invalidateAnalysisPreview() {
  analysis.previewId = null;
  analysis.preview = null;
  $('analysis-preview').hidden = true;
  $('analysis-payload').textContent = '';
  $('analysis-consent').checked = false;
  analysisError('');
  refreshAnalysisReadiness();
}
function invalidateAnalysisArchive() {
  if (analysis.sourcePath && analysis.sourcePath !== archiveSource()) renderSelfRole('analysis', '');
  analysis.inspection = null;
  analysis.sourcePath = '';
  $('analysis-loaded').hidden = true;
  $('analysis-quality').hidden = true;
  $('analysis-self').replaceChildren(new Option('先读取档案，再选择你的身份', ''));
  invalidateAnalysisPreview();
}
function analysisReady() {
  return !!analysis.inspection && analysis.sourcePath === archiveSource() && (analysis.inspection.groupArchive || !!$('analysis-self').value);
}
function refreshAnalysisReadiness() {
  const busy = workspaceBusy();
  // Starting analysis takes two requests. A previous report may still be
  // visible until the new task's first state response arrives.
  for (const id of ['analysis-open-report', 'analysis-folder', 'analysis-evidence', 'demo-own'])
    $(id).disabled = busy || !state.analysisResult;
  document
    .querySelectorAll('input[name="relationship"]')
    .forEach((el) => el.closest?.('label')?.classList.toggle('selected', el.checked));
  document
    .querySelectorAll(
      '#analysis-form input,#analysis-form select,#analysis-form textarea,#analysis-form button',
    )
    .forEach((element) => (element.disabled = busy));
  const group = !!analysis.inspection?.groupArchive;
  for (const id of ['analysis-who','analysis-self','analysis-identity-note','analysis-options']) $(id).hidden = group;
  $('analysis-badge').textContent = group ? '群聊' : '本机档案';
  $('analysis-self').disabled = busy || !analysis.inspection || group;
  $('analysis-load').disabled = busy || !$('analysis-archive').value.trim();
  $('analysis-prepare').hidden = !!analysis.previewId && analysis.mode === 'ai';
  $('analysis-prepare').disabled = busy || !analysisReady() || $('analysis-prepare').hidden;
  $('analysis-prepare').querySelector('span').textContent = busy
    ? '正在处理…'
    : group ? '生成群聊报告' : analysis.mode === 'ai'
      ? '预览 AI 分析内容'
      : '生成关系报告';
  $('analysis-stop').hidden = !state.busy || !!state.localIO || state.operation !== 'analyze';
  $('analysis-stop').disabled = state.status === 'stopping';
  $('analysis-ai-start').disabled = busy || !analysis.previewId || !$('analysis-consent').checked;
  $('analysis-ready-hint').textContent = busy
    ? state.operation === 'analyze'
      ? '正在生成报告，请稍候'
      : '正在准备，请稍候'
    : !analysis.inspection
      ? '读取档案并选择你的身份后即可开始'
      : group ? '本机匿名统计 · 不发送给 AI' : !$('analysis-self').value
        ? '请选择哪位是你'
        : analysis.mode === 'ai'
          ? analysis.previewId
            ? '核对请求后，勾选同意以继续'
            : '先查看发送内容，再授权本次 AI 调用'
          : '已就绪，无需 API 即可生成报告';
}
function updateAnalysisMode(modeName) {
  if (modeName === 'local') $('analysis-key').value = '';
  analysis.mode = modeName;
  document.querySelectorAll('[data-analysis-mode]').forEach((button) => {
    const active = button.dataset.analysisMode === modeName;
    button.classList.toggle('active', active);
    button.setAttribute('aria-pressed', String(active));
  });
  $('analysis-ai-settings').hidden = modeName !== 'ai';
  $('analysis-mode-hint').textContent =
    modeName === 'ai'
      ? 'AI 按所选关系的心理学框架，分批读取日期范围内全部有效文字与已有转写，解释互动与表达特点，区分事实和推测。其他媒介只参与本地统计。'
      : '无需 API。统计联系节奏、回应间隔和正向、负向、混合表达。未标记的消息可能需要更多语境。';
  invalidateAnalysisPreview();
}
async function inspectAnalysisArchive(flowId) {
  if (workspaceBusy() || !$('analysis-archive').value.trim()) return false;
  const source = archiveSource();
  analysis.pending = true;
  analysisError('');
  refreshReadiness();
  try {
    const data = await api('analysis/inspect', {
      archive: source, sourceReview: window.currentSourceReview?.(source, 'analysis-archive'),
      ...(typeof flowId === 'string' ? {flowId} : {}),
    });
    analysis.inspection = data;
    analysis.sourcePath = source;
    invalidateAnalysisPreview();
    if (data.groupArchive) {
      updateAnalysisMode('local');
      $('analysis-loaded').hidden = false;
      $('analysis-loaded-title').textContent = Number(data.messageCount).toLocaleString() + ' 条消息 · 群聊档案';
      $('analysis-loaded-detail').textContent = '统计整份档案的发言分布、时段和明确回复，不生成个人画像。';
      $('analysis-quality').hidden = true;
      return true;
    }
    const participants = data.participants || [];
    $('analysis-self').replaceChildren(new Option('请选择你的身份', ''));
    for (const person of participants)
      $('analysis-self').append(
        new Option(
          person.name + ' · ' + Number(person.count || 0).toLocaleString() + ' 条',
          String(person.id),
        ),
      );
    $('analysis-loaded').hidden = false;
    $('analysis-loaded-title').textContent =
      Number(data.messageCount || 0).toLocaleString() + ' 条消息 · ' + participants.length + ' 位参与者';
    const range = data.dateRange || {};
    const quality = data.quality || {};
    if (!quality.selfConflict) {
      const verified = participants.filter(person => person.isSelf === true);
      if (verified.length === 1) $('analysis-self').value = String(verified[0].id);
    }
    const formats = {
      'qce-chunked-jsonl': 'QQ 分块 JSONL',
      'qce-jsonl': 'QQ JSONL',
      'qce-json': 'QQ JSON',
      'chatarchive/1': '统一档案',
      'qce-zip': 'QQ ZIP',
      qce_chunked_jsonl: 'QQ 分块 JSONL',
      qce_jsonl: 'QQ JSONL',
      qce_json: 'QQ JSON',
      chatarchive: '统一档案',
      qce_zip: 'QQ ZIP',
    };
    const format = data.sourceFormat || quality.sourceFormat || data.source?.rawFormat;
    const formatLabel = typeof format === 'string' ? formats[format] || format : '';
    $('analysis-loaded-detail').textContent =
      (range.start && range.end
        ? String(range.start).slice(0, 10) + ' 至 ' + String(range.end).slice(0, 10)
        : '已读取聊天记录') +
      ' · ' +
      participants.map((person) => person.name).join(' / ') +
      (formatLabel ? ' · ' + formatLabel : '');
    const warnings = Array.isArray(quality.warnings)
      ? quality.warnings
      : Array.isArray(data.warnings)
        ? data.warnings
        : [];
    $('analysis-quality').textContent = warnings.join('；');
    $('analysis-quality').hidden = !warnings.length;
    return true;
  } catch (error) {
    invalidateAnalysisArchive();
    analysisError(error.message);
    return false;
  } finally {
    analysis.pending = false;
    refreshReadiness();
    if (analysis.inspection) $(analysis.inspection.groupArchive ? 'analysis-prepare' : 'analysis-self').focus();
  }
}
function analysisPayload() {
  const selfRole = selectedSelfRole('analysis');
  const service =
    analysis.mode === 'ai'
      ? {
          endpoint: normalizeAnalysisEndpoint($('analysis-endpoint').value),
          model: $('analysis-model').value.trim(),
        }
      : {};
  return {
    ...service,
    mode: analysis.mode,
    archive: archiveSource(),
    relationship: selectedRelationship(),
    ...(selfRole ? { selfRole } : {}),
    selfId: $('analysis-self').value,
    begin: $('analysis-begin').value,
    end: $('analysis-end').value,
    customPrompt: analysis.mode === 'ai' ? $('analysis-custom-prompt').value.trim() : '',
  };
}
function normalizeAnalysisEndpoint(value) {
  let url;
  try {
    url = new URL(value.trim());
  } catch {
    throw new Error('请填写有效的 API 服务地址，例如 https://api.example.com/v1。');
  }
  if (!['http:', 'https:'].includes(url.protocol) || !url.hostname)
    throw new Error('API 服务地址应使用 https://。');
  if (url.username || url.password || url.search || url.hash)
    throw new Error('API 服务地址不能包含账号密码、查询参数或片段；API Key 请单独填写。');
  const host = url.hostname.toLowerCase();
  if (url.protocol !== 'https:' && !['localhost', '127.0.0.1', '[::1]', '::1'].includes(host))
    throw new Error('远程 API 服务必须使用 https://；本机服务可使用 http://。');
  const path = url.pathname.replace(/\/+$/, '');
  url.pathname = path.endsWith('/chat/completions') ? path : path + '/chat/completions';
  return url.href;
}
function validateAnalysisSettings(requireKey = false) {
  if (
    $('analysis-begin').value &&
    $('analysis-end').value &&
    $('analysis-begin').value > $('analysis-end').value
  )
    throw new Error('开始日期不能晚于结束日期。');
  if (analysis.mode === 'ai') {
    const endpoint = new URL(normalizeAnalysisEndpoint($('analysis-endpoint').value));
    const localService = ['localhost', '127.0.0.1', '[::1]', '::1'].includes(endpoint.hostname.toLowerCase());
    if (!$('analysis-model').value.trim()) throw new Error('请填写模型名称。');
    if (requireKey && !localService && !$('analysis-key').value.trim())
      throw new Error('请在 API 密钥输入框填写所选服务商的密钥。');
    if ($('analysis-custom-prompt').value.trim().length > 2000) throw new Error('补充分析要求最多 2000 字。');
  }
}
function showAnalysisPreview(data) {
  analysis.previewId = data.previewId;
  analysis.preview = data.preview;
  const preview = data.preview || {};
  const stats = preview.stats || {};
  const coverage = preview.coverage || {};
  const batches = Array.isArray(preview.batches) ? preview.batches : [];
  const count =
    stats.messageCount ??
    coverage.totalMessages ??
    preview.messageCount ??
    analysis.inspection?.messageCount ??
    0;
  const validTextCount =
    coverage.validTextMessageCount ?? preview.validTextMessageCount ?? preview.sampleCount ?? 0;
  const sentCount =
    coverage.sentMessageCount ?? batches.reduce((total, batch) => total + Number(batch.messageCount || 0), 0);
  const batchCount = coverage.batchCount ?? batches.length;
  const fullCoverage = coverage.mode === 'full' && sentCount === validTextCount;
  const endpoint = normalizeAnalysisEndpoint($('analysis-endpoint').value);
  $('analysis-preview-meta').textContent =
    (preview.relationshipLabel || '关系') +
    '视角' +
    (preview.selfRoleLabel ? ' · 我是' + preview.selfRoleLabel : '') +
    (preview.otherRoleLabel ? '，对方是' + preview.otherRoleLabel : '') +
    ' · 范围内 ' +
    Number(count).toLocaleString() +
    ' 条消息 · ' +
    (fullCoverage
      ? '拟发送全部 ' + Number(validTextCount).toLocaleString() + ' 条有效文字 / 已有转写'
      : '拟发送 ' +
        Number(sentCount).toLocaleString() +
        ' / ' +
        Number(validTextCount).toLocaleString() +
        ' 条有效文字 / 已有转写') +
    ' · 分 ' +
    Number(batchCount).toLocaleString() +
    ' 批 · 调用地址：' +
    endpoint +
    ' · 模型：' +
    $('analysis-model').value.trim();
  if (preview.frameworkProfile?.primaryTheory?.name) {
    $('analysis-preview-meta').textContent += ' · 主框架：' + preview.frameworkProfile.primaryTheory.name;
  }
  const sections = batches.map(
    (batch, index) =>
      '第 ' +
      (batch.index ?? index + 1) +
      ' / ' +
      batches.length +
      ' 批 · ' +
      Number(batch.messageCount || 0).toLocaleString() +
      ' 条文字\n\nSYSTEM\n' +
      (batch.systemPrompt ?? preview.systemPrompt ?? '') +
      '\n\nUSER\n' +
      (typeof batch.payloadText === 'string'
        ? batch.payloadText
        : JSON.stringify(batch.payload || {}, null, 2)),
  );
  if (!batches.length) {
    const userPayload =
      typeof preview.payloadText === 'string'
        ? preview.payloadText
        : JSON.stringify(preview.payload || preview, null, 2);
    sections.push(
      (preview.systemPrompt ? 'SYSTEM\n' + preview.systemPrompt + '\n\nUSER\n' : '') + userPayload,
    );
  }
  if (preview.synthesis?.required) {
    const synthesis = preview.synthesis;
    sections.push(
      '批次结果汇总\n' +
        (synthesis.description ||
          '以下是固定汇总规则与请求模板。各批通过校验的结果返回后，程序再生成实际汇总请求；长结果可能分层汇总。') +
        '\n\n最终综合 SYSTEM\n' +
        (synthesis.systemPrompt || '') +
        (synthesis.intermediateSystemPrompt
          ? '\n\n中间综合 SYSTEM（需要分层时使用）\n' + synthesis.intermediateSystemPrompt
          : '') +
        '\n\nUSER 请求模板（批次结果返回后动态填入）\n' +
        (typeof synthesis.payloadTemplate === 'string'
          ? synthesis.payloadTemplate
          : JSON.stringify(synthesis.payloadTemplate || {}, null, 2)),
    );
  }
  $('analysis-payload').textContent = sections.join('\n\n' + '─'.repeat(32) + '\n\n');
  $('analysis-redaction').textContent =
    '参与者以代号显示，常见联系方式已脱敏。正文仍可能包含可识别信息，请展开请求内容核对；不发送原始图片或音频。';
  if (preview.canUseAI === false || preview.planningError) {
    analysis.previewId = null;
    analysisError(preview.planningError || '当前记录无法按接口限制完整发送，请调整日期范围。');
  }
  $('analysis-consent').checked = false;
  $('analysis-preview').hidden = false;
  $('analysis-preview').scrollIntoView({ behavior: scrollBehavior(), block: 'nearest' });
}
async function startPreparedAnalysis() {
  if (!analysis.previewId) return;
  const isAI = analysis.mode === 'ai';
  if (isAI && !$('analysis-consent').checked) return;
  const body = { previewId: analysis.previewId, mode: analysis.mode };
  if (isAI) {
    validateAnalysisSettings(true);
    body.endpoint = normalizeAnalysisEndpoint($('analysis-endpoint').value);
    body.model = $('analysis-model').value.trim();
    body.apiKey = $('analysis-key').value.trim();
    body.consent = true;
  }
  try {
    await api('analysis/start', body);
  } finally {
    if (isAI) $('analysis-key').value = '';
    invalidateAnalysisPreview();
  }
  renderState(await api('state'));
  if (activeView === 'analysis') {
    const results = document.querySelector('.analysis-result-column');
    if (window.matchMedia?.('(max-width: 800px)').matches || results.getBoundingClientRect?.()?.bottom < 60)
      results.scrollIntoView({ behavior: scrollBehavior(), block: 'start' });
  }
}
async function prepareAnalysis() {
  if (workspaceBusy() || !analysisReady() || $('analysis-prepare').hidden) return;
  analysis.pending = true;
  analysisError('');
  refreshReadiness();
  try {
    const group = analysis.inspection.groupArchive;
    if (!group) validateAnalysisSettings();
    const request = group ? {archive:archiveSource(), mode:'local', relationship:'group'} : analysisPayload();
    request.sourceReview = window.currentSourceReview?.(request.archive, 'analysis-archive');
    const data = await api('analysis/prepare', request);
    if (analysis.mode === 'ai') showAnalysisPreview(data);
    else {
      analysis.previewId = data.previewId;
      analysis.preview = data.preview;
      await startPreparedAnalysis();
    }
  } catch (error) {
    analysisError(error.message);
  } finally {
    analysis.pending = false;
    refreshReadiness();
  }
}
function renderAnalysisState(data) {
  // An identical source can reuse a freshly verified text-only archive.
  if (data.archiveRevision && analysis.revision !== data.archiveRevision) {
    analysis.revision = data.archiveRevision;
    $('analysis-custom-prompt').value = '';
    invalidateAnalysisArchive();
    window.clearSourceReview?.('analysis-archive');
    $('analysis-archive').value = data.analysisArchive;
    $('analysis-begin').value = $('analysis-end').value = '';
    updateAnalysisMode('local');
    const job = data.reportFlow;
    const restored = job && selectRelationship(job.relationship);
    setSelfRole('analysis', restored ? job.selfRole : '');
  }
  if (data.analysisArchive && !$('analysis-archive').value.trim())
    $('analysis-archive').value = data.analysisArchive;
  const analyzing = data.operation === 'analyze';
  const busy = analyzing && !!data.busy && !data.localIO;
  const status = analyzing ? data.status : 'ready';
  const result = !!data.analysisResult && !busy;
  const labels = {
    running: '分析中',
    stopping: '正在停止',
    complete: '已生成',
    error: '未完成',
    stopped: '已停止',
  };
  $('analysis-status-badge').textContent = analyzing
    ? labels[status] || '待分析'
    : result
      ? '已生成'
      : '待分析';
  $('analysis-status-badge').className =
    'status-badge ' + (analyzing ? status : result ? 'complete' : 'ready');
  $('analysis-status-title').textContent = busy
    ? '正在生成报告'
    : analyzing && status === 'error'
      ? '这次分析未完成'
      : analyzing && status === 'stopped'
        ? '分析已停止'
        : result
          ? '关系报告已生成'
          : '等待分析';
  $('analysis-stage').textContent =
    analyzing && (busy || ['error', 'stopped'].includes(status))
      ? data.stage || '正在处理聊天记录'
      : result
        ? '报告包含互动观察、双方沟通画像与聊天图表，可以离线打开。'
        : '读取私聊后核对身份，已确认的群聊档案可直接生成统计报告。';
  $('analysis-task-progress').hidden = !busy;
  if (data.progress === null || data.progress === undefined) {
    $('analysis-progress').removeAttribute('value');
    $('analysis-progress-label').textContent = '处理中';
  } else {
    $('analysis-progress').value = data.progress;
    $('analysis-progress-label').textContent = Math.round(data.progress) + '%';
  }
  const summary = data.analysisSummary || {};
  $('demo-own').hidden = !result || !summary.demo || $('analysis-archive').value !== exampleLabel;
  if (result && summary.demo) {
    $('analysis-stage').textContent = '打开示例报告，查看互动图表和沟通建议。也可以将报告打印为 PDF。';
  }
  $('analysis-report-meta').hidden = !result;
  const names = { local: '离线分析', ai: 'AI 分析', local_fallback: '本地报告（AI 调用失败）' };
  $('analysis-report-meta').textContent = result
    ? (summary.demo ? '合成示例 · ' : '最近生成的报告 · ') +
      (summary.relationshipLabel || '关系回顾') +
      (summary.selfRoleLabel ? ' · 我是' + summary.selfRoleLabel : '') +
      ' · ' +
      (names[summary.mode] || summary.mode || '离线分析') +
      (summary.messageCount ? ' · ' + Number(summary.messageCount).toLocaleString() + ' 条消息' : '')
    : '';
  $('analysis-folder').hidden = !result;
  $('analysis-evidence').hidden = !result || !data.evidenceAvailable;
  const group = result && summary.relationship === 'group';
  if (group) {
    $('analysis-status-title').textContent = '群聊报告已生成';
    $('analysis-stage').textContent = '匿名展示成员参与、发言时段和有依据的回复关系。';
  }
  $('analysis-open-report').firstChild && ($('analysis-open-report').firstChild.textContent =
    group ? '打开群聊报告' : '打开关系报告');
  const counts = result && !group && summary.sentiment;
  $('analysis-art').hidden = !!counts;
  document.querySelector('.analysis-deliverables').hidden = !!counts || !!group || !!analysis.inspection?.groupArchive;
  $('expression-summary').hidden = !counts;
  if (counts) {
    let total = 0;
    for (const type of ['positive', 'negative', 'mixed', 'unmarked']) {
      const count = Number(counts[type] || 0);
      total += count;
      $('tone-' + type).textContent = count.toLocaleString();
    }
    $('expression-total').textContent = '共 ' + total.toLocaleString() + ' 条有效文字 · 本地规则统计';
  }
  if (analyzing && status === 'error') analysisError(data.stage || '分析未完成，请查看处理记录。');
}

// Check before either entry point changes the form or closes the tutorial.
function confirmDemoSwitch() {
  const source = $('analysis-archive').value.trim();
  if ((source && source !== exampleLabel) || analysis.mode === 'ai' || analysis.previewId ||
      $('analysis-begin').value || $('analysis-end').value || $('analysis-key').value) {
    return confirm('示例将切换到合成档案和离线模式，并清除当前日期、AI 预览和密钥输入。已保存的文件不受影响。继续吗？');
  }
  return true;
}

// Demo data uses the same inspection, redaction and report path as user input.
async function loadDemo({ asOther = false } = {}) {
  if (!demoArchive || workspaceBusy()) return;
  showView('analysis');
  invalidateAnalysisArchive();
  updateAnalysisMode('local');
  window.clearSourceReview?.('analysis-archive');
  $('analysis-archive').value = exampleLabel;
  $('analysis-begin').value = $('analysis-end').value = '';
  if (!(await inspectAnalysisArchive())) return;
  const self = analysis.inspection.participants.find((person) => Boolean(person.isSelf) !== asOther);
  if (self) $('analysis-self').value = self.id;
  $('analysis-loaded-title').textContent = '合成示例 · ' + $('analysis-loaded-title').textContent;
  refreshAnalysisReadiness();
  if (analysisReady()) await prepareAnalysis();
}

function addFocus(key) {
  const prompts = {
    response: '找出明确表达需要之后的回应，区分倾听、提供建议和实际帮助。指出无法判断回应效果的地方。',
    repair: '观察分歧之后是否出现澄清、道歉或重新协商。核对双方先后表达，不将沉默解释为拒绝。',
    change: '对比记录早期和后期相近情境中的表达，有日期空档或样本不足时说明限制，不外推长期趋势。',
  };
  const field = $('analysis-custom-prompt');
  const line = prompts[key];
  if (!line || field.value.includes(line)) return;
  const value = [field.value.trimEnd(), line].filter(Boolean).join('\n');
  if (value.length > 2000) return toast('补充分析要求最多 2000 字，请先精简内容。');
  field.value = value;
  invalidateAnalysisPreview();
  field.focus();
}
