'use strict';

// Lists exist only in this window. Reading a Mac selection is distinct from
// writing it to disk, and never inherits an AI prompt, token, or earlier consent.
function setupSessions(config) {
  const dialog = $('sessions-dialog');
  const list = $('sessions-items');
  const search = $('sessions-search');
  const roles = new Map(config.relationshipRoles.map(r=>[r.id,r]));
  populateRoleMenu($('client-role'), roles);
  let source, client, items = [], preview, busy = false, generation = 0, limited = false;
  let saved, savedFlow, refreshing = false;
  const clientGuide = '通过 Mac 辅助功能读取会话列表。选中会话会切换客户端窗口，只读取可见且能核对的文字，确认后才保存。';
  const title = () => client === 'WeChat' ? '微信' : 'QQ';
  const say = (label, warning = false) => {
    $('sessions-note').hidden = !label;
    $('sessions-note').textContent = label;
    $('sessions-note').classList.toggle('warning', warning);
  };
  function refresh() {
    const disabled = busy || workspaceBusy();
    $('folder-list').disabled = $('client-list').disabled = disabled;
    $('client-list').hidden = !config.macSessions;
    $('client-title').textContent = platform === 'WeChat' ? '从微信窗口选会话' : '从 QQ 窗口选会话';
    $('session-entries').classList.toggle('wx',platform==='WeChat');
    $('pending-save').disabled = $('pending-clear').disabled = $('pending-restore').disabled = disabled || refreshing;
    const linked = saved && savedFlow === state.reportFlow?.id;
    $('pending-save').hidden = !!linked || state.reportFlow?.origin !== 'export';
    $('pending-banner').hidden = !saved;
    $('pending-restore').hidden = !!linked;
    if (saved) $('pending-meta').textContent = [saved.relationshipLabel,saved.selfRoleLabel,
      saved.messageCount.toLocaleString()+' 条',saved.savedAt.slice(0,16).replace('T',' ')].filter(Boolean).join(' · ');
    if (linked && !refreshing && !state.busy && state.reportFlow.phase !== 'identity') loadSaved();
  }
  window.sessionPanel = {refresh};

  async function loadSaved(action = '', body) {
    if (refreshing || (action && workspaceBusy())) return;
    refreshing = true;
    refresh();
    try {
      const data = await api('pending'+action,body);
      if (action === '/restore') {
        if (officialWechat()) { mode = 'import'; updateMode(); }
        const snapshot = await api('state');
        savedFlow = snapshot.reportFlow?.id;
        renderState(snapshot);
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

  function controls(on) {
    busy = !on;
    for (const el of dialog.querySelectorAll('button,input,select')) {
      if (el.id !== 'sessions-close') el.disabled = busy;
    }
    if (preview) reviewControls();
    refresh();
  }
  function clearReview() {
    preview = null;
    $('sessions-review').hidden = true;
    $('sessions-contact').textContent = $('sessions-coverage').textContent = '';
    $('sessions-save-location').textContent = $('sessions-save-location').title = '';
    $('sessions-self').replaceChildren();
    $('sessions-group').checked = false;
    $('client-role').value = '';
    setSelfRole('client');
  }
  function reset() {
    clearReview();
    items = []; limited = false;
    list.replaceChildren(); search.value = '';
    $('sessions-choices').hidden = $('sessions-request').hidden = true;
    say('');
  }
  function help(data) {
    if (data.ok !== false) return false;
    say(data.error || '暂时无法读取，请打开客户端主窗口，或改用导出文件。', true);
    $('sessions-request').hidden = data.code !== 'permission';
    return true;
  }
  function reviewControls() {
    const group = $('sessions-group').checked;
    $('sessions-group').disabled = busy;
    $('sessions-identify').hidden = $('sessions-private').hidden = group || preview.group;
    $('sessions-start').disabled = busy || (!group && (preview.group || !$('sessions-self').value));
    $('sessions-start').textContent = group || preview.group ? '确认群聊并生成离线报告' : '确认私聊并生成离线报告';
  }
  function review(data) {
    preview = data;
    $('sessions-choices').hidden = true;
    dialog.scrollTop = 0;
    $('sessions-guide').textContent='核对来源、范围和身份。确认后会在本机保存档案并生成报告。';
    $('sessions-review').hidden = false;
    $('sessions-contact').textContent = data.name;
    $('sessions-coverage').textContent = '本次可见选段 · '+data.count+' 条文字 · '+data.memberCount+
      ' 位发言者'+(data.skipped?' · 跳过 '+data.skipped+' 项':'')+'。不含完整历史和原始附件。';
    updateLocation();
    $('sessions-group').checked = false;
    const choices = [new Option('请选择本人','')];
    data.participants.forEach((person,i)=>choices.push(new Option(person.name+' · '+person.count+' 条',String(i),false,person.suggested)));
    $('sessions-self').replaceChildren(...choices);
    $('client-role').value = $('flow-role').value || 'friend';
    setSelfRole('client',selectedSelfRole('flow'));
    say('');
    reviewControls();
  }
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
    const path=$('output').value;
    const location=$('sessions-save-location');
    location.textContent=path===config.output?'保存到应用的本机导出目录':'保存到 '+path;
    location.title=path;
  }
  $('sessions-location').onclick=()=>task('请选择保存位置…',async valid=>{
    const result=await api('browse',{kind:'folder',category:'output'});
    if(!valid()) return;
    if(result.path) $('output').value=result.path;
    updateLocation();refreshReadiness();say('');
  });
  $('client-role').onchange = () => setSelfRole('client');
  $('client-self-role').onchange = () => renderSelfRole('client');
  $('sessions-self').onchange = reviewControls;
  $('sessions-group').onchange = reviewControls;
  async function task(text, action) {
    if (busy) return;
    const seq = ++generation;
    const valid = () => seq === generation && dialog.open;
    controls(false); say(text);
    try {
      await action(valid);
    } catch (error) {
      if (valid()) say(error.message,true);
    } finally {
      if (valid()) controls(true);
      else if (busy && !dialog.open) await clear();
    }
  }
  async function select(item) {
    await task('正在核对所选会话…',async valid=>{
      if (source==='folder') {
        const info=await api('sessions/resolve',{id:item.id});
        if (!valid()) return;
        await api('sessions/clear',{});
        if (state.localIO) renderState(await api('state'));
        if (!valid()) return;
        close(false);
        await window.receiveChatFile(info.path,true);
      } else {
        const data=await api('sessions/read',{platform:client,id:item.id});
        if (valid() && !help(data)) review(data);
      }
    });
  }
  function draw() {
    const q = search.value.trim().normalize('NFKC').toLowerCase().split(/\s+/);
    const shown = items.filter(item=>{
      const terms = [item.name,item.kind,item.platform==='WeChat'?'微信':'QQ',item.format]
        .join(' ').normalize('NFKC').toLowerCase();
      return q.every(word=>terms.includes(word));
    });
    const children = [];
    for (const item of shown.slice(0,200)) {
      const button=document.createElement('button');
      button.type='button';
      const name=document.createElement('bdi');
      name.textContent=item.name;
      const small=document.createElement('small');
      small.textContent=[item.format || (item.platform==='WeChat'?'微信':item.platform==='QQ'?'QQ':'档案'),item.kind,
        Number.isInteger(item.count)?item.count.toLocaleString()+' 条':''].filter(Boolean).join(' · ');
      button.append(name,small);
      button.onclick=()=>select(item);
      children.push(button);
    }
    list.replaceChildren(...children);
    $('sessions-count').textContent=(shown.length ? shown.length+' 个会话' : '没有匹配的会话')+
      (shown.length>200?' · 仅显示前 200 个，请搜索':'')+(limited?(source==='folder'?' · 扫描已达上限，请缩小文件夹范围':' · 仅列出部分会话'):'');
  }
  search.oninput=draw;
  search.onkeydown=e=>{
    if (e.isComposing || e.keyCode===229) return;
    if (e.key==='Enter' || e.key==='ArrowDown') {
      e.preventDefault();
      const first=list.querySelector('button');
      if (e.key==='Enter' && list.childElementCount===1) first?.click();
      else first?.focus();
    }
  };
  function open(type) {
    if (workspaceBusy() || busy) return;
    const filter = dialog.open && type==='client' && source===type && client===platform ? search.value : '';
    source=type; client=platform;
    const folder=type==='folder';
    reset();
    search.value=filter;
    $('sessions-title').textContent=folder?'从导出目录选择会话':'从'+title()+'窗口选择会话';
    $('sessions-guide').textContent=folder?'选择包含多份 QQ 或微信聊天导出的文件夹。只读取你选中的目录。':clientGuide;
    $('sessions-folders').hidden=folder;
    $('sessions-shots').hidden=folder || !config.screenshotAvailable;
    $('sessions-share').hidden=folder || client!=='WeChat' || !config.wechatShareBundled;
    $('sessions-retry').textContent=folder?'重新选择目录':'刷新会话';
    if (!dialog.open) dialog.showModal();
    task(folder?'请选择导出目录…':'正在检查客户端…',async valid=>{
      let data;
      if (folder) {
        const result=await api('browse',{kind:'folder',category:'messages'});
        if (!valid()) return;
        if (!result.path) return close(false);
        say('正在本机识别会话…');
        data=await api('sessions/folder',{path:result.path});
      } else {
        const status=await api('sessions/status',{platform:client});
        if (!valid() || help(status)) return;
        if (!status.running) return say('请先打开'+title()+'，登录后显示会话列表，再点「刷新会话」。也可直接导入已有文件。');
        if (!status.trusted) {
          $('sessions-request').hidden=false;
          return say('需要在系统设置的「隐私与安全性 → 辅助功能」中允许本应用。也可以直接选择聊天文件。');
        }
        say('正在读取会话列表…');
        data=await api('sessions/list',{platform:client});
      }
      if (!valid() || help(data)) return;
      items=data.sessions;
      limited=data.truncated;
      if (!items.length) return say(folder?'没有找到兼容的聊天文件，请选择包含导出记录的目录。':
        '当前客户端没有提供可读取的会话，请让主窗口保持可见，或改用分享和文件导入。',true);
      $('sessions-choices').hidden=false;
      say('');
      draw();
      requestAnimationFrame(()=>{if(valid())search.focus()});
    });
  }
  async function clear() {
    controls(false);
    try {
      await api('sessions/clear',{});
      if (state.localIO) renderState(await api('state'));
    } catch (error) { toast(error.message); }
    finally { controls(true); }
  }
  async function close(discard = true) {
    ++generation;
    reset(); dialog.close();
    if (!discard) controls(true);
    else if (!busy) await clear(); // A pending read clears its result in task() on return.
  }
  $('sessions-close').onclick=()=>close();
  dialog.oncancel=event=>{event.preventDefault();close()};
  $('client-list').onclick=()=>open('client');
  $('folder-list').onclick=$('sessions-folders').onclick=()=>open('folder');
  $('sessions-retry').onclick=()=>open(source);
  $('sessions-shots').onclick=async()=>{await close();window.reviewWindowShots(client)};
  $('sessions-files').onclick=async()=>{await close();$('intake-start').click()};
  $('sessions-share').onclick=async()=>{
    await close();
    mode='import';updateMode();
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
    await api('sessions/export',{ticket:preview.ticket,output:$('output').value,
      ...(group?{groupChat:true}:{selfIndex:Number($('sessions-self').value)}),
      reportFlow:{mode:'local',includeGroups:true,relationship:group?'friend':$('client-role').value,
        ...(selfRole?{selfRole}:{})}});
    if (!valid()) return;
    close(false);
    if (officialWechat()) {mode='import';updateMode()}
    renderState(await api('state'));
    $('flow-card').scrollIntoView({block:'center',behavior:scrollBehavior()});
  });
}
