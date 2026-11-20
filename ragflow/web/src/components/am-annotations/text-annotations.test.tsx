// Added by agents-memory; see ragflow/UPSTREAM.md
import { fireEvent, render, screen } from '@testing-library/react';
import type { AppConf } from '@/hooks/logic-hooks';
import { flush, installFetch, lastBody, openPanel, row, selectText, wrapper } from './test-utils';
import { AmTextAnnotations } from './text-annotations';
let mockConf: AppConf;
jest.mock('@/hooks/logic-hooks', () => ({ ...jest.requireActual('@/hooks/logic-hooks'), useFetchAppConf: () => mockConf }));
const PREVIEW = '/api/v1/documents/doc-1/preview';
const highlight = () => (CSS as any).highlights.get('am-annotation');
beforeEach(() => {
  mockConf = { appName: 'RAGFlow', workbenchUrl: '/workbench', workspaceKind: 'team' };
  (CSS as any).highlights = new Map();   // extends the jest-setup CSS object, never replaces it
  (globalThis as any).Highlight = class { ranges: Range[]; size: number; constructor(...r: Range[]) { this.ranges = r; this.size = r.length; } };
});

test('disabled renders the children only', () => {
  mockConf = { appName: 'RAGFlow' };
  const { container } = render(<AmTextAnnotations url={PREVIEW}><pre>alpha</pre></AmTextAnnotations>, { wrapper });
  expect(container.firstChild?.nodeName).toBe('PRE');
});
test('re-anchors by quote after the text drifts', async () => {
  installFetch({ list: [row({ annotation_id: 'a1', quote: 'beta', locator: { start_offset: 6, end_offset: 10 } })] });
  render(<AmTextAnnotations url={PREVIEW}><pre>xx alpha beta</pre></AmTextAnnotations>, { wrapper }); await flush();
  expect(highlight().ranges.map((r: Range) => r.toString())).toEqual(['beta']);
});
test('a vanished quote is marked not found once the text is present', async () => {
  installFetch({ list: [row({ annotation_id: 'a1', quote: 'delta' })] });
  render(<AmTextAnnotations url={PREVIEW}><pre>alpha beta</pre></AmTextAnnotations>, { wrapper }); await openPanel();
  expect(screen.getByText('This passage is no longer found in the file')).toBeInTheDocument();
});
test('nothing is marked unresolved while the text is still loading', async () => {
  installFetch({ list: [row({ annotation_id: 'a1', quote: 'beta' })] });
  render(<AmTextAnnotations url={PREVIEW}>{false}</AmTextAnnotations>, { wrapper }); await openPanel();
  expect(screen.queryByText('This passage is no longer found in the file')).toBeNull();
  expect(screen.getByText('beta')).toBeInTheDocument();
});
test('a selection inside the text saves quote and UTF-16 offsets', async () => {
  const f = installFetch({ list: [], create: row() });
  render(<AmTextAnnotations url={PREVIEW}><pre>alpha beta</pre></AmTextAnnotations>, { wrapper }); await flush();
  selectText(screen.getByText('alpha beta'), 'beta');
  fireEvent.click(screen.getByRole('button', { name: 'Annotate' }));
  fireEvent.change(screen.getByLabelText('Comment'), { target: { value: 'why' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save' })); await flush();
  expect(lastBody(f.calls, 'create_annotation')).toMatchObject({ quote: 'beta', visibility: 'team', locator: { start_offset: 6, end_offset: 10 } });
});
test('an over-long selection is refused before any call', async () => {
  const f = installFetch({ list: [] }); const long = 'x'.repeat(8001);
  render(<AmTextAnnotations url={PREVIEW}><pre>{long}</pre></AmTextAnnotations>, { wrapper }); await flush();
  selectText(screen.getByText(long), long);
  expect(screen.getByText(/too long to quote/)).toBeInTheDocument();
  expect(f.calls.some((c) => c.url.endsWith('create_annotation'))).toBe(false);
});
test('without CSS.highlights it still lists notes and draws nothing', async () => {
  delete (CSS as any).highlights; installFetch({ list: [row({ quote: 'beta', body: 'note' })] });
  render(<AmTextAnnotations url={PREVIEW}><pre>alpha beta</pre></AmTextAnnotations>, { wrapper }); await openPanel();
  expect(screen.getByText('note')).toBeInTheDocument();
});
