import { expect, test } from 'vitest';
import { passes } from '../../src/graph/filter.ts';
import type { Gap, OddRows } from '../../src/trace/types.ts';
import { instead } from '../../src/panels/icons.ts';
import { holding, lacks, looked, marked } from '../../src/trace/carried.ts';
import { isIn, looks } from '../../src/trace/words.ts';
import { graph } from './helpers.ts';

const gap: Gap = { pipeline: 'shop', every: 'day', due: [1, 2, 3, 4], lacks: new Set([2, 3]) };
const empty: OddRows = { node: 'stock', trace: 'run', rows: 0, usual: 9, since: '2026-01-01T00:00:00Z' };
const columns = ['day', 'sales', 'returns'].map((name) => ({ name }));

/** Returns lack two days, stock is empty, and a test warns about orders. */
const view = graph(
  [
    { id: 'returns', stage: 'raw' },
    { id: 'stock', stage: 'raw' },
    { id: 'orders', stage: 'raw', tests_run: 2, tests_warned: 1 },
    { id: 'daily', stage: 'mart', columns },
    { id: 'levels', stage: 'mart', columns },
    { id: 'report', stage: 'output' },
    { id: 'file', stage: 'output' },
    { id: 'agent', stage: 'output' },
    {
      id: 'board',
      stage: 'output',
      parts: [
        { name: 'Sales', tables: ['orders'] },
        { name: 'Back', tables: ['daily'] },
      ],
    },
  ],
  [
    'returns>daily',
    'orders>daily',
    'stock>levels',
    'daily>report',
    'orders>file',
    'daily>agent',
    'levels>agent',
  ].concat(['orders>agent', 'orders>board', 'daily>board']),
  {
    gaps: new Map([['returns', gap]]),
    odd: new Map([['stock', empty]]),
    carried: new Map([
      [
        'daily',
        [
          { node: 'daily', from: 'orders' },
          { node: 'daily', from: 'returns', columns: ['returns'] },
        ],
      ],
      ['levels', [{ node: 'levels', from: 'stock' }]],
      ['report', [{ node: 'report', from: 'returns' }]],
      ['file', [{ node: 'file', from: 'orders' }]],
      ['agent', ['stock', 'returns'].map((from) => ({ node: 'agent', from }))],
      ['board', [{ node: 'board', from: 'returns' }]],
    ]),
  },
);
const tile = (name: string) => view.tiles.find((t) => t.key === name)!;
const said = (name: string) => holding(lacks(tile(name))!);

test('a table says in which of its columns something is wrong', () => {
  expect(said('daily')).toBe('2 days missing in 1 of 3 columns');
  expect(said('levels')).toBe('Built on an empty table');
});

test('a report nobody knows more about shows the columns of the one table it reads', () => {
  expect(said('report')).toBe('2 days missing in 1 of 3 columns');
  expect([...lacks(tile('report'))!.in!]).toEqual(['returns']);
});

test('who reads many tables says in how many, missing days before missing rows', () => {
  expect(said('agent')).toBe('2 days missing in 1 of 3 tables');
  expect(tile('agent').touched!.map((t) => t.from.name)).toEqual(['returns', 'stock']);
});

test('a dashboard names the charts', () => {
  expect(said('board')).toBe('2 days missing in 1 of 2 charts');
  expect([...lacks(tile('board'))!.in!]).toEqual(['Back']);
});

test('metrics are named by what they are made of, not by the tables they come from', () => {
  const metric = (name: string) => ({ name, metric: name.toLowerCase(), tables: ['daily'] });
  const agent = (columns: string[]) =>
    graph(
      [
        { id: 'returns', stage: 'raw' },
        { id: 'daily', stage: 'mart' },
        { id: 'agent', stage: 'output', parts: ['Sales', 'Returned'].map(metric) },
      ],
      ['returns>daily', 'daily>agent'],
      {
        gaps: new Map([['returns', gap]]),
        carried: new Map([
          ['daily', [{ node: 'daily', from: 'returns' }]],
          ['agent', [{ node: 'agent', from: 'returns', columns }]],
        ]),
      },
    ).tiles;
  expect(holding(lacks(agent(['Returned', 'country'])[2])!)).toBe('2 days missing in 1 of 2 metrics');
  // only what they can be split by
  const [returns, , split] = agent(['country']);
  expect(split.touched).toBeUndefined();
  expect(returns.spoils).toBeUndefined();
});

test('what a test only warns of keeps nobody from using a file', () => {
  expect(tile('file').touched).toHaveLength(1);
  expect(lacks(tile('file'))).toBeUndefined();
});

