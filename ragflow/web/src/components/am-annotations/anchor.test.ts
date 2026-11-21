// Added by agents-memory; see ragflow/UPSTREAM.md
import { documentIdFromPreviewUrl, MAX_RECTS, offsetsFromRange, pdfLocator, rangeFromOffsets,
  resolveTextAnchor, toScaledPosition } from './anchor';
const S = (x1: number, y1: number, x2: number, y2: number, pageNumber = 1) =>
  ({ x1, y1, x2, y2, width: 600, height: 800, pageNumber });

test('pdf rects are normalized, clamped, and carry no offsets', () => {
  const loc = pdfLocator({ pageNumber: 1, boundingRect: S(60, 80, 650, 100), rects: [S(60, 80, 300, 100), S(590, 0, 650, 10)] });
  expect(loc).toEqual({ page: 1, rects: [{ x: 0.1, y: 0.1, width: 0.4, height: 0.025 },
                                         { x: 590 / 600, y: 0, width: 10 / 600, height: 10 / 800 }] });
  expect(loc).not.toHaveProperty('start_offset');
});
test('a selection spanning pages is refused', () => {
  expect(pdfLocator({ pageNumber: 1, boundingRect: S(0, 0, 10, 10), rects: [S(0, 0, 10, 10, 1), S(0, 0, 10, 10, 2)] })).toBeNull();
});
test('zero-size rects drop and more than 50 collapse to the bounding rect', () => {
  const many = Array.from({ length: MAX_RECTS + 1 }, (_, i) => S(0, i, 60, i + 8));
  expect(pdfLocator({ pageNumber: 1, boundingRect: S(0, 0, 60, 58), rects: many })!.rects).toEqual([{ x: 0, y: 0, width: 0.1, height: 58 / 800 }]);
  expect(pdfLocator({ pageNumber: 1, boundingRect: S(5, 5, 5, 9), rects: [S(5, 5, 5, 9)] })!.rects).toEqual([]);
});
test('stored rects round-trip to a unit-size ScaledPosition', () => {
  const pos = toScaledPosition({ page: 2, rects: [{ x: 0.1, y: 0.2, width: 0.3, height: 0.05 }] })!;
  expect(pos.pageNumber).toBe(2);
  expect(pos.rects[0]).toMatchObject({ x1: 0.1, y1: 0.2, x2: 0.4, y2: 0.25, width: 1, height: 1, pageNumber: 2 });
  expect(toScaledPosition({ page: 2 })).toBeNull();
});
test('quote wins over drifted offsets and picks the nearest occurrence', () => {
  expect(resolveTextAnchor('alpha beta gamma beta', { quote: 'beta', start_offset: 17, end_offset: 21 })).toEqual({ start: 17, end: 21 });
  expect(resolveTextAnchor('xx alpha beta gamma beta', { quote: 'beta', start_offset: 6, end_offset: 10 })).toEqual({ start: 9, end: 13 });
  expect(resolveTextAnchor('alpha', { quote: 'delta', start_offset: 0, end_offset: 5 })).toBeNull();
  expect(resolveTextAnchor('alpha', { start_offset: 0, end_offset: 5 })).toEqual({ start: 0, end: 5 });
  expect(resolveTextAnchor('alpha', { start_offset: 2, end_offset: 9 })).toBeNull();
});
test('offsets are UTF-16 units', () => {
  expect(resolveTextAnchor('\u{1D7D8} note', { quote: 'note' })).toEqual({ start: 3, end: 7 });
});
test('DOM offsets round-trip across text nodes', () => {
  const root = document.createElement('div'); root.innerHTML = '<p>alpha <b>beta</b></p><p> gamma</p>';
  const r = rangeFromOffsets(root, 6, 16)!;
  expect(r.toString()).toBe('beta gamma'); expect(offsetsFromRange(root, r)).toEqual({ start: 6, end: 16 });
});
test('only RAGFlow document preview URLs enable the feature', () => {
  expect(documentIdFromPreviewUrl('/api/v1/documents/abc/preview')).toBe('abc');
  expect(documentIdFromPreviewUrl('/api/v1/files/abc')).toBeNull();
  expect(documentIdFromPreviewUrl('/api/v1/documents/abc/preview?x=1')).toBeNull();
});
