import { expect, test } from 'vitest';
import {
  followView,
  pathOf,
  pathThrough,
  platformView,
  reach,
  tilesOf,
  between,
  stepByStep,
} from '../../src/graph/views.ts';
import { briefOf, givenOf } from '../../src/graph/names.ts';
import type { Stage, Tile, View } from '../../src/graph/types.ts';
import { narrow } from '../../src/graph/filter.ts';
import { example, graph, room } from './helpers.ts';

const shop = () =>
  graph(
    [
      { id: 'db', stage: 'source', status: 'unknown' },
      { id: 'raw', stage: 'raw', domain: 'sales' },
      { id: 'stg', stage: 'staging', domain: 'sales', status: 'failed' },
      { id: 'fct', stage: 'mart', domain: 'sales', status: 'blocked' },
      { id: 'money', stage: 'mart', domain: 'cash_flow', status: 'blocked' },
      { id: 'board', stage: 'output', domain: 'cash_flow', status: 'blocked' },
    ],
    ['db>raw', 'raw>stg', 'stg>fct', 'fct>money', 'money>board', 'db>gone'],
  );
const keys = (view: { tiles: { key: string }[] }) => view.tiles.map((t) => t.key).sort();

test('a table without a domain goes under Other', () => {
  expect(shop().tiles[0].domain).toBe('Other');
});

test('two letters in a domain are an abbreviation, unless they are a word', () => {
  const nodes = ['nl_government', 'cost_of_sales'].map((d) => ({ id: d, stage: 'raw', domain: d }) as const);
  expect(graph(nodes, []).tiles.map((t) => t.domain)).toEqual(['NL government', 'Cost of sales']);
});

test('a domain is in capitals where the descriptions always write it so', () => {
  const description = 'UK POST orders from the CRM (`extract crm`), a post at a time';
  const nodes = ['uk_crm', 'post'].map(
    (domain) => ({ id: domain, stage: 'raw', domain, description }) as const,
  );
  expect(graph(nodes, []).tiles.map((t) => t.domain)).toEqual(['UK CRM', 'Post']);
});

test('links to tables the file does not contain are left out', () => {
  expect(shop().links).toHaveLength(5);
});

test('links after a failure carry nothing, and the one into it still flows', () => {
  expect(shop().links.map((l) => l.share)).toEqual([1, 1, 0, 0, 0]);
});

test('after a table with too few rows less flows, in a stream as wide as usual', () => {
  const odd = { node: 'raw', trace: '1', since: '' };
  const [a, b] = [{ id: 'raw', stage: 'raw' } as const, { id: 'stg', stage: 'staging' } as const];
  const flow = (rows: number, usual?: number) => {
    const said = { odd: new Map([['raw', { ...odd, rows, usual }]]) };
    const [{ width, share }] = graph([{ ...a, rows }, b], ['raw>stg'], said).links;
    return { width, share };
  };
  expect(flow(100, 100_000)).toEqual({ width: 5, share: 0.001 });
  expect(flow(100_000, 100)).toEqual({ width: 5, share: 1 });
  expect(flow(0)).toEqual({ width: 2, share: 0 });
});

test('an unchecked source counts as seen once something loaded from it', () => {
  expect(shop().tiles[0].seen).toBe(true);
  expect(graph([{ id: 'a', stage: 'source', status: 'unknown' }], []).tiles[0].seen).toBe(false);
});

test('a label decides whether a table is guarded, and without one what it is built from does', () => {
  const inherited = { stage: 'mart', sensitivity_inherited: 'secret' } as const;
  const g = graph(
    [
      { id: 'a', ...inherited, sensitivity: 'unclassified' },
      { id: 'b', ...inherited },
    ],
    [],
  );
  expect(g.tiles.map((t) => t.guarded)).toEqual([true, false]);
});

test('where nobody labelled anything, nothing is marked as guarded', () => {
  const unlabelled = { sensitivity: 'unclassified', sensitivity_inherited: 'confidential' };
  expect(graph([{ id: 'a', stage: 'mart', ...unlabelled }], []).tiles[0].guarded).toBe(false);
});

test('a loop does not hang the search for a path', () => {
  const g = graph(
    [
      { id: 'a', stage: 'staging' },
      { id: 'b', stage: 'staging' },
    ],
    ['a>b', 'b>a'],
  );
  expect(reach(g, 0, 'out').size).toBe(2);
});

const count = (tiles: Tile[]) => tiles.reduce((sum, t) => sum + (t.more ? t.more.keys.length : 1), 0);

