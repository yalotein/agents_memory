// Added by agents-memory; see ragflow/UPSTREAM.md
import type { AppConf } from '@/hooks/logic-hooks';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { DesktopNavbar } from '../global-navbar';

let mockConf: AppConf;
jest.mock('@/hooks/logic-hooks', () => ({
  ...jest.requireActual('@/hooks/logic-hooks'),
  useFetchAppConf: () => mockConf,
}));

const familyIds = ['nav-agent', 'nav-memory', 'nav-files'];

it('member mode shows agents, memories and files and the workspace chip', () => {
  mockConf = {
    appName: 'RAGFlow',
    workbenchUrl: '/workbench',
    workspaceName: 'Team A',
    workspaceKind: 'team',
  };
  render(
    <MemoryRouter>
      <DesktopNavbar />
    </MemoryRouter>,
  );
  familyIds.forEach((id) => expect(screen.getByTestId(id)).toBeInTheDocument());
  expect(screen.getByTestId('nav-chat')).toBeInTheDocument();
  expect(screen.getByTestId('nav-workspace-chip')).toBeInTheDocument();
  ['nav-workbench', 'nav-workspace-guide'].forEach((id) =>
    expect(screen.queryByTestId(id)).toBeNull(),
  );
});

it('operator mode keeps upstream items', () => {
  mockConf = { appName: 'RAGFlow' };
  render(
    <MemoryRouter>
      <DesktopNavbar />
    </MemoryRouter>,
  );
  familyIds.forEach((id) => expect(screen.getByTestId(id)).toBeInTheDocument());
  expect(screen.queryByTestId('nav-workspace-chip')).toBeNull();
});
