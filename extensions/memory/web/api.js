// Same-origin JSON client. With a gateway the session cookie authenticates; without one,
// the access key the user pasted (kept in memory only) is sent as a bearer.
import { adoptSavedLanguage, currentLanguage, t } from './i18n.js';

export const state = {
  gateway: null, documents: true, credential: null, me: null, workspaces: [], workspaceId: null, session: null,
};

export class ApiError extends Error {
  constructor(code, status, message = '', { messageZh = '', requestId = null, details = null } = {}) {
    super(message || code);
    this.name = 'ApiError';
    this.code = code;
    this.status = status;
    this.messageZh = messageZh;
    this.requestId = requestId;
    this.details = details;
  }
}

function unavailable(status) {
  const text = t('error.unavailable');
  return new ApiError('INTERNAL_ERROR', status, text, { messageZh: text });
}

export async function api(path, { method = 'GET', body } = {}) {
  // The language picked in the Workbench beats the browser's own Accept-Language (I18N-05).
  const headers = { 'X-AM-Workbench': '1', 'Accept-Language': currentLanguage() };
  if (state.credential) headers.Authorization = `Bearer ${state.credential}`;
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  let response;
  try {
    response = await fetch(path, {
      method, headers, credentials: 'same-origin',
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw unavailable(0);
  }
  if (response.status === 204) return null;
  const data = await response.json().catch(() => undefined);
  if (response.ok && data !== undefined) return data;
  const error = data && data.error;
  if (!error || !error.code) throw unavailable(response.status);
  throw new ApiError(error.code, response.status, error.message, {
    messageZh: error.message_zh, requestId: error.request_id, details: error.details,
  });
}

export function callTool(name, args = {}) {
  const body = 'workspace_id' in args || !state.workspaceId ? args : { ...args, workspace_id: state.workspaceId };
  return api(`/am/v1/tools/${encodeURIComponent(name)}`, { method: 'POST', body });
}

export async function probeGateway() {
  try {
    await api('/workbench/session');
  } catch (error) {
    // The platform alone has no /workbench/session route; the gateway answers 200, 401 or 503.
    if (error instanceof ApiError && (error.status === 404 || error.status === 405)) return false;
  }
  return true;
}

// False only when the platform says it has no RAGFlow (`/ready` mode memory_only); then document screens hide.
export async function probeDocuments() {
  try {
    return (await api('/ready')).mode !== 'memory_only';
  } catch {
    return true;
  }
}

export async function loadAccount() {
  state.me = await api('/am/v1/me');
  await adoptSavedLanguage(state.me.language);
  const directory = await api('/am/v1/workspaces');
  state.workspaces = directory.workspaces || [];
  state.workspaceId = state.workspaceId || directory.current_workspace_id || null;
}

// Save the language on the account, so mail and a new browser follow it; a pinned key's 403 is ignored.
export async function saveLanguage(language) {
  try {
    await api('/am/v1/me', { method: 'PATCH', body: { language } });
    if (state.me) state.me.language = language;
  } catch {
    // The switch still holds in this browser.
  }
}
