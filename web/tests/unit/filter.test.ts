import { expect, test } from 'vitest';
import { sortsFor } from '../../src/graph/arrange.ts';
import {
  asksForLocks,
  asText,
  choices,
  FIELDS,
  fromText,
  narrow,
  passes,
  PERSONAL,
  runOnly,
  valuesOf,
  type Rule,
} from '../../src/graph/filter.ts';
import { builtTogether, cost } from '../../src/graph/spent.ts';
import { example, graph } from './helpers.ts';

const shop = () =>
  graph(
    [
      { id: 'raw_orders', stage: 'raw', domain: 'sales', owner: 'Sam' },
      { id: 'stg_orders', stage: 'staging', domain: 'sales', owner: 'Sam' },
      { id: 'int_orders', stage: 'intermediate', domain: 'sales' },
      { id: 'fct_orders', stage: 'mart', domain: 'sales', owner: 'Ann', tags: ['daily'] },
      { id: 'cash', stage: 'mart', domain: 'finance', owner: 'Ann' },
    ],
    [
      'raw_orders>stg_orders',
      'stg_orders>int_orders',
      'int_orders>fct_orders',
      'raw_orders>cash',
      'fct_orders>cash',
    ],
  );
const rules = (...texts: string[]) => texts.map((t) => fromText(t)!);
const left = (...texts: string[]) =>
  narrow(shop(), rules(...texts)).tiles.flatMap((t) => (t.guest ? [] : t.key));
const guests = (...texts: string[]) =>
  narrow(shop(), rules(...texts)).tiles.flatMap((t) => (t.guest ? t.key : []));

test('values of one field add up, and fields narrow each other down', () => {
  expect(left('owner:Sam', 'owner:Ann')).toHaveLength(4);
  expect(left('owner:Ann', 'domain:Finance')).toEqual(['cash']);
  expect(left('owner:Ann', '-domain:Finance')).toEqual(['fct_orders']);
  expect(left(':ORD', ':stg')).toEqual(['stg_orders']);
  expect(left('known:no owner')).toEqual(['int_orders']);
});

test('a domain and an owner come with what feeds them, unless another rule leaves that out', () => {
  expect(guests('domain:Finance')).toEqual(['raw_orders', 'fct_orders']);
  expect(guests('owner:Ann')).toEqual(['raw_orders', 'int_orders']);
  expect(guests('domain:Finance', '-stage:raw')).toEqual(['fct_orders']);
  expect(guests('stage:mart')).toEqual([]);
  expect(guests('owner:Ann', 'owner:Sam')).toEqual([]);
  expect(narrow(shop(), rules('domain:Finance')).links.some((l) => l.through)).toBe(false);
});

test('a path past tables that are left out stays as a link that says so', () => {
  const { tiles, links } = narrow(shop(), rules('-stage:staging', '-stage:intermediate'));
  const said = links.map((l) => `${tiles[l.from].key}${l.through ? '~' : '>'}${tiles[l.to].key}`);
  expect(said.sort()).toEqual(['fct_orders>cash', 'raw_orders>cash', 'raw_orders~fct_orders']);
});

test('a filter never joins tables that no path joins, on any size', () => {
  const all = example('made-up-130');
  const small = narrow(all, rules('-stage:staging'));
  for (const l of small.links.filter((l) => l.through)) {
    const [from, to] = [l.from, l.to].map((i) => all.tiles[all.byKey.get(small.tiles[i].key)!]);
    expect(
      from.out.some((i) => all.tiles[i].stage === 'staging' && all.tiles[i].out.includes(to.index)),
    ).toBe(true);
  }
});

test('a rule survives the address, and nonsense from an address is left out', () => {
  const all: Rule[] = [
    { field: 'owner', value: 'A: b&c' },
    { field: 'text', value: 'x', not: true },
  ];
  expect(all.map(asText).map(fromText)).toEqual(all);
  expect(['', 'owner', 'owner:', 'nothing:x'].map(fromText)).toEqual([null, null, null, null]);
});

