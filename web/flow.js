'use strict';

// The service owns the job. Polls only render a snapshot, so reloading this
// window cannot restart an export, duplicate a report, or send a cloud request.
let flowUI = null;

function setupReportFlow(config) {
  if (!config.relationshipRoles?.length) return;
  const roles = new Map(config.relationshipRoles.map(role => [role.id, role]));
  const steps = [...$('flow-steps').children];
  const phaseNames = {
    archiving: '正在保存聊天档案', inspecting: '正在核对记录', identity: '档案已保存',
    analyzing: '正在分析对话', writing: '正在生成报告', complete: '离线报告已生成',
    failed: '报告未生成', stopped: '已停止分析', archive_only: '已保存聊天档案',
  };
  populateRoleMenu($('flow-role'), roles);
  populateRoleMenu($('shot-role'), roles);
  $('flow-role').value = $('shot-role').value = 'friend';
  let chosenJob = '', lastResult = null, waiting = false;
  function canSubmit() {
    const next = $('flow-next');
    return !waiting && (next.hidden || next.getAttribute('aria-expanded') === 'true');
  }
  function groupChat() {
    return (mode === 'direct' && platform === 'QQ' && selectedSession !== null &&
      sessionItems.find(s => s.index === selectedSession)?.kind === '群聊') || importFields.groupCandidate;
  }
  function needsNames() {
    return $('flow-local').checked && mode === 'import' && platform === 'WeChat' &&
      importFields.native && !importFields.confirmedSelf() && !importFields.confirmedGroup();
  }
  // A user who asked for a report should not silently get only an archive.
  function requestIdentity() {
    if (!needsNames()) return false;
    const review = $('wechat-participants');
    if ($('wechat-identities').hidden && !importFields.groupCandidate) review.click();
    const target = importFields.groupCandidate ? $('wechat-group') : $('wechat-identities').hidden ? review :
      $('wechat-private').disabled ? $('wechat-self-1') : $('wechat-private');
    target.focus({preventScroll:true});
    $('wechat-identity').scrollIntoView({block:'center', behavior:scrollBehavior()});
    return true;
  }
  function plan() {
    if (!$('flow-local').checked || needsNames()) return {};
    const selfRole = groupChat() ? '' : selectedSelfRole('flow');
    return { reportFlow: { mode:'local', relationship:$('flow-role').value, includeGroups:true,
      ...(selfRole ? {selfRole} : {}) } };
  }
  async function resume(id, index) {
    if (waiting || workspaceBusy() || state.reportFlow?.id !== id) return;
    waiting = true;
    $('flow-error').hidden = true;
    render();
    try {
      await api('report-flow/resume', { id, index });
      renderState(await api('state'));
    } catch (error) {
      $('flow-error').textContent = error.message;
      $('flow-error').hidden = false;
    } finally {
      waiting = false;
      render();
    }
  }
  function people(job) {
    if (chosenJob !== job.id) {
      chosenJob = job.id;
      $('flow-people').replaceChildren();
      $('flow-error').hidden = true;
      for (const person of job.participants) {
        const choose = document.createElement('button');
        choose.type = 'button';
        choose.className = 'button secondary';
        const name = document.createElement('bdi');
        name.textContent = person.name;
        const count = document.createElement('small');
        count.textContent = person.count.toLocaleString() + ' 条';
        choose.append(name, count);
        choose.addEventListener('click', () => resume(job.id, person.index));
        $('flow-people').append(choose);
      }
    }
    for (const button of $('flow-people').children) button.disabled = waiting || workspaceBusy();
  }
  function render() {
    const busy = workspaceBusy();
    const job = state.reportFlow;
    const phase = job?.phase;
    const complete = phase === 'complete' && state.analysisResult;
    const identity = phase === 'identity';
    const active = job && ['archiving','inspecting','analyzing','writing'].includes(phase);
    const exporting = state.busy && !state.localIO && ['import','export'].includes(state.operation);
    const available = state.result && phase !== 'archiving' && !(exporting && !job);
    const group = groupChat();
    const confirmNames = needsNames();
    const auto = $('flow-local').checked;
    const role = roles.get($('flow-role').value);
    const card = $('flow-card');
    card.classList.toggle('has-archive', !!available);
    card.classList.toggle('has-flow', !!job);
    $('flow-role').disabled = $('flow-self-role').disabled = busy || waiting;
    $('flow-local').disabled = $('flow-archive').disabled = busy || waiting;
    $('shot-role').disabled = $('shot-self-role').disabled = $('shot-auto').disabled = busy;
    $('flow-settings').hidden = !!active || exporting || !!sourcePicker?.quick;
    $('flow-next').hidden = !available || !!active || !!sourcePicker?.quick;
    if (lastResult !== state.archiveRevision || active || exporting) {
      $('flow-next').setAttribute('aria-expanded','false');
      $('flow-next').textContent = '开始下一次导出';
      lastResult = state.archiveRevision;
    }
    if (job && !active) $('task-progress').hidden = true;
    card.classList.toggle('planning', !$('flow-next').hidden && $('flow-next').getAttribute('aria-expanded') === 'true');
    $('flow-lens').hidden = !auto || group;
    $('flow-group').hidden = !auto || !group;
    $('flow-note').textContent = !auto ? '只保存聊天档案，不自动分析。' :
      confirmNames ? (group ? '请确认所有消息来自同一群聊。' : '生成报告前请核对本人昵称，确认这是双人私聊。') :
      group ? '仅在本机统计，群聊不会发送给 AI。' : '本机处理。若识别为群聊，将改用匿名群聊统计。';
    $('flow-hint').textContent = role?.hint || '';
    $('flow-identity').hidden = !identity;
    $('flow-success').hidden = !complete;
    if (identity) people(job);
    else if (chosenJob) {
      chosenJob = '';
      $('flow-people').replaceChildren();
    }
    const groupResult = job?.relationship === 'group';
    $('flow-evidence').hidden = !complete || !state.evidenceAvailable;
    $('flow-evidence').disabled = busy;
    $('flow-ai').hidden = $('flow-adjust').hidden = groupResult;
    $('flow-history').hidden = !available;
    if (complete) {
      const summary = state.analysisSummary;
      const roleName = summary.selfRoleLabel ? ' · 我是' + summary.selfRoleLabel : '';
      $('flow-summary').textContent = (groupResult ? '群聊 · ' + summary.memberCount + ' 位发言者' :
        job.relationshipLabel + '视角' + roleName) + ' · ' + Number(summary.messageCount).toLocaleString() + ' 条消息';
      $('flow-open').firstChild.textContent = groupResult ? '打开群聊报告 ' : '打开关系报告 ';
    }
    for (const id of ['flow-open','flow-adjust','flow-ai']) $(id).disabled = busy || waiting;
    $('flow-stats').hidden = (!available && !state.busy) || (complete && !state.voiceCount);
    $('open-archive').hidden = $('open-folder').hidden = !available;
    if (!available) $('save-copy').hidden = true;
    $('after-export-analysis').hidden = !available || complete || identity || !!active ||
      phase === 'archive_only' || (state.summary?.analysisEligible === false && !state.summary?.isGroup);
    $('flow-copy').hidden = !job && !state.result && !busy && (state.operation === 'analyze' || ['ready', 'connected', 'installed'].includes(state.status));
    $('flow-steps').hidden = !job && (!auto || !!available);
    const timing = {archiving:0, inspecting:1, identity:1, analyzing:1, writing:2, complete:3};
    const stage = timing[phase] ?? (available ? 1 : 0);
    steps.forEach((item, i) => {
      item.classList.toggle('done', stage > i);
      item.classList.toggle('current', i === stage && !['archive_only','failed','stopped'].includes(phase));
      item.querySelector('span').textContent = stage > i ? '✓' : String(i + 1);
      if (stage === i && active) item.setAttribute('aria-current', 'step');
      else item.removeAttribute('aria-current');
    });
    if (job && !(state.busy && ['connect','component','install'].includes(state.operation))) {
      $('status-title').textContent = phaseNames[phase] || '聊天档案';
      $('stage').textContent = job.message;
      $('stage').hidden = identity || complete;
      $('status-badge').textContent = identity ? '待确认' : active ? '处理中' :
        complete ? '已完成' : phase === 'failed' ? '需重试' : '已归档';
      if (phase === 'archiving' && typeof state.progress === 'number') {
        $('progress').value = state.progress * .6;
        $('progress-label').textContent = Math.round(state.progress * .6) + '%';
      }
    } else $('stage').hidden = false;
    if (!busy) {
      const verb = mode === 'import' ? '整合' : '导出';
      $('start').querySelector('span').textContent = auto ? verb + '并生成报告' : '开始' + verb;
      if (ready() && auto) $('ready-hint').textContent = (group ? '匿名群聊统计' : role.label + '视角') + ' · 本机分析';
      if (ready() && !auto) $('ready-hint').textContent = '只保存档案，不生成报告';
      if (confirmNames) {
        $('start').querySelector('span').textContent = group ? '核对群聊来源' : $('wechat-identities').hidden ? '读取微信昵称' : '核对私聊身份';
        $('ready-hint').textContent = '无需分析时可选「仅保存档案」';
      }
      if (identity && !card.classList.contains('planning')) $('ready-hint').textContent = '上方可继续本次分析，重新导出将结束这次选择。';
    }
    $('start').disabled = busy || !canSubmit() || !ready();
    $('shot-role').hidden = !$('shot-auto').checked;
    $('shot-export').textContent = $('shot-auto').checked ? '3. 保存并生成离线报告' : '3. 保存截图档案';
  }
  async function review(modeName) {
    if (workspaceBusy() || !state.analysisArchive) return;
    const job = state.reportFlow;
    const path = state.analysisArchive;
    if (analysis.previewId && analysis.mode === 'ai' &&
        !confirm('打开本次导出会清除尚未发送的 AI 预览，继续吗？')) return;
    showView('analysis');
    window.clearSourceReview?.('analysis-archive');
    $('analysis-archive').value = path;
    $('analysis-begin').value = $('analysis-end').value = '';
    invalidateAnalysisArchive();
    if (job && selectRelationship(job.relationship)) setSelfRole('analysis', job.selfRole || '');
    updateAnalysisMode(modeName);
    if (!await inspectAnalysisArchive(job?.phase === 'complete' ? job.id : undefined)) return;
    const persons = analysis.inspection.participants;
    const person = persons[analysis.inspection.selectedIndex] || persons.find(p => p.isSelf === true);
    if (person) $('analysis-self').value = String(person.id);
    refreshAnalysisReadiness();
    const target = !person ? $('analysis-self') : modeName === 'ai' ? $('analysis-endpoint') : $('analysis-role');
    target.focus({preventScroll:true});
    target.scrollIntoView({block:'center', behavior:scrollBehavior()});
  }
  for (const id of ['flow-local','flow-archive','flow-role','shot-auto']) $(id).addEventListener('change', render);
  $('flow-next').addEventListener('click', () => {
    const expanded = $('flow-next').getAttribute('aria-expanded') !== 'true';
    $('flow-next').setAttribute('aria-expanded', String(expanded));
    $('flow-next').textContent = expanded ? '返回上一次结果' : '开始下一次导出';
    render();
  });
  setSelfRole('flow');
  setSelfRole('shot');
  $('flow-open').addEventListener('click', () => $('analysis-open-report').click());
  $('flow-adjust').addEventListener('click', () => review('local'));
  $('flow-ai').addEventListener('click', () => review('ai'));
  function prepareNext() {
    if (!$('flow-next').hidden && $('flow-next').getAttribute('aria-expanded') === 'false')
      $('flow-next').click();
  }
  $('export-form').addEventListener('input', prepareNext);
  flowUI = {plan, render, review, prepareNext, requestIdentity, canSubmit};
  render();
}
