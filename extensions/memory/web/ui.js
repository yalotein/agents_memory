// Shared UI pieces. Text always goes through textContent; nothing parses HTML.
import { ApiError, state } from './api.js';
import { errorText, t } from './i18n.js';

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

export function confirmDialog({ title, body, confirmLabel, requireText = null }) {
  return new Promise((resolve) => {
    let confirmed = false;
    const cancel = el('button', { text: t('common.cancel'), attrs: { type: 'button' } });
    const confirm = el('button', {
      text: confirmLabel, className: 'danger', attrs: { type: 'button', disabled: requireText !== null },
    });
    const input = requireText === null ? null : el('input', {
      attrs: { autocomplete: 'off', spellcheck: 'false', 'aria-label': t('common.typeToConfirm', { text: requireText }) },
      on: { input: () => { confirm.disabled = input.value !== requireText; } },
    });
    const dialog = el('dialog', { className: 'confirm' }, [
      el('h2', { text: title }),
      body ? el('p', { text: body }) : null,
      input ? el('label', { text: t('common.typeToConfirm', { text: requireText }) }, [input]) : null,
      el('div', { className: 'actions' }, [cancel, confirm]),
    ]);
    cancel.addEventListener('click', () => dialog.close());
    confirm.addEventListener('click', () => { confirmed = true; dialog.close(); });
    // Escape fires cancel then close, so it resolves false.
    dialog.addEventListener('close', () => { dialog.remove(); resolve(confirmed); });
    document.body.append(dialog);
    dialog.showModal();
    cancel.focus();
  });
}

export function toast(message) {
  const item = el('div', { text: message, className: 'toast-item' });
  document.getElementById('toast').append(item);
  setTimeout(() => item.remove(), 5000);
}

export function showAlert(container, error) {
  container.querySelector(':scope > .alert')?.remove();
  container.prepend(el('p', { text: errorText(error), className: 'alert', attrs: { role: 'alert' } }));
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
    const button = node.querySelector('button[type=submit]');
    button.disabled = true;
    try {
      node.querySelector(':scope > .alert')?.remove();
      await onSubmit(Object.fromEntries(new FormData(node)), node);
    } catch (error) {
      showAlert(node, error);
    } finally {
      button.disabled = false;
    }
  });
  return node;
}

export function emptyState(text) {
  return el('p', { text: text || t('common.empty'), className: 'empty' });
}

export function table(columns, rows) {
  if (!rows.length) return emptyState();
  const cell = (value) => (value instanceof Node ? value : String(value ?? ''));
  return el('table', {}, [
    el('thead', {}, [el('tr', {}, columns.map((c) => el('th', { text: c.label, attrs: { scope: 'col' } })))]),
    el('tbody', {}, rows.map((row) => el('tr', {}, columns.map((c) => el('td', {}, [cell(c.render(row))]))))),
  ]);
}

export function workspaceLabel(workspace) {
  return workspace.kind === 'personal'
    ? t('workspace.personal')
    : `${t('workspace.team')} · ${workspace.name || workspace.workspace_id}`;
}

export function workspaceSelect(onChange) {
  const ordered = [...state.workspaces].sort((a, b) => (b.kind === 'personal') - (a.kind === 'personal'));
  const select = el('select', { attrs: { 'aria-label': t('nav.workspaces') } }, ordered.map((w) => el('option', {
    text: workspaceLabel(w), attrs: { value: w.workspace_id, selected: w.workspace_id === state.workspaceId },
  })));
  select.addEventListener('change', () => {
    state.workspaceId = select.value;
    if (onChange) onChange(select.value);
  });
  return select;
}

export function setTitle(key) {
  document.title = `agents-memory · ${t(key)}`;
}
