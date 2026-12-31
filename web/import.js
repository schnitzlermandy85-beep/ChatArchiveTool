'use strict';

// The local preview is optional. Keep names and the source fingerprint only
// while this exact WeChat import is selected, never in persistent storage.
function createImportFields() {
  const radios = [$('wechat-self-1'), $('wechat-self-2')];
  const confirmation = $('wechat-private');
  const check = $('wechat-participants');
  const status = $('wechat-review-status');
  // Each platform owns its paths for this page session. Identity confirmation
  // is deliberately excluded so returning to a file requires a fresh review.
  const paths = { QQ: '', WeChat: '' };
  let activePlatform = platform;
  let qqMedia = '';
  let source = '';
  let request = null;
  let review = null;

  function reviewSource() {
    const value = $('source').value.trim();
    if (!value || mode !== 'import' || platform !== 'WeChat') return '';
    // Folder pickers may return a path with or without a trailing slash.
    // A folder can contain either original TXT files or a parsed JSON export.
    const leaf = value.split(/[\\/]/).pop();
    return !leaf.includes('.') || /\.(txt|zip)$/i.test(leaf) ? value : '';
  }

  function reset() {
    source = reviewSource();
    request = review = null;
    confirmation.checked = false;
    $('wechat-identities').hidden = true;
    status.textContent = '';
    status.classList.remove('warning');
    check.textContent = '读取昵称';
    radios.forEach((radio, index) => {
      radio.checked = false;
      radio.value = '';
      $('wechat-name-' + (index + 1)).textContent = '';
      $('wechat-count-' + (index + 1)).textContent = '';
    });
  }

  function refresh(busy) {
    if (platform !== activePlatform) {
      paths[activePlatform] = $('source').value;
      if (activePlatform === 'QQ') qqMedia = $('media').value;
      activePlatform = platform;
      $('source').value = paths[platform];
      $('media').value = platform === 'QQ' ? qqMedia : '';
      reset();
    } else if (reviewSource() !== source) {
      reset();
    }
    const media = !!$('media').value.trim();
    $('clear-media').hidden = !media;
    $('export-save-card').classList.toggle('import-messages-only', mode === 'import' && platform === 'QQ' && !media);
    $('wechat-identity').hidden = !source;
    check.disabled = busy || !source || !!request;
    confirmation.disabled = busy || !review || !radios.some((item) => item.checked);
  }

  function confirmedSelf() {
    if (!review || source !== reviewSource() || !confirmation.checked) return null;
    const selected = radios.findIndex((item) => item.checked);
    if (selected < 0) return null;
    return { name: review.participants[selected].name, privateChat: true, fingerprint: review.fingerprint };
  }

  function hint() {
    if (!$('source').value.trim()) return '请选择消息文件或导出目录';
    if (request) return '正在本机读取昵称…';
    if (!$('output').value.trim()) return '请选择保存位置';
    if (confirmedSelf()) return '已确认私聊身份，可以开始整合';
    if (review || /\.(txt|zip)$/i.test(source)) return '尚未确认身份，整合后仅供浏览';
    if (platform === 'QQ' && !$('media').value.trim()) return '仅保存消息和已有语音转写';
    return '设置已就绪，可以开始';
  }

  async function preview() {
    if (workspaceBusy() || request || !reviewSource()) return;
    reset();
    const current = { source };
    request = current;
    check.textContent = '读取中…';
    status.textContent = '正在本机核对发言人数…';
    refreshReadiness();
    try {
      const data = await api('wechat/participants', current);
      // A new source, including switching away and back, invalidates this response.
      if (request !== current || reviewSource() !== current.source) return;
      const people = data.participants;
      if (data.canConfirm !== true || typeof data.fingerprint !== 'string' || !data.fingerprint ||
          !Array.isArray(people) || people.length !== 2 ||
          !people.every((p) => typeof p?.name === 'string' && p.name.trim() && Number.isInteger(p.count) && p.count > 0) ||
          people[0].name === people[1].name) {
        status.classList.add('warning');
        status.textContent = data.reason || '无法区分两位发言者。你仍可以直接整合，保存浏览档案。';
        return;
      }
      review = { participants: people, fingerprint: data.fingerprint };
      people.forEach(({ name, count }, index) => {
        radios[index].value = name;
        $('wechat-name-' + (index + 1)).textContent = name;
        $('wechat-count-' + (index + 1)).textContent = count.toLocaleString() + ' 条消息';
      });
      status.textContent = '已读取两个昵称，请核对是否为同一段私聊。';
      $('wechat-identities').hidden = false;
    } catch (error) {
      if (request !== current) return;
      status.classList.add('warning');
      status.textContent = error.message || '读取昵称失败，请检查文件并重试。';
    } finally {
      if (request === current) {
        request = null;
        check.textContent = '重新读取';
        refreshReadiness();
      }
    }
  }

  $('clear-media').addEventListener('click', () => {
    $('media').value = '';
    refreshReadiness();
    $('media').focus();
  });
  check.addEventListener('click', preview);
  for (const radio of radios) {
    radio.addEventListener('change', () => {
      confirmation.checked = false;
      refreshReadiness();
    });
  }
  confirmation.addEventListener('change', refreshReadiness);
  return { refresh, reset, hint, confirmedSelf, get pending() { return !!request; } };
}
