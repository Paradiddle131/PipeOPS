import { readFileSync } from 'node:fs';
import { expect, test } from 'vitest';
import { columnPath, keyOf, valuePath } from '../../src/columns/path.ts';
import type { Against, Cell, ColumnsFile, ValueFile } from '../../src/columns/types.ts';
import { isNumber } from '../../src/columns/useNumbers.ts';
import {
  amountOf,
  doubt,
  lengthsOf,
  neat,
  nothingLost,
  partings,
  takenAs,
  whichOf,
} from '../../src/columns/words.ts';
import type { View } from '../../src/graph/types.ts';
import { example, graph, room } from './helpers.ts';

const shop = graph(
  [
    { id: 'till', stage: 'source' },
    { id: 'raw', stage: 'raw' },
    { id: 'orders', stage: 'staging' },
    { id: 'sales', stage: 'mart' },
    { id: 'old', stage: 'mart', columns_unknown: true },
    { id: 'board', stage: 'output' },
  ],
  ['till>raw', 'raw>orders', 'orders>sales', 'orders>old', 'sales>board'],
);
const file: ColumnsFile = {
  tables: {
    orders: {
      from: {
        amount: [['raw', 'price', 'transformation']],
        day: [['raw', 'at', 'identity']],
        '*': [
          ['raw', 'at', 'window'],
          ['raw', 'state', 'filter'],
        ],
      },
    },
    sales: {
      from: { total: [['orders', 'amount', 'aggregation']], '*': [['orders', 'day', 'group_by']] },
    },
  },
};
const hops = (view: View, steers = false) =>
  view.links
    .filter((l) => steers === l.width < 2)
    .map((l) => `${view.tiles[l.from].key} > ${view.tiles[l.to].key}`)
    .sort();

test('a column goes from the system it came from to what is delivered', () => {
  const view = columnPath(shop, file, 'sales|total', room(10));
  expect(hops(view)).toEqual([
    'orders|amount > sales|total',
    'raw|price > orders|amount',
    'till > raw|price',
  ]);
  // nothing says which columns the dashboard reads
  expect(hops(view, true)).toContain('sales|total > board');
  const how = (key: string) => view.tiles[view.byKey.get(key)!].part!.how;
  expect(['sales|total', 'orders|amount', 'raw|price'].map(how)).toEqual([
    'aggregation',
    'transformation',
    null,
  ]);
});

test('what only decides which rows count folds into one tile per place', () => {
  const view = columnPath(shop, file, 'sales|total', room(10));
  const folded = view.tiles.filter((t) => t.more);
  expect(folded.map((t) => [t.more!.keys.length, t.more!.word])).toEqual([[2, 'conditions']]);
  const opened = columnPath(shop, file, 'sales|total', {
    ...room(10),
    opened: new Map([[folded[0].cell, 1]]),
  });
  expect(hops(opened, true)).toContain('raw|state > orders|amount');
});

test('from its start a column shows all that is made of it, and what nobody could read', () => {
  const view = columnPath(shop, file, 'raw|price', room(10));
  expect([...view.byKey.keys()]).toEqual(expect.arrayContaining(['orders|amount', 'sales|total', 'old|?']));
  expect(view.tiles[view.byKey.get('old|?')!].status).toBe('unknown');
});

type Uses = ColumnsFile['tables'][string];
test('only those who use a column are named, and who may use it apart from them', () => {
  const nodes = ['raw', 'orders', 'top', 'closed'].map((id) => ({ id, stage: 'mart' as const }));
  const ends = ['board', 'ann', 'agent', 'late', 'file', 'agency'].map((id) => ({
    id,
    stage: 'output' as const,
  }));
  const all = graph(
    [...nodes, ...ends],
    [
      ...['orders>top', 'orders>closed', 'closed>late', 'file>agency'],
      ...['board', 'ann', 'agent', 'file'].map((end) => `orders>${end}`),
    ],
  );
  const from = (...columns: string[]): Uses => ({
    from: Object.fromEntries(columns.map((c) => [c, [['orders', c, 'transformation']]])),
  });
  const tables: ColumnsFile['tables'] = {
    top: from('amount'),
    board: { ...from('amount', 'day'), unsure: [['orders', 'state']] },
    ann: { from: { '*': [['orders', 'state', 'filter']], note: [['orders', 'note', 'identity']] } },
    file: from('amount', 'note'),
  };
  const named = (column: string) => {
    const view = columnPath(all, { tables }, `orders|${column}`, room(10));
    const takes = view.tiles.filter((t) => t.takes).map((t) => [t.key, takenAs(t.takes!)]);
    return Object.fromEntries(takes);
  };
  const unknown = { agent: 'not known', late: 'not known' };
  expect(named('amount')).toEqual({ board: 'amount', file: 'amount', agency: 'not known', ...unknown });
  expect(named('note')).toEqual({ ann: 'note', file: 'note', agency: 'not known', ...unknown });
  expect(named('state')).toEqual({ ann: 'to choose rows', board: 'not known', ...unknown });
  expect(named('day')).toEqual({ board: 'day', ...unknown });
});

