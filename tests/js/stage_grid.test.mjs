// node tests/js/stage_grid.test.mjs
import assert from 'node:assert/strict';
import { resolve, firstFree, resizeRect, moveRect, deriveNarrow, overlaps } from '../../lls/ui/static/stage-grid.js';

const L = [
  { id: 'a', type: 'section', x: 0, y: 0, w: 4, h: 3 }, { id: 'b', type: 'next', x: 4, y: 0, w: 3, h: 3 },
  { id: 'c', type: 'chord', x: 7, y: 0, w: 5, h: 3 }, { id: 'd', type: 'keys', x: 0, y: 3, w: 12, h: 4 },
];
// dragging a onto b pushes b (and anything below) down, never overlapping
let r = resolve(L.map((i) => i.id === 'a' ? { ...i, x: 4 } : i), 'a', 12);
assert.equal(overlaps(r), null); assert.deepEqual(r.find((i) => i.id === 'a'), { ...L[0], x: 4 });
assert.ok(r.find((i) => i.id === 'b').y >= 3);
// random drags/resizes never leave overlaps or leave the grid
let s = 1; const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647;
let cur = L;
for (let n = 0; n < 400; n++) {
  const it = cur[Math.floor(rnd() * cur.length)];
  const next = rnd() < .5 ? moveRect(it, Math.floor(rnd() * 9) - 4, Math.floor(rnd() * 7) - 3, 12)
    : resizeRect(it, ['n', 's', 'e', 'w', 'ne', 'nw', 'se', 'sw'][Math.floor(rnd() * 8)], Math.floor(rnd() * 7) - 3, Math.floor(rnd() * 7) - 3, 12, { w: 2, h: 1 });
  cur = resolve(cur.map((i) => i.id === it.id ? { ...i, ...next } : i), it.id, 12);
  assert.equal(overlaps(cur), null, 'overlap at step ' + n);
  for (const i of cur) { assert.ok(i.x >= 0 && i.x + i.w <= 12 && i.y >= 0 && i.w >= 1 && i.h >= 1, JSON.stringify(i)); }
}
// resize respects min and the grid edge, west/north handles keep the opposite edge fixed
assert.deepEqual(resizeRect({ x: 2, y: 2, w: 4, h: 3 }, 'e', 99, 0, 12, { w: 2, h: 1 }), { x: 2, y: 2, w: 10, h: 3 });
assert.deepEqual(resizeRect({ x: 2, y: 2, w: 4, h: 3 }, 'w', 5, 0, 12, { w: 2, h: 1 }), { x: 4, y: 2, w: 2, h: 3 });
assert.deepEqual(resizeRect({ x: 2, y: 2, w: 4, h: 3 }, 'n', 0, -9, 12, { w: 2, h: 1 }), { x: 2, y: 0, w: 4, h: 5 });
// firstFree and phone derivation
assert.deepEqual(firstFree(L, 4, 2, 12), { x: 0, y: 7 });
const nar = deriveNarrow(L, { keys: { w: 4, h: 3 } });
assert.equal(overlaps(nar), null); assert.ok(nar.every((i) => i.x + i.w <= 4));
assert.deepEqual(nar.map((i) => i.id), ['a', 'b', 'c', 'd'].filter((x) => nar.some((i) => i.id === x)));
assert.equal(nar.find((i) => i.id === 'd').w, 4);           // 12 wide -> full width on a phone
assert.equal(nar.find((i) => i.id === 'a').w, 2);           // 4 wide pairs up (so does a 5-wide)
console.log('stage grid: ok');
