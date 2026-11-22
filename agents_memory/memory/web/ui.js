// Shared UI pieces. Text always goes through textContent; nothing parses HTML.
import { ApiError, state } from './api.js';
import { errorText, t } from './i18n.js';
import { icon } from './icons.js';

export function el(tag, { text, className, attrs, on } = {}, children = []) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = text;
  if (className) node.className = className;
  for (const [name, value] of Object.entries(attrs || {})) {
    if (value === true) node.setAttribute(name, '');
    else if (value !== false && value !== null && value !== undefined) node.setAttribute(name, String(value));
  }
  for (const [type, handler] of Object.entries(on || {})) node.addEventListener(type, handler);
  for (const child of children) if (child !== null && child !== undefined && child !== false) node.append(child);
  return node;
}

// A button with an icon before its label; `className` picks primary, danger or none (secondary).
export const button = (text, className, onClick, iconName) => el('button', {
  className, attrs: { type: 'button' }, on: onClick ? { click: onClick } : {},
}, [iconName ? icon(iconName) : null, text]);
// A destructive action: error outline, trash icon, verb plus object (design 31 section 2.4).
export const dangerButton = (text, onClick, iconName = 'trash-2') => button(text, 'danger', onClick, iconName);
export const tag = (text) => el('span', { text, className: 'badge' });

// A modal that removes itself on close; the browser returns focus to the opener.
export function openDialog(children, { className = '', focus = null } = {}) {
  const dialog = el('dialog', { className }, children);
  dialog.addEventListener('close', () => dialog.remove());
  document.body.append(dialog);
  dialog.showModal();
  (focus || dialog.querySelector('input, select, textarea'))?.focus();
  return dialog;
}

export function confirmDialog({ title, body, confirmLabel, requireText = null, iconName = 'trash-2' }) {
  return new Promise((resolve) => {
    let confirmed = false;
    const cancel = el('button', { text: t('common.cancel'), attrs: { type: 'button' } });
    const confirm = dangerButton(confirmLabel, () => { confirmed = true; dialog.close(); }, iconName);
    confirm.disabled = requireText !== null;
    const input = requireText === null ? null : el('input', {
      attrs: { autocomplete: 'off', spellcheck: 'false' },
      on: { input: () => { confirm.disabled = input.value !== requireText; } },
    });
    const dialog = openDialog([
      el('h2', { text: title }),
      body ? el('p', { text: body }) : null,
      input ? el('label', { text: t('common.typeToConfirm', { text: requireText }) }, [input]) : null,
      el('div', { className: 'actions' }, [cancel, confirm]),
    ], { className: 'confirm' });
    cancel.addEventListener('click', () => dialog.close());
    // Escape fires cancel then close, so it resolves false. Focus starts on Cancel.
    dialog.addEventListener('close', () => resolve(confirmed));
    cancel.focus();
  });
}

// The one toast: success and info leave after 5 s, an error stays until closed; at most three.
export function toast(message, kind = 'success') {
  const error = kind === 'error';
  const close = el('button', {
    className: 'icon-only', attrs: { type: 'button', 'aria-label': t('common.close'), title: t('common.close') },
  }, [icon('x')]);
  const item = el('div', { className: `toast-item ${kind}`, attrs: { role: error ? 'alert' : 'status' } }, [
    icon(error ? 'octagon-alert' : 'square-check'), el('span', {}, [error ? el('strong', { text: t('common.error') }) : null, message]), close,
  ]);
  close.addEventListener('click', () => item.remove());
  const box = document.getElementById('toast');
  box.append(item);
  const shown = box.querySelectorAll('.toast-item');
  if (shown.length > 3) shown[0].remove();
  if (!error) setTimeout(() => item.remove(), 5000);
  return item;
}

// An error block: the octagon, the word Error, the message and the request id (design 31 section 2.4).
export function errorBlock(text, requestId = null, action = null) {
  return el('div', { className: 'alert', attrs: { role: 'alert' } }, [
    icon('octagon-alert'),
    el('div', { className: 'stack' }, [
      el('p', {}, [el('strong', { text: t('common.error') }), text]),
      requestId ? el('p', { className: 'mono muted', text: t('common.requestId', { id: requestId }) }) : null,
      action,
    ]),
  ]);
}

export function showAlert(container, error) {
  container.querySelector(':scope > .alert')?.remove();
  container.prepend(errorBlock(errorText(error), error && error.requestId));
}

export const field = (text, attrs) => el('label', { text }, [el('input', { attrs })]);
export const submitButton = (text, className = 'primary') => el('button', { text, className, attrs: { type: 'submit' } });

// A client-side check failure rendered like a server error.
export const localError = (key) => new ApiError('VALIDATION_ERROR', 400, t(key), { messageZh: t(key) });

// A form whose submit runs onSubmit(values, form); a failure renders inline at the top of the form.
export function formCard(children, onSubmit, className = 'card stack') {
  const node = el('form', { className }, children);
  node.addEventListener('submit', async (event) => {
    event.preventDefault();
    const submit = node.querySelector('button[type=submit]');
    submit.disabled = true;
    try {
      node.querySelector(':scope > .alert')?.remove();
      await onSubmit(Object.fromEntries(new FormData(node)), node);
    } catch (error) {
      showAlert(node, error);
    } finally {
      submit.disabled = false;
    }
  });
  return node;
}