const real = <T>(path: string): T =>
  JSON.parse(readFileSync(new URL(`../../public/graphs/pplk8s/${path}`, import.meta.url), 'utf8'));

test('every column of the real platform has a way that ends', () => {
  const all = example('pplk8s');
  const columns = real<ColumnsFile>('columns.json');
  for (const t of all.tiles)
    for (const c of t.node!.columns ?? []) {
      const view = columnPath(all, columns, keyOf(t.key, c.name), room(10));
      expect(view.byKey.has(keyOf(t.key, c.name))).toBe(true);
      for (const l of view.links) expect(l.from).not.toBe(l.to);
    }
});

test('rows that came too late for a number carry nothing into it', () => {
  const all = example('pplk8s');
  const { values } = real<{ values: { id: string; value?: string }[] }>('values.json');
  const asked = values.find((v) => v.value === '10599.03')!;
  const number = real<ValueFile>(`values/${asked.id}.json`);
  const look = () => {
    const view = valuePath(all, number, null, room(10));
    const late = view.tiles.filter((t) => t.part?.late).map((t) => t.part!.table);
    const shares = view.links.map((l) => [view.tiles[l.from].part?.table, l.share] as const);
    return { late, shares: new Map(shares), view };
  };
  // where a tile has one line, it still says what was in it
  const amounts = look().view.tiles.map((t) => t.part && amountOf(t.part));
  expect(amounts).toContainEqual({ text: '10,599.03', old: true });
  expect(amounts).toContainEqual({ text: '2,004.87', old: false });
  expect(look().late).toEqual([]);
  expect(look().shares.get('warehouse.silver.returns')).toBeCloseTo(1 / 6);
  expect(look().shares.get('warehouse.gold.daily_sales')).toBe(1);
  expect(doubt(number, (t) => t.split('.').pop()!)!.text).toBe('5 rows of partner_returns came too late');
  const { cells } = number.steps.find((s) => s.table === 'warehouse.ds_source.partner_returns')!;
  for (const c of cells) c.late = true;
  expect(look().late).toEqual(
    expect.arrayContaining(['warehouse.silver.returns', 'warehouse.ds_source.partner_returns']),
  );
  expect(look().shares.get('warehouse.silver.returns')).toBe(0);
});

test('rows loaded since only count as too late when the number says so', () => {
  const [now, name] = ['5', () => 'returns'];
  const file = (...late: Cell['late'][]): ValueFile => {
    const rows = late.map((l, i): Cell => ({ id: i + 1, row: {}, ...(l ? { late: l } : { again: true }) }));
    const root: Cell = { id: 0, row: {}, value: '9', check: 'different', now };
    const steps = [[root], rows].map((cells) => ({ table: 't', column: 'c', cells }));
    return { id: 'x', asked: { table: 't', column: 'c', row: {} }, steps };
  };
  expect(doubt(file(true, true, undefined), name)!.text).toBe('2 rows of returns came too late');
  expect(doubt(file('maybe', 'maybe'), name)!.text).toBe('2 rows of returns may have come too late');
  expect(doubt(file(undefined), name)!.text).toBe('Its sources or its SQL changed since');
});

test('numbers get groups of three, and other values stay as they are', () => {
  expect(['10743.06', '-1234567', '2026-12-20', '0.5', 'NL', null].map(neat)).toEqual([
    '10,743.06',
    '-1,234,567',
    '2026-12-20',
    '0.5',
    'NL',
    'empty',
  ]);
});

test('what looks like a number that somebody saw is looked for, and part of a name is not', () => {
  for (const text of ['10,599.03', '10.599,03', '€ 10.6k', '12.5%', '(1,200)', '1042'])
    expect(isNumber(text), text).toBe(true);
  for (const text of ['', '7', '42', 'orders 2026', '20 Dec', '2026-12-20'])
    expect(isNumber(text), text).toBe(false);
});

