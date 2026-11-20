// Added by agents-memory; see ragflow/UPSTREAM.md
// PDF previewer hook: merges annotation highlights, offers Annotate on a selection, and
// renders the panel. Without `workbenchUrl` it returns the upstream values unchanged.
import { useMemo, useState, type JSX } from 'react';
import { useTranslation } from 'react-i18next';
import type { IHighlight, ScaledPosition } from 'react-pdf-highlighter';
import { MAX_QUOTE, pdfLocator, toScaledPosition } from './anchor';
import { AnnotationPanel } from './annotation-panel';
import {
  useAmContext,
  useDocumentAnnotations,
  type AnnotationRow,
  type Draft,
} from './api';
import { newDraft, SelectionPopover } from './selection-popover';

type OnSelectionFinished = (
  position: ScaledPosition,
  content: { text?: string; image?: string },
  hideTipAndSelection: () => void,
  transformSelection: () => void,
) => JSX.Element | null;

const NONE: IHighlight[] = [];
const NO_UNRESOLVED: ReadonlySet<string> = new Set();
const off: OnSelectionFinished = () => null;

// Rect-less rows stay out of the layer; the panel lists them as "Page N".
function toHighlight(row: AnnotationRow): IHighlight[] {
  const position = toScaledPosition(row.locator ?? {});
  if (!position) return [];
  return [
    {
      id: 'am:' + row.annotation_id,
      position,
      content: { text: row.quote ?? '' },
      comment: { text: row.body ?? '', emoji: '' },
    },
  ];
}

const Guidance = ({ text }: { text: string }) => (
  <div
    role="alert"
    className="rounded-md border border-border-button bg-bg-base p-2 text-sm text-text-primary shadow-lg"
  >
    {text}
  </div>
);

export function useAmPdfAnnotations(
  url: string,
  base?: IHighlight[],
): {
  highlights: IHighlight[];
  onSelectionFinished: OnSelectionFinished;
  panel: JSX.Element | null;
  onReady: () => void;
} {
  const { t } = useTranslation();
  const ctx = useAmContext(url);
  const rows = useDocumentAnnotations(ctx).data;
  // The draft outlives the tip: a click-away unmounts it, the panel form restores it.
  const [draft, setDraft] = useState<Draft | null>(null);
  const [shown, setShown] = useState('');
  // PdfHighlighter re-renders its layers on every new highlights array and throws while its
  // viewer is still initializing (the chunk page, whose chunk highlights arrive during that
  // window, then shows "File error"); pass highlights only once the highlighter has called
  // scrollRef, which it does after the viewer exists.
  const [ready, setReady] = useState(false);
  const onReady = () => setReady(true);
  const highlights = useMemo(
    () => [...(base ?? []), ...(rows ?? []).flatMap(toHighlight)],
    [base, rows],
  );
  if (!ctx)
    return {
      highlights: base ?? NONE,
      onSelectionFinished: off,
      panel: null,
      onReady,
    };

  const onSelectionFinished: OnSelectionFinished = (
    position,
    content,
    hideTipAndSelection,
    transformSelection,
  ) => {
    if (content.image) return null;
    const locator = pdfLocator(position);
    if (!locator) return <Guidance text={t('amAnnotations.onePageOnly')} />;
    const quote = content.text ?? '';
    if (quote.length > MAX_QUOTE)
      return <Guidance text={t('amAnnotations.tooLong')} />;
    return (
      <SelectionPopover
        ctx={ctx}
        draft={newDraft(ctx, quote, locator)}
        onDraft={setDraft}
        onOpen={transformSelection}
        onDone={() => {
          setDraft(null);
          hideTipAndSelection();
        }}
      />
    );
  };

  const onShow = (row: AnnotationRow) => {
    const page = row.locator?.page;
    if (page === undefined) return;
    document
      .querySelector(`.page[data-page-number="${page}"]`)
      ?.scrollIntoView({ block: 'start' });
    setShown(t('amAnnotations.showingPage', { page }));
  };

  return {
    highlights: ready ? highlights : NONE,
    onReady,
    onSelectionFinished,
    panel: (
      <>
        <AnnotationPanel
          ctx={ctx}
          isPdf
          draft={draft}
          onDraft={setDraft}
          unresolvedIds={NO_UNRESOLVED}
          onShow={onShow}
        />
        <div aria-live="polite" className="sr-only">
          {shown}
        </div>
      </>
    ),
  };
}
