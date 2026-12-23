import { expect, test } from 'vitest';
import { ownOf } from '../../src/changes/Last.tsx';
import type { Change, Changed } from '../../src/changes/types.ts';
import { withAdded } from '../../src/changes/added.ts';
import { withChanges } from '../../src/changes/useChanges.ts';
import { doing, firstWith, harms, sayRule, settle, titleOf } from '../../src/changes/words.ts';
import { choices, narrow } from '../../src/graph/filter.ts';
import type { Run } from '../../src/trace/types.ts';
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

test('a link to a pull request still finds it once it is merged, and one to an unknown change is dropped', () => {
  const landed = [change('a1b2', '2026-01-03T00:00:00Z', { number: 7 })];
  const rule = (value: string) => ({ field: 'change' as const, value });
  expect(settle([rule('pull-7')], landed)).toEqual({ rules: [rule('a1b2')], gone: false });
  expect(settle([rule('pull-8')], landed)).toEqual({ rules: [], gone: true });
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

test('the first run of a table with new code is marked, also when another pipeline ran the change first', () => {
  const run = (id: string, hour: number, ...nodes: string[]) => {
    const start = Date.parse(`2026-01-02T0${hour}:00:00Z`);
    return { id, visits: new Map(nodes.map((n) => [n, { start }])) } as unknown as Run;
  };
  const runs = [run('late', 5, 'a'), run('next', 4, 'a'), run('first', 3, 'b'), run('old', 1, 'a', 'b')];
  const used = (id: string, how: 'query' | 'config'): Changed => ({
    change: change(id, '', { first_run: { trace: 'first', at: '2026-01-02T03:00:00Z', sure: 'known' } }),
    touch: { node: 'a', how, sure: 'known' },
  });
  const first = firstWith('a', [used('new', 'query'), used('tests', 'config')], runs);
  expect([...first].map(([id, list]) => [id, list.map((c) => c.id)])).toEqual([['next', ['new']]]);
});

test('new tables come next to what they read, and what they read is on the map with them', () => {
  const adds: Change['adds'] = [
    { name: 'fines', stage: 'mart', reads: [], after: ['late'] },
    { name: 'late', stage: 'staging', reads: ['orders'] },
  ];
  const only = change('only', '2026-01-04T00:00:00Z', { state: 'open', adds });
  const all = withChanges(shop, [only], []);
  const left = withAdded(narrow(all, [{ field: 'change', value: 'only' }]), only);
  const names = left.tiles.map((t) => t.name);
  expect(names).toEqual(['orders', 'fines', 'late']);
  expect(left.links.map((l) => `${names[l.from]}>${names[l.to]}`).sort()).toEqual([
    'late>fines',
    'orders>late',
  ]);
  expect(left.tiles[1].turned?.added).toBe(true);
});

test('a column that goes says so on its table until a run has used the change', () => {
  const turn = { node: 'orders', column: 'price', is: 'gone' as const, grows: 'fails' as const };
  const one = (more: Partial<Change>) => change('drop', '2026-01-03T00:00:00Z', { columns: [turn], ...more });
  const all = graph([{ id: 'orders', stage: 'raw' }], []);
  const on = (c: Change) => withChanges(all, [c], []).tiles[0].turning?.map((t) => t.turn.column);
  const used = { first_run: { trace: 'r', at: '2026-01-04T00:00:00Z', sure: 'known' as const } };
  expect(on(one({ state: 'open' }))).toEqual(['price']);
  expect(on(one({ not_yet: true }))).toEqual(['price']);
  expect(on(one(used))).toBeUndefined();
  expect(on(one({ ...used, columns: [{ ...turn, not_yet: true }] }))).toEqual(['price']);
  expect(harms(one({ state: 'open' }), (n) => n)).toHaveLength(1);
  expect(harms(one(used), (n) => n)).toHaveLength(0);
  const touch = { node: 'orders', how: 'query' as const, sure: 'known' as const, columns: ['price', 'tax'] };
  expect(doing(touch, one({}))).toEqual(['Its query changes', 'price goes away', 'tax']);
});

test('a change says which metrics it counts in another way, and which are new', () => {
  const touch = { node: 'agent', how: 'metric', sure: 'known', columns: ['Orders'] } as const;
  const columns = [{ node: 'agent', column: 'Signups', is: 'new' }] as const;
  const change = { id: '1', state: 'merged', at: '2026-01-01T00:00:00Z', columns: [...columns] } as const;
  expect(doing({ ...touch, columns: ['Orders'] }, { ...change, columns: [...columns] })).toEqual([
    'Its metrics change',
    'Signups is new',
    'Counted in another way: Orders',
  ]);
});