const against: Against = {
  id: 'other',
  row: { day: '2026-12-20' },
  value: '60.5',
  steps: [
    { table: 'orders', column: 'amount', rows: [1, 3], totals: ['30', '60.5'], into: [['sales', 'total']] },
    { table: 'old', column: 'extra', rows: [0, 1], totals: ['0', '2'], into: [['sales', 'total']] },
  ],
  parted: [
    { how: 'came_in', table: 'raw', rows: [2, 3], adds: ['50', '60.5'] },
    { how: 'lost', table: 'orders', from: 'raw', rows: [1, 0], adds: ['-20', '0'], holds: ['20', '0'] },
    { how: 'left_out', table: 'sales', from: 'orders', rows: [1, 1], adds: ['0', '-1'] },
  ],
  not_known: [],
};
const number: ValueFile = {
  id: 'open',
  asked: { table: 'sales', column: 'total', row: { day: '2026-12-21' }, value: '30' },
  steps: [
    { table: 'sales', column: 'total', cells: [{ id: 1, row: { day: '2026-12-21' }, value: '30' }] },
    { table: 'orders', column: 'amount', cells: [{ id: 2, row: { id: '7' }, value: '30' }] },
    { table: 'raw', column: 'price', cells: [{ id: 3, row: { id: '7' }, value: '30' }] },
  ],
  against,
};
const same = (table: string) => table;

test('next to another day the way says where the two part, and leaves out what hardly matters', () => {
  expect(partings(against, same).map((p) => [p.text, p.adds, p.broken])).toEqual([
    ['1 fewer row came in from raw', '−10.5', false],
    ['Never reached orders: 1 row', '−20', true],
  ]);
  expect(nothingLost(against, same)).toBeNull();
  const fine = { ...against, parted: against.parted.slice(0, 1) };
  expect(nothingLost(fine, same)).toBe('Nothing lost');
  expect(nothingLost({ ...fine, not_known: [{ table: 'orders', from: 'raw' }] }, same)).toBe(
    'Not known whether rows got lost between raw and orders',
  );
});

test('a column that only the other day came through is on the way too', () => {
  const view = valuePath(shop, number, null, room(10));
  expect(hops(view)).toContain('old|extra > sales|total');
  const beside = (key: string) => view.tiles[view.byKey.get(key)!].part!.beside!;
  expect(lengthsOf('total', beside('sales|total'))!.map((b) => b.text)).toEqual(['30.0', '60.5']);
  expect(lengthsOf('price', beside('raw|price'))).toBeNull();
  expect(beside('raw|price').stayed.map((p) => p.how)).toEqual(['lost']);
  expect(lengthsOf('amount', beside('orders|amount'))!.map((b) => b.text)).toEqual(['30.0', '60.5']);
  // the numbers of customers say nothing when they are added up
  expect(lengthsOf('customer_id', beside('orders|amount'))!.map((b) => b.text)).toEqual(['1 row', '3 rows']);
});

test('a total says which rows it adds up, and any of them can be the one that is wrong', () => {
  const row = { country: 'NL' };
  expect(whichOf({ row })).toBe('NL');
  expect(whichOf({ row, over: { rows: 2 } })).toBe('NL, all rows');
  const over = { rows: 2, column: 'day', from: '2026-12-01', to: '2026-12-02' };
  expect(whichOf({ row: {}, over })).toBe('1 Dec to 2 Dec');
  expect(whichOf({ row, over: { ...over, to: '2027-01-02' } })).toBe('NL, 1 Dec 2026 to 2 Jan 2027');

  const cells: Cell[] = [
    { id: 0, row: {}, value: '0', check: 'same', from: [] },
    { id: 1, row: {}, value: '12.50', check: 'different', now: '14', from: [{ cell: 2, part: '12.50' }] },
  ];
  const steps: ValueFile['steps'] = [
    { table: 'sales', column: 'total', cells },
    { table: 'orders', column: 'amount', partly: true, cells: [{ id: 2, row: {}, value: '12.50' }] },
  ];
  const asked = { table: 'sales', column: 'total', row, value: '12.50', over };
  const value: ValueFile = { id: 'x', asked, steps };
  expect(doubt(value, (t) => t)!.text).toBe('Its sources or its SQL changed since');
  const view = valuePath(shop, value, null, room(10));
  const amounts = ['sales|total', 'orders|amount'].map(
    (k) => amountOf(view.tiles[view.byKey.get(k)!].part!)!.text,
  );
  expect(amounts).toEqual(['12.50', '1 row or more']);
});
