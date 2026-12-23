import { expect, test } from 'vitest';
import { groupsFor, ORDERS, regroup, SORTS, sortsFor } from '../../src/graph/arrange.ts';
import { layout } from '../../src/canvas/layout.ts';
import { platformView } from '../../src/graph/views.ts';
import { example, graph, room } from './helpers.ts';

const all = example('made-up-700');

test('each order puts the highest first in every group, and what is not known last', () => {
  for (const sort of SORTS) {
    const { value } = ORDERS[sort];
    const view = platformView(all, room(8, { order: ORDERS[sort] }));
    const shown = view.tiles.filter((t) => !t.more);
    for (const cell of new Set(shown.map((t) => t.cell))) {
      const tiles = shown.filter((t) => t.cell === cell);
      const found = tiles.map((t) => value(t) ?? -Infinity);
      expect(found, `${sort} in ${cell}`).toEqual([...found].sort((a, b) => b - a));
      const best = all.tiles
        .filter((t) => `${t.domain}|${t.stage}` === cell)
        .map((t) => value(t) ?? -Infinity);
      expect(found[0]).toBe(best.reduce((a, b) => Math.max(a, b)));
      for (const t of tiles) expect(!!t.say).toBe(value(t) !== undefined);
    }
  }
});

test('an order that hardly tells tables apart is not offered', () => {
  const small = graph(
    [
      { id: 'a', stage: 'raw' },
      { id: 'b', stage: 'mart' },
    ],
    ['a>b'],
  );
  expect(sortsFor(small)).toEqual(['read']);
  const alike = { ...small, tiles: small.tiles.map((t) => ({ ...t, feeds: 1 })) };
  expect(sortsFor(alike)).toEqual([]);
  expect(sortsFor(alike, 'read')).toEqual(['read']);
});

test('a way to group that makes one group is not offered, unless it is on', () => {
  const alike = {
    ...all,
    tiles: all.tiles.map((t) => ({ ...t, node: { ...t.node!, sensitivity: 'secret' } })),
  };
  expect(groupsFor(all, 'domain')).toEqual(['domain', 'owner', 'level']);
  expect(groupsFor(alike as typeof all, 'domain')).toEqual(['domain', 'owner']);
  expect(groupsFor(alike as typeof all, 'level')).toEqual(['domain', 'owner', 'level']);
});

test('lanes can stand for owners or labels, and keep every table', () => {
  const lanes = (by: 'owner' | 'level') => {
    const view = platformView(regroup(all, by), room(8), true);
    const count = view.tiles.reduce((n, t) => n + (t.more ? t.more.keys.length : 1), 0);
    expect(count).toBe(all.tiles.length);
    return [view.kind, new Set(view.tiles.map((t) => t.domain)).size];
  };
  expect(lanes('owner')).toEqual(['lanes', new Set(all.tiles.map((t) => t.node!.owner)).size]);
  expect(lanes('level')[0]).toBe('lanes');
});

test('labels go from the least to the most strict', () => {
  const some = regroup(example('made-up-700'), 'level');
  const { lanes } = layout(platformView(some, room(4), true), { width: 1290, height: 690 });
  expect(lanes.map((l) => l.domain)).toEqual(['Internal', 'Confidential', 'Secret']);
});
