// Team: roster, add member, roles, leave, data retention, cleanup and delete.
import { api, loadAccount, state } from '../api.js';
import { navigate } from '../app.js';
import { t } from '../i18n.js';
import { confirmDialog, el, field, formCard, showAlert, submitButton, table, toast } from '../ui.js';

const label = (member) => member.email || member.user_id;

// Runs a change from a row or button; a failure shows inline in `section`, a success re-renders.
async function act(section, run) {
  try {
    const done = await run();
    if (done !== false) navigate(location.hash);
  } catch (error) {
    showAlert(section, error);
  }
}

function roleCell(ctx, member, section) {
  const select = el('select', { attrs: { 'aria-label': `${t('team.role')}: ${label(member)}` } },
    ['owner', 'member'].map((r) => el('option', { text: t(`role.${r}`), attrs: { value: r, selected: r === member.role } })));
  select.addEventListener('change', () => act(section, async () => {
    const who = label(member);
    if (select.value === 'owner') {
      const ok = await confirmDialog({
        title: t('team.transferTitle', { who }), body: t('team.transferBody'), confirmLabel: t('team.transferConfirm'),
      });
      if (!ok) { select.value = member.role; return false; }
      await api(`${ctx.base}/transfer`, { method: 'POST', body: { user_id: member.user_id } });
      toast(t('team.transferred', { who, team: ctx.team.name }));
    } else {
      await api(`${ctx.base}/members/${encodeURIComponent(member.user_id)}`, { method: 'PATCH', body: { role: 'member' } });
      toast(t('team.madeMember', { who, team: ctx.team.name }));
    }
    return true;
  }));
  return select;
}

function actionsCell(ctx, member, section) {
  const who = label(member);
  const team = ctx.team.name;
  const button = (text, className, run) => el('button', {
    text, className, attrs: { type: 'button' }, on: { click: () => act(section, run) },
  });
  if (member.user_id === ctx.me) {
    return button(t('team.leave'), '', async () => {
      const ok = await confirmDialog({ title: t('team.leaveTitle', { team }), body: t('team.leaveBody'), confirmLabel: t('team.leave') });
      if (!ok) return false;
      await api(`${ctx.base}/members/me`, { method: 'DELETE' });
      toast(t('team.left', { team }));
      await loadAccount();
      navigate('#/workspaces');
      return false;
    });
  }
  if (!ctx.owner) return '';
  return button(t('team.remove'), 'danger', async () => {
    const ok = await confirmDialog({
      title: t('team.removeTitle', { who, team }), body: t('team.removeBody'), confirmLabel: t('team.removeConfirm'),
    });
    if (!ok) return false;
    await api(`${ctx.base}/members/${encodeURIComponent(member.user_id)}`, { method: 'DELETE' });
    toast(t('team.removed', { who, team }));
    return true;
  });
}

function roster(ctx, members) {
  const section = el('section', { className: 'card stack' }, [el('h2', { text: t('team.members') })]);
  section.append(table([
    { label: t('team.account'), render: (m) => el('span', {}, [
      label(m), m.user_id === ctx.me ? ` ${t('team.you')}` : null,
      m.status === 'pending' ? el('span', { text: t('team.pending'), className: 'badge' }) : null,
    ]) },
    { label: t('team.role'), render: (m) => (ctx.owner && m.user_id !== ctx.me ? roleCell(ctx, m, section) : t(`role.${m.role}`)) },
    { label: t('team.added'), render: (m) => (m.added_at ? new Date(m.added_at).toLocaleDateString() : '') },
    { label: t('team.actions'), render: (m) => actionsCell(ctx, m, section) },
  ], members));
  return section;
}