// A form dialog with Cancel and one primary submit; onSubmit runs before it closes.
export function formDialog(title, fields, submitLabel, onSubmit) {
  const cancel = el('button', { text: t('common.cancel'), attrs: { type: 'button' } });
  const dialog = openDialog([formCard([
    el('h2', { text: title }), ...fields, el('div', { className: 'actions' }, [cancel, submitButton(submitLabel)]),
  ], async (values, form) => {
    const after = await onSubmit(values, form);
    dialog.close();
    if (typeof after === 'function') await after();
  }, 'stack')]);
  cancel.addEventListener('click', () => dialog.close());
  return dialog;
}

// Empty state: an icon, one sentence on what the area is, at most one action (MUI-13).
export function emptyState(text, action = null, iconName = 'folder-open') {
  return el('div', { className: 'empty' }, [icon(iconName, 24), el('p', { text: text || t('common.empty') }), action]);
}

// Below 768px each row is a card; data-label carries the column name into it.
export function table(columns, rows) {
  if (!rows.length) return emptyState();
  const cell = (value) => (value instanceof Node ? value : String(value ?? ''));
  return el('table', {}, [
    el('thead', {}, [el('tr', {}, columns.map((c) => el('th', { text: c.label, attrs: { scope: 'col' } })))]),
    el('tbody', {}, rows.map((row) => el('tr', {}, columns.map((c) => el('td', { attrs: { 'data-label': c.label } }, [cell(c.render(row))]))))),
  ]);
}

// Copy falls back to select plus execCommand, then to "Select and copy by hand" (MUI-09).
export function copyButton(read, field = null) {
  const node = el('button', { text: t('common.copy'), attrs: { type: 'button' } });
  node.addEventListener('click', async () => {
    let copied = false;
    try {
      await navigator.clipboard.writeText(read());
      copied = true;
    } catch {
      if (field) {
        field.select();
        try { copied = document.execCommand('copy'); } catch { copied = false; }
      }
    }
    node.textContent = t(copied ? 'common.copied' : 'common.copyByHand');
    setTimeout(() => { node.textContent = t('common.copy'); }, 2000);
  });
  return node;
}

// A read-only mono box with its Copy button.
export function copyRow(value, label) {
  const input = el('input', { attrs: { readonly: true, value, 'aria-label': label, spellcheck: 'false' } });
  return el('div', { className: 'copy-row' }, [input, copyButton(() => input.value, input)]);
}

export function workspaceName(workspace) {
  return workspace.kind === 'personal' ? t('workspace.personal') : workspace.name || workspace.workspace_id;
}

export function workspaceLabel(workspace) {
  return workspace.kind === 'personal' ? t('workspace.personal') : `${t('workspace.team')} · ${workspaceName(workspace)}`;
}

// Fills the one workspace switcher in the app bar (MUI-05), personal first.
export function fillWorkspaceSelect(select) {
  const ordered = [...state.workspaces].sort((a, b) => (b.kind === 'personal') - (a.kind === 'personal'));
  select.replaceChildren(...ordered.map((w) => el('option', {
    text: workspaceLabel(w), attrs: { value: w.workspace_id, selected: w.workspace_id === state.workspaceId },
  })));
  select.value = state.workspaceId || '';
}

// The query part of the address, and an address built from a path and the non-empty params.
export const hashQuery = () => new URLSearchParams(location.hash.split('?')[1] || '');
export function hashFor(path, params = {}) {
  const query = String(new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '')));
  return query ? `${path}?${query}` : path;
}

// The address of a screen inside a workspace: #/w/<workspace>/<rest>.
export const inWorkspace = (rest, params) => hashFor(`#/w/${encodeURIComponent(state.workspaceId || '')}/${rest}`, params);

// Workspace home (MUI-08): the name, the role as a tag, and tabs Members, Memory, Documents and Access keys.
export function workspaceHeader(active) {
  const workspace = state.workspaces.find((w) => w.workspace_id === state.workspaceId);
  const tabs = [workspace && workspace.kind === 'team' && 'members', 'memory', state.documents && 'documents', 'keys'].filter(Boolean);
  return el('div', {}, [
    el('div', { className: 'title-row' }, [
      el('h1', { text: workspace ? workspaceName(workspace) : state.workspaceId, attrs: { id: 'page-title', tabindex: -1 } }),
      workspace ? tag(t(workspace.kind === 'team' ? 'workspace.team' : 'workspace.personal')) : null,
      workspace ? tag(t(`role.${workspace.role}`)) : null,
    ]),
    el('nav', { className: 'tabs', attrs: { 'aria-label': t('workspace.sections') } }, tabs.map((name) => el('a', {
      text: t(`workspace.tab.${name}`),
      attrs: { id: `wtab-${name}`, href: inWorkspace(name), 'aria-current': name === active ? 'page' : null },
    }))),
  ]);
}

export function setTitle(key) {
  document.title = `agents-memory · ${t(key)}`;
}
