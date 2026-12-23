import { expect, test } from 'vitest';
import { ownOf } from '../../src/changes/Last.tsx';
import type { Change, Changed } from '../../src/changes/types.ts';
import { withChanges } from '../../src/changes/useChanges.ts';
import { doing, sayRule, titleOf } from '../../src/changes/words.ts';
import { choices, narrow } from '../../src/graph/filter.ts';
import { graph } from './helpers.ts';

const change = (id: string, at: string, more: Partial<Change> = {}): Change => ({
  id,
  state: 'merged',
  at,
  title: `fix(sales): ${id}`,
  ...more,
});
const changes = [
  change('new', '2026-01-03T00:00:00Z', {
    state: 'open',
    number: 7,
    touches: [{ node: 'orders', how: 'query', sure: 'known', columns: ['price'] }],
    breaks: [{ node: 'sales', from: 'orders', column: 'price' }],
    reaches: ['sales', 'report'],
  }),
  change('old', '2026-01-01T00:00:00Z', {
    touches: [{ node: 'people', how: 'macro', sure: 'likely', via: 'clean' }],
  }),
];
const shop = withChanges(
  graph(
    [
      { id: 'orders', stage: 'raw' },
      { id: 'people', stage: 'raw' },
      { id: 'sales', stage: 'mart' },
      { id: 'report', stage: 'mart' },
    ],
    ['orders>sales', 'people>sales', 'sales>report'],
  ),
  changes,
  [],
);
const on = (key: string) => shop.tiles.find((t) => t.key === key)!.changes;

test('a change is on what it touches, what it breaks and what it reaches, once each', () => {
  expect(on('orders')).toMatchObject([{ change: { id: 'new' }, touch: { how: 'query' } }]);
  expect(on('sales')).toMatchObject([{ change: { id: 'new' }, breaks: 'price' }]);
  expect(on('report')).toHaveLength(1);
  expect(on('report')![0].touch).toBeUndefined();
});

test('choosing a change leaves its tables, and the newest is offered first', () => {
  const left = narrow(shop, [{ field: 'change', value: 'new' }]).tiles.map((t) => t.key);
  expect(left).toEqual(['orders', 'sales', 'report']);
  expect(choices(shop, [], 'change').map((c) => c.rule.value)).toEqual(['new', 'old']);
});

test('a change is called by its number and title', () => {
  expect(sayRule({ field: 'change', value: 'new' }, shop)).toBe('#7 New');
  expect(titleOf(change('x', '', { title: 'feat!: drop it' }))).toBe('Drop it');
  expect(titleOf(change('x', '', { title: undefined }))).toMatch(/may not see/);
});

test('a guess about a change says so', () => {
  expect(doing({ node: 'a', how: 'query', sure: 'known', columns: ['b', '*'] })).toEqual([
    'Its query changes',
    'b',
    'It can have other rows',
  ]);
  expect(doing({ node: 'a', how: 'macro', sure: 'likely', via: 'clean' }).at(-1)).toMatch(/may still/);
});

test('of the changes to one table, what breaks it comes first and what leaves its data alone last', () => {
  const by = (id: string, how: 'query' | 'config' | null, breaks?: string): Changed => ({
    change: change(id, ''),
    touch: how ? { node: 'a', how, sure: 'known' } : undefined,
    breaks,
  });
  const own = ownOf([
    by('tests', 'config'),
    by('new', 'query'),
    by('far', null),
    by('bad', null, 'b'),
    by('old', 'query'),
  ]);
  expect(own.map((c) => c.change.id)).toEqual(['bad', 'new', 'old', 'tests']);
});
