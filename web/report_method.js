/* Method figure controls run in the exported document, including file://. */
(() => {
  'use strict';
  const el = (name) => document.getElementById('method-' + name);
  const dialog = el('dialog');
  const input = el('import');
  const preview = el('preview');
  const custom = el('custom');
  const apply = el('apply');
  let revision = 0;

  function download(name, contents, type) {
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([contents], { type: type + ';charset=utf-8' }));
    link.download = name;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  }
  function clearPending() {
    revision++;
    preview.removeAttribute('src');
    preview.hidden = true;
    apply.disabled = true;
    el('error').textContent = '';
  }
  function showImage(src) {
    if (src) custom.src = src;
    else custom.removeAttribute('src');
    custom.hidden = !src;
    el('original').hidden = Boolean(src);
    for (const id of ['origin', 'reset', 'save']) el(id).hidden = !src;
    dialog.close();
  }

  el('tools').addEventListener('click', () => {
    dialog.showModal();
    dialog.scrollTop = 0;
  });
  dialog.addEventListener('close', () => {
    clearPending();
    input.value = '';
    el('copy-status').textContent = '';
  });
  el('download').addEventListener('click', () => {
    const xml = new XMLSerializer().serializeToString(el('svg'));
    download('method.svg', xml, 'image/svg+xml');
  });
  el('export').addEventListener('click', () => {
    download('paperbanana-method.txt', el('brief').textContent, 'text/plain');
  });
  el('copy').addEventListener('click', async () => {
    const code = el('command');
    try {
      await navigator.clipboard.writeText(code.textContent);
      el('copy-status').textContent = '已复制';
    } catch {
      code.closest('details').open = true;
      const range = document.createRange();
      range.selectNodeContents(code);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      el('copy-status').textContent = '已选中命令，请手动复制';
    }
  });
  input.addEventListener('change', async () => {
    clearPending();
    const file = input.files[0];
    if (!file) return;
    const current = revision;
    try {
      const src = await readMethodPNG(file);
      if (current !== revision || !dialog.open) return;
      preview.src = src;
      await preview.decode();
      if (current !== revision || !dialog.open) return;
      preview.hidden = false;
      apply.disabled = false;
      apply.scrollIntoView({ block: 'nearest' });
    } catch (error) {
      if (current !== revision) return;
      input.value = '';
      el('error').textContent = error.message || '请检查图片格式。';
    }
  });
  apply.addEventListener('click', () => {
    if (!preview.hidden && !apply.disabled) showImage(preview.src);
  });
  el('reset').addEventListener('click', () => showImage(''));
  el('save').addEventListener('click', () => {
    // Preserve the raster, never the chosen file name or a second preview.
    const copy = document.documentElement.cloneNode(true);
    copy.querySelector('#method-dialog').removeAttribute('open');
    copy.querySelector('#method-preview').removeAttribute('src');
    copy.querySelector('#method-import').removeAttribute('value');
    for (const block of copy.querySelectorAll('details[open]')) block.open = false;
    download('report-illustrated.html', '<!doctype html>\n' + copy.outerHTML, 'text/html');
  });
})();
