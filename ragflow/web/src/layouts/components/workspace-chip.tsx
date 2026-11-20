// Added by agents-memory; see ragflow/UPSTREAM.md
import message from '@/components/ui/message';
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { useFetchAppConf } from '@/hooks/logic-hooks';
import { LucideChevronDown } from 'lucide-react';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

// agents-memory member mode: the selected workspace, a switcher and Workbench links.
type Workspace = { workspace_id: string; name: string; kind: string };

const WORKBENCH = { 'X-AM-Workbench': '1' };

export function WorkspaceChip() {
  const { t } = useTranslation();
  const { workbenchUrl, workspaceName, workspaceKind } = useFetchAppConf();
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  if (!workbenchUrl) return null;

  const base = workbenchUrl.replace(/\/$/, '');
  const nameOf = (kind?: string, name?: string) =>
    kind === 'team'
      ? `${t('header.workspaceTeam')} · ${name}`
      : t('header.workspacePersonal');
  // shortcut: conf.json carries no workspace id, so a team is matched by name; add the id if names collide.
  const isCurrent = (w: Workspace) =>
    w.kind === workspaceKind &&
    (w.kind === 'personal' || w.name === workspaceName);

  const load = async (open: boolean) => {
    if (!open) return;
    const res = await fetch('/am/v1/workspaces', {
      credentials: 'same-origin',
      headers: WORKBENCH,
    });
    if (res.ok) setWorkspaces((await res.json()).workspaces ?? []);
  };

  const pick = async (w: Workspace) => {
    const res = await fetch('/workbench/session', {
      method: 'PUT',
      credentials: 'same-origin',
      headers: { ...WORKBENCH, 'Content-Type': 'application/json' },
      body: JSON.stringify({ workspace_id: w.workspace_id }),
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      message.error(body?.error?.message ?? res.statusText);
      return;
    }
    location.assign('/dataset/files/' + body.dataset_id);
  };

  return (
    <DropdownMenu onOpenChange={load}>
      <DropdownMenuTrigger
        data-testid="nav-workspace-chip"
        className="h-10 px-4 xl:px-6 text-sm xl:text-base inline-flex items-center gap-1 whitespace-nowrap rounded-full transition-all hover:text-current focus-visible:text-current"
      >
        {nameOf(workspaceKind, workspaceName)}
        <LucideChevronDown className="size-[1em]" aria-hidden />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start">
        <DropdownMenuLabel>{t('header.workspaceSwitch')}</DropdownMenuLabel>
        {workspaces.map((w) => (
          <DropdownMenuCheckboxItem
            key={w.workspace_id}
            checked={isCurrent(w)}
            onSelect={() => pick(w)}
          >
            {w.kind === 'team' ? w.name : t('header.workspacePersonal')}
          </DropdownMenuCheckboxItem>
        ))}
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild>
          <a href={`${base}#/annotations`}>
            {t('header.workspaceAnnotations')}
          </a>
        </DropdownMenuItem>
        <DropdownMenuItem asChild>
          <a href={`${base}#/memory`}>{t('header.workspaceMemory')}</a>
        </DropdownMenuItem>
        <DropdownMenuItem asChild>
          <a href={`${base}#/workspaces`}>{t('header.workspaceManage')}</a>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
