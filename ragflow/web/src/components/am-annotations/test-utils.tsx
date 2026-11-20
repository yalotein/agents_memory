// Added by agents-memory; see ragflow/UPSTREAM.md
// Test-only helpers for the viewer annotation suites; never imported by product code.
import i18n, { changeLanguageAsync } from '@/locales/config';
import zh from '@/locales/zh';
import zhTw from '@/locales/zh-traditional';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { useState, type ReactNode } from 'react';
import type { ScaledPosition } from 'react-pdf-highlighter';
import { AnnotationPanel } from './annotation-panel';
import { useAmContext, type AnnotationRow, type Draft } from './api';

export type Call = { url: string; init: RequestInit };
type Reply = [number, unknown];
const PAGE_W = 600;
const PAGE_H = 800;
export const PREVIEW = '/api/v1/documents/doc-1/preview';

const reply = ([status, body]: Reply) =>
  ({
    ok: status >= 200 && status < 300,
    status,
    statusText: String(status),
    json: async () => {
      if (body === undefined) throw new SyntaxError('not JSON');
      return JSON.parse(JSON.stringify(body));
    },
  }) as Response;

export const row = (over: Partial<AnnotationRow> = {}): AnnotationRow => ({
  annotation_id: 'a1',
  author_user_id: 'u_a',
  document_id: 'doc-1',
  quote: 'beta',
  body: 'note',
  locator: {},
  visibility: 'team',
  created_at: '2026-11-20T00:00:00Z',
  updated_at: '2026-11-20T00:00:00Z',
  mine: true,
  can_delete: true,
  ...over,
});

export function installFetch(o: {
  list: AnnotationRow[];
  create?: unknown;
  createError?: Reply;
  del?: unknown;
}) {
  const calls: Call[] = [];
  let active = 'team_a';
  let listFailure: Reply | null = null;
  const answer = (url: string): Reply => {
    if (url === '/workbench/session')
      return [
        200,
        {
          workspace_id: active,
          workspace_name: active,
          dataset_id: 'ds-1',
          expires_at: '2099-01-01T00:00:00Z',
          language: 'en',
        },
      ];
    const tool = url.startsWith('/am/v1/tools/') ? url.slice(13) : '';
    if (tool === 'list_annotations')
      return listFailure ?? [200, { annotations: o.list }];
    if (tool === 'create_annotation')
      return o.createError ?? [200, o.create ?? row()];
    if (tool === 'delete_annotation')
      return [
        200,
        o.del ?? {
          annotation_id: 'a1',
          deleted: true,
          already_deleted: false,
          owner_override: false,
        },
      ];
    return [404, { error: { code: 'NOT_FOUND', message: 'Not found.' } }];
  };
  globalThis.fetch = (async (url: string, init: RequestInit = {}) => {
    calls.push({ url, init });
    return reply(answer(url));
  }) as typeof fetch;
  return {
    calls,
    failList: (status: number, body: unknown) => {
      listFailure = [status, body];
    },
    setActive: (ws: string) => {
      active = ws;
    },
  };
}

export function wrapper({ children }: { children: ReactNode }) {
  const [client] = useState(
    () => new QueryClient({ defaultOptions: { queries: { retry: false } } }),
  );
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function Harness({ url }: { url: string }) {
  const ctx = useAmContext(url);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [none] = useState<ReadonlySet<string>>(() => new Set());
  if (!ctx) return null;
  return (
    <AnnotationPanel
      ctx={ctx}
      isPdf={false}
      draft={draft}
      onDraft={setDraft}
      unresolvedIds={none}
      onShow={() => {}}
    />
  );
}

export const renderPanel = (url: string) =>
  render(<Harness url={url} />, { wrapper });

// Fake timers are on when jest replaced setTimeout with a clock.
const fakeTimers = () => 'clock' in setTimeout;

export async function flush() {
  for (let i = 0; i < 5; i++) {
    await act(async () => {
      if (fakeTimers()) await jest.advanceTimersByTimeAsync(1);
      else await new Promise((r) => setTimeout(r, 0));
    });
  }
}

const toggleName = () => i18n.t('amAnnotations.toggle');

// Renders the bare panel unless the test already rendered a host, then opens it.
export async function openPanel() {
  await flush();
  if (!screen.queryByRole('button', { name: toggleName() })) {
    renderPanel(PREVIEW);
    await flush();
  }
  fireEvent.click(screen.getByRole('button', { name: toggleName() }));
  await flush();
}

export function lastBody(calls: Call[], tool: string) {
  const c = calls.filter((x) => x.url.endsWith('/' + tool)).pop();
  if (!c) throw new Error(`no ${tool} call`);
  return JSON.parse(String(c.init.body));
}

// Jest cannot run the lazy locale import(), so the Chinese bundles are registered up front.
i18n.addResourceBundle('zh-Hans', 'translation', zh.translation);
i18n.addResourceBundle('zh-Hant', 'translation', zhTw.translation);
export const setLang = (lng: string) =>
  changeLanguageAsync(lng, { persist: false });

// Selects the first occurrence of `text` inside `el` and fires the events previewers listen to.
export function selectText(el: Element, text: string) {
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const at = n.textContent!.indexOf(text);
    if (at < 0) continue;
    const range = document.createRange();
    range.setStart(n, at);
    range.setEnd(n, at + text.length);
    const sel = window.getSelection()!;
    sel.removeAllRanges();
    sel.addRange(range);
    act(() => {
      document.dispatchEvent(new Event('selectionchange'));
      fireEvent.mouseUp(el);
    });
    return range;
  }
  throw new Error(`text not found: ${text}`);
}

// A react-pdf-highlighter position on a 600x800 page; rects are [x1, y1, x2, y2] pixels.
export function pos(page: number, rects: number[][]): ScaledPosition {
  const scaled = rects.map(([x1, y1, x2, y2]) => ({
    x1,
    y1,
    x2,
    y2,
    width: PAGE_W,
    height: PAGE_H,
    pageNumber: page,
  }));
  return {
    pageNumber: page,
    boundingRect: {
      x1: Math.min(...scaled.map((r) => r.x1)),
      y1: Math.min(...scaled.map((r) => r.y1)),
      x2: Math.max(...scaled.map((r) => r.x2)),
      y2: Math.max(...scaled.map((r) => r.y2)),
      width: PAGE_W,
      height: PAGE_H,
      pageNumber: page,
    },
    rects: scaled,
  };
}