test('every count says how many tables a press would leave', () => {
  const all = example('made-up-700');
  const now = rules('owner:Sales team');
  for (const field of FIELDS)
    for (const { rule, count } of choices(all, now, field)) {
      const after = [...now.filter((r) => r.field !== field), rule];
      expect(all.tiles.filter((t) => passes(t, after)).length, asText(rule)).toBe(count);
    }
});

test('words are found as the finder finds them', () => {
  const nodes = ['daily_net_sales', 'net_sales_file', 'sales', 'magnet'].map((id) => ({
    id,
    stage: 'mart' as const,
  }));
  const kept = (rule: string) => graph(nodes, []).tiles.filter((t) => passes(t, rules(rule))).length;
  expect([kept(':net sales'), kept(':sales'), kept('-:net sales')]).toEqual([2, 3, 2]);
});

test('what is withheld from someone does not count as missing', () => {
  const { tiles } = graph([{ id: 'a', stage: 'mart', restricted: true, owner: 'Ann' }], []);
  expect(choices(narrow({ kind: 'tables', tiles, links: [], byKey: new Map() }, []), [], 'known')).toEqual(
    [],
  );
});

test('a value that all tables have is not offered, unless it is what someone asked for', () => {
  const small = graph(
    [
      { id: 'a', stage: 'mart', owner: 'Ann' },
      { id: 'b', stage: 'mart', owner: 'Bo' },
    ],
    [],
  );
  expect(choices(small, [], 'stage')).toEqual([]);
  expect(choices(small, rules('stage:mart'), 'stage')).toHaveLength(1);
  expect(choices(small, [], 'owner')).toHaveLength(2);
});

test('a tag that only repeats a domain or a layer is not offered, unless it is on', () => {
  const g = graph(
    [
      { id: 'a', stage: 'raw', domain: 'net_sales', tags: ['net-sales', 'raw', 'nightly'] },
      { id: 'b', stage: 'mart', domain: 'returns', tags: ['Returns'] },
    ],
    [],
  );
  expect(choices(g, [], 'tag').map((c) => c.rule.value)).toEqual(['nightly']);
  expect(choices(g, rules('tag:raw'), 'tag').map((c) => c.rule.value)).toContain('raw');
});

test('a table nobody uses says so, and not that its reader is unknown', () => {
  const spent = { runs: 30, seconds: 150 };
  const g = graph(
    [
      { id: 'old', stage: 'mart', reader_unknown: true, unused_since: '2026-12-01T00:00:00Z', built: spent },
      { id: 'new', stage: 'mart', reader_unknown: true, built: { runs: 2, seconds: 5 } },
    ],
    [],
  );
  expect(g.tiles.map((t) => valuesOf(t, 'known').includes('nobody uses it'))).toEqual([true, false]);
  expect(g.tiles.map((t) => valuesOf(t, 'known').includes('no known reader'))).toEqual([false, true]);
  expect(builtTogether(g.tiles)).toBe('2 min 35 s');
  expect(sortsFor(g)).toContain('build');
  expect(sortsFor(g)).not.toContain('scan');
  expect(cost({ seconds: 5, bytes: 4_230_000_000_000 })).toBe('4.2 TB');
});

test('locks come onto the map for who looks for labels, and for no other rule', () => {
  expect(asksForLocks([{ field: 'level', value: 'confidential' }])).toBe(true);
  expect(asksForLocks([{ field: 'known', value: PERSONAL }])).toBe(true);
  expect(asksForLocks([{ field: 'domain', value: 'Sales' }])).toBe(false);
});

test('a run on the map has its own tables and, as guests, the sources they were loaded from', () => {
  const all = graph(
    [
      { id: 'till', stage: 'source' },
      { id: 'raw', stage: 'raw' },
      { id: 'stg', stage: 'staging' },
      { id: 'fct', stage: 'mart' },
    ],
    ['till>raw', 'raw>stg', 'stg>fct'],
  );
  const view = runOnly(all, new Set(['raw', 'fct']));
  expect(view.tiles.map((t) => [t.key, t.guest])).toEqual([
    ['till', true],
    ['raw', false],
    ['fct', false],
  ]);
  // the way past a table that is left out is not part of the run
  expect(view.links.map((l) => [l.from, l.to])).toEqual([[0, 1]]);
});
