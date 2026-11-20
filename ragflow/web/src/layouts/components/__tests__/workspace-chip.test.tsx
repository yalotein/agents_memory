// Added by agents-memory; see ragflow/UPSTREAM.md
import type { AppConf } from '@/hooks/logic-hooks';
import i18n from '@/locales/config';
import zh from '@/locales/zh';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { WorkspaceChip } from '../workspace-chip';

let mockConf: AppConf;
jest.mock('@/hooks/logic-hooks', () => ({
  ...jest.requireActual('@/hooks/logic-hooks'),
  useFetchAppConf: () => mockConf,
}));

const workspaces = [
  { workspace_id: 'u_a', name: 'Personal', kind: 'personal', dataset_id: null },
  {
    workspace_id: 'team_r',
    name: 'Review Team',
    kind: 'team',
    dataset_id: 'ds-r',
  },
];
const team: AppConf = {
  appName: 'RAGFlow',
  workbenchUrl: '/workbench',
  workspaceName: 'Review Team',
  workspaceKind: 'team',
};

beforeAll(() =>
  i18n.addResourceBundle('zh-Hans', 'translation', zh.translation),
);
beforeEach(async () => {
  await i18n.changeLanguage('en');
  globalThis.fetch = jest.fn().mockResolvedValue({
    ok: true,
    json: async () => ({ workspaces }),
  }) as unknown as typeof fetch;
});

it('labels a team workspace as "Team · <name>"', async () => {
  mockConf = team;
  render(<WorkspaceChip />);
  expect(await screen.findByTestId('nav-workspace-chip')).toHaveTextContent(
    'Team · Review Team',
  );
});

it('shows 个人空间 for personal in zh', async () => {
  await i18n.changeLanguage('zh-Hans');
  mockConf = { ...team, workspaceName: 'Personal', workspaceKind: 'personal' };
  render(<WorkspaceChip />);
  expect(screen.getByTestId('nav-workspace-chip')).toHaveTextContent(
    '个人空间',
  );
});

it('renders nothing without workbenchUrl', () => {
  mockConf = { appName: 'RAGFlow' };
  const { container } = render(<WorkspaceChip />);
  expect(container).toBeEmptyDOMElement();
});

it('menu lists workspaces and links to annotations, memory and manage', async () => {
  mockConf = team;
  render(<WorkspaceChip />);
  await userEvent.click(screen.getByTestId('nav-workspace-chip'));
  expect(globalThis.fetch).toHaveBeenCalledWith('/am/v1/workspaces', {
    credentials: 'same-origin',
    headers: { 'X-AM-Workbench': '1' },
  });
  const current = await screen.findByRole('menuitemcheckbox', {
    name: 'Review Team',
  });
  expect(current).toHaveAttribute('aria-checked', 'true');
  expect(
    screen.getByRole('menuitemcheckbox', { name: 'Personal workspace' }),
  ).toHaveAttribute('aria-checked', 'false');
  const href = (name: string) =>
    screen.getByRole('menuitem', { name }).getAttribute('href');
  expect(href('Annotations')).toBe('/workbench#/annotations');
  expect(href('Memory')).toBe('/workbench#/memory');
  expect(href('Manage workspaces')).toBe('/workbench#/workspaces');
});
