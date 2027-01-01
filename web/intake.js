'use strict';

// Accept exactly one user-selected export. A native path keeps adjacent media
// accessible. The browser fallback copies only the dropped file to loopback.
function setupIntake() {
  const launch = $('intake-start');
  const note = $('intake-state');
  let accepting = false;
  // Keep each page's selections in memory only. The export form remembers
  // separate source paths for QQ and WeChat when switching platforms.
  const reviews = new Map();
  function fieldKey(field) {
    if (field === 'source') return 'source-' + platform;
    if (field === 'analysis-archive') return field;
  }
  const fields = ['source', 'analysis-archive'];
  const folderFor = field => {
    const review = reviews.get(fieldKey(field));
    return review && review.path === $(field).value ? review.folder : '';
  };
  function refreshFolders(disabled) {
    for (const field of fields) {
      const button = $(field + '-reselect');
      button.hidden = !folderFor(field);
      if (disabled !== undefined) button.disabled = disabled;
    }
  }
  function bindReview(field, path, key, folder) {
    const slot = fieldKey(field);
    // An explicit edit or a new unreviewed selection must not inherit a
    // previous review, even if the user enters the same path again.
    if (slot) reviews.set(slot, key ? {path, key, folder} : null);
    refreshFolders();
  }
  window.clearSourceReview = field => bindReview(field);
  window.currentSourceReview = (path, field = activeView === 'analysis' ? 'analysis-archive' : 'source') => {
    let review = reviews.get(fieldKey(field));
    if (field === 'source' && review === undefined)
      review = reviews.get(platform === 'QQ' ? 'source-WeChat' : 'source-QQ');
    // The server checks expiry. Dropping an expired key here would turn a
    // reviewed selection into an unchecked manual import.
    if (review && review.path === path && $(field).value === path) return review.key;
  };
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
  async function accept(input, replace = false, sourceReview, folder) {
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
      const reviewed = sourceReview !== undefined;
      if (reviewed && (!nativePath || input !== input.trim() ||
          typeof sourceReview !== 'string' || !sourceReview.trim()))
        throw new Error('会话选择已失效，请重新扫描导出目录。');
      const info = nativePath ? await api('intake/inspect', {
        path:input, ...(reviewed ? {sourceReview} : {}),
      }) : await upload(input);
      // A status poll can still show our completed local read.
      if (state.localIO === 'intake') renderState(await api('state'));
      intakePending = false;
      if (workspaceBusy()) throw new Error('当前任务尚未结束，请完成后重新选择。');
      if (reviewed && info.path !== input) throw new Error('会话来源已变化，请重新扫描导出目录。');
      if (info.kind === 'archive') {
        message('');
        if (analysis.previewId && !confirm('打开档案会清除现有 AI 预览。继续吗？')) return false;
        showView('analysis');
        updateAnalysisMode('local');
        $('analysis-archive').value = info.path;
        bindReview('analysis-archive', info.path, sourceReview, folder);
        $('analysis-begin').value = $('analysis-end').value = $('analysis-custom-prompt').value = '';
        invalidateAnalysisArchive();
        return await inspectAnalysisArchive();
      }
      showView('export');
      sourcePicker?.edit();
      platform = ['QQ','WeChat'].includes(info.platform) ? info.platform : platform;
      mode = 'import';
      updatePlatform();
      $('source').value = info.path;
      bindReview('source', info.path, sourceReview, folder);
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
      const path = await pickExportPath('file', 'messages');
      if (path) await accept(path, true);
    } catch (error) { toast(error.message); }
  });
  for (const field of fields) {
    $(field + '-reselect').onclick = () => {
      const folder = folderFor(field);
      if (folder) window.sessionPanel?.openFolder(folder);
    };
    $(field).addEventListener('input', () => {
      window.clearSourceReview(field);
      if (field === 'source') message('');
    }, true);
  }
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
  return {refreshFolders};
}
