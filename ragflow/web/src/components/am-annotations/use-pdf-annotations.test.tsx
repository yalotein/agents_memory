// Added by agents-memory; see ragflow/UPSTREAM.md
import {
  act,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
} from '@testing-library/react';
import type { AppConf } from '@/hooks/logic-hooks';
import { flush, installFetch, lastBody, pos, row, wrapper } from './test-utils';
import { useAmPdfAnnotations } from './use-pdf-annotations';
let mockConf: AppConf;
jest.mock('@/hooks/logic-hooks', () => ({
  ...jest.requireActual('@/hooks/logic-hooks'),
  useFetchAppConf: () => mockConf,
}));
const PREVIEW = '/api/v1/documents/doc-1/preview';
const BASE = [
  {
    id: 'chunk-1',
    position: pos(1, [[0, 0, 10, 10]]),
    content: { text: 'c' },
    comment: { text: '', emoji: '' },
  },
];
beforeEach(() => {
  mockConf = {
    appName: 'RAGFlow',
    workbenchUrl: '/workbench',
    workspaceKind: 'team',
  };
});

test('disabled without workbenchUrl: base highlights, no-op selection, no panel', () => {
  mockConf = { appName: 'RAGFlow' };
  const f = installFetch({ list: [] });
  const { result } = renderHook(() => useAmPdfAnnotations(PREVIEW, BASE), {
    wrapper,
  });
  expect(result.current.highlights).toBe(BASE);
  expect(result.current.panel).toBeNull();
  expect(
    result.current.onSelectionFinished(
      pos(1, [[60, 80, 300, 100]]),
      { text: 'x' },
      jest.fn(),
      jest.fn(),
    ),
  ).toBeNull();
  expect(f.calls).toEqual([]);
});
test('rows with rects merge after the base highlights with am: ids and the body as comment', async () => {
  installFetch({
    list: [
      row({
        annotation_id: 'a1',
        body: 'note',
        locator: {
          page: 1,
          rects: [{ x: 0.1, y: 0.1, width: 0.4, height: 0.025 }],
        },
      }),
      row({ annotation_id: 'a2', locator: { page: 2 } }),
    ],
  });
  const { result, rerender } = renderHook(
    () => useAmPdfAnnotations(PREVIEW, BASE),
    { wrapper },
  );
  await waitFor(() => expect(result.current.panel).not.toBeNull());
  await flush();
  // Before the highlighter is ready the array stays the same empty one: no layer re-render.
  const before = result.current.highlights;
  expect(before).toEqual([]);
  rerender();
  expect(result.current.highlights).toBe(before);
  act(() => result.current.onReady());
  await waitFor(() => expect(result.current.highlights).toHaveLength(2));
  expect(result.current.highlights[0]).toBe(BASE[0]);
  expect(result.current.highlights[1]).toMatchObject({
    id: 'am:a1',
    comment: { text: 'note', emoji: '' },
  });
});
test('a selection saves page and rects only', async () => {
  const f = installFetch({ list: [], create: row() });
  const { result } = renderHook(() => useAmPdfAnnotations(PREVIEW, []), {
    wrapper,
  });
  await waitFor(() => expect(result.current.panel).not.toBeNull());
  const transform = jest.fn();
  render(
    result.current.onSelectionFinished(
      pos(1, [[60, 80, 300, 100]]),
      { text: 'beta' },
      jest.fn(),
      transform,
    )!,
    { wrapper },
  );
  fireEvent.click(screen.getByRole('button', { name: 'Annotate' }));
  expect(transform).toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText('Comment'), {
    target: { value: 'why' },
  });
  fireEvent.click(screen.getByRole('button', { name: 'Save' }));
  await flush();
  expect(lastBody(f.calls, 'create_annotation')).toEqual({
    workspace_id: 'team_a',
    document_id: 'doc-1',
    quote: 'beta',
    body: 'why',
    visibility: 'team',
    locator: {
      page: 1,
      rects: [{ x: 0.1, y: 0.1, width: 0.4, height: 0.025 }],
    },
  });
});
test('a two-page or image selection shows guidance and never creates', async () => {
  const f = installFetch({ list: [] });
  const { result } = renderHook(() => useAmPdfAnnotations(PREVIEW, []), {
    wrapper,
  });
  await waitFor(() => expect(result.current.panel).not.toBeNull());
  const two = {
    ...pos(1, [[0, 0, 10, 10]]),
    rects: [
      ...pos(1, [[0, 0, 10, 10]]).rects,
      ...pos(2, [[0, 0, 10, 10]]).rects,
    ],
  };
  render(
    result.current.onSelectionFinished(
      two,
      { text: 'x' },
      jest.fn(),
      jest.fn(),
    )!,
    { wrapper },
  );
  expect(
    screen.getByText('Select text on one page at a time.'),
  ).toBeInTheDocument();
  expect(
    result.current.onSelectionFinished(
      pos(1, [[0, 0, 10, 10]]),
      { image: 'data:' },
      jest.fn(),
      jest.fn(),
    ),
  ).toBeNull();
  expect(f.calls.some((c) => c.url.endsWith('create_annotation'))).toBe(false);
});
test('click-away keeps the typed comment for the panel form', async () => {
  installFetch({ list: [] });
  const { result } = renderHook(() => useAmPdfAnnotations(PREVIEW, []), {
    wrapper,
  });
  await waitFor(() => expect(result.current.panel).not.toBeNull());
  const tip = render(
    result.current.onSelectionFinished(
      pos(1, [[60, 80, 300, 100]]),
      { text: 'beta' },
      jest.fn(),
      jest.fn(),
    )!,
    { wrapper },
  );
  fireEvent.click(screen.getByRole('button', { name: 'Annotate' }));
  fireEvent.change(screen.getByLabelText('Comment'), {
    target: { value: 'keep' },
  });
  tip.unmount();
  render(result.current.panel!, { wrapper });
  fireEvent.click(screen.getByRole('button', { name: /Annotations/ }));
  fireEvent.click(screen.getByRole('button', { name: 'New annotation' }));
  expect(screen.getByLabelText('Comment')).toHaveValue('keep');
  expect(screen.getByLabelText('Quoted text')).toHaveValue('beta');
  expect(screen.getByRole('status')).toHaveTextContent('Draft restored');
});
