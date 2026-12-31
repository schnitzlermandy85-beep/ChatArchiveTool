'use strict';

// Both the four quick choices and the full, grouped picker have one source
// of truth: the checked radio in that form. The tutorial has its own group.
function selectedRelationship() {
  return document.querySelector('input[name="relationship"]:checked')?.value || 'friend';
}

function selectRelationship(id) {
  return chooseRole('analysis', id);
}

function roleInputs(scope) {
  const name = scope === 'tour' ? 'tour-relationship' : 'relationship';
  return [...document.querySelectorAll('input[name="' + name + '"]')];
}

function chooseRole(scope, id) {
  if (!id) return false;
  const extra = $(scope + '-role-extra');
  const quick = roleInputs(scope).find((item) => item !== extra && item.value === id);
  if (!quick) {
    const menu = $(scope + '-role');
    if (![...menu.options].some((option) => option.value === id)) return false;
    extra.value = id;
  }
  const input = quick || extra;
  input.checked = true;
  // Dispatch even when changing between two extra roles. The radio stays
  // checked, but an existing AI preview and consent must be invalidated.
  input.dispatchEvent(new Event('change', { bubbles: true }));
  return true;
}

// The export and screenshot forms use the same ordering as the analysis
// and tutorial menus, without sharing a selected value.
function populateRoleMenu(menu, roles) {
  const groups = new Map();
  for (const role of roles.values()) {
    const label = role.group || '其他关系';
    if (!groups.has(label)) {
      const group = document.createElement('optgroup');
      group.label = label;
      groups.set(label, group);
    }
    groups.get(label).append(new Option(role.label, role.id));
  }
  menu.replaceChildren(...groups.values());
}

const roleCatalog = new Map();

function selectedSelfRole(scope) {
  const menu = $(scope + '-self-role');
  // IDs such as "peer" may be valid for several different relationships.
  if (!menu?.value || menu.dataset.relationship !== $(scope + '-role').value) return '';
  return menu.value;
}

function renderSelfRole(scope, id = selectedSelfRole(scope)) {
  const relationship = $(scope + '-role').value;
  const choices = roleCatalog.get(relationship)?.selfRoles || [];
  const panel = $(scope + '-self-role-picker');
  const menu = $(scope + '-self-role');
  if (menu.dataset.relationship !== relationship) {
    menu.dataset.relationship = relationship;
    menu.replaceChildren(new Option('不指定', ''), ...choices.map(item => new Option(item.label, item.id)));
  }
  const choice = choices.find(item => item.id === id);
  menu.value = choice?.id || '';
  panel.hidden = !choices.length || (scope === 'shot' && !$('shot-auto').checked);
  panel.classList.toggle('is-specified', !!choice);
  if (scope !== 'tour') {
    $(scope + '-self-role-hint').textContent = choice
      ? '我是' + choice.label + '，对方是' + choice.otherLabel + '。' + (choice.hint ? '关注' + choice.hint + '。' : '')
      : '不指定时，报告不会推测双方的角色。';
  }
}

function setSelfRole(scope, id = '') {
  const previous = selectedSelfRole(scope);
  renderSelfRole(scope, id);
  const selected = selectedSelfRole(scope);
  if (previous !== selected && scope === 'analysis') invalidateAnalysisPreview();
  return selected === id;
}

function setupSelfRoles() {
  // The compact tutorial uses its existing live tip below the scene.
  const panel = document.createElement('div');
  panel.id = 'tour-self-role-picker';
  panel.className = 'self-role-picker';
  const label = document.createElement('label');
  label.htmlFor = 'tour-self-role';
  label.textContent = '我的角色';
  const menu = document.createElement('select');
  menu.id = 'tour-self-role';
  menu.autocomplete = 'off';
  menu.setAttribute('aria-describedby', 'tour-tip');
  panel.append(label, menu);
  $('tour-role-picker').append(panel);
  for (const scope of ['analysis', 'flow', 'shot', 'tour']) {
    $(scope + '-self-role').addEventListener('change', () => {
      renderSelfRole(scope);
      if (scope === 'analysis') invalidateAnalysisPreview();
    });
    // Analysis and tutorial changes also arrive via the quick cards.
    if (scope === 'flow' || scope === 'shot') {
      $(scope + '-role').addEventListener('change', () => renderSelfRole(scope));
      renderSelfRole(scope);
    }
  }
  $('shot-auto').addEventListener('change', () => renderSelfRole('shot'));
}

function setupRoles(config) {
  if (!Array.isArray(config.relationshipRoles)) return;
  for (const role of config.relationshipRoles) {
    if (typeof role?.id === 'string' && role.id && typeof role.label === 'string' && role.label) {
      roleCatalog.set(role.id, role);
    }
  }

  setupSelfRoles();
  for (const scope of ['analysis', 'tour']) {
    const picker = $(scope + '-role-picker');
    const menu = $(scope + '-role');
    const extra = $(scope + '-role-extra');
    const inputs = roleInputs(scope);
    const quick = inputs.filter((item) => item !== extra);
    // Keep the original cards usable with a server missing the new catalog.
    if (roleCatalog.size <= quick.length || !quick.every((item) => roleCatalog.has(item.value))) continue;
    populateRoleMenu(menu, roleCatalog);
    $(scope + '-role-count').textContent = roleCatalog.size;
    picker.hidden = false;

    function sync() {
      const input = inputs.find((item) => item.checked);
      const current = roleCatalog.get(input?.value);
      if (!current) return;
      menu.value = current.id;
      renderSelfRole(scope);
      picker.classList.toggle('is-extra', input === extra);
      if (scope === 'analysis') {
        $('analysis-role-note').hidden = input !== extra;
        $('analysis-role-icon').textContent = current.icon || current.label.slice(0, 1);
        $('analysis-role-hint').textContent = current.hint || current.label;
      }
    }
    for (const input of inputs) input.addEventListener('change', sync);
    menu.addEventListener('change', () => chooseRole(scope, menu.value));
    sync();
  }
}
