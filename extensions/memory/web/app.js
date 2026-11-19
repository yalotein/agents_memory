'use strict';
const byId = (id) => document.getElementById(id);
let key = '';
let accessibleWorkspaces = [];
let activeLanguage = localStorage.getItem('amUiLanguage') || 'zh';
const uiText = {
  en: {
    'brand-subtitle': 'Workspace', guide: 'Getting started', disconnect: 'Disconnect',
    'connect-title': 'Connect to your memory workspace',
    'connect-help': 'Sign in with your account to create a personal access key, or paste an existing key. Keys stay only in this tab.',
    'access-key': 'Access key', 'connect-button': 'Connect', 'create-key-summary': 'I need an access key: sign in and create one',
    'create-key-help': 'This signs in to your existing account and creates a personal access key. It does not create another account or database. The key is shown once; copy it somewhere safe.',
    'account-email': 'Account email', 'account-password': 'Account password', 'create-key-button': 'Sign in and create a personal key',
    'new-key-label': 'New personal access key (shown only once)', 'reveal-key': 'Show key', 'copy-key': 'Copy key', 'use-new-key': 'Connect with this key',
    'workspace-title': 'Which workspace do you want to enter?',
    'workspace-help': 'Choose your personal space or a team you belong to. Team files are shared; chats are personal. A dataset is prepared the first time you enter.',
    'create-team-label': 'No team yet? Create one', 'team-name-placeholder': 'Team name', 'create-team-button': 'Create team',
    'team-membership-help': 'A personal space is always available. Owners manage team membership; once an owner adds you, the team appears in your list.',
    'language-label': 'Language'
  },
  zh: {
    'brand-subtitle': '工作空间', guide: '新手指南', disconnect: '退出工作空间',
    'connect-title': '连接到你的记忆工作区',
    'connect-help': '用账户登录即可创建个人访问密钥，或粘贴已有密钥。密钥只保存在当前标签页。',
    'access-key': '访问密钥', 'connect-button': '连接', 'create-key-summary': '我还没有访问密钥：登录并创建一个',
    'create-key-help': '这会用你的现有账户登录，并为你创建一把个人访问密钥。它不会新建账户或数据库。密钥只显示一次，请复制保存。',
    'account-email': '账户邮箱', 'account-password': '账户密码', 'create-key-button': '登录并创建个人密钥',
    'new-key-label': '新建的个人访问密钥（只显示这一次）', 'reveal-key': '显示密钥', 'copy-key': '复制密钥', 'use-new-key': '用此密钥连接',
    'workspace-title': '你要进入哪个空间？',
    'workspace-help': '选择个人空间或你加入的团队空间。团队文件由成员共享；聊天记录属于个人。新空间第一次进入时会自动准备文档集。',
    'create-team-label': '没有团队空间？创建一个', 'team-name-placeholder': '团队名称', 'create-team-button': '创建团队空间',
    'team-membership-help': '个人空间会自动提供；团队成员由 owner 管理。owner 添加你后，团队会自动出现在列表中。',
    'language-label': '语言'
  }
};
function t(zh, en) { return activeLanguage === 'en' ? en : zh; }
function applyLanguage() {
  for (const node of document.querySelectorAll('[data-i18n]')) {
    const value = uiText[activeLanguage][node.dataset.i18n];
    if (value) node.textContent = value;
  }
  for (const node of document.querySelectorAll('[data-i18n-placeholder="team-name-placeholder"]')) {
    node.placeholder = t('团队名称', 'Team name');
  }
  byId('language-select').value = activeLanguage;
}
function status(message) { byId('status').textContent = message; }
byId('language-select').onchange = async (event) => {
  activeLanguage = event.target.value === 'en' ? 'en' : 'zh';
  localStorage.setItem('amUiLanguage', activeLanguage);
  applyLanguage();
  try {
    await fetch('/workbench/language', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ language: activeLanguage }) });
  } catch { /* The setting remains local if the language endpoint is unavailable. */ }
  renderWorkspaceList();
};
applyLanguage();
void fetch('/workbench/language', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ language: activeLanguage }) }).catch(() => {});
async function connectWithKey(value) {
  key = value.trim();
  const directory = await api('/memory/tools/list_accessible_workspaces', {});
  accessibleWorkspaces = directory.workspaces || [];
  byId('access-key').value = '';
  byId('connect-panel').hidden = true;
  byId('workspace').hidden = false;
  byId('disconnect').hidden = false;
  renderWorkspaceList();
  status(t('已连接。请选择要进入的个人或团队空间。', 'Connected. Choose a personal or team workspace.'));
}
// Server errors share one envelope; show only its text, in the active language.
function errorText(data, httpStatus) {
  const error = data && data.error;
  if (error && error.message) return activeLanguage === 'zh' ? (error.message_zh || error.message) : error.message;
  return t(`请求失败（${httpStatus}）。`, `Request failed (${httpStatus}).`);
}
async function api(path, body, method = body === undefined ? 'GET' : 'POST') {
  const response = await fetch(path, { method, headers: { Authorization: `Bearer ${key}`, 'Content-Type': 'application/json', 'Accept-Language': activeLanguage }, body: ['GET', 'DELETE'].includes(method) ? undefined : JSON.stringify(body) });
  const data = await response.json();
  if (!response.ok || data.error) throw new Error(errorText(data, response.status));
  return data;
}
function element(tag, text) { const node = document.createElement(tag); if (text !== undefined) node.textContent = text; return node; }
byId('connect-form').onsubmit = async (event) => {
  event.preventDefault(); key = byId('access-key').value.trim();
  try { await connectWithKey(key); }
  catch (error) { key = ''; status(error.message); }
};
byId('create-key-form').onsubmit = async (event) => {
  event.preventDefault();
  const button = byId('create-key-button'); button.disabled = true;
  const passwordInput = byId('account-password');
  const credentials = { email: byId('account-email').value.trim(), password: passwordInput.value };
  passwordInput.value = '';
  try {
    const loginResponse = await fetch('/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(credentials) });
    const session = await loginResponse.json();
    if (!loginResponse.ok) {
      const message = loginResponse.status === 401
        ? '邮箱或密码不正确。'
        : loginResponse.status >= 500
          ? `登录服务暂时不可用（服务器错误 ${loginResponse.status}），请稍后重试或联系管理员。`
          : errorText(session, loginResponse.status);
      throw new Error(message);
    }
    const mintResponse = await fetch('/provision-key', { method: 'POST', headers: { Authorization: `Bearer ${session.access_token}`, 'Content-Type': 'application/json' }, body: JSON.stringify({ label: 'Workbench' }) });
    const minted = await mintResponse.json();
    if (!mintResponse.ok) throw new Error(errorText(minted, mintResponse.status));
    const mintedKey = minted.api_key || minted.key;
    if (!mintedKey) throw new Error('服务没有返回新密钥，请稍后重试。');
    byId('new-access-key').value = mintedKey;
    byId('new-key-panel').hidden = false;
    status(t('已创建个人访问密钥。请复制保存；密钥只显示这一次。', 'Personal access key created. Copy and save it; it will only be shown once.'));
  } catch (error) { status(error.message); }
  finally { button.disabled = false; }
};
byId('reveal-key').onclick = () => { const input = byId('new-access-key'); input.type = input.type === 'password' ? 'text' : 'password'; };
byId('copy-key').onclick = async () => { try { await navigator.clipboard.writeText(byId('new-access-key').value); status(t('密钥已复制，请保存到安全位置。', 'Key copied. Save it somewhere safe.')); } catch { status(t('无法自动复制，请点“显示密钥”后手动复制。', 'Could not copy automatically. Show the key and copy it manually.')); } };
byId('use-new-key').onclick = async () => { try { await connectWithKey(byId('new-access-key').value); byId('new-access-key').value = ''; byId('new-key-panel').hidden = true; } catch (error) { key = ''; status(error.message); } };
function renderWorkspaceList() {
  const list = byId('workspace-list');
  list.replaceChildren();
  for (const workspace of accessibleWorkspaces) {
    const card = element('article');
    card.className = 'workspace-option';
    const title = element('h2', workspace.name ?? t('个人空间', 'Personal space'));
    const meta = element('p', workspace.kind === 'team'
      ? t(`团队空间 · ${workspace.role === 'owner' ? 'owner' : '成员'}`, `Team · ${workspace.role || 'member'}`)
      : t('个人空间', 'Personal space'));
    const dataset = element('p', workspace.dataset_id
      ? t('文档集已就绪', 'Dataset ready')
      : t('进入后会准备这个空间的文档集', 'A dataset will be prepared when you enter'));
    const enter = element('button', t('进入空间', 'Enter workspace'));
    enter.type = 'button';
    enter.onclick = () => { void enterWorkspace(workspace); };
    card.append(title, meta, dataset, enter);
    if (workspace.kind === 'team') {
      const membersButton = element('button', t('查看团队成员', 'View team members'));
      membersButton.type = 'button';
      const panel = element('section');
      panel.className = 'team-members-panel';
      panel.hidden = true;
      membersButton.onclick = async () => {
        if (!panel.hidden) { panel.hidden = true; membersButton.textContent = t('查看团队成员', 'View team members'); return; }
        panel.hidden = false;
        membersButton.textContent = t('收起团队成员', 'Hide team members');
        await loadTeamMembers(workspace, panel);
      };
      card.append(membersButton, panel);
    }
    list.append(card);
  }
  if (!accessibleWorkspaces.length) list.append(element('p', t('当前账户没有可进入的空间。', 'No accessible workspaces for this account.')));
}
async function refreshWorkspaceDirectory() {
  if (byId('workspace').hidden) return;
  try {
    const directory = await api('/memory/tools/list_accessible_workspaces', {});
    const next = directory.workspaces || [];
    if (JSON.stringify(next) !== JSON.stringify(accessibleWorkspaces)) {
      accessibleWorkspaces = next;
      renderWorkspaceList();
      status('团队空间列表已更新。');
    }
  } catch { /* Keep the current list visible during transient network errors. */ }
}
async function loadTeamMembers(workspace, panel) {
  panel.replaceChildren(element('p', t('正在读取团队成员…', 'Loading team members…')));
  try {
    const team = encodeURIComponent(workspace.workspace_id);
    const result = await api(`/teams/${team}/members`);
    const members = result.members || [];
    panel.replaceChildren(element('h3', t('团队成员', 'Team members')));
    const list = element('ul');
    for (const member of members) {
      const row = element('li');
      row.append(element('span', `${member.user_id} · ${member.role === 'owner' ? 'owner' : t('成员', 'member')}`));
      if (workspace.role === 'owner') {
        const remove = element('button', t('移除', 'Remove'));
        remove.type = 'button';
        remove.onclick = async () => {
          remove.disabled = true;
          try {
            await api(`/teams/${team}/members/${encodeURIComponent(member.user_id)}`, undefined, 'DELETE');
            await loadTeamMembers(workspace, panel);
            const directory = await api('/memory/tools/list_accessible_workspaces', {});
            accessibleWorkspaces = directory.workspaces || [];
            renderWorkspaceList();
            status(t('已移除团队成员。', 'Team member removed.'));
          } catch (error) { remove.disabled = false; status(error.message); }
        };
        row.append(remove);
      }
      list.append(row);
    }
    panel.append(list);
    if (workspace.role === 'owner') {
      const form = element('form');
      form.className = 'team-add-member-form';
      const label = element('label', t('添加已有账户', 'Add an existing account'));
      const input = element('input');
      input.required = true;
      input.placeholder = t('账户 ID', 'Account ID');
      const submit = element('button', t('添加成员', 'Add member'));
      submit.type = 'submit';
      const help = element('small', t('请向对方索取其账户 ID（GET /tenant 会返回）。', 'Ask the person for their account ID (GET /tenant returns it).'));
      form.append(label, input, submit, help);
      form.onsubmit = async (event) => {
        event.preventDefault();
        submit.disabled = true;
        try {
          await api(`/teams/${team}/members`, { user_id: input.value.trim(), role: 'member' });
          await loadTeamMembers(workspace, panel);
          status(t('成员已加入团队。', 'Member added to the team.'));
        } catch (error) { status(error.message); }
        finally { submit.disabled = false; }
      };
      panel.append(form);
    }
  } catch (error) {
    panel.replaceChildren(element('p', `无法读取团队成员：${error.message}`));
  }
}
byId('create-workspace-form').onsubmit = async (event) => {
  event.preventDefault();
  const button = byId('create-workspace-button');
  const name = byId('new-team-name').value.trim();
  if (!name) return;
  button.disabled = true;
  status(activeLanguage === 'en' ? `Creating “${name}”…` : `正在创建「${name}」…`);
  try {
    await api('/teams', { display_name: name });
    const directory = await api('/memory/tools/list_accessible_workspaces', {});
    accessibleWorkspaces = directory.workspaces || [];
    renderWorkspaceList();
    byId('new-team-name').value = '';
    status(`「${name}」已创建。它已经出现在空间列表中；首次进入时会准备文档集。`);
  } catch (error) {
    status(error.message);
  } finally {
    button.disabled = false;
  }
};
async function enterWorkspace(workspace) {
  const buttons = [...byId('workspace-list').querySelectorAll('button')];
  buttons.forEach((button) => { button.disabled = true; });
  const name = workspace.name ?? t('个人空间', 'Personal space');
  status(activeLanguage === 'en' ? `Entering “${name}”…` : `正在进入「${name}」…`);
  try {
    const headers = { 'Content-Type': 'application/json' };
    if (key) headers.Authorization = `Bearer ${key}`;
    const response = await fetch('/workbench/session', {
      method: 'POST',
      headers,
      body: JSON.stringify({ workspace_id: workspace.workspace_id }),
    });
    const result = await response.json();
    if (!response.ok) {
      // The platform port has no /workbench/session route (404/405): the gateway is absent.
      const routeMissing = ['NOT_FOUND', 'METHOD_NOT_ALLOWED'].includes(result.error?.code);
      const message = routeMissing
        ? '当前页面没有经过 RAGFlow 网关。请从 Web Gateway 地址进入（默认端口 18081）。'
        : errorText(result, response.status);
      throw new Error(message);
    }
    window.location.assign(result.redirect || '/datasets');
  } catch (error) {
    status(error.message);
    buttons.forEach((button) => { button.disabled = false; });
  }
}
byId('disconnect').onclick = async () => { try { await fetch('/workbench/session', { method: 'DELETE' }); } catch {} key = ''; accessibleWorkspaces = []; byId('workspace').hidden = true; byId('connect-panel').hidden = false; byId('disconnect').hidden = true; status('已退出工作空间。'); };

async function restoreWorkspaceSession() {
  try {
    const response = await fetch('/workbench/session', { headers: { Accept: 'application/json' } });
    if (!response.ok) return;
    const directory = await response.json();
    accessibleWorkspaces = directory.workspaces || [];
    byId('connect-panel').hidden = true;
    byId('workspace').hidden = false;
    byId('disconnect').hidden = false;
    renderWorkspaceList();
    status('已恢复登录。请选择要进入的个人或团队空间。');
  } catch { /* The standalone workbench still supports direct key connection. */ }
}
void restoreWorkspaceSession();
window.setInterval(() => { void refreshWorkspaceDirectory(); }, 20000);
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible') void refreshWorkspaceDirectory();
});
