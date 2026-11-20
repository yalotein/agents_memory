// Added by agents-memory; see ragflow/UPSTREAM.md
// Same-origin client for the agents-memory annotation tools. The gateway injects the
// workbench session credential; this module never sends Authorization.
import { useFetchAppConf } from '@/hooks/logic-hooks';
import {
  useMutation,
  useQuery,
  useQueryClient,
  type UseMutationResult,
  type UseQueryResult,
} from '@tanstack/react-query';
import type { TFunction } from 'i18next';
import { useEffect, useId, useState } from 'react';
import { documentIdFromPreviewUrl, type Locator } from './anchor';

export const AM_TOOLS = '/am/v1/tools/';
const WORKBENCH = { 'X-AM-Workbench': '1' };

export class AmError extends Error {
  code: string;
  status: number;
  messageZh?: string;
  constructor(
    code: string,
    message: string,
    status: number,
    messageZh?: string,
  ) {
    super(message);
    this.code = code;
    this.status = status;
    this.messageZh = messageZh;
  }
}

export type AnnotationRow = {
  annotation_id: string;
  author_user_id: string;
  document_id: string;
  quote: string | null;
  body: string | null;
  locator: Locator;
  visibility: 'private' | 'team';
  created_at: string;
  updated_at: string;
  mine: boolean;
  can_delete?: boolean;
};
export type AmContext = {
  workspaceId: string;
  workspaceKind: 'personal' | 'team';
  documentId: string;
};
export type Draft = {
  quote: string;
  locator: Locator;
  comment: string;
  visibility: 'private' | 'team';
};
export type AmWarning = {
  code?: string;
  message?: string;
  message_zh?: string;
};
type CreateResult = AnnotationRow | { warnings?: AmWarning[]; reason?: string };

async function readJson(res: Response): Promise<any> {
  try {
    return await res.json();
  } catch {
    return undefined;
  }
}

export async function amTool<T>(
  name: string,
  args: Record<string, unknown>,
): Promise<T> {
  const res = await fetch(AM_TOOLS + name, {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', ...WORKBENCH },
    body: JSON.stringify(args),
  });
  const body = await readJson(res);
  if (!body || typeof body !== 'object' || !res.ok || body.error) {
    const e = body?.error;
    throw new AmError(
      e?.code ?? 'http_' + res.status,
      e?.message ?? res.statusText,
      res.status,
      e?.message_zh,
    );
  }
  return body as T;
}

const isZh = (lng: string) => lng.startsWith('zh');

export function localized(m: AmWarning | undefined, lng: string) {
  return (isZh(lng) && m?.message_zh) || m?.message || '';
}

export function errorText(err: unknown, lng: string, t: TFunction): string {
  // Envelope errors carry their own text; non-JSON bodies (http_*) and network failures do not.
  if (err instanceof AmError && !err.code.startsWith('http_')) {
    const text = isZh(lng) && err.messageZh ? err.messageZh : err.message;
    if (text) return text;
  }
  return t('amAnnotations.unavailable');
}

type Session = { workspace_id: string };

export function useAmContext(previewUrl: string): AmContext | null {
  const { workbenchUrl, workspaceKind } = useFetchAppConf();
  const documentId = documentIdFromPreviewUrl(previewUrl);
  const mountId = useId();
  const { data } = useQuery<Session>({
    queryKey: ['amSession', mountId],
    enabled: !!workbenchUrl && !!documentId,
    queryFn: async () => {
      const res = await fetch('/workbench/session', {
        credentials: 'same-origin',
        headers: WORKBENCH,
      });
      if (!res.ok)
        throw new AmError('http_' + res.status, res.statusText, res.status);
      return res.json();
    },
    gcTime: 0,
    staleTime: Infinity,
    retry: false,
    refetchOnWindowFocus: false,
  });
  if (!workbenchUrl || !documentId || !data?.workspace_id) return null;
  return {
    workspaceId: data.workspace_id,
    // Unknown kind falls back to the stricter private visibility.
    workspaceKind: workspaceKind === 'team' ? 'team' : 'personal',
    documentId,
  };
}

const listKey = (ctx: AmContext | null) => [
  'amAnnotations',
  ctx?.workspaceId,
  ctx?.documentId,
];
const LOST = new Set([401, 403, 404]);

export function useDocumentAnnotations(
  ctx: AmContext | null,
): UseQueryResult<AnnotationRow[], AmError> {
  const qc = useQueryClient();
  const [lost, setLost] = useState<AmError | null>(null);
  const q = useQuery<AnnotationRow[], AmError>({
    queryKey: listKey(ctx),
    enabled: !!ctx && !lost,
    queryFn: async () =>
      (
        await amTool<{ annotations?: AnnotationRow[] }>('list_annotations', {
          workspace_id: ctx!.workspaceId,
          document_id: ctx!.documentId,
          limit: 200,
        })
      ).annotations ?? [],
    refetchInterval: (query) => (query.state.error ? false : 15000),
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
    retry: (n, e) => !(e instanceof AmError && e.status < 500) && n < 2,
  });
  const err = q.error;
  useEffect(() => {
    // Membership loss: drop cached rows and stop polling for this mount.
    if (err && LOST.has(err.status)) {
      qc.removeQueries({ queryKey: listKey(ctx), exact: true });
      setLost(err);
    }
  }, [err]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!lost) return q;
  return {
    ...q,
    data: undefined,
    error: lost,
    isError: true,
    status: 'error',
  } as UseQueryResult<AnnotationRow[], AmError>;
}

export function useCreateAnnotation(
  ctx: AmContext | null,
): UseMutationResult<CreateResult, AmError, Draft> {
  const qc = useQueryClient();
  return useMutation<CreateResult, AmError, Draft>({
    mutationFn: (d) =>
      amTool<CreateResult>('create_annotation', {
        workspace_id: ctx!.workspaceId,
        document_id: ctx!.documentId,
        quote: d.quote,
        body: d.comment,
        locator: d.locator,
        visibility:
          ctx!.workspaceKind === 'personal' ? 'private' : d.visibility,
      }),
    onSuccess: (r) => {
      if ('annotation_id' in r)
        qc.invalidateQueries({ queryKey: listKey(ctx) });
    },
  });
}

export function useDeleteAnnotation(
  ctx: AmContext | null,
): UseMutationResult<
  { deleted: boolean; already_deleted: boolean },
  AmError,
  string
> {
  const qc = useQueryClient();
  return useMutation<
    { deleted: boolean; already_deleted: boolean },
    AmError,
    string
  >({
    mutationFn: (id) =>
      amTool('delete_annotation', {
        workspace_id: ctx!.workspaceId,
        annotation_id: id,
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: listKey(ctx) }),
  });
}

export const isSaved = (r: CreateResult): r is AnnotationRow =>
  !!(r as AnnotationRow).annotation_id;

export function notSavedReason(r: CreateResult, lng: string, t: TFunction) {
  const w = 'warnings' in r ? r.warnings?.[0] : undefined;
  return (
    localized(w, lng) ||
    ('reason' in r && r.reason) ||
    t('amAnnotations.unavailable')
  );
}