test('no table or link disappears when groups are folded', () => {
  const all = example('made-up-700');
  const view = platformView(all, room(8));
  expect(count(view.tiles)).toBe(all.tiles.length);
  expect(view.tiles.length).toBeLessThan(all.tiles.length / 1.5);
  const inside = new Map(view.tiles.flatMap((t) => (t.more?.keys ?? [t.key]).map((k) => [k, t.index])));
  const own = all.links.filter(
    (l) => inside.get(all.tiles[l.from].key) === inside.get(all.tiles[l.to].key),
  ).length;
  expect(view.links.reduce((sum, l) => sum + l.count, 0)).toBe(all.links.length - own);
});

test('trouble is never folded away while something healthy is shown', () => {
  const view = platformView(example('made-up-700'), room(8));
  for (const { more, cell } of view.tiles) {
    if (!more?.statuses.has('failed')) continue;
    expect(view.tiles.filter((t) => t.cell === cell && !t.more).every((t) => t.status === 'failed')).toBe(
      true,
    );
  }
});

test('asking for more shows more, and at the end offers to fold again', () => {
  const all = example('made-up-700');
  const size = (times: number) => {
    const view = platformView(all, room(8, { opened: new Map([['Sales|staging', times]]) }));
    return view.tiles.filter((t) => t.cell === 'Sales|staging');
  };
  expect(size(0)).toHaveLength(8);
  expect(size(1).length).toBeGreaterThan(20);
  expect(size(5).at(-1)!.more!.keys).toEqual([]);
});

test('a filtered state comes to the front, and a table someone looked for is always there', () => {
  const all = example('made-up-700');
  const hidden = platformView(all, room(8)).tiles.find((t) => t.more?.keys.length)!.more!.keys[0];
  expect(platformView(all, room(8, { pinned: [hidden] })).byKey.has(hidden)).toBe(true);
  const late = platformView(all, room(8, { first: new Set(['stale']) }));
  const shown = late.tiles.filter((t) => t.status === 'stale').length;
  expect(shown).toBe(all.tiles.filter((t) => t.status === 'stale').length);
});

test('an opened domain holds its own tables and marks those that only feed it', () => {
  const view = platformView(narrow(shop(), [{ field: 'domain', value: 'Cash flow' }]), room(10));
  expect(keys(view)).toEqual(['board', 'fct', 'money']);
  expect(view.tiles.filter((t) => t.guest).map((t) => t.key)).toEqual(['fct']);
});

test('following a table shows only the steps asked for', () => {
  expect(keys(followView(shop(), 'stg', 1, 1, room(10)))).toEqual(['fct', 'raw', 'stg']);
  expect(keys(followView(shop(), 'stg', 0, 9, room(10)))).toEqual(['board', 'fct', 'money', 'stg']);
});

test('a selected table lights everything before and after it, folded or not', () => {
  const all = shop();
  expect(pathThrough(all, 'stg').size).toBe(6);
  const big = example('made-up-700');
  const view = platformView(big, room(8));
  const path = pathThrough(big, big.tiles.find((t) => t.status === 'failed')!.key);
  const lit = [...tilesOf(view, path)].map((i) => view.tiles[i]);
  for (const key of path) expect(lit.some((t) => t.key === key || t.more?.keys.includes(key))).toBe(true);
});

test('a name on the map leaves out what its place already says, unless two would look the same', () => {
  const g = graph(
    ['stg_shop__orders', 'stg_till__orders', 'stg_shop__stock', 'customers'].map((id) => ({
      id,
      stage: 'staging' as const,
    })),
    [],
  );
  const labels = platformView(g, room(10)).tiles.map((t) => t.label);
  expect(labels).toEqual(['stg_shop__orders', 'stg_till__orders', 'stock', 'customers']);
  const sources = graph(
    ['HR system teams', 'HR system payroll'].map((id) => ({ id, stage: 'source' as const })),
    [],
  );
  expect(platformView(sources, room(10)).tiles.map((t) => t.label)).toEqual(['teams', 'payroll']);
});

