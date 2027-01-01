'use strict';

// A pending identity belongs to a saved archive. It survives closing a source
// picker and never includes the text of a discarded client preview.
function setupPendingReport(isPicking) {
  let saved, savedFlow, refreshing = false;
  function refresh() {
    const disabled = isPicking() || workspaceBusy();
    $('pending-save').disabled = $('pending-clear').disabled = $('pending-restore').disabled = disabled || refreshing;
    const linked = saved && savedFlow === state.reportFlow?.id;
    $('pending-save').hidden = !!linked || state.reportFlow?.origin !== 'export';
    $('pending-banner').hidden = !saved;
    $('pending-restore').hidden = !!linked;
    if (saved) $('pending-meta').textContent = [saved.relationshipLabel,saved.selfRoleLabel,
      saved.messageCount.toLocaleString()+' 条',saved.savedAt.slice(0,16).replace('T',' ')].filter(Boolean).join(' · ');
    if (linked && !refreshing && !state.busy && state.reportFlow.phase !== 'identity') loadSaved();
  }

  async function loadSaved(action = '', body) {
    if (refreshing || (action && workspaceBusy())) return;
    refreshing = true;
    refresh();
    try {
      const data = await api('pending'+action,body);
      if (action === '/restore') {
        if (officialWechat()) { mode = 'import'; updateMode(); }
        renderState(await api('state'));
        savedFlow = state.reportFlow?.id;
        $('flow-next').setAttribute('aria-expanded','false');
        flowUI.render();
        $('flow-identity').scrollIntoView({block:'center',behavior:scrollBehavior()});
        $('flow-people').querySelector('button')?.focus({preventScroll:true});
      } else {
        saved = data.pending;
        if (action === '/save') {
          savedFlow = body.id;
          toast('已保留选人步骤，下次启动后可以继续。');
        } else savedFlow = null;
      }
    } catch (error) {
      if (!action) savedFlow = null;
      toast(error.message);
    }
    finally { refreshing = false; refresh(); }
  }
  $('pending-save').onclick = () => {
    if (saved && !confirm('已保存另一条待办，替换后仍会保留原档案。继续吗？')) return;
    if (state.reportFlow?.phase === 'identity') loadSaved('/save',{id:state.reportFlow.id});
  };
  $('pending-clear').onclick = () => {
    if (saved && confirm('移除这条待办？已保存的聊天档案会保留。')) loadSaved('/clear',{id:saved.id});
  };
  $('pending-restore').onclick = () => {
    if (!saved) return;
    if ((analysis.previewId || state.reportFlow?.phase === 'identity') &&
        !confirm('这将切换当前任务并清除未发送的预览。继续吗？')) return;
    loadSaved('/restore',{id:saved.id});
  };
  loadSaved();
  return {refresh};
}
