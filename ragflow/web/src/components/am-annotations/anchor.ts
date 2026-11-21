// Added by agents-memory; see ragflow/UPSTREAM.md
// Pure locator math for viewer annotations: PDF rects <-> stored locators, and text
// offsets (UTF-16 units) re-anchored by quote when the document text drifts.
import type { Scaled, ScaledPosition } from 'react-pdf-highlighter';

export type Rect = { x: number; y: number; width: number; height: number };
export type Locator = {
  page?: number;
  start_offset?: number;
  end_offset?: number;
  rects?: Rect[];
};
export const MAX_QUOTE = 8000; // UTF-16 units; stricter than the server's code-point limit
export const MAX_RECTS = 50; // the server's limit

const PREVIEW_URL = /^\/api\/v1\/documents\/([^/?#]+)\/preview$/;

export function documentIdFromPreviewUrl(url: string): string | null {
  return PREVIEW_URL.exec(url)?.[1] ?? null;
}

const clamp = (v: number, max: number) => Math.min(Math.max(v, 0), max);

// Clamp in page pixels, then divide, so x + width <= 1 and exact fractions stay exact.
function normalize(s: Scaled): Rect {
  const x1 = clamp(s.x1, s.width);
  const y1 = clamp(s.y1, s.height);
  return {
    x: x1 / s.width,
    y: y1 / s.height,
    width: (clamp(s.x2, s.width) - x1) / s.width,
    height: (clamp(s.y2, s.height) - y1) / s.height,
  };
}

// NaN (a zero-size page) fails the comparison and drops too.
const hasArea = (r: Rect) => r.width > 0 && r.height > 0;

export function pdfLocator(
  pos: ScaledPosition,
): { page: number; rects: Rect[] } | null {
  const page = pos.pageNumber;
  if (pos.rects.some((r) => (r.pageNumber ?? page) !== page)) return null;
  let rects = pos.rects.map(normalize).filter(hasArea);
  // shortcut: one bounding rect above 50 rects; store per-line rects if long PDF quotes need them
  if (rects.length > MAX_RECTS) rects = [normalize(pos.boundingRect)];
  return { page, rects };
}

export function toScaledPosition(loc: Locator): ScaledPosition | null {
  if (loc.page === undefined || !loc.rects?.length) return null;
  const pageNumber = loc.page;
  // Unit-size rects: react-pdf-highlighter scales them exactly (dist/lib/coordinates.js).
  const unit = { width: 1, height: 1, pageNumber };
  const rects: Scaled[] = loc.rects.map((r) => ({
    x1: r.x,
    y1: r.y,
    x2: r.x + r.width,
    y2: r.y + r.height,
    ...unit,
  }));
  const boundingRect: Scaled = {
    x1: Math.min(...rects.map((r) => r.x1)),
    y1: Math.min(...rects.map((r) => r.y1)),
    x2: Math.max(...rects.map((r) => r.x2)),
    y2: Math.max(...rects.map((r) => r.y2)),
    ...unit,
  };
  return { pageNumber, boundingRect, rects };
}

export function resolveTextAnchor(
  text: string,
  a: { quote?: string | null; start_offset?: number; end_offset?: number },
): { start: number; end: number } | null {
  const { quote, start_offset: s, end_offset: e } = a;
  const inBounds =
    s !== undefined && e !== undefined && s >= 0 && s < e && e <= text.length;
  if (!quote) return inBounds ? { start: s!, end: e! } : null;
  if (inBounds && text.slice(s, e) === quote) return { start: s!, end: e! };
  let best = -1;
  for (let i = text.indexOf(quote); i !== -1; i = text.indexOf(quote, i + 1)) {
    if (best === -1 || Math.abs(i - s!) < Math.abs(best - s!)) best = i;
    if (s === undefined || i >= s) break; // later occurrences are only farther away
  }
  return best === -1 ? null : { start: best, end: best + quote.length };
}

export function offsetsFromRange(
  root: Node,
  range: Range,
): { start: number; end: number } | null {
  if (!root.contains(range.startContainer) || !root.contains(range.endContainer)) {
    return null;
  }
  const before = (root.ownerDocument ?? document).createRange();
  before.setStart(root, 0);
  before.setEnd(range.startContainer, range.startOffset);
  const start = before.toString().length;
  return { start, end: start + range.toString().length };
}

export function rangeFromOffsets(
  root: Node,
  start: number,
  end: number,
): Range | null {
  if (start < 0 || end < start) return null;
  const doc = root.ownerDocument ?? document;
  const walker = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const range = doc.createRange();
  let pos = 0;
  let started = false;
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const len = (n as Text).data.length;
    if (!started && start <= pos + len) {
      range.setStart(n, start - pos);
      started = true;
    }
    if (started && end <= pos + len) {
      range.setEnd(n, end - pos);
      return range;
    }
    pos += len;
  }
  return null;
}