test('letters that stand for a layer go, letters that say something else stay', () => {
  const of = (stage: Stage, layer: string, ...ids: string[]) => ids.map((id) => ({ id, stage, layer }));
  const all = [
    ...of('raw', 'raw', 'raw_materials', 'made_orders', 'made_leads', 'made_spend', 'weather'),
    ...of('staging', 'bronze', 'brz_made_orders', 'brz_made_leads', 'brz_weather', 'snp_stages'),
    ...of('mart', 'gold', 'gld_sales', 'gld_leads', 'parity'),
    ...of('mart', 'exposed', 'exp_sales', 'exp_leads'),
  ];
  const { tiles } = platformView(graph(all, []), room(10));
  const by = new Map(tiles.map((t) => [t.name, t]));
  const says = (...names: string[]) => names.map((name) => by.get(name)!.label);
  expect(says('brz_made_orders', 'brz_weather', 'snp_stages')).toEqual([
    'made_orders',
    'weather',
    'snp_stages',
  ]);
  // the smaller layer of a column keeps its letters, as nothing else tells the two sales apart
  expect(says('gld_sales', 'exp_sales', 'parity')).toEqual(['sales', 'exp_sales', 'parity']);
  expect(givenOf(by.get('brz_made_orders')!)).toBe('brz_');
  expect(givenOf(by.get('parity')!)).toBe('');
  expect(briefOf(by.get('made_orders')!)).toBe('orders');
  expect(briefOf(by.get('weather')!)).toBe('weather');
});

test('a word that most of a layer starts with goes, once it is in domain after domain', () => {
  const made = (...domains: string[]) => {
    const names = ['made_orders', 'made_leads', 'made_calls', 'weather'];
    const tables = names.map((id, i) => ({ id, stage: 'raw' as const, domain: domains[i % domains.length] }));
    return graph(tables, []).tiles.map((t) => t.label);
  };
  expect(made('sales', 'marketing', 'service')).toEqual(['orders', 'leads', 'calls', 'weather']);
  expect(made('sales', 'marketing')).toEqual(['made_orders', 'made_leads', 'made_calls', 'weather']);
});

test('one page of a dashboard lights what it reads, and one table of a source what it fills', () => {
  expect([...pathOf(shop(), 'board', ['fct'])].sort()).toEqual(['board', 'db', 'fct', 'raw', 'stg']);
  expect(pathOf(shop(), 'db', ['stg'])).toContain('money');
  expect([...pathOf(shop(), 'board', ['hidden'])]).toEqual(['board']);
});

test('news keeps every table in its place, and brings new trouble out of the fold', () => {
  const tables = (failed: string[]) =>
    graph(
      ['a', 'b', 'c', 'd', 'e', 'f'].map((id) => ({
        id,
        stage: 'mart' as const,
        status: failed.includes(id) ? ('failed' as const) : ('ok' as const),
      })),
      [],
    );
  const shown = (view: View) => view.tiles.filter((t) => !t.more).map((t) => t.key);
  const first = platformView(tables([]), room(4));
  expect(shown(first)).toEqual(['a', 'b', 'c']);
  const next = platformView(tables(['b', 'e']), room(4, { before: first.order }));
  expect(shown(next)).toEqual(['a', 'b', 'e']);
  // and it stays when it is well again
  const last = platformView(tables([]), room(4, { before: next.order }));
  expect(shown(last)).toEqual(['a', 'b', 'e']);
});

test('a run that nobody knows the end of gets no bar, because that would look like a good one', () => {
  const at = '2026-01-01T00:00:00Z';
  const history = ['success', 'unknown', 'error'].map((state) => ({ at, state }));
  const view = graph([{ id: 'orders', stage: 'raw', history }], []);
  expect(view.tiles.find((t) => t.key === 'orders')!.runs.map((r) => r.state)).toEqual(['ok', 'failed']);
});

test('the way between two tables is the same from either end, and holds only what lies between', () => {
  const all = graph(
    ['a', 'b', 'c', 'd', 'aside'].map((id) => ({ id, stage: 'raw' as const })),
    ['a>b', 'b>d', 'a>c', 'c>d', 'aside>d', 'a>d'],
  );
  const names = (one: string, two: string) =>
    [...(between(all, one, two) ?? [])].map((i) => all.tiles[i].key).sort();
  expect(names('a', 'd')).toEqual(['a', 'b', 'c', 'd']);
  expect(names('d', 'a')).toEqual(names('a', 'd'));
  expect(names('b', 'd')).toEqual(['b', 'd']);
  expect(between(all, 'b', 'c')).toBeNull();
  expect(between(all, 'a', 'a')).toBeNull();
  expect(between(all, 'a', 'gone')).toBeNull();
  const view = stepByStep(all, between(all, 'd', 'a')!, ['d', 'a'], room(1));
  expect([view.centre, view.other].map((i) => view.tiles[i!].key)).toEqual(['d', 'a']);
});
