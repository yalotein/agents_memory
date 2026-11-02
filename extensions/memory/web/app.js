'use strict';
const byId = (id) => document.getElementById(id);
let key = '';
let catalog = [];
let investigation = '';
let conversation = sessionStorage.getItem('amWorkbenchConversationId') || '';
let current = null;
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
  team: ['list_my_teams', ...management.filter((operation) => operation[0] !== 'ask_agent').map((operation) => operation[0])],
};
const titles = {
  start_investigation: 'Start an investigation', list_investigations: 'Your investigations', record_finding: 'Record a finding', record_ruled_out: 'Record an excluded direction', record_claim_provenance: 'Add evidence to a conclusion', recall_investigation: 'Recall the investigation', what_have_we_ruled_out: 'Review excluded directions', provenance_for: 'Trace a conclusion', redact_quote: 'Redact a quotation', remember: 'Save a memory', recall: 'Recall memories', forget: 'Forget a memory', recall_latest: 'Latest memory', list_my_memory: 'Your memories', search_memory: 'Search memories', index_projection_stats: 'Index synchronization', corpus_upload: 'Upload a document', corpus_parse: 'Parse a document', corpus_documents: 'Your documents', search_corpus: 'Search documents', list_my_teams: 'Your teams', list_prompt_templates: 'Your prompt templates', create_prompt_template: 'Create a prompt template', update_prompt_template: 'Update a prompt template', delete_prompt_template: 'Delete a prompt template', a2a_peers: 'Available agent peers', a2a_skills: 'Peer skills', a2a_call: 'Agent-to-agent skill call',
};
const labels = { investigation_id: 'Investigation', idempotency_key: 'Request reference (optional)', summary: 'Finding', detail: 'Details', direction: 'Excluded direction', reason: 'Reason', claim: 'Conclusion', content: 'Content', title: 'Title', status: 'Status', query: 'Search', source_uri: 'Source location', ref_version: 'Source version', quote: 'Quotation', filename: 'File name', document_id: 'Document', dataset_id: 'Document collection', memory_id: 'Memory', thread_id: 'Conversation', user_id: 'Author', namespace: 'Memory category', kind: 'Memory kind', template_id: 'Template ID', prompt_template_id: 'Prompt template ID', name: 'Template name', prompt: 'System prompt', peer_id: 'Peer ID', action: 'Skill action', params: 'Skill parameters (JSON)', trace_id: 'Trace ID', request_id: 'Request ID', peer_http_status: 'Peer HTTP status', peer_agent_id: 'Peer agent' };
function status(message) { byId('status').textContent = message; }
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
  byId('operation-title').textContent = titles[name] || name;
  const form = byId('operation-form'); form.replaceChildren();
  for (const [field, property] of Object.entries(current.schema.properties || {})) {
    const spec = shape(property);
    const label = element('label', labels[field] || field.replaceAll('_', ' ')); label.htmlFor = `field-${field}`; form.append(label);
    let input;
    if (spec.enum || (field === 'prompt_template_id' && name === 'ask_agent')) { input = element('select'); if (field === 'prompt_template_id') { const empty = element('option', 'Use default prompt'); empty.value = ''; input.append(empty); try { const result = await api('/memory/tools/list_prompt_templates', {}); for (const template of result.templates || []) { const option = element('option', `${template.name} (${template.scope})`); option.value = template.template_id; input.append(option); } } catch (error) { status(`Could not load prompt templates: ${error.message}`); } } else { for (const value of spec.enum) { const option = element('option', String(value)); option.value = String(value); input.append(option); } } }
    else { input = element(spec.type === 'object' || spec.type === 'array' || ['content', 'quote', 'summary', 'reason', 'prompt'].includes(field) ? 'textarea' : 'input'); if (input.tagName === 'INPUT') { input.type = spec.type === 'number' || spec.type === 'integer' ? 'number' : spec.type === 'boolean' ? 'checkbox' : 'text'; if (spec.type === 'number') input.step = 'any'; else if (spec.type === 'integer') input.step = '1'; } }
    input.id = `field-${field}`; input.name = field; input.dataset.kind = spec.type || 'string';
    input.required = (current.schema.required || []).includes(field);
    if (property.default !== null && property.default !== undefined) { if (spec.type === 'boolean') input.checked = property.default; else input.value = typeof property.default === 'object' ? JSON.stringify(property.default) : String(property.default); }
    if (field === 'investigation_id' && investigation && name !== 'start_investigation') input.value = investigation;
    if (field === 'session_id') { if (!conversation) { const parts = new Uint32Array(4); crypto.getRandomValues(parts); conversation = Array.from(parts, (part) => part.toString(16).padStart(8, '0')).join(''); } input.value = conversation; }
    form.append(input);
    if (spec.type === 'object' || spec.type === 'array') { const help = element('div', 'Optional structured details (JSON).'); help.className = 'field-help'; form.append(help); }
  }
  if (name === 'corpus_upload') {
    const label = element('label', 'Choose a file instead of pasting its content'); label.htmlFor = 'upload-file'; form.append(label);
    const file = element('input'); file.type = 'file'; file.id = 'upload-file'; file.onchange = () => { if (file.files?.[0]) byId('field-filename').value = file.files[0].name; }; form.append(file);
  }
  const button = element('button', 'Run'); button.type = 'submit'; form.append(button);
}
function renderGroup(group) {
  byId('group-title').textContent = ({ investigation: 'Investigations', memory: 'Memory', assistant: 'Assistant', agents: 'Agents', prompts: 'Prompt templates', corpus: 'Documents', team: 'Teams' })[group];
  const operations = byId('operations'); operations.replaceChildren();
  for (const name of groups[group]) { const button = element('button', titles[name]); button.onclick = () => { void renderOperation(name); }; operations.append(button); }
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
  else status('Completed.');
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
  try { catalog = (await api('/memory/tools')).tools; for (const [name, title, method, path, properties, required] of management) { titles[name] = title; catalog.push({ name, method, path, schema: { properties, required } }); } byId('access-key').value = ''; byId('connect-panel').hidden = true; byId('workspace').hidden = false; byId('disconnect').hidden = false; renderGroup('investigation'); status('Connected.'); }
  catch (error) { key = ''; status(error.message); }
};
byId('disconnect').onclick = () => { key = ''; catalog = []; investigation = ''; conversation = ''; sessionStorage.removeItem('amWorkbenchConversationId'); byId('workspace').hidden = true; byId('result-panel').hidden = true; byId('result').replaceChildren(); byId('connect-panel').hidden = false; byId('disconnect').hidden = true; status('Disconnected.'); };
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
    let path = definition.path || `/memory/tools/${operation}`;
    path = path.replace(/\{(\w+)\}/g, (_, field) => { const value = encodeURIComponent(args[field] || ''); delete args[field]; return value; });
    status('Working…'); renderResult(await api(path, args, definition.method || 'POST'));
  } catch (error) { status(error.message); }
  finally { button.disabled = false; }
};
