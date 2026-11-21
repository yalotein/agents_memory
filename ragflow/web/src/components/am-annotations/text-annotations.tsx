// Added by agents-memory; see ragflow/UPSTREAM.md
// Text and Markdown previewer wrapper: Annotate on a selection, quote-anchored CSS
// highlights, and the panel. Without `workbenchUrl` it renders the children unwrapped.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import {
  MAX_QUOTE,
  offsetsFromRange,
  rangeFromOffsets,
  resolveTextAnchor,
} from "./anchor";
import { AnnotationPanel } from "./annotation-panel";
import {
  useAmContext,
  useDocumentAnnotations,
  type AnnotationRow,
  type Draft,
} from "./api";
import { newDraft, SelectionPopover } from "./selection-popover";

type Sel = {
  quote: string;
  start: number;
  end: number;
  top: number;
  left: number;
};
const NONE: ReadonlySet<string> = new Set();

export function AmTextAnnotations(props: { url: string; children: ReactNode }) {
  const { url, children } = props;
  const { t } = useTranslation();
  const ctx = useAmContext(url);
  const rows = useDocumentAnnotations(ctx).data;
  const textRoot = useRef<HTMLDivElement>(null);
  const ranges = useRef(new Map<string, Range>());
  const [unresolved, setUnresolved] = useState(NONE);
  // The draft outlives the popover: the panel form restores it.
  const [draft, setDraft] = useState<Draft | null>(null);
  const [sel, setSel] = useState<Sel | null>(null);
  const enabled = !!ctx;

  // Records the last non-collapsed selection inside the text; others are ignored.
  const record = () => {
    const root = textRoot.current;
    const s = window.getSelection();
    if (!root || !s || s.isCollapsed || !s.rangeCount) return;
    const range = s.getRangeAt(0);
    const o = offsetsFromRange(root, range);
    if (!o) return;
    const box = range.getBoundingClientRect?.(); // absent in jsdom
    const wrap = root.parentElement!.getBoundingClientRect();
    setSel({
      quote: range.toString(),
      ...o,
      top: box ? box.bottom - wrap.top : 0,
      left: box ? box.left - wrap.left : 0,
    });
  };

  useEffect(() => {
    if (!enabled) return;
    document.addEventListener("selectionchange", record);
    return () => document.removeEventListener("selectionchange", record);
  }, [enabled]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const root = textRoot.current;
    const text = root?.textContent ?? "";
    const found = new Map<string, Range>();
    const lost = new Set<string>();
    // Nothing resolves (or is reported lost) until the text is present.
    if (root && text) {
      for (const row of rows ?? []) {
        const at = resolveTextAnchor(text, {
          quote: row.quote,
          ...row.locator,
        });
        const range = at && rangeFromOffsets(root, at.start, at.end);
        if (range) found.set(row.annotation_id, range);
        else lost.add(row.annotation_id);
      }
    }
    ranges.current = found;
    setUnresolved(lost.size ? lost : NONE);
    if (!("highlights" in CSS) || !found.size) return;
    // shortcut: one global highlight name; use per-instance names if two text previewers ever mount together
    CSS.highlights.set("am-annotation", new Highlight(...found.values()));
    return () => {
      CSS.highlights.delete("am-annotation");
    };
  }, [rows, children, enabled]);

  if (!ctx) return <>{children}</>;

  const done = () => {
    setSel(null);
    setDraft(null);
    window.getSelection()?.removeAllRanges();
  };
  const onShow = (row: AnnotationRow) =>
    ranges.current
      .get(row.annotation_id)
      ?.startContainer.parentElement?.scrollIntoView({ block: "center" });

  const popover = sel && (
    <div
      className="absolute z-10"
      style={{ top: sel.top, left: sel.left }}
      key={`${sel.start}:${sel.end}`}
    >
      {sel.quote.length > MAX_QUOTE ? (
        <div
          role="alert"
          className="rounded-md border border-border-button bg-bg-base p-2 text-sm text-text-primary shadow-lg"
        >
          {t("amAnnotations.tooLong")}
        </div>
      ) : (
        <SelectionPopover
          ctx={ctx}
          draft={newDraft(ctx, sel.quote, {
            start_offset: sel.start,
            end_offset: sel.end,
          })}
          onDraft={setDraft}
          onDone={done}
        />
      )}
    </div>
  );

  return (
    <div className="relative">
      <div ref={textRoot} onMouseUp={record} onKeyUp={record}>
        {children}
      </div>
      {popover}
      <AnnotationPanel
        ctx={ctx}
        isPdf={false}
        draft={draft}
        onDraft={setDraft}
        unresolvedIds={unresolved}
        onShow={onShow}
      />
    </div>
  );
}
