'use strict';

// Accept exactly one user-selected export. A native path keeps adjacent media
// accessible. The browser fallback copies only the dropped file to loopback.
function setupIntake() {
  const launch = $('intake-start');
  const note = $('intake-state');
  let accepting = false;
  function message(text, warning = false) {
    note.textContent = text;
    note.hidden = !text;
    note.classList.toggle('warning', warning);
  }
  async function upload(file) {
    if (!file.size || file.size > 256 * 1024 * 1024)
      throw new Error('请拖入一个不超过 256 MB 的文件。更大的记录可点「打开或拖入聊天文件」选择。');
    if (!/\.(jsonl?|zip|txt)$/i.test(file.name))
      throw new Error('支持 JSON、JSONL、TXT 和 ZIP。截图请从「截图导入」打开。');
    const response = await fetch('/api/intake/upload', {
      method:'POST', body:file, headers:{
        'X-Archive-Token':auth, 'X-File-Name':encodeURIComponent(file.name),
        'Content-Type':'application/octet-stream',
      },
    });
    const info = await response.json();
    if (!response.ok) throw new Error(info.error || '读取文件失败');
    return info;
  }
  async function accept(input, replace = false) {
    if (accepting || workspaceBusy() || importFields.pending) {
      toast('请先完成当前任务，再打开聊天文件。');
      return false;
    }
    if (document.querySelector('dialog[open]:not(#onboarding):not(#export-chooser)')) {
      toast('请先关闭当前窗口，再打开文件。');
      return false;
    }
    if (typeof input === 'string' && !input.trim()) return false;
    if (!replace && $('source').value && mode === 'import' &&
        !confirm('切换文件将清除当前来源的昵称核对。继续吗？')) return false;
    if ($('onboarding').open) $('tour-skip').click();
    if ($('export-chooser').open) $('export-chooser').close();
    accepting = true;
    intakePending = true;
    refreshReadiness();
    message('正在本机识别文件…');
    try {
      const nativePath = typeof input === 'string';
      const info = nativePath ? await api('intake/inspect', {path:input}) : await upload(input);
      // A status poll can still show our completed local read.
      if (state.localIO === 'intake') renderState(await api('state'));
      intakePending = false;
      if (workspaceBusy()) throw new Error('当前任务尚未结束，请完成后重新选择。');
      if (info.kind === 'archive') {
        message('');
        if (analysis.previewId && !confirm('打开档案会清除现有 AI 预览。继续吗？')) return false;
        showView('analysis');
        updateAnalysisMode('local');
        $('analysis-archive').value = info.path;
        $('analysis-begin').value = $('analysis-end').value = $('analysis-custom-prompt').value = '';
        invalidateAnalysisArchive();
        return await inspectAnalysisArchive();
      }
      showView('export');
      platform = ['QQ','WeChat'].includes(info.platform) ? info.platform : platform;
      mode = 'import';
      updatePlatform();
      $('source').value = info.path;
      if (platform === 'QQ') $('media').value = '';
      importFields.reset(info.kind, info.groupChat === true);
      flowUI?.prepareNext();
      refreshReadiness();
      const known = info.platform !== 'unknown';
      const label = info.platform === 'WeChat' ? '微信' : 'QQ';
      message((known ? '已识别' + label + '文件 · ' : '未能识别来源，请核对平台 · ') + info.name +
        (!nativePath ? '。已暂存在本机。需要相邻附件时请选择原文件或目录。' : ''), !known);
      if (info.kind === 'wechat-native' && $('flow-local').checked) await importFields.preview();
      const target = info.kind === 'wechat-native' ? $('wechat-identity') : $('source');
      target.scrollIntoView({block:'center',behavior:scrollBehavior()});
      return true;
    } catch (error) {
      message(error.message, true);
      toast(error.message);
      return false;
    } finally {
      intakePending = false;
      accepting = false;
      refreshReadiness();
    }
  }
  launch.addEventListener('click', async () => {
    if (workspaceBusy() || accepting) return;
    try {
      const result = await api('browse', {kind:'file',category:'messages'});
      if (result.path) await accept(result.path, true);
    } catch (error) { toast(error.message); }
  });
  $('source').addEventListener('input', () => message(''));
  document.querySelectorAll('[data-platform],[data-mode]').forEach(button =>
    button.addEventListener('click', () => message('')));
  if (!window.chatArchiveDesktop) {
    const files = e => Array.from(e.dataTransfer?.types || []).includes('Files');
    document.addEventListener('dragover', event => {
      if (!files(event) || activeView === 'screenshots') return;
      event.preventDefault();
      launch.classList.add('receiving');
    });
    document.addEventListener('dragleave', event => {
      if (!event.relatedTarget) launch.classList.remove('receiving');
    });
    document.addEventListener('drop', event => {
      if (!files(event) || activeView === 'screenshots') return;
      event.preventDefault();
      launch.classList.remove('receiving');
      if (event.dataTransfer.files.length !== 1) return toast('每次请拖入一份聊天文件。文件夹请用“选择导出文件夹”。');
      accept(event.dataTransfer.files[0]);
    });
  }
  // Install the native handoff only after the app and tutorial are ready.
  window.receiveChatFile = accept;
}
