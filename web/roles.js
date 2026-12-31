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

function setupRoles(config) {
  if (!Array.isArray(config.relationshipRoles)) return;
  const roles = new Map();
  for (const role of config.relationshipRoles) {
    if (typeof role?.id === 'string' && role.id && typeof role.label === 'string' && role.label) {
      roles.set(role.id, role);
    }
  }

  for (const scope of ['analysis', 'tour']) {
    const picker = $(scope + '-role-picker');
    const menu = $(scope + '-role');
    const extra = $(scope + '-role-extra');
    const inputs = roleInputs(scope);
    const quick = inputs.filter((item) => item !== extra);
    // Keep the original cards usable with a server missing the new catalog.
    if (roles.size <= quick.length || !quick.every((item) => roles.has(item.value))) continue;
    populateRoleMenu(menu, roles);
    $(scope + '-role-count').textContent = roles.size;
    picker.hidden = false;

    function sync() {
      const input = inputs.find((item) => item.checked);
      const current = roles.get(input?.value);
      if (!current) return;
      menu.value = current.id;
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
