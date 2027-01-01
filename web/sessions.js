'use strict';

// Lists exist only in this window. Reading a Mac selection is distinct from
// writing it to disk, and never inherits an AI prompt, token, or earlier consent.
function setupSessions(config, intake) {
  const dialog = $('sessions-dialog');
  const picker = createSessionList(select);
  const search = $('sessions-search');
  const roles = new Map(config.relationshipRoles.map(r=>[r.id,r]));
  populateRoleMenu($('client-role'), roles);
  let source, client, preview, busy = false, folderPath = '';
  let request, scope, expiryTimer, deadline = 0;
  const clientGuide = '通过 Mac 辅助功能读取会话列表。选中会话会切换客户端窗口，只读取可见且能核对的文字，确认后才保存。';
  const title = () => client === 'WeChat' ? '微信' : 'QQ';
  const say = (label, warning = false) => {
    $('sessions-note').hidden = !label;
    $('sessions-note').textContent = label;
    $('sessions-note').classList.toggle('warning', warning);
  };
  const pending = setupPendingReport(() => busy);
  function refresh() {
    const disabled = busy || workspaceBusy() || !!importFields?.pending;
    $('folder-list').disabled = $('client-qq').disabled = $('client-wechat').disabled = disabled;
    intake?.refreshFolders(disabled);
    pending.refresh();
  }
  function openWindow(sourcePlatform) {
    if (!config.macSessions) return;
    if (busy || workspaceBusy() || importFields?.pending)
      return toast('请等待本次任务完成，再选择会话。');
    open('client', sourcePlatform);
  }
  window.sessionPanel = {refresh, openWindow, openFolder: folder => open('folder', client, folder)};
  refresh();

  function controls(on) {
    busy = !on;
    for (const el of dialog.querySelectorAll('button,input,select')) {
      if (el.id !== 'sessions-close') el.disabled = busy;
    }
    if (preview) reviewControls();
    else $('sessions-start').disabled = true;
    refresh();
  }
  function clearReview() {
    preview = null;
    $('sessions-review').hidden = true;
    $('sessions-repeat').hidden = true;
    $('sessions-existing').textContent = '';
    $('sessions-contact').textContent = $('sessions-coverage').textContent = $('sessions-range').textContent = '';
    $('sessions-save-location').textContent = $('sessions-save-location').title = '';
    $('sessions-location').removeAttribute('aria-invalid');
    $('sessions-self').replaceChildren();
    $('sessions-group').checked = false;
    $('client-role').value = '';
    setSelfRole('client');
  }
  function reset(keepFilter = false) {
    clearTimeout(expiryTimer);
    deadline = 0;
    clearReview();
    picker.clear(keepFilter);
    $('sessions-choices').hidden = $('sessions-request').hidden = true;
    say('');
  }
  // Only a successful list or read grants a new lifetime. Returning to the
  // list, choosing a destination and foregrounding the page never renew it.
  function armExpiry(data, started) {
    clearTimeout(expiryTimer);
    const seconds = data.expiresInSeconds;
    deadline = started + (Number.isFinite(seconds) ? seconds * 1000 : 0);
    if (!expired()) expiryTimer = setTimeout(expire, deadline - Date.now());
  }
  function expired() {
    if (!deadline || Date.now() < deadline) return false;
    expire();
    return true;
  }
  function expire() {
    if (!deadline) return;
    if (request) request.cancelled = true;
    reset();
    $('sessions-guide').textContent = clientGuide;
    say('会话选择已过期。请点「刷新会话」重新选择并核对。', true);
    // An outstanding read must release its result before accepting a retry.
    if (!busy) void clear();
  }
  document.addEventListener('visibilitychange', () => { if (!document.hidden) expired(); });
  window.addEventListener('pageshow', expired);
  window.addEventListener('focus', expired);
  function help(data) {
    if (data.ok !== false) return false;
    rememberSessionIssue(data.code);
    say(data.error || '暂时无法读取，请打开客户端主窗口，或改用导出文件。', true);
    $('sessions-request').hidden = data.code !== 'permission';
    return true;
  }
  function reviewControls() {
    const group = $('sessions-group').checked;
    $('sessions-group').disabled = busy;
    $('sessions-identify').hidden = $('sessions-private').hidden = group || preview.group;
    $('sessions-start').disabled = busy || !preview.output || (!group && (preview.group || !$('sessions-self').value));
    const kind = group || preview.group ? '群聊' : '私聊';
    $('sessions-start').textContent = preview.matchingReport
      ? '确认' + kind + '并另存一份新报告' : '确认' + kind + '并生成离线报告';
  }
  function review(data) {
    // Freeze the reviewed location. Only the picker's own location button can
    // change it, even if a background form or a native chooser finishes late.
    preview = {...data, output: $('output').value.trim() || config.output};
    $('sessions-choices').hidden = true;
    dialog.scrollTop = 0;
    $('sessions-guide').textContent='核对来源、范围和身份。确认后会在本机保存档案并生成报告。';
    $('sessions-review').hidden = false;
    $('sessions-contact').textContent = data.name;
    const {start, end, precision} = data.coverage;
    const last = end.slice(0,10) === start.slice(0,10) ? end.slice(11) : end;
    $('sessions-range').textContent = start + (start === end ? '' : ' 至 ' + last) +
      ' · 本机时间，精确到' + (precision === 'second' ? '秒' : '分钟');
    $('sessions-coverage').textContent = '本次可见选段 · '+data.count+' 条文字 · '+data.memberCount+
      ' 位发言者'+(data.skipped?' · 跳过 '+data.skipped+' 项':'')+'。不含完整历史和原始附件。';
    $('sessions-repeat').hidden = !data.matchingReport;
    $('sessions-existing').textContent = data.matchingReport
      ? '本次可见选段与上次相同，已有「' + data.matchingReport.label + '」报告。' : '';
    updateLocation();
    $('sessions-group').checked = false;
    const choices = [new Option('请选择本人','')];
    data.participants.forEach((person,i)=>choices.push(new Option(person.name+' · '+person.count+' 条',String(i),false,person.suggested)));
    $('sessions-self').replaceChildren(...choices);
    $('client-role').value = sourcePicker.quick ? 'friend' : $('flow-role').value || 'friend';
    setSelfRole('client', sourcePicker.quick ? '' : selectedSelfRole('flow'));
    say('');
    reviewControls();
    requestAnimationFrame(() => {
      if (preview?.ticket === data.ticket && dialog.open) $('sessions-contact').focus({preventScroll:true});
    });
  }
  $('sessions-open-previous').onclick = () => {
    if (expired() || !preview?.matchingReport || busy) return;
    openHistoryReport(preview.matchingReport.id);
  };
  $('sessions-back').onclick = async () => {
    if (!preview || busy) return;
    const ticket = preview.ticket;
    await task('正在清除本次选段…', async valid => {
      await api('sessions/discard', {ticket});
      if (!valid()) return;
      clearReview();
      $('sessions-guide').textContent = clientGuide;
      $('sessions-choices').hidden = false;
      dialog.scrollTop = 0;
      say('');
    });
    if (dialog.open && !busy && !$('sessions-choices').hidden) {
      search.focus({preventScroll:true});
      search.select();
    }
  };
  function updateLocation() {
    const path=preview.output;
    const location=$('sessions-save-location');
    location.textContent=!path ? '请选择本机保存位置' :
      path===config.output ? '保存到应用的本机导出目录' : '保存到 '+path;
    location.title=path || '';
  }
  $('sessions-location').onclick=()=>task('请选择保存位置…',async valid=>{
    const result=await api('browse',{kind:'folder',category:'output'});
    if(!valid()) return;
    if (result.path) {
      preview.output = $('output').value = result.path;
      $('sessions-location').removeAttribute('aria-invalid');
    }
    updateLocation();
    refreshReadiness();
    if ($('sessions-location').hasAttribute('aria-invalid')) say('请选择一个可写的文件夹。', true);
    else say('');
  });
  $('client-role').onchange = () => setSelfRole('client');
  $('client-self-role').onchange = () => renderSelfRole('client');
  $('sessions-self').onchange = reviewControls;
  $('sessions-group').onchange = reviewControls;
  async function task(text, action) {
    if (busy || expired()) return;
    const current = {cancelled:false};
    request = current;
    const valid = () => request === current && !current.cancelled && dialog.open && !expired();
    controls(false); say(text);
    try {
      await action(valid);
    } catch (error) {
      if (valid() && source === 'client' && error.code) rememberSessionIssue(error.code);
      if (valid() && source === 'client' && error.code === 'session_expired') {
        // Refresh only the list. Never read another conversation or resubmit
        // automatically with the previous identity.
        scope = null;
        reset(true);
        $('sessions-guide').textContent = clientGuide;
        try {
          await readClient(valid);
          if (valid() && !$('sessions-choices').hidden)
            say('选段已过期，已刷新会话列表。请重新选择并核对。', true);
        } catch (refreshError) {
          if (valid()) say(refreshError.message, true);
        }
      } else if (valid()) {
        say(error.message,true);
        if (error.code === 'output_unavailable' && preview) {
          $('sessions-location').setAttribute('aria-invalid', 'true');
          requestAnimationFrame(() => { if (valid()) $('sessions-location').focus(); });
        }
      }
    } finally {
      if (valid()) controls(true);
      else if (current === request) await clear();
    }
  }
  async function select(item) {
    await task('正在核对所选会话…',async valid=>{
      if (source==='folder') {
        const info=await api('sessions/resolve',{id:item.id});
        if (!valid()) return;
        await releaseScope();
        if (!valid()) return;
        const origin = folderPath;
        close(false);
        await window.receiveChatFile(info.path, true, info.sourceReview, origin);
      } else {
        const started = Date.now();
        const data=await api('sessions/read',{platform:client,id:item.id});
        if (valid() && !help(data)) {
          armExpiry(data, started);
          if (valid()) review(data);
        }
      }
    });
  }
  function showChoices(data, valid) {
    if (!valid() || help(data)) return;
    const folder = source === 'folder';
    if (!data.sessions.length) {
      if (!folder && data.omittedNames)
        return say('当前会话名称重复、显示不全或无法核对。请展开客户端的会话列表后刷新，或选择聊天文件。', true);
      const message = folder ? '没有找到兼容的聊天文件，请选择包含导出记录的目录。' :
        '当前客户端没有提供可读取的会话，请让主窗口保持可见，或改用分享和文件导入。';
      return say(message, true);
    }
    picker.populate(data, folder);
    $('sessions-choices').hidden = false;
    say(!folder && data.omittedNames
      ? data.omittedNames + ' 个名称重复或无法核对的会话已隐藏。可展开客户端列表后刷新，或选择聊天文件。' : '');
    requestAnimationFrame(() => { if (valid()) search.focus(); });
  }

  async function readClient(valid) {
    const status = await api('sessions/status', {platform:client});
    if (!valid() || help(status)) return;
    if (!status.running) {
      rememberSessionIssue('not_running');
      return say('请先打开' + title() + '，登录后显示会话列表，再点「刷新会话」。也可直接导入已有文件。');
    }
    if (!status.trusted) {
      rememberSessionIssue('permission');
      $('sessions-request').hidden = false;
      return say('需要在系统设置的「隐私与安全性 → 辅助功能」中允许本应用。也可以直接选择聊天文件。');
    }
    say('正在读取会话列表…');
    const started = Date.now();
    const data = await api('sessions/list', {platform:client});
    // Even a response arriving after Close belongs to this picker. Keep its
    // handle for cleanup without ever rendering the late names.
    if (data.ok !== false && !data.listingId)
      throw new Error('会话列表凭证无效，请刷新后重新选择。');
    if (data.listingId) {
      scope = {listingId:data.listingId};
      if (valid()) armExpiry(data, started);
    }
    showChoices(data, valid);
  }

  async function readFolder(valid, choose) {
    if (choose) {
      const result = await api('browse', {kind:'folder',category:'messages'});
      if (!valid()) return;
      if (!result.path) {
        if (!folderPath) return close();
        say('');
        return;
      }
      reset(result.path === folderPath);
      folderPath = result.path;
    }
    $('sessions-retry').textContent = '重新扫描';
    $('sessions-folders').hidden = false;
    $('sessions-folders').textContent = '更换目录';
    say('正在本机识别会话…');
    scope = {folder:true};
    showChoices(await api('sessions/folder', {path:folderPath}), valid);
  }

  function open(type, nextClient = client, previousFolder = '') {
    if (workspaceBusy() || busy || importFields?.pending || expired()) return;
    const folder = type === 'folder';
    const retry = dialog.open && source === type && client === nextClient;
    const ticket = preview?.ticket;
    source = type;
    client = nextClient;
    if (!retry) folderPath = folder ? previousFolder : '';
    reset(retry);
    $('sessions-title').textContent = folder ? '从导出目录选择会话' : '从' + title() + '窗口选择会话';
    $('sessions-guide').textContent = folder ? '选择存放聊天记录的目录。搜索和筛选都在本机完成。' : clientGuide;
    $('sessions-folders').hidden = folder;
    $('sessions-folders').textContent = '选择导出目录';
    $('sessions-shots').hidden = folder || !config.screenshotAvailable;
    $('sessions-share').hidden = folder || client !== 'WeChat' || !config.wechatShareBundled;
    $('sessions-retry').textContent = folder ? '重新选择目录' : '刷新会话';
    if (!dialog.open) dialog.showModal();
    task(folder ? '正在打开目录…' : '正在检查客户端…', async valid => {
      // Revoke the old selection before a system chooser or permission check
      // can be cancelled. Both can return without ever issuing a new list.
      if (ticket) await api('sessions/discard', {ticket});
      if (scope?.listingId) await releaseScope();
      if (!valid()) return;
      if (folder) await readFolder(valid, !folderPath);
      else await readClient(valid);
    });
  }
  async function releaseScope() {
    if (scope) {
      await api('sessions/clear', scope);
      scope = null;
    }
    if (state.localIO === 'sessions') renderState(await api('state'));
  }
  async function clear() {
    controls(false);
    try {
      await releaseScope();
    } catch (error) { toast(error.message); }
    finally { scope = null; controls(true); }
  }
  async function close(discard = true) {
    if (request) request.cancelled = true;
    folderPath = '';
    reset(); dialog.close();
    if (!discard) {
      request = scope = null;
      controls(true);
    } else if (!busy) await clear(); // A pending read clears its result in task() on return.
  }
  $('sessions-close').onclick=()=>close();
  dialog.oncancel=event=>{event.preventDefault();close()};
  $('client-wechat').onclick = () => openWindow('WeChat');
  $('client-qq').onclick = () => openWindow('QQ');
  $('folder-list').onclick = () => open('folder');
  $('sessions-folders').onclick = () => {
    if (source === 'folder') task('请选择导出目录…', valid => readFolder(valid, true));
    else open('folder');
  };
  $('sessions-retry').onclick=()=>open(source);
  $('sessions-shots').onclick=async()=>{await close();window.reviewWindowShots(client)};
  $('sessions-files').onclick=async()=>{await close();$('intake-start').click()};
  $('sessions-share').onclick=async()=>{
    await close();
    sourcePicker.edit();
    platform = 'WeChat'; mode = 'import'; updatePlatform();
    $('wechat-native-guide').open=true;
    $('enable-wechat-share').focus();
  };
  $('sessions-request').onclick=()=>task('请在系统设置中确认…',async valid=>{
    const data=await api('sessions/request',{platform:client});
    if (!valid() || help(data)) return;
    say('请在系统设置的辅助功能中勾选系统列出的应用，然后点「刷新会话」。若仍未生效，请重启应用。');
    $('sessions-request').hidden=true;
  });
  $('sessions-start').onclick=()=>task('正在保存选段…',async valid=>{
    const group=$('sessions-group').checked;
    const selfRole=group?'':selectedSelfRole('client');
    await api('sessions/export',{ticket:preview.ticket,output:preview.output,
      ...(group?{groupChat:true}:{selfIndex:Number($('sessions-self').value)}),
      reportFlow:{mode:'local',includeGroups:true,relationship:group?'friend':$('client-role').value,
        ...(selfRole?{selfRole}:{})}});
    if (!valid()) return;
    rememberSessionIssue('');
    close(false);
    if (officialWechat()) {mode='import';updateMode()}
    renderState(await api('state'));
    const result = $('flow-card');
    const bounds = result.getBoundingClientRect();
    if (bounds.top < 0 || bounds.bottom > innerHeight)
      result.scrollIntoView({block:'start',behavior:scrollBehavior()});
  });
}
