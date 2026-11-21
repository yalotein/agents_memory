// Added by agents-memory; see ragflow/UPSTREAM.md
import type { AppConf } from '@/hooks/logic-hooks';
import { renderHook } from '@testing-library/react';
import { useWarnEmptyModel } from '../use-warn-empty-model';

let mockConf: AppConf;
const mockNavigate = jest.fn();
const mockWarning = jest.fn();
jest.mock('@/hooks/logic-hooks', () => ({ useFetchAppConf: () => mockConf }));
jest.mock('../logic-hooks/navigate-hooks', () => ({
  useNavigatePage: () => ({ navigateToModelSetting: mockNavigate }),
}));
jest.mock('@/components/ui/modal/modal', () => ({
  Modal: { warning: (props: unknown) => mockWarning(props) },
}));

const confirmReminder = () => {
  // onOk resets the module-level isWarningVisible flag for the next case.
  renderHook(() => useWarnEmptyModel(true, 'embd@x', '', false));
  expect(mockWarning).toHaveBeenCalledTimes(1);
  mockWarning.mock.calls[0][0].onOk();
};

beforeEach(() => jest.clearAllMocks());

it('member mode: the no-model reminder does not redirect', () => {
  mockConf = { appName: 'RAGFlow', workbenchUrl: '/workbench' };
  confirmReminder();
  expect(mockNavigate).not.toHaveBeenCalled();
});

it('operator mode: the reminder opens the model settings', () => {
  mockConf = { appName: 'RAGFlow' };
  confirmReminder();
  expect(mockNavigate).toHaveBeenCalledTimes(1);
});
