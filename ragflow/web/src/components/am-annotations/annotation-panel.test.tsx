// Added by agents-memory; see ragflow/UPSTREAM.md
// annotation-panel.test.tsx
import { act, fireEvent, screen } from '@testing-library/react';
import type { AppConf } from '@/hooks/logic-hooks';
import {
  flush,
  installFetch,
  lastBody,
  openPanel,
  renderPanel,
  row,
  setLang,
} from './test-utils';
let mockConf: AppConf;
jest.mock('@/hooks/logic-hooks', () => ({
  ...jest.requireActual('@/hooks/logic-hooks'),
  useFetchAppConf: () => mockConf,
}));
beforeEach(async () => {
  jest.useFakeTimers();
  await setLang('en');
  mockConf = {
    appName: 'RAGFlow',
    workbenchUrl: '/workbench',
    workspaceKind: 'team',
  };
});

test('inert without workbenchUrl or outside a document preview URL', async () => {
  const f = installFetch({ list: [] });
  mockConf = { appName: 'RAGFlow' };
  renderPanel('/api/v1/documents/doc-1/preview');
  await flush();
  mockConf = { appName: 'RAGFlow', workbenchUrl: '/workbench' };
  renderPanel('/api/v1/files/doc-1');
  await flush();
  expect(f.calls).toEqual([]);
  expect(screen.queryByRole('region')).toBeNull();
});
test('every call is same-origin with the workbench header and no Authorization', async () => {
  const f = installFetch({ list: [row()] });
  await openPanel();
  for (const c of f.calls.filter((c) => c.url.startsWith('/am/v1/tools/'))) {
    expect(c.init.credentials).toBe('same-origin');
    expect(c.init.headers).toMatchObject({ 'X-AM-Workbench': '1' });
    expect(c.init.headers).not.toHaveProperty('Authorization');
  }
});
test('rows render as text and the toggle is labelled in zh', async () => {
  installFetch({ list: [row({ body: '<b>x</b>' })] });
  await setLang('zh-Hans');
  await openPanel();
  expect(screen.getByRole('button', { name: '批注' })).toHaveAttribute(
    'aria-expanded',
    'true',
  );
  expect(screen.getByText('<b>x</b>')).toBeInTheDocument();
});
test('Delete appears only for can_delete true; moderation dialog focuses Cancel', async () => {
  installFetch({
    list: [
      row({ annotation_id: 'a1', mine: false, can_delete: true }),
      row({ annotation_id: 'a2', mine: false, can_delete: false }),
      row({ annotation_id: 'a3', mine: true, can_delete: undefined }),
    ],
  });
  await openPanel();
  expect(screen.getAllByRole('button', { name: 'Delete…' })).toHaveLength(1);
  fireEvent.click(screen.getByRole('button', { name: 'Delete…' }));
  expect(screen.getByRole('alertdialog')).toHaveTextContent(
    "You are deleting a teammate's annotation",
  );
  expect(document.activeElement).toHaveTextContent('Cancel');
});
test('a degraded create keeps the draft and shows the reason', async () => {
  const f = installFetch({
    list: [],
    create: {
      workspace_id: 'team_a',
      degraded: true,
      warnings: [
        {
          code: 'RAGFLOW_UNAVAILABLE',
          message: 'RAGFlow is unavailable.',
          message_zh: 'RAGFlow 暂不可用。',
        },
      ],
    },
  });
  await openPanel();
  fireEvent.click(screen.getByRole('button', { name: 'New annotation' }));
  fireEvent.change(screen.getByLabelText('Comment'), {
    target: { value: 'keep me' },
  });
  fireEvent.click(screen.getByRole('button', { name: 'Save' }));
  await flush();
  expect(screen.getByRole('alert')).toHaveTextContent(
    'Not saved: RAGFlow is unavailable.',
  );
  expect(screen.getByLabelText('Comment')).toHaveValue('keep me');
  expect(lastBody(f.calls, 'create_annotation').visibility).toBe('team');
});
test('a personal workspace sends private and hides the visibility control', async () => {
  mockConf = { ...mockConf, workspaceKind: 'personal' };
  const f = installFetch({ list: [], create: row() });
  await openPanel();
  fireEvent.click(screen.getByRole('button', { name: 'New annotation' }));
  expect(screen.queryByLabelText('Visibility')).toBeNull();
  fireEvent.change(screen.getByLabelText('Comment'), {
    target: { value: 'x' },
  });
  fireEvent.click(screen.getByRole('button', { name: 'Save' }));
  await flush();
  expect(lastBody(f.calls, 'create_annotation').visibility).toBe('private');
});
test('errors show message_zh in zh', async () => {
  installFetch({
    list: [],
    createError: [
      404,
      {
        error: {
          code: 'NOT_FOUND',
          message: 'Not found.',
          message_zh: '未找到。',
        },
      },
    ],
  });
  await setLang('zh-Hans');
  await openPanel();
  fireEvent.click(screen.getByRole('button', { name: '新建批注' }));
  fireEvent.change(screen.getByLabelText('评论'), { target: { value: 'x' } });
  fireEvent.click(screen.getByRole('button', { name: '保存' }));
  await flush();
  expect(screen.getByRole('alert')).toHaveTextContent('未找到。');
});
test('membership loss clears cached rows and stops polling', async () => {
  const f = installFetch({ list: [row({ body: 'secret' })] });
  await openPanel();
  expect(screen.getByText('secret')).toBeInTheDocument();
  f.failList(404, {
    error: {
      code: 'WORKSPACE_NOT_AVAILABLE',
      message: 'Workspace not available.',
      message_zh: '空间不可用。',
    },
  });
  await act(() => jest.advanceTimersByTimeAsync(15000));
  expect(screen.queryByText('secret')).toBeNull();
  expect(screen.getByText('Could not load annotations')).toBeInTheDocument();
  const n = f.calls.length;
  await act(() => jest.advanceTimersByTimeAsync(30000));
  expect(f.calls.length).toBe(n);
});
test('the session is read once per mount and list keys keep that workspace', async () => {
  const f = installFetch({ list: [] });
  renderPanel('/api/v1/documents/doc-1/preview');
  await flush();
  f.setActive('team_b');
  await act(() => jest.advanceTimersByTimeAsync(15000));
  expect(f.calls.filter((c) => c.url === '/workbench/session')).toHaveLength(1);
  expect(lastBody(f.calls, 'list_annotations').workspace_id).toBe('team_a');
});
