// Stage Deck grid maths: pure functions (no DOM), tested with `node tests/js/stage_grid.test.mjs`.
// A layout is a list of {id, type, x, y, w, h, opts} on a grid of `cols` columns (cells, not pixels).

export const WIDE_COLS = 12, NARROW_COLS = 4, MAX_ROWS = 40;

const hit = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

/** Make room for the pinned item (the one being dragged/resized): everything else keeps its place unless it collides,
 *  then moves down just far enough. Nothing is ever left overlapping, and nothing falls upward (gaps stay where you put them). */
export function resolve(items, pinnedId, cols) {
  const all = items.map((i) => ({ ...i }));
  const fit = (i) => { i.w = Math.max(1, Math.min(i.w, cols)); i.x = Math.max(0, Math.min(i.x, cols - i.w)); i.y = Math.max(0, i.y); };
  const pinned = all.find((i) => i.id === pinnedId);
  const placed = [];
  if (pinned) { fit(pinned); placed.push(pinned); }
  const rest = all.filter((i) => i !== pinned).sort((a, b) => a.y - b.y || a.x - b.x);
  for (const i of rest) {
    fit(i);
    let guard = 0;
    while (placed.some((p) => hit(i, p)) && guard++ < 400) i.y++;
    placed.push(i);
  }
  return all;
}

/** First free spot of size w×h, scanning rows top to bottom. */
export function firstFree(items, w, h, cols) {
  w = Math.min(w, cols);
  for (let y = 0; y < MAX_ROWS; y++)
    for (let x = 0; x + w <= cols; x++) {
      const r = { x, y, w, h };
      if (!items.some((i) => hit(r, i))) return { x, y };
    }
  return { x: 0, y: items.reduce((m, i) => Math.max(m, i.y + i.h), 0) };
}

/** New rect after dragging a resize handle `dir` (any of n/s/e/w, e.g. "se") by (dx, dy) cells. */
export function resizeRect(r0, dir, dx, dy, cols, min = { w: 1, h: 1 }, max = { w: cols, h: MAX_ROWS }) {
  let { x, y, w, h } = r0;
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  if (dir.includes('e')) w = clamp(r0.w + dx, min.w, Math.min(max.w, cols - r0.x));
  if (dir.includes('w')) { x = clamp(r0.x + dx, Math.max(0, r0.x + r0.w - max.w), r0.x + r0.w - min.w); w = r0.x + r0.w - x; }
  if (dir.includes('s')) h = clamp(r0.h + dy, min.h, max.h);
  if (dir.includes('n')) { y = clamp(r0.y + dy, Math.max(0, r0.y + r0.h - max.h), r0.y + r0.h - min.h); h = r0.y + r0.h - y; }
  return { x, y, w, h };
}

export function moveRect(r0, dx, dy, cols) {
  return { ...r0, x: Math.max(0, Math.min(cols - r0.w, r0.x + dx)), y: Math.max(0, r0.y + dy) };
}

/** Phone/narrow layout derived from the wide one: reading order, wide widgets go full width, the rest pair up. */
export function deriveNarrow(wide, mins = {}) {
  const src = [...wide].sort((a, b) => a.y - b.y || a.x - b.x);
  const out = [];
  for (const i of src) {
    const m = mins[i.type] || { w: 1, h: 1 };
    const full = i.w >= 6 || m.w > 2;
    const w = full ? NARROW_COLS : 2;
    const h = Math.max(m.h, Math.min(i.h, full ? 6 : 5));
    const spot = firstFree(out, w, h, NARROW_COLS);
    out.push({ ...i, w, h, x: spot.x, y: spot.y });
  }
  return out;
}

export function overlaps(items) {
  for (let a = 0; a < items.length; a++) for (let b = a + 1; b < items.length; b++) if (hit(items[a], items[b])) return [items[a].id, items[b].id];
  return null;
}

/** Pixel rect of a cell rect. */
export function cellPx(r, cw, rh, gap) {
  return { left: gap + r.x * (cw + gap), top: gap + r.y * (rh + gap), width: r.w * cw + (r.w - 1) * gap, height: r.h * rh + (r.h - 1) * gap };
}

/** Which cell a pixel offset falls in (for drag deltas): rounds to the nearest whole cell step. */
export const cellDelta = (px, size, gap) => Math.round(px / (size + gap));

export const uid = (p = 'w') => p + Math.random().toString(36).slice(2, 8);
