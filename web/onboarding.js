'use strict';

// All fields in the tutorial are separate from the live analysis form. Only the
// explicit demo action applies the chosen perspective to the synthetic data.
function setupOnboarding(config, openExport) {
  const dialog = $('onboarding');
  const scenes = [$('tour-source'), $('tour-perspective'), $('tour-report')];
  const choices = [...dialog.querySelectorAll('[name="tour-relationship"]')];
  const hints = {
    friend: '朋友视角关注互助和共同活动',
    family: '亲人视角关注照顾和分工',
    partner: '恋人视角关注回应和沟通修复',
    best_friend: '亲密朋友视角关注倾诉和支持',
  };
  const steps = [
    ['先读入一份双人聊天', '从 QQ 或微信选一段双人私聊，导出后会自动分析。手边没有记录？点「下一步」用示例试试。'],
    ['确认自己，选个关系视角', '选好自己的名字，再点一张关系卡片，或从「全部关系」里选择。示例报告会沿用你的选择。'],
    ['先在本机生成一份报告', '在导出页选好关系，点「导出并生成报告」。确认身份后，点「打开关系报告」查看图表或保存 PDF。'],
  ];
  if (config.macSessions) {
    // Only the two explicit shortcuts touch the client. The animation is local
    // HTML and uses no permissions, account names or real conversation list.
    steps[0] = ['先选一段对话', '从下方选择微信或 QQ 会话，授权后核对窗口中可见的文字。没有记录也可以点「下一步」体验示例。'];
    steps[2] = ['在本机生成报告', '核对时间、消息条数和身份后，确认生成离线报告。打开报告可查看图表，也能打印为 PDF。'];
    $('tour-wechat').textContent = '选微信会话';
    $('tour-export').textContent = '选 QQ 会话';
    const scene = $('tour-source');
    scene.querySelector('.tour-drawing').setAttribute('hidden', '');
    scene.querySelector('.tour-window-demo').hidden = false;
    scene.querySelector('.tour-file-row > svg use').setAttribute('href', '#i-chat');
    $('tour-example-name').textContent = '小禾 · 示例';
    scene.querySelector('.tour-read b').textContent = '选择会话';
    $('tour-read-status').textContent = '已选择';
  }
  let step = 0;
  let seen = config.onboardingSeen;
  let replaying = false;
  let saving = false;
  const currentChoice = () => choices.find((item) => item.checked);
  const currentSelfRole = () => roleCatalog.get(currentChoice().value)?.selfRoles
    ?.find(item => item.id === selectedSelfRole('tour'));
  function updateTip() {
    if (step !== 1) return;
    const id = currentChoice().value;
    const role = roleCatalog.get(id);
    const side = currentSelfRole();
    if (side) {
      $('tour-tip').textContent = '我是' + side.label + '，对方是' + side.otherLabel + ' · ' + side.hint;
      return;
    }
    $('tour-tip').textContent = role?.hint ? role.label + ' · ' + role.hint : hints[id] || role?.label || '';
  }
  function replayAnimation() {
    const scene = scenes[step];
    scene.classList.remove('playing');
    // Restart this step only. No timer can advance or refocus a later step.
    void scene.offsetWidth;
    scene.classList.add('playing');
  }
  function showStep(index, focus = true) {
    step = index;
    dialog.dataset.step = String(index + 1);
    scenes.forEach((scene, i) => { scene.hidden = i !== index; });
    $('tour-count').textContent = '第 ' + (index + 1) + ' 步，共 3 步';
    $('tour-title').textContent = steps[index][0];
    $('tour-copy').textContent = steps[index][1];
    $('tour-back').hidden = $('tour-tip').hidden = index === 0;
    $('tour-own').hidden = $('tour-export').hidden = $('tour-wechat').hidden = index !== 0;
    $('tour-shots').hidden = index !== 0 || !config.screenshotAvailable;
    $('tour-next').hidden = index === 2;
    $('tour-demo').hidden = index !== 2;
    $('tour-demo').querySelector('span').textContent = demoArchive ? '生成示例报告' : '去关系分析';
    if (index === 2) {
      const label = roleCatalog.get(currentChoice().value)?.label;
      const side = currentSelfRole();
      $('tour-tip').textContent = demoArchive
        ? (label ? label + '视角 · ' : '') + (side ? '我是' + side.label + ' · ' : '') +
          '1,724 条合成消息，无需登录或 API 密钥'
        : '当前未找到内置示例，请选择自己的聊天档案';
    }
    updateTip();
    dialog.scrollTop = 0;
    if (focus) {
      const target = [$('tour-next'), $('tour-self'), $('tour-demo')][index];
      target.focus({ preventScroll: true });
    }
    replayAnimation();
  }
  function open(replay) {
    if (dialog.open) return;
    replaying = replay;
    $('tour-self').value = 'self';
    if (!chooseRole('tour', selectedRelationship())) chooseRole('tour', 'friend');
    if ($('tour-self-role')) setSelfRole('tour', '');
    $('tour-skip').textContent = replay ? '关闭教程' : '跳过教程';
    showStep(0, false);
    if (dialog.showModal) dialog.showModal();
    else dialog.setAttribute('open', '');
    dialog.scrollTop = 0;
    replayAnimation();
  }
  function finish() {
    if (dialog.close) dialog.close();
    else dialog.removeAttribute('open');
    if (!replaying) $('page-title').focus({ preventScroll: true });
    if (!seen && !saving) {
      saving = true;
      api('onboarding/finish', {}).then(() => { seen = true; })
        .catch(() => toast('教程已关闭。未能保存进度，下次打开时可能再次显示。'))
        .finally(() => { saving = false; });
    }
  }
  function chooseArchive() {
    if (workspaceBusy()) {
      if (dialog.open) finish();
      return toast('请稍等，当前任务还在运行。');
    }
    if (dialog.open) finish();
    if ($('analysis-archive').value === exampleLabel) {
      $('analysis-archive').value = '';
      invalidateAnalysisArchive();
      $('demo-own').hidden = true;
    }
    showView('analysis');
    $('analysis-archive').focus({ preventScroll: true });
    $('analysis-archive').scrollIntoView({ behavior: scrollBehavior(), block: 'nearest' });
  }
  function beginDemo() {
    if (!demoArchive) return chooseArchive();
    if (workspaceBusy()) {
      finish();
      return toast('当前任务还在运行。完成后可点「体验示例分析」。');
    }
    if (!confirmDemoSwitch()) return;
    if (!selectRelationship(currentChoice().value)) return toast('请选择可用的关系视角。');
    setSelfRole('analysis', selectedSelfRole('tour'));
    finish();
    loadDemo({ asOther: $('tour-self').value === 'other' });
  }
  $('tour-replay').addEventListener('click', () => open(true));
  $('tour-repeat').addEventListener('click', replayAnimation);
  $('tour-next').addEventListener('click', () => showStep(Math.min(2, step + 1)));
  $('tour-back').addEventListener('click', () => showStep(Math.max(0, step - 1)));
  $('tour-skip').addEventListener('click', finish);
  $('tour-demo').addEventListener('click', beginDemo);
  $('tour-own').addEventListener('click', chooseArchive);
  $('demo-own').addEventListener('click', chooseArchive);
  for (const button of choices) button.addEventListener('change', updateTip);
  $('tour-self-role')?.addEventListener('change', updateTip);
  for (const [id, source] of [['tour-export', 'QQ'], ['tour-wechat', 'WeChat']]) {
    $(id).addEventListener('click', () => {
      finish();
      if (!config.macSessions) return openExport(source);
      showView('export');
      window.sessionPanel.openWindow(source);
    });
  }
  $('tour-shots').addEventListener('click', () => {
    finish();
    showView('screenshots');
    $('page-title').focus({ preventScroll: true });
  });
  dialog.addEventListener('cancel', event => { event.preventDefault(); finish(); });
  dialog.addEventListener('keydown', event => {
    if (event.target.type === 'radio' || event.target.tagName === 'SELECT' || event.altKey || event.ctrlKey || event.metaKey) return;
    if (event.key === 'ArrowRight' && step < 2) showStep(step + 1);
    if (event.key === 'ArrowLeft' && step > 0) showStep(step - 1);
  });
  // Do not intercept a report/archive handoff or interrupt an existing job.
  if (seen === false && !window.location.hash && !workspaceBusy() && !closing &&
      !state.result && !state.analysisResult && !document.querySelector('dialog[open]') &&
      document.activeElement === document.body) open(false);
}