test('a table knows where its fault ends up, and what is built on one can be found', () => {
  expect(tile('returns').spoils!.map((t) => t.name)).toEqual(['report', 'agent', 'board']);
  const found = view.tiles.filter((t) =>
    passes(t, [{ field: 'known', value: 'built on data that looks wrong' }]),
  );
  expect(found.map((t) => t.name)).toEqual(['daily', 'levels', 'report', 'agent', 'board']);
});

test('what was built on a load that was done again since says so, the table itself is fine', () => {
  const then = (node: string) => [node, [{ node, from: 'raw', rows: 8, now: 39 }]] as const;
  const { tiles } = graph(
    [
      { id: 'raw', stage: 'raw' },
      { id: 'sales', stage: 'mart' },
      { id: 'file', stage: 'output' },
      { id: 'agent', stage: 'output' },
    ],
    ['raw>sales', 'sales>file', 'sales>agent', 'raw>agent'],
    { carried: new Map(['sales', 'file', 'agent'].map(then).map(([k, v]) => [k, [...v]])) },
  );
  const [raw, sales, file, agent] = tiles;
  expect(instead('ok', undefined, sales)!.text).toBe('Built on too few rows');
  expect(looked(sales.touched![0])).toBe('8 rows then, 39 now');
  expect(marked(file).odd).toEqual({ rows: 8, usual: 39 });
  // it reads the table itself too, which has all rows now
  expect(holding(lacks(agent)!)).toBe('Too few rows in 1 of 2 tables');
  expect(instead('ok', undefined, raw)).toBeUndefined();
  expect(raw.spoils).toBeUndefined();
  // it counts once, where building it again puts it right
  expect(tiles.map((t) => isIn(t, new Set(['look'])))).toEqual([false, true, false, false]);
  expect(marked(sales).odd).toEqual({ rows: 8, usual: 39 });
  expect(looks(sales)).toBe('raw had 8 rows then, 39 now');
});

test('what waits or is late in a dashboard or an agent, when the rest is as it should be', () => {
  const both = (key: string) => [`good>${key}`, `held>${key}`];
  const { tiles } = graph(
    [
      { id: 'good', stage: 'mart' },
      { id: 'held', stage: 'mart', status: 'blocked' },
      { id: 'old', stage: 'mart', status: 'stale' },
      {
        ...{ id: 'board', stage: 'output', status: 'blocked' },
        parts: [
          { name: 'Sales', tables: ['good'] },
          { name: 'Back', tables: ['good', 'held'] },
        ],
      },
      { id: 'agent', stage: 'output', status: 'stale' },
      { id: 'file', stage: 'output', status: 'blocked' },
    ],
    [...both('board'), 'good>agent', 'old>agent', 'held>file'],
  );
  const [board, agent, file] = tiles.slice(3);
  expect(instead('blocked', undefined, board)!.text).toBe('Waiting on a failure in 1 of 2 charts');
  expect([...board.waits!.in!]).toEqual(['Back']);
  expect(instead('stale', undefined, agent)!.text).toBe('Late in 1 of 2 tables');
  expect(file.waits).toBeUndefined();
  // in a past run its state is about that run
  expect(instead('failed', undefined, board)).toBeUndefined();
});

test('what dbt built without data, or on a sample, never says it is healthy', () => {
  const since = '2026-01-01T00:00:00Z';
  const cut = graph(
    [
      { id: 'a', stage: 'staging' },
      { id: 'b', stage: 'staging' },
      { id: 'one', stage: 'output' },
      { id: 'two', stage: 'output' },
      { id: 'left', stage: 'mart' },
    ],
    ['a>one', 'b>two', 'b>left'],
    {
      odd: new Map([
        ['a', { node: 'a', trace: 'r', cut: 'empty' as const, usual: 9, since }],
        ['b', { node: 'b', trace: 'r', cut: 'sample' as const, since }],
      ]),
      carried: new Map([
        ['one', [{ node: 'one', from: 'a' }]],
        ['two', [{ node: 'two', from: 'b' }]],
        ['left', [{ node: 'left', from: 'a', cut: 'empty' as const }]],
      ]),
    },
  );
  const [a, b, one, two, left] = cut.tiles;
  expect([a, b].map((t) => instead('ok', t.odd, t)!.text)).toEqual([
    'Built without data',
    'Built on a sample',
  ]);
  expect([one, two].map((t) => instead('ok', undefined, t)!.text)).toEqual([
    'Built on an empty table',
    'Built on a sample',
  ]);
  expect(looks(a)).toBe('built without data, usually 9 rows');
  expect(looks(left)).toBe('a was built without data then');
  expect(cut.links.find((l) => l.from === a.index)!.share).toBe(0);
  expect([a, b, left].every((t) => isIn(t, new Set(['look'])))).toBe(true);
});
