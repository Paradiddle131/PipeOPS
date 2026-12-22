import { expect, test } from 'vitest';
import type { View } from '../../src/graph/types.ts';
import { journey } from '../../src/trace/journey.ts';
import { pastId, readPast, versions } from '../../src/trace/past.ts';
import type { Run, Visit } from '../../src/trace/types.ts';
import { graph } from './helpers.ts';

const map = (links: string[], views: string[] = []) =>
  graph(
    [...new Set(links.flatMap((l) => l.split('>')))].map((id) => ({
      id,
      stage: 'mart' as const,
      materialized: views.includes(id) ? 'view' : 'table',
    })),
    links,
  );

const at = (day: number, minute: number) => Date.UTC(2026, 11, day, 6, minute);

/** `orders:1-2` was written from minute 1 to 2; `orders:blocked` was not. */
function run(name: string, day: number, ...tables: string[]): Run {
  const visits = tables.map((text): [string, Visit] => {
    const [node, when] = text.split(':');
    const [start, end] = when.split('-').map((m) => at(day, Number(m)));
    const times = when.includes('-') ? { status: 'ok', start, end } : { status: when };
    return [node, { node, span: `${node}-${day}`, ...times } as Visit];
  });
  return { id: `${name}-${day}`, name, status: 'ok', start: at(day, 0), visits: new Map(visits) } as Run;
}

const told = (all: View, runs: Run[], node: string, now = at(23, 0)) => {
  const { steps, oldest } = journey(all, runs, node, now);
  return {
    steps: steps.map((s) => [s.node, s.write?.run.id, s.missed?.status].filter(Boolean).join(' ')),
    oldest: oldest === undefined ? undefined : steps[oldest].node,
  };
};

const shop = map(['db>orders', 'orders>sales', 'weather>sales', 'sales>board']);

test('a table leads back through every run that fed it, each at the moment it was read', () => {
  const runs = [
    run('weather', 20, 'weather:1-2'),
    run('shop', 21, 'orders:1-2', 'sales:3-4'),
    run('late', 21, 'orders:8-9'),
  ];
  expect(told(shop, runs, 'board')).toEqual({
    steps: ['board', 'sales shop-21', 'weather weather-20', 'orders shop-21', 'db'],
    oldest: 'weather',
  });
});

test('after a failure the table still holds the last good run, and says what was missed', () => {
  const runs = [run('shop', 21, 'orders:1-2', 'sales:3-4'), run('shop', 22, 'orders:1-2', 'sales:blocked')];
  expect(told(shop, runs, 'sales').steps).toEqual([
    'sales shop-21 blocked',
    'weather',
    'orders shop-21',
    'db',
  ]);
});

test('a view passes on what its parents hold when it is read', () => {
  const graph = map(['raw>view', 'view>sales'], ['view']);
  const runs = [
    run('build', 20, 'raw:1-2', 'view:3-4'),
    run('load', 21, 'raw:1-2'),
    run('mart', 21, 'sales:5-6'),
  ];
  expect(told(graph, runs, 'sales').steps).toEqual(['sales mart-21', 'view build-20', 'raw load-21']);
});

test('one table read at two moments is two steps', () => {
  const graph = map(['raw>early', 'raw>late', 'early>board', 'late>board']);
  const runs = [
    run('load', 20, 'raw:1-2'),
    run('a', 20, 'early:3-4'),
    run('load', 21, 'raw:1-2'),
    run('b', 21, 'late:3-4'),
  ];
  const raw = told(graph, runs, 'board').steps.filter((s) => s.startsWith('raw'));
  expect(raw.sort()).toEqual(['raw load-20', 'raw load-21']);
});

test('tables that feed each other end the walk', () => {
  const runs = [run('a', 20, 'one:1-2', 'two:3-4')];
  expect(told(map(['one>two', 'two>one']), runs, 'two').steps).toHaveLength(2);
});

test('newer data that came after a table read is named, also behind a view', () => {
  const views = map(['orders>clean', 'clean>sales', 'sales>board'], ['clean']);
  const runs = [run('shop', 21, 'orders:1-2', 'clean:2-3', 'sales:3-4'), run('late', 21, 'orders:8-9')];
  const { steps } = journey(views, runs, 'board', at(23, 0));
  expect(steps.map((s) => [s.node, s.newer?.run.id, s.newer?.node])).toEqual([
    ['board', undefined, undefined],
    ['sales', 'late-21', 'orders'],
    ['clean', undefined, undefined],
    ['orders', undefined, undefined],
  ]);
});

test('the runs behind a table open as one trace, with what came later apart', () => {
  const runs = [run('shop', 21, 'orders:1-2', 'sales:3-4'), run('late', 21, 'orders:8-9')];
  const { run: open, root, byId, behind } = readPast(shop, runs, pastId('board'))!;
  expect(root.children.map((task) => task.children.map((s) => [s.writes[0], !!s.later]))).toEqual([
    [
      ['sales', false],
      ['orders', false],
    ],
    [],
    [['orders', true]],
  ]);
  expect(open.past).toMatchObject({ asOf: at(21, 1), runs: 1, behind: { node: 'sales', by: 'orders' } });
  expect([...open.visits.keys()]).toEqual(['sales', 'orders', 'board']);
  expect(byId.get('shown')!.after.map((l) => l.span)).toEqual(['shop-21/sales-21']);
  expect([...behind]).toEqual([['sales', 'orders']]);
});

test('an earlier version of a table opens as it was then', () => {
  const runs = [run('shop', 20, 'orders:1-2', 'sales:3-4'), run('shop', 21, 'orders:1-2', 'sales:3-4')];
  expect(versions(shop, runs, 'sales').map((v) => v.id)).toEqual(['of:sales', 'of:sales@shop-20']);
  const { run: open } = readPast(shop, runs, 'of:sales@shop-20')!;
  expect(open.past).toMatchObject({ asOf: at(20, 1), behind: undefined });
  expect(readPast(shop, runs, 'of:sales@gone')).toBeNull();
  expect(readPast(shop, [], 'of:sales')).toBeNull();
});
