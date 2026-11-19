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

it('member mode hides agents, memories and files', () => {
  mockConf = { appName: 'RAGFlow', workbenchUrl: '/workbench' };
  render(
    <MemoryRouter>
      <DesktopNavbar />
    </MemoryRouter>,
  );
  familyIds.forEach((id) => expect(screen.queryByTestId(id)).toBeNull());
  expect(screen.getByTestId('nav-chat')).toBeInTheDocument();
});

it('operator mode keeps upstream items', () => {
  mockConf = { appName: 'RAGFlow' };
  render(
    <MemoryRouter>
      <DesktopNavbar />
    </MemoryRouter>,
  );
  familyIds.forEach((id) => expect(screen.getByTestId(id)).toBeInTheDocument());
});
