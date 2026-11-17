'use strict';
const byId = (id) => document.getElementById(id);
let key = '';
let catalog = [];
let investigation = '';
let conversation = sessionStorage.getItem('amWorkbenchConversationId') || '';
let current = null;
let activeWorkspaceId = '';
let activeWorkspaceName = '';
let activeWorkspaceDatasetId = '';
let accessibleWorkspaces = [];
let activeWorkspaceKind = 'personal';
let activeLanguage = localStorage.getItem('amUiLanguage') || 'zh';
const management = [
  ['ask_agent', 'Ask the assistant', 'POST', '/agent', { message: {}, session_id: {}, prompt_template_id: {} }, ['message', 'session_id']],
  ['a2a_peers', 'List A2A peers', 'GET', '/a2a/peers', {}, []],
  ['a2a_skills', 'List peer skills', 'GET', '/a2a/peers/{peer_id}/skills', { peer_id: {} }, ['peer_id']],
  ['a2a_call', 'Call a peer skill', 'POST', '/a2a/call', { peer_id: {}, action: {}, params: { type: 'object' } }, ['peer_id', 'action']],
  ['create_team', 'Create a team', 'POST', '/teams', { display_name: {} }, []],
  ['team_members', 'Team members', 'GET', '/teams/{tenant}/members', { tenant: {} }, ['tenant']],
  ['invite_member', 'Invite a member', 'POST', '/teams/{tenant}/invites', { tenant: {}, invitee_sub: {}, role: { enum: ['member', 'owner'], default: 'member' } }, ['tenant', 'invitee_sub', 'role']],
  ['accept_invite', 'Accept an invitation', 'POST', '/invites/{invite_id}/accept', { invite_id: {} }, ['invite_id']],
  ['decline_invite', 'Decline an invitation', 'POST', '/invites/{invite_id}/decline', { invite_id: {} }, ['invite_id']],
  ['member_role', 'Change a member role', 'POST', '/teams/{tenant}/members/{sub}/role', { tenant: {}, sub: {}, role: { enum: ['member', 'owner'] } }, ['tenant', 'sub', 'role']],
  ['remove_member', 'Remove a member', 'DELETE', '/teams/{tenant}/members/{sub}', { tenant: {}, sub: {} }, ['tenant', 'sub']],
  ['retention_policy', 'Retention policy', 'GET', '/teams/{tenant}/retention', { tenant: {} }, ['tenant']],
  ['set_retention', 'Set retention policy', 'PUT', '/teams/{tenant}/retention', { tenant: {}, days: { type: 'integer' } }, ['tenant', 'days']],
  ['account', 'Your identity', 'GET', '/tenant', {}, []],
  ['keys', 'Your access keys', 'GET', '/keys', {}, []],
  ['mint_key', 'Create an access key', 'POST', '/provision-key', { label: {}, host: {}, team: {} }, []],
  ['revoke_key', 'Revoke an access key', 'DELETE', '/keys/{key_id}', { key_id: {} }, ['key_id']],
];
const groups = {
  investigation: ['start_investigation', 'list_investigations', 'record_finding', 'record_ruled_out', 'record_claim_provenance', 'recall_investigation', 'what_have_we_ruled_out', 'provenance_for', 'redact_quote'],
  memory: ['remember', 'recall', 'forget', 'recall_latest', 'list_my_memory', 'search_memory', 'index_projection_stats'],
  corpus: ['corpus_upload', 'corpus_parse', 'corpus_documents', 'search_corpus'],
  assistant: ['ask_agent'],
  agents: ['a2a_peers', 'a2a_skills', 'a2a_call'],
  prompts: ['list_prompt_templates', 'create_prompt_template', 'update_prompt_template', 'delete_prompt_template'],
  team: ['list_accessible_workspaces', 'list_my_teams', 'create_team', 'team_members', 'invite_member', 'accept_invite', 'decline_invite', 'member_role', 'remove_member', 'retention_policy', 'set_retention'],
  annotations: ['create_annotation', 'list_annotations', 'delete_annotation'],
  keys: ['account', 'keys', 'mint_key', 'revoke_key'],
};
const titles = {
  start_investigation: 'Start an investigation', list_investigations: 'Your investigations', record_finding: 'Record a finding', record_ruled_out: 'Record an excluded direction', record_claim_provenance: 'Add evidence to a conclusion', recall_investigation: 'Recall the investigation', what_have_we_ruled_out: 'Review excluded directions', provenance_for: 'Trace a conclusion', redact_quote: 'Redact a quotation', remember: 'Save a memory', recall: 'Recall memories', forget: 'Forget a memory', recall_latest: 'Latest memory', list_my_memory: 'Your memories', search_memory: 'Search memories', index_projection_stats: 'Index synchronization', corpus_upload: 'Upload a document', corpus_parse: 'Parse a document', corpus_documents: 'Your documents', search_corpus: 'Search documents', create_annotation: 'Save a highlight/comment', list_annotations: 'Document annotations', delete_annotation: 'Delete your annotation', list_my_teams: 'Your teams', list_accessible_workspaces: 'Accessible workspaces', list_prompt_templates: 'Your prompt templates', create_prompt_template: 'Create a prompt template', update_prompt_template: 'Update a prompt template', delete_prompt_template: 'Delete a prompt template', a2a_peers: 'Available agent peers', a2a_skills: 'Peer skills', a2a_call: 'Agent-to-agent skill call',
};
Object.assign(titles, {
  create_team: 'Create a shared team space', team_members: 'View team members', invite_member: 'Invite an account', accept_invite: 'Accept a team invitation', decline_invite: 'Decline a team invitation', member_role: 'Change a member role', remove_member: 'Remove a member', retention_policy: 'View team data retention', set_retention: 'Set team data retention', account: 'Your account identity', keys: 'Your access keys', mint_key: 'Create an access key', revoke_key: 'Revoke an access key',
});
const englishTitles = { ...titles };
Object.assign(titles, {
  start_investigation: '开始调查', list_investigations: '查看调查', record_finding: '记录发现', record_ruled_out: '记录排除方向', record_claim_provenance: '补充结论证据', recall_investigation: '回顾调查', what_have_we_ruled_out: '查看排除方向', provenance_for: '追溯结论来源', redact_quote: '隐藏引用内容', remember: '保存长期记忆', recall: '召回记忆', forget: '删除记忆', recall_latest: '查看最近记忆', list_my_memory: '查看我的记忆', search_memory: '搜索记忆', index_projection_stats: '查看索引同步状态', corpus_upload: '上传文档', corpus_parse: '解析文档', corpus_documents: '查看文档', search_corpus: '搜索文档', create_annotation: '保存文档批注', list_annotations: '查看文档批注', delete_annotation: '删除自己创建的批注', ask_agent: '向助手提问', list_my_teams: '查看我加入的团队', list_accessible_workspaces: '查看可进入的空间', list_prompt_templates: '查看提示词模板', create_prompt_template: '新建提示词模板', update_prompt_template: '修改提示词模板', delete_prompt_template: '删除提示词模板', a2a_peers: '查看可用 Agent', a2a_skills: '查看 Agent 技能', a2a_call: '调用 Agent 技能',
  create_team: '创建共享团队', team_members: '查看团队成员', invite_member: '邀请账户加入团队', accept_invite: '接受团队邀请', decline_invite: '拒绝团队邀请', member_role: '修改成员角色', remove_member: '移除团队成员', retention_policy: '查看数据保留期限', set_retention: '设置数据保留期限', account: '查看账户 ID', keys: '查看访问密钥', mint_key: '创建访问密钥', revoke_key: '撤销访问密钥',
});
const descriptions = {
  investigation: '把一个项目的问题、发现、排除过的方向和证据记在一起。先创建调查，再随着工作进展记录结论。',
  memory: '在这里新增、查看、搜索或删除记忆记录。“保存记忆”就是把一条事实或偏好存进当前选中的个人或团队空间。团队空间访问会由 agents-memory 成员关系验证。',
  assistant: '向内置助手提问。助手目前仍使用连接密钥对应的空间；上方空间选择器切换的是 MCP 记忆、提示词和文档操作。',
  agents: '发现并调用已登记的其它 Agent（A2A）。这是 Agent 之间互相调用的入口，不是创建工作流。',
  prompts: '创建可重复使用的助手指令。个人模板仅自己可见；团队模板按当前团队空间共享。',
  corpus: '在当前个人或团队空间上传、解析、列出和搜索文档。文档能力由 agents-memory 后端调用 RAGFlow 处理；用户只需登录 agents-memory。',
  annotations: '保存和查看文档选区/批注。团队空间默认团队可见；你可以选择仅自己可见。个人空间的批注只对自己可见。',
  team: '这里查看你可进入的个人/团队空间，并管理团队身份和成员。团队成员关系由 agents-memory 管理；文档 dataset 是按空间绑定的工具层资源。',
  keys: '在这里查看账户 ID、查看密钥标签和状态、创建或撤销密钥。没有密钥时，先在连接页选择“我还没有访问密钥”；登录后也可在此处创建。团队密钥用于共享记忆和文档，不能管理成员。',
  other: '这里会自动列出 MCP 服务新增的工具，让网页和 MCP 客户端保持相同的可用工具范围。',
};
const operationDescriptions = {
  start_investigation: '为一个项目建立独立的调查记录。后续发现和证据可以关联到这次调查。',
  record_finding: '把已经确认的发现记入当前调查，方便之后继续和追溯。',
  record_ruled_out: '记录已排除的方向和原因，避免团队重复走弯路。',
  recall_investigation: '查看这次调查已经记录的发现、证据和排除方向。',
  remember: '保存一条可在后续工作中召回的长期记忆。这里的“保存”会新增一条记忆记录，不会新建账户、数据库或团队。',
  search_memory: '按关键词搜索当前密钥可访问的记忆。',
  corpus_upload: '上传到当前个人或团队空间绑定的文档集。',
  search_corpus: '在当前空间的文档集中检索相关片段。',
  create_annotation: '保存高亮文本和批注内容。定位信息可用 JSON 记录页码、偏移或区域；团队空间默认对团队可见，个人空间仅自己可见。',
  list_annotations: '列出当前空间中该文档的团队批注和你自己的私人批注。',
  delete_annotation: '只能删除自己创建的批注；团队 owner 也不能通过此操作删除别人的批注。',
  ask_agent: '向助手发送一条消息；数据范围跟随当前个人或团队密钥。',
  create_team: '创建团队共享空间的身份和成员边界，创建者自动成为 owner（管理员）。这不会创建另一套数据库；团队记忆和个人记忆存放在同一服务中，按访问密钥隔离。',
  team_members: '查看当前团队成员及其角色。',
  invite_member: '通过现有账户的 ID 邀请对方。系统不会发送邮件，请把返回的邀请 ID 安全地交给对方。',
  accept_invite: '用受邀账户自己的个人密钥接受邀请。',
  decline_invite: '拒绝发给当前账户的团队邀请。',
  member_role: 'owner 可以在 owner（管理员）和 member（成员）之间调整角色。',
  remove_member: 'owner 可以移除成员；团队必须至少保留一位 owner。',
  retention_policy: '查看团队记忆和文档的数据保留期限。',
  set_retention: 'owner 可以设置团队记忆和文档保留的天数。',
  account: '显示你的账户 ID，团队 owner 需要用它邀请你。',
  keys: '列出密钥的标签和状态。密钥值只会在创建时显示一次。',
  mint_key: '创建一把用于连接工作台或 MCP 客户端的访问凭证。默认密钥访问你的个人空间；填写团队 ID 会创建访问该团队共享数据的密钥。它不会创建记忆或数据库，密钥值只显示一次。',
  revoke_key: '撤销你创建的一把密钥；撤销后无法继续使用。',
};
const labels = { investigation_id: 'Investigation', idempotency_key: 'Request reference (optional)', summary: 'Finding', detail: 'Details', direction: 'Excluded direction', reason: 'Reason', claim: 'Conclusion', content: 'Content', title: 'Title', status: 'Status', query: 'Search', source_uri: 'Source location', ref_version: 'Source version', quote: 'Selected text', body: 'Comment', locator: 'Selection location (JSON)', visibility: 'Who can see it', annotation_id: 'Annotation', filename: 'File name', document_id: 'Document', dataset_id: 'Document collection', memory_id: 'Memory', thread_id: 'Conversation', user_id: 'Account ID / author', invitee_sub: 'Invited account ID', invite_id: 'Invitation ID', tenant: 'Team ID', tenant_id: 'Account ID', sub: 'Account ID', team: 'Team ID (optional)', role: 'Role', days: 'Retention days', label: 'Key label', host: 'Where this key will be used', namespace: 'Memory category', kind: 'Memory kind', template_id: 'Template ID', prompt_template_id: 'Prompt template ID', name: 'Template name', prompt: 'System prompt', peer_id: 'Peer ID', action: 'Skill action', params: 'Skill parameters (JSON)', trace_id: 'Trace ID', request_id: 'Request ID', peer_http_status: 'Peer HTTP status', peer_agent_id: 'Peer agent' };
const englishLabels = { ...labels };
Object.assign(labels, {
  investigation_id: '调查 ID', idempotency_key: '请求参考编号（可选）', summary: '发现摘要', detail: '详细内容', direction: '排除的方向', reason: '排除原因', claim: '结论', content: '内容', title: '标题', status: '状态', query: '搜索内容', source_uri: '来源地址', ref_version: '来源版本', quote: '选中的原文', body: '批注内容', locator: '选区定位信息（JSON）', visibility: '可见范围', annotation_id: '批注 ID', filename: '文件名', document_id: '文档 ID', dataset_id: '文档集 ID', memory_id: '记忆 ID', thread_id: '对话 ID', user_id: '账户 ID / 作者', invitee_sub: '受邀人的账户 ID', invite_id: '邀请 ID', tenant: '团队 ID', tenant_id: '账户 ID', sub: '账户 ID', team: '团队 ID（可选）', role: '角色', days: '保留天数', label: '密钥标签', host: '密钥使用位置', namespace: '记忆分类', kind: '记忆类型', template_id: '模板 ID', prompt_template_id: '提示词模板 ID', name: '名称', prompt: '系统提示词', peer_id: 'Agent ID', action: '技能动作', params: '技能参数（JSON）', trace_id: '追踪 ID', request_id: '请求 ID', peer_http_status: '对端 HTTP 状态', peer_agent_id: '对端 Agent', message: '你的问题', session_id: '对话 ID', display_name: '团队名称', invitee_sub: '受邀人的账户 ID',
});
const uiText = {
  en: {
    'brand-subtitle': 'Workspace', guide: 'Getting started', disconnect: 'Disconnect',
    'connect-title': 'Connect to your memory workspace',
    'connect-help': 'Create and manage access keys in Account & keys. You can sign in with an existing account to create a personal key. Keys are kept only for this tab session.',
    'access-key': 'Access key', 'connect-button': 'Connect', 'create-key-summary': 'I need an access key: sign in and create one',
    'create-key-help': 'This signs in to your existing account and creates a personal access key. It does not create another account or database. The key is shown once; copy it somewhere safe.',
    'account-email': 'Account email', 'account-password': 'Account password', 'create-key-button': 'Sign in and create a personal key',
    'new-key-label': 'New personal access key (shown only once)', 'reveal-key': 'Show key', 'copy-key': 'Copy key', 'use-new-key': 'Connect with this key',
    'workspace-title': 'Which workspace do you want to enter?',
    'workspace-help': 'Choose your personal space or a team you belong to. Team files are shared; chats are personal. A dataset is prepared the first time you enter.',
    'create-team-label': 'No team yet? Create one', 'team-name-placeholder': 'Team name', 'create-team-button': 'Create team',
    'team-membership-help': 'A personal space is always available. Owners manage team membership; once an owner adds you, the team appears in your list.',
    'nav-investigation': 'Investigations', 'nav-memory': 'Long-term memory', 'nav-assistant': 'Assistant', 'nav-agents': 'Agent network',
    'nav-prompts': 'Prompt templates', 'nav-documents': 'Documents', 'nav-annotations': 'Annotations', 'nav-team': 'Team', 'nav-keys': 'Account & keys',
    'language-label': 'Language'
  },
  zh: {
    'brand-subtitle': '工作空间', guide: '新手指南', disconnect: '退出工作空间',
    'connect-title': '连接到你的记忆工作区',
    'connect-help': '访问密钥在工作台的“账户与密钥”中创建和管理。首次使用时，可以用已有账户登录并创建个人密钥；密钥只保存在当前标签页会话中。',
    'access-key': '访问密钥', 'connect-button': '连接', 'create-key-summary': '我还没有访问密钥：登录并创建一个',
    'create-key-help': '这会用你的现有账户登录，并为你创建一把个人访问密钥。它不会新建账户或数据库。密钥只显示一次，请复制保存。',
    'account-email': '账户邮箱', 'account-password': '账户密码', 'create-key-button': '登录并创建个人密钥',
    'new-key-label': '新建的个人访问密钥（只显示这一次）', 'reveal-key': '显示密钥', 'copy-key': '复制密钥', 'use-new-key': '用此密钥连接',
    'workspace-title': '你要进入哪个空间？',
    'workspace-help': '选择个人空间或你加入的团队空间。团队文件由成员共享；聊天记录属于个人。新空间第一次进入时会自动准备文档集。',
    'create-team-label': '没有团队空间？创建一个', 'team-name-placeholder': '团队名称', 'create-team-button': '创建团队空间',
    'team-membership-help': '个人空间会自动提供；团队成员由 owner 管理。owner 添加你后，团队会自动出现在列表中。',
    'nav-investigation': '调查', 'nav-memory': '长期记忆', 'nav-assistant': '助手', 'nav-agents': 'Agent 互联',
    'nav-prompts': '提示词模板', 'nav-documents': '文档', 'nav-annotations': '批注', 'nav-team': '团队共享', 'nav-keys': '账户与密钥',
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
  if (current) renderOperation(current.name);
  renderWorkspaceList();
};
applyLanguage();
void fetch('/workbench/language', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ language: activeLanguage }) }).catch(() => {});
async function connectWithKey(value) {
  key = value.trim();
  const directory = await api('/memory/tools/list_accessible_workspaces', {});
  accessibleWorkspaces = directory.workspaces || [];
  activeWorkspaceId = directory.current_workspace_id || accessibleWorkspaces[0]?.workspace_id || '';
  const selectedWorkspace = accessibleWorkspaces.find((workspace) => workspace.workspace_id === activeWorkspaceId);
  activeWorkspaceKind = selectedWorkspace?.kind === 'team' ? 'team' : 'personal';
  activeWorkspaceName = selectedWorkspace?.name || '';
  activeWorkspaceDatasetId = selectedWorkspace?.dataset_id || '';
  renderWorkspaceList();
  byId('access-key').value = '';
  byId('connect-panel').hidden = true;
  byId('workspace').hidden = false;
  byId('disconnect').hidden = false;
  byId('workspace-tools').hidden = true;
  renderWorkspaceList();
  status(t('已连接。请选择要进入的个人或团队空间。', 'Connected. Choose a personal or team workspace.'));
}
async function api(path, body, method = body === undefined ? 'GET' : 'POST') {
  const response = await fetch(path, { method, headers: { Authorization: `Bearer ${key}`, 'Content-Type': 'application/json' }, body: ['GET', 'DELETE'].includes(method) ? undefined : JSON.stringify(body) });
  const data = await response.json();
  if (!response.ok || (data.error && !(data.status === 'failed' && data.error_code))) throw new Error(data.error?.message || (typeof data.detail === 'string' ? data.detail : `Request failed (${response.status})`));
  return data;
}
function element(tag, text) { const node = document.createElement(tag); if (text !== undefined) node.textContent = text; return node; }
function shape(property) { return property.type ? property : (property.anyOf || []).find((item) => item.type && item.type !== 'null') || property; }
async function renderOperation(name) {
  current = catalog.find((tool) => tool.name === name);
  if (!current) return;
  byId('operation-title').textContent = (activeLanguage === 'en' ? englishTitles[name] : titles[name]) || name;
  byId('operation-help').textContent = activeLanguage === 'en' ? (current.description || '') : (operationDescriptions[name] || current.description || '');
  const form = byId('operation-form'); form.replaceChildren();
  for (const [field, property] of Object.entries(current.schema.properties || {})) {
    if (field === 'workspace_id') continue;
    const spec = shape(property);
    const label = element('label', (activeLanguage === 'en' ? englishLabels[field] : labels[field]) || field.replaceAll('_', ' ')); label.htmlFor = `field-${field}`; form.append(label);
    let input;
    if (spec.enum || (field === 'prompt_template_id' && name === 'ask_agent')) { input = element('select'); if (field === 'prompt_template_id') { const empty = element('option', 'Use default prompt'); empty.value = ''; input.append(empty); try { const result = await api('/memory/tools/list_prompt_templates', {}); for (const template of result.templates || []) { const option = element('option', `${template.name} (${template.scope})`); option.value = template.template_id; input.append(option); } } catch (error) { status(`Could not load prompt templates: ${error.message}`); } } else { if (field === 'visibility' && !(current.schema.required || []).includes(field)) { const empty = element('option', 'Use workspace default'); empty.value = ''; input.append(empty); } for (const value of spec.enum) { const option = element('option', String(value)); option.value = String(value); input.append(option); } } }
    else { input = element(spec.type === 'object' || spec.type === 'array' || ['content', 'quote', 'summary', 'reason', 'prompt'].includes(field) ? 'textarea' : 'input'); if (input.tagName === 'INPUT') { input.type = spec.type === 'number' || spec.type === 'integer' ? 'number' : spec.type === 'boolean' ? 'checkbox' : 'text'; if (spec.type === 'number') input.step = 'any'; else if (spec.type === 'integer') input.step = '1'; } }
    input.id = `field-${field}`; input.name = field; input.dataset.kind = spec.type || 'string';
    input.required = (current.schema.required || []).includes(field);
    if (property.default !== null && property.default !== undefined) { if (spec.type === 'boolean') input.checked = property.default; else input.value = typeof property.default === 'object' ? JSON.stringify(property.default) : String(property.default); }
    if (field === 'investigation_id' && investigation && name !== 'start_investigation') input.value = investigation;
    if (field === 'dataset_id' && activeWorkspaceDatasetId) input.value = activeWorkspaceDatasetId;
    if (field === 'session_id') { if (!conversation) { const parts = new Uint32Array(4); crypto.getRandomValues(parts); conversation = Array.from(parts, (part) => part.toString(16).padStart(8, '0')).join(''); } input.value = conversation; }
    form.append(input);
    const fieldDescription = property.description || (field === 'locator' ? 'JSON anchor: page is 1-based; start_offset/end_offset are paired, zero-based half-open character offsets into extracted document text; rects use normalized x/y/width/height values from 0 to 1 and require page.' : name === 'invite_member' && field === 'invitee_sub' ? 'The invited person must already have an account. Enter their account ID from Accounts & keys; email addresses are not accepted.' : name === 'mint_key' && field === 'team' ? 'Leave blank for your private scope. Enter a team ID to create a key for shared team data.' : '');
    if (fieldDescription || spec.type === 'object' || spec.type === 'array') { const help = element('div', fieldDescription || 'Enter valid JSON.'); help.className = 'field-help'; form.append(help); }
  }
  if (name === 'corpus_upload') {
    const label = element('label', 'Choose a file instead of pasting its content'); label.htmlFor = 'upload-file'; form.append(label);
    const file = element('input'); file.type = 'file'; file.id = 'upload-file'; file.onchange = () => { if (file.files?.[0]) byId('field-filename').value = file.files[0].name; }; form.append(file);
  }
  const button = element('button', t('执行', 'Run')); button.type = 'submit'; form.append(button);
}
function renderGroup(group) {
  const groupTitles = activeLanguage === 'en'
    ? { investigation: 'Investigations', memory: 'Long-term memory', assistant: 'Assistant', agents: 'Agent network', prompts: 'Prompt templates', corpus: 'Documents', annotations: 'Annotations', team: 'Team', keys: 'Account & keys', other: 'More MCP tools' }
    : { investigation: '调查', memory: '长期记忆', assistant: '助手', agents: 'Agent 互联', prompts: '提示词模板', corpus: '文档', annotations: '批注', team: '团队共享', keys: '账户与密钥', other: '更多 MCP 工具' };
  byId('group-title').textContent = groupTitles[group];
  byId('group-help').textContent = activeLanguage === 'en' ? (catalog.find((tool) => groups[group]?.includes(tool.name))?.description || '') : (descriptions[group] || descriptions.other);
  const operations = byId('operations'); operations.replaceChildren();
  for (const name of groups[group] || []) { const button = element('button', (activeLanguage === 'en' ? englishTitles[name] : titles[name]) || name.replaceAll('_', ' ')); button.onclick = () => { void renderOperation(name); }; operations.append(button); }
  void renderOperation(groups[group][0]);
}
function renderResult(data) {
  const result = byId('result'); result.replaceChildren();
  if (data.investigation_id) investigation = data.investigation_id;
  if (data.session_id) {
    conversation = data.session_id;
    sessionStorage.setItem('amWorkbenchConversationId', conversation);
  }
  if (current?.name === 'index_projection_stats') {
    const messages = {
      disabled: 'Index projection is disabled: no RAGFlow integration is configured.',
      unknown: 'Index status is unverified: no projection has completed in this process yet.',
      busy: `Index projection is running (${data.pending} pending).`,
      degraded: `Index projection is degraded (${data.failed} failed, ${data.dropped} dropped).`,
      idle: `No index projection is running (${data.succeeded} succeeded, ${data.failed} failed, ${data.dropped} dropped).`,
    };
    status(messages[data.status] || 'Index projection status is unknown.');
  } else if (data.status === 'failed') status(`A2A call failed (${data.error_code || 'unknown'}); trace ${data.trace_id || 'unavailable'}; peer HTTP ${data.peer_http_status || 'unavailable'}.`);
  else if (data.degraded) status(`The operation is degraded: ${data.reason || 'a dependency is unavailable'}`);
  else status('操作完成。');
  function display(value, parent) {
    if (value === null || value === undefined) { parent.append(element('span', '—')); return; }
    if (Array.isArray(value)) { const list = element('ul'); if (!value.length) parent.append(element('p', 'No records found.')); for (const item of value) { const row = element('li'); display(item, row); list.append(row); } parent.append(list); return; }
    if (typeof value === 'object') { for (const [field, item] of Object.entries(value)) { const row = element('div'); row.append(element('strong', `${labels[field] || field.replaceAll('_', ' ')}: `)); if (['api_key', 'access_token', 'refresh_token', 'key'].includes(field) && typeof item === 'string') { const secret = element('input'); secret.type = 'password'; secret.value = item; secret.readOnly = true; const reveal = element('button', 'Show once to copy'); reveal.onclick = () => { secret.type = secret.type === 'password' ? 'text' : 'password'; }; row.append(secret, reveal); } else display(item, row); parent.append(row); } return; }
    parent.append(element('span', String(value)));
  }
  display(data, result);
  byId('result-panel').hidden = false;
}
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
          : session.error?.message || session.detail || `登录失败（${loginResponse.status}）。`;
      throw new Error(message);
    }
    const mintResponse = await fetch('/provision-key', { method: 'POST', headers: { Authorization: `Bearer ${session.access_token}`, 'Content-Type': 'application/json' }, body: JSON.stringify({ label: 'Workbench' }) });
    const minted = await mintResponse.json();
    if (!mintResponse.ok) throw new Error(minted.detail || '创建密钥失败。');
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
    const title = element('h2', workspace.name);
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
      const help = element('small', t('输入对方在“账户与密钥”中看到的账户 ID。添加后，对方的团队列表会自动更新。', 'Enter the account ID shown under Account & keys. Their team list updates automatically after you add them.'));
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
  status(activeLanguage === 'en' ? `Entering “${workspace.name}”…` : `正在进入「${workspace.name}」…`);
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
      const message = response.status === 404
        ? '当前页面没有经过 RAGFlow 网关。请从 Web Gateway 地址进入（默认端口 18081）。'
        : result.detail || `无法进入空间（${response.status}）。`;
      throw new Error(message);
    }
    window.location.assign(result.redirect || '/datasets');
  } catch (error) {
    status(error.message);
    buttons.forEach((button) => { button.disabled = false; });
  }
}
byId('disconnect').onclick = async () => { try { await fetch('/workbench/session', { method: 'DELETE' }); } catch {} key = ''; catalog = []; accessibleWorkspaces = []; activeWorkspaceId = ''; activeWorkspaceName = ''; activeWorkspaceDatasetId = ''; activeWorkspaceKind = 'personal'; investigation = ''; conversation = ''; sessionStorage.removeItem('amWorkbenchConversationId'); byId('workspace').hidden = true; byId('result-panel').hidden = true; byId('result').replaceChildren(); byId('connect-panel').hidden = false; byId('disconnect').hidden = true; status('已退出工作空间。'); };
document.querySelectorAll('[data-group]').forEach((button) => { button.onclick = () => renderGroup(button.dataset.group); });
byId('operation-form').onsubmit = async (event) => {
  event.preventDefault(); const operation = current.name; const button = event.currentTarget.querySelector('button'); button.disabled = true;
  try {
    const args = {};
    for (const input of event.currentTarget.querySelectorAll('[name]')) {
      if (input.dataset.kind === 'boolean') args[input.name] = input.checked;
      else if (input.value.trim()) args[input.name] = ['object', 'array'].includes(input.dataset.kind) ? JSON.parse(input.value) : ['integer', 'number'].includes(input.dataset.kind) ? Number(input.value) : input.value;
    }
    const file = byId('upload-file')?.files?.[0];
    if (file) { if (file.size > 10 * 1024 * 1024) throw new Error('Please select a file smaller than 10 MiB.'); args.filename = file.name; delete args.content; args.content_base64 = await new Promise((resolve, reject) => { const reader = new FileReader(); reader.onload = () => resolve(String(reader.result).split(',')[1]); reader.onerror = reject; reader.readAsDataURL(file); }); }
    const definition = catalog.find((tool) => tool.name === operation);
    if (definition.schema.properties?.workspace_id && activeWorkspaceId) args.workspace_id = activeWorkspaceId;
    let path = definition.path || `/memory/tools/${operation}`;
    path = path.replace(/\{(\w+)\}/g, (_, field) => { const value = encodeURIComponent(args[field] || ''); delete args[field]; return value; });
    status('Working…'); renderResult(await api(path, args, definition.method || 'POST'));
  } catch (error) { status(error.message); }
  finally { button.disabled = false; }
};

async function restoreWorkspaceSession() {
  try {
    const response = await fetch('/workbench/session', { headers: { Accept: 'application/json' } });
    if (!response.ok) return;
    const directory = await response.json();
    accessibleWorkspaces = directory.workspaces || [];
    activeWorkspaceId = directory.current_workspace_id || '';
    byId('connect-panel').hidden = true;
    byId('workspace').hidden = false;
    byId('workspace-tools').hidden = true;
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
