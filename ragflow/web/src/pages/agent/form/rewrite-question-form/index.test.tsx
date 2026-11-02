import { fireEvent, render, screen } from '@testing-library/react';
import { TooltipProvider } from '@/components/ui/tooltip';
import type { BaseNode } from '@/interfaces/database/agent';
import { Operator } from '../../constant';
import { useWatchFormChange } from '../../hooks/use-watch-form-change';
import RewriteQuestionForm from './index';

jest.mock('../../context', () => ({ useOwnerTenantId: () => undefined }));
jest.mock('../../hooks/use-watch-form-change', () => ({
  useWatchFormChange: jest.fn(),
}));
jest.mock('@/components/model-tree-select', () => ({
  ModelTreeSelectFormField: () => null,
}));
jest.mock('@/components/message-history-window-size-item', () => ({
  MessageHistoryWindowSizeFormField: () => null,
}));
jest.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));
jest.mock('@/components/ui/select', () => {
  const ReactModule = jest.requireActual<typeof import('react')>('react');
  return {
    RAGFlowSelect: ReactModule.forwardRef<
      HTMLSelectElement,
      { value: string; onChange: (value: string) => void }
    >(({ value, onChange }, ref) => (
      <select
        ref={ref}
        aria-label="language"
        value={value}
        onChange={(event) => onChange(event.target.value)}
      >
        <option value="">Default</option>
        <option value="Chinese">Chinese</option>
        <option value="English">English</option>
      </select>
    )),
  };
});

it('opens a rewrite node without an externally supplied form and syncs its edits', () => {
  const node: BaseNode = {
    id: 'rewrite:1',
    type: 'ragNode',
    position: { x: 0, y: 0 },
    data: {
      label: Operator.RewriteQuestion,
      name: 'Rewrite',
      form: { language: 'Chinese' },
    },
  };
  render(
    <TooltipProvider>
      <RewriteQuestionForm node={node} />
    </TooltipProvider>,
  );
  expect(screen.getByLabelText('language')).toHaveValue('Chinese');
  fireEvent.change(screen.getByLabelText('language'), {
    target: { value: 'English' },
  });
  const calls = jest.mocked(useWatchFormChange).mock.calls;
  expect(calls[calls.length - 1][0]).toBe('rewrite:1');
  expect(calls[calls.length - 1][1]?.getValues('language')).toBe('English');
});
