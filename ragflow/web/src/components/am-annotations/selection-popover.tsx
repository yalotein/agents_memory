// Added by agents-memory; see ragflow/UPSTREAM.md
// Annotate button for a fresh selection, and the comment form shared with the panel.
import { Button } from '@/components/ui/button';
import { useId, useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import {
  errorText,
  isSaved,
  notSavedReason,
  useCreateAnnotation,
  type AmContext,
  type AnnotationRow,
  type Draft,
} from './api';

export type Announce = (kind: 'status' | 'alert', text: string) => void;

export function newDraft(ctx: AmContext, quote = '', locator = {}): Draft {
  const visibility = ctx.workspaceKind === 'team' ? 'team' : 'private';
  return { quote, locator, comment: '', visibility };
}

const FIELD =
  'w-full rounded-md border border-border-button bg-bg-input px-2 py-1 text-sm text-text-primary';

export function AnnotationForm(props: {
  ctx: AmContext;
  draft: Draft;
  onDraft(d: Draft): void;
  onSaved(row: AnnotationRow): void;
  onCancel(): void;
  announce: Announce;
}) {
  const { ctx, onDraft, onSaved, onCancel, announce } = props;
  const { t, i18n } = useTranslation();
  const id = useId();
  // Local state: a tip rendered once by the previewer still edits; the owner gets a mirror.
  const [d, setD] = useState(props.draft);
  const create = useCreateAnnotation(ctx);
  const update = (p: Partial<Draft>) => {
    const next = { ...d, ...p };
    setD(next);
    onDraft(next);
  };
  const save = (e: FormEvent) => {
    e.preventDefault();
    announce('alert', '');
    create.mutate(d, {
      onSuccess: (r) =>
        isSaved(r)
          ? onSaved(r)
          : announce(
              'alert',
              t('amAnnotations.notSaved', {
                reason: notSavedReason(r, i18n.language, t),
              }),
            ),
      onError: (err) => announce('alert', errorText(err, i18n.language, t)),
    });
  };
  const empty = !d.comment.trim() && !d.quote.trim();
  return (
    <form onSubmit={save} className="flex flex-col gap-2">
      {d.quote && (
        <>
          <label htmlFor={id + 'q'} className="text-xs text-text-secondary">
            {t('amAnnotations.quote')}
          </label>
          <textarea
            id={id + 'q'}
            readOnly
            rows={2}
            value={d.quote}
            className={FIELD}
          />
        </>
      )}
      <label htmlFor={id + 'c'} className="text-xs text-text-secondary">
        {t('amAnnotations.comment')}
      </label>
      <textarea
        id={id + 'c'}
        rows={3}
        value={d.comment}
        onChange={(e) => update({ comment: e.target.value })}
        className={FIELD}
      />
      {ctx.workspaceKind === 'team' && (
        <>
          <label htmlFor={id + 'v'} className="text-xs text-text-secondary">
            {t('amAnnotations.visibility')}
          </label>
          <select
            id={id + 'v'}
            value={d.visibility}
            onChange={(e) =>
              update({ visibility: e.target.value as Draft['visibility'] })
            }
            className={FIELD}
          >
            <option value="team">{t('amAnnotations.team')}</option>
            <option value="private">{t('amAnnotations.private')}</option>
          </select>
        </>
      )}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" size="sm" onClick={onCancel}>
          {t('amAnnotations.cancel')}
        </Button>
        <Button type="submit" size="sm" disabled={empty || create.isPending}>
          {t('amAnnotations.save')}
        </Button>
      </div>
    </form>
  );
}

export function SelectionPopover(props: {
  ctx: AmContext;
  draft: Draft;
  onDraft(d: Draft): void;
  onDone(saved: boolean): void;
  onOpen?(): void;
}) {
  const { ctx, draft, onDraft, onDone, onOpen } = props;
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [alert, setAlert] = useState('');
  if (!open) {
    return (
      <Button
        size="sm"
        onClick={() => {
          onDraft(draft); // a click-away after this still leaves the quote for the panel
          onOpen?.();
          setOpen(true);
        }}
      >
        {t('amAnnotations.annotate')}
      </Button>
    );
  }
  return (
    <div className="am-annotations-popover w-72 rounded-md border border-border-button bg-bg-base p-3 shadow-lg">
      <AnnotationForm
        ctx={ctx}
        draft={draft}
        onDraft={onDraft}
        onSaved={() => onDone(true)}
        onCancel={() => onDone(false)}
        announce={(kind, text) => kind === 'alert' && setAlert(text)}
      />
      <div role="alert" className="mt-2 text-sm text-state-error">
        {alert}
      </div>
    </div>
  );
}
