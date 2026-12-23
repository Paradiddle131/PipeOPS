import { expect, test } from 'vitest';
import type { View } from '../../src/graph/types.ts';
import { platformView } from '../../src/graph/views.ts';
import { walk, type Came } from '../../src/graph/walk.ts';
import { example, graph, room } from './helpers.ts';

const shop = graph(
  [
    { id: 'orders', stage: 'staging' },
    { id: 'returns', stage: 'staging' },
    { id: 'sales', stage: 'intermediate' },
    { id: 'costs', stage: 'intermediate' },
    { id: 'revenue', stage: 'mart' },
    { id: 'alone', stage: 'mart' },
  ],
  ['orders>sales', 'orders>revenue', 'returns>sales', 'returns>costs'],
);
/** Where some keys lead, from table to table. */
function press(view: View, start: string, ...keys: string[]) {
  let [at, came]: [number, Came | null] = [view.byKey.get(start)!, null];
  return keys.map((key) => {
    const next = walk(view, at, `Arrow${key}`, false, came);
    if (next) [at, came] = [next.to.index, next.came];
    return view.tiles[at].key;
  });
}

test('up and down go through all that read from a table, also in other layers', () => {
  expect(press(shop, 'orders', 'Right', 'Down', 'Down', 'Up')).toEqual([
    'sales',
    'revenue',
    'sales',
    'revenue',
  ]);
  expect(press(shop, 'sales', 'Left', 'Down')).toEqual(['orders', 'returns']);
});

test('turning round leads back, and from there to what else is on that side', () => {
  expect(press(shop, 'returns', 'Right', 'Down', 'Left', 'Right')).toEqual([
    'sales',
    'costs',
    'returns',
    'costs',
  ]);
});

test('without a neighbour in common they go through the layer', () => {
  expect(press(shop, 'revenue', 'Down', 'Down', 'Right')).toEqual(['alone', 'revenue', 'revenue']);
});

test.each(['pplk8s', 'made-up-130', 'made-up-700'])('every link of %s can be walked both ways', (id) => {
  const view = platformView(example(id), room(8), false);
  for (const tile of view.tiles)
    for (const [key, way] of [
      ['Right', 'out'],
      ['Left', 'in'],
    ] as const) {
      const all = new Set(tile[way].map((i) => view.tiles[i].key));
      const met = press(view, tile.key, key, ...Array(Math.max(0, all.size - 1)).fill('Down'));
      if (all.size) expect(new Set(met)).toEqual(all);
    }
});

test.each(['pplk8s', 'made-up-130', 'made-up-700'])('no table of %s is out of reach', (id) => {
  const view = platformView(example(id), room(8), false);
  const start = walk(view, null, 'ArrowRight', false, null)!;
  const states = new Map([['', start]]);
  for (const { to, came } of states.values())
    for (const key of ['ArrowRight', 'ArrowLeft', 'ArrowUp', 'ArrowDown']) {
      const next = walk(view, to.index, key, false, came);
      if (next) states.set(`${next.to.key} ${next.came?.from} ${next.came?.way}`, next);
    }
  expect(new Set([...states.values()].map((s) => s.to.key)).size).toBe(view.tiles.length);
});