function addMember(ctx) {
  return formCard([
    el('h2', { text: t('team.add') }),
    field(t('team.addEmail'), { name: 'email', type: 'email', autocomplete: 'off' }),
    el('details', {}, [el('summary', { text: t('common.details') }), field(t('team.addUserId'), { name: 'user_id', autocomplete: 'off' })]),
    el('div', { className: 'actions' }, [submitButton(t('team.add'))]),
  ], async ({ email, user_id: userId }) => {
    const body = userId.trim() ? { user_id: userId.trim() } : { email: email.trim() };
    const added = await api(`${ctx.base}/members`, { method: 'POST', body: { ...body, role: 'member' } });
    const who = body.email || added.user_id;
    // An existing account joins only after it accepts (202 with invite_id); a new one gets a set-password link.
    toast(added.invite_id ? t('team.joinAsked', { who, team: ctx.team.name }) : t('team.invited', { email: body.email }));
    navigate(location.hash);
  });
}

function retention(ctx) {
  const days = (name, value, attrs = {}) => field(t(name === 'retention_days' ? 'team.retentionDays' : 'team.documentDays'),
    { name, type: 'number', min: 1, step: 1, value: value ?? '', disabled: !ctx.owner, ...attrs });
  const children = [
    el('h2', { text: t('team.retention') }),
    days('retention_days', ctx.team.retention_days, { required: true }),
    days('document_retention_days', ctx.team.document_retention_days),
  ];
  if (!ctx.owner) return el('section', { className: 'card stack' }, children);
  return formCard([...children, el('div', { className: 'actions' }, [submitButton(t('team.save'))])], async (values) => {
    await api(`${ctx.base}/retention`, { method: 'PUT', body: {
      retention_days: Number(values.retention_days),
      document_retention_days: values.document_retention_days === '' ? null : Number(values.document_retention_days),
    } });
    toast(t('team.retentionSaved', { team: ctx.team.name }));
    navigate(location.hash);
  });
}

function dangerZone(ctx) {
  const section = el('section', { className: 'card stack' });
  const team = ctx.team.name;
  const cleanup = () => act(section, async () => {
    const plan = await api(`${ctx.base}/retention/runs`, { method: 'POST', body: { dry_run: true } });
    if (!await confirmDialog({ title: t('team.cleanup'), body: t('team.cleanupBody', plan), confirmLabel: t('team.cleanupConfirm') })) return false;
    const run = await api(`${ctx.base}/retention/runs`, { method: 'POST', body: { dry_run: false, confirm_team_id: ctx.id } });
    toast(t('team.cleaned', { team, memories: run.memories, documents: run.documents }));
    return true;
  });
  const remove = () => act(section, async () => {
    if (!await confirmDialog({ title: t('team.deleteTitle', { team }), body: t('team.deleteBody'), confirmLabel: t('team.deleteConfirm'), requireText: team })) return false;
    await api(ctx.base, { method: 'DELETE', body: { confirm_name: team } });
    toast(t('team.deleted', { team }));
    await loadAccount();
    navigate('#/workspaces');
    return false;
  });
  section.append(el('div', { className: 'actions start' }, [
    el('button', { text: t('team.cleanup'), attrs: { type: 'button' }, on: { click: cleanup } }),
    el('button', { text: t('team.delete'), className: 'danger', attrs: { type: 'button' }, on: { click: remove } }),
  ]));
  return section;
}

export async function render(main, [rawId]) {
  const id = decodeURIComponent(rawId);
  const base = `/am/v1/teams/${encodeURIComponent(id)}`;
  const [team, { members }] = await Promise.all([api(base), api(`${base}/members?limit=200`)]);
  const ctx = { id, base, team, me: state.me && state.me.user_id, owner: team.role === 'owner' };
  document.title = `agents-memory · ${team.name}`;
  main.append(...[
    el('div', { className: 'screen-head' }, [
      el('h1', { text: team.name }),
      el('span', { className: 'muted', text: t('workspaces.kindRole', { kind: t('workspace.team'), role: t(`role.${team.role}`) }) }),
    ]),
    el('p', { className: 'muted', text: t('team.sharedRagflowNote') }),
    roster(ctx, members),
    ctx.owner ? addMember(ctx) : null,
    retention(ctx),
    ctx.owner ? dangerZone(ctx) : null,
  ].filter(Boolean));
}
