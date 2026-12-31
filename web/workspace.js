'use strict';
// The desktop WebView and default browser have separate cookie stores.
// Open the root first, then navigate to a validated, authenticated route.
if (window.location?.hash === '#open-report') window.location.replace('/analysis/report.html');
if (window.location?.hash === '#open-archive') window.location.replace('/archive/index.html');

const historyHandoff = /^#open-history-([A-Za-z0-9_-]{1,100})$/.exec(window.location?.hash || '');
if (historyHandoff) window.location.replace('/history/' + historyHandoff[1] + '/report.html');

const pages = {
  export: ['聊天导出', '保存聊天档案，自动生成私聊或群聊报告。'],
  screenshots: ['截图导入', '在 Mac 上识别聊天截图，核对内容后生成档案。'],
  analysis: ['关系分析', '回顾私聊互动与情感表达，或查看群聊参与和回复。'],
  help: ['使用帮助', '按主题浏览，或搜索你遇到的问题。'],
};

function scrollBehavior() {
  return window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth';
}

function showView(view, updateHistory = true) {
  if (!Object.prototype.hasOwnProperty.call(pages, view)) return;
  activeView = view;
  for (const name of Object.keys(pages)) {
    const active = name === view;
    $(name + '-view').hidden = !active;
    $('nav-' + name).classList.toggle('selected', active);
    $('tab-' + name).classList.toggle('active', active);
    for (const prefix of ['nav-', 'tab-']) {
      $(prefix + name).setAttribute('aria-current', active ? 'page' : 'false');
    }
  }
  const [title, description] = pages[view];
  document.querySelector('.breadcrumb span').textContent = title;
  $('page-title').textContent = title;
  $('page-subtitle').textContent = description;
  document.title = title + ' · ChatArchive';
  if (view === 'analysis' && !$('analysis-archive').value.trim() && state.analysisArchive) {
    $('analysis-archive').value = state.analysisArchive;
  }
  if (updateHistory && window.history && window.location.hash !== '#' + view) {
    window.history.pushState(null, '', '#' + view);
  }
  closeMenu();
  refreshReadiness();
  window.scrollTo?.(0, 0);
}

function showLogs() {
  const dialog = $('logs-dialog');
  if (!dialog.open) {
    if (dialog.showModal) dialog.showModal();
    else dialog.setAttribute('open', '');
  }
  $('log-list').scrollTop = $('log-list').scrollHeight;
}

function closeLogs() {
  const dialog = $('logs-dialog');
  if (dialog.close) dialog.close();
  else dialog.removeAttribute('open');
}

function setupWorkspace() {
  const theme = $('theme');
  const system = window.matchMedia?.('(prefers-color-scheme: dark)');
  let preference;
  try {
    preference = localStorage.getItem('chatarchive.theme');
  } catch {}
  function applyTheme() {
    const dark = preference ? preference === 'dark' : system?.matches;
    document.documentElement.dataset.theme = dark ? 'dark' : 'light';
    theme.querySelector('use').setAttribute('href', dark ? '#i-sun' : '#i-moon');
    theme.title = dark ? '切换浅色模式' : '切换深色模式';
    theme.setAttribute('aria-label', theme.title);
  }
  applyTheme();
  system?.addEventListener?.('change', applyTheme);
  theme.addEventListener('click', () => {
    preference = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    try {
      localStorage.setItem('chatarchive.theme', preference);
    } catch {}
    applyTheme();
  });
  $('mobile-logs').addEventListener('click', showLogs);
  $('mobile-exit').addEventListener('click', () => $('exit').click());
  document.querySelector('.brand').addEventListener('click', (event) => {
    event.preventDefault();
    showView('export');
  });
  window.addEventListener('popstate', () => showView(window.location.hash.slice(1) || 'export', false));
  if (window.location.hash) showView(window.location.hash.slice(1), false);
}
