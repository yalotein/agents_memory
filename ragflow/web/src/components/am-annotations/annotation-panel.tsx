// Added by agents-memory; see ragflow/UPSTREAM.md
// Right-edge panel: toggle, annotation list, New annotation form, delete dialog, live regions.
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import './am-annotations.css';
import {
  errorText,
  useDeleteAnnotation,
  useDocumentAnnotations,
  type AmContext,
  type AnnotationRow,
  type Draft,
} from './api';
import { AnnotationForm, newDraft, type Announce } from './selection-popover';

export function AnnotationPanel(props: {
  ctx: AmContext;
  isPdf: boolean;
  draft: Draft | null;
  onDraft(d: Draft | null): void;
  unresolvedIds: ReadonlySet<string>;
  onShow(row: AnnotationRow): void;
}) {
  const { ctx, isPdf, draft, onDraft, unresolvedIds, onShow } = props;
  const { t, i18n } = useTranslation();
  const [open, setOpen] = useState(false);
  const [composing, setComposing] = useState(false);
  const [status, setStatus] = useState('');
  const [alert, setAlert] = useState('');
  const [pending, setPending] = useState<AnnotationRow | null>(null);
  const list = useDocumentAnnotations(ctx);
  const del = useDeleteAnnotation(ctx);
  const rows = list.data ?? [];
  const announce: Announce = (kind, text) =>
    (kind === 'status' ? setStatus : setAlert)(text);

  const startNew = () => {
    setComposing(true);
    setAlert('');
    if (draft && (draft.comment || draft.quote))
      setStatus(t('amAnnotations.restored'));
  };
  const confirmDelete = (row: AnnotationRow) => {
    setAlert('');
    // already_deleted is a success too: the row is gone either way.
    del.mutate(row.annotation_id, {
      onSuccess: () => setStatus(t('amAnnotations.deleted')),
      onError: (e) => setAlert(errorText(e, i18n.language, t)),
    });
  };

  const body = list.isError ? (
    <p className="text-sm text-state-error">{t('amAnnotations.loadFailed')}</p>
  ) : list.isSuccess && rows.length === 0 ? (
    <p className="text-sm text-text-secondary">{t('amAnnotations.empty')}</p>
  ) : (
    <ul className="flex flex-col gap-2">
      {rows.map((row) => {
        const page = row.locator?.page;
        const unresolved = unresolvedIds.has(row.annotation_id);
        return (
          <li key={row.annotation_id} className="am-annotations-row">
            <div className="flex justify-between text-xs text-text-secondary">
              <span>
                {row.mine
                  ? t('amAnnotations.you')
                  : t('amAnnotations.teammate')}
              </span>
              <span>
                {row.visibility === 'team'
                  ? t('amAnnotations.team')
                  : t('amAnnotations.private')}
              </span>
            </div>
            {row.quote && (
              <blockquote className="border-l-2 border-border-default pl-2 text-sm text-text-secondary">
                {row.quote}
              </blockquote>
            )}
            {row.body && (
              <p className="text-sm text-text-primary">{row.body}</p>
            )}
            {isPdf && page !== undefined && (
              <p className="text-xs text-text-secondary">
                {t('amAnnotations.page', { page })}
              </p>
            )}
            {unresolved && (
              <p className="text-xs text-state-warning">
                {t('amAnnotations.notFound')}
              </p>
            )}
            <div className="flex justify-end gap-2">
              {!unresolved && (
                <Button variant="ghost" size="xs" onClick={() => onShow(row)}>
                  {t('amAnnotations.showInDocument')}
                </Button>
              )}
              {row.can_delete === true && (
                <Button
                  variant="danger"
                  size="xs"
                  onClick={() => setPending(row)}
                >
                  {t('amAnnotations.delete')}
                </Button>
              )}
            </div>
          </li>
        );
      })}
    </ul>
  );

  return (
    <div className="am-annotations">
      <Button
        variant="outline"
        size="sm"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        {t('amAnnotations.toggle')}
      </Button>
      {open && (
        <aside
          role="region"
          aria-label={t('amAnnotations.toggle')}
          className="am-annotations-panel z-10 border border-border-button bg-bg-base"
        >
          {composing ? (
            <AnnotationForm
              ctx={ctx}
              draft={draft ?? newDraft(ctx)}
              onDraft={onDraft}
              onSaved={() => {
                onDraft(null);
                setComposing(false);
                setStatus(t('amAnnotations.saved'));
              }}
              onCancel={() => setComposing(false)}
              announce={announce}
            />
          ) : (
            <Button size="sm" className="self-start" onClick={startNew}>
              {t('amAnnotations.new')}
            </Button>
          )}
          {body}
        </aside>
      )}
      <div role="status" aria-live="polite" className="sr-only">
        {status}
      </div>
      <div role="alert" className="text-sm text-state-error">
        {alert}
      </div>
      <AlertDialog
        open={!!pending}
        onOpenChange={(o) => !o && setPending(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {t('amAnnotations.deleteTitle')}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {pending?.mine
                ? t('amAnnotations.deleteBody')
                : t('amAnnotations.deleteOthersBody')}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t('amAnnotations.cancel')}</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => pending && confirmDelete(pending)}
            >
              {t('common.delete')}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
