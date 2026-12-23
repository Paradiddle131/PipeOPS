import { readFileSync } from 'node:fs';
import { expect, test } from 'vitest';
import type { Place } from '../../src/address.ts';
import { choices, FIELDS, narrow, wordFor } from '../../src/graph/filter.ts';
import { nameFor } from '../../src/views/name.ts';
import { isLost, isSecret, tells, veil } from '../../src/views/veil.ts';
import { example, graph } from './helpers.ts';

const at = (change: Partial<Place>): Place => ({
  ...{
    graph: 'g',
    table: null,
    follow: null,
    to: null,
    before: 2,
    after: 2,
    run: null,
    as: 'map',
    dag: null,
    dagRun: null,
  },
  ...{
    column: null,
    value: null,
    again: null,
    runs: false,
    only: [],
    by: null,
    sort: null,
    fold: null,
    show: null,
  },
  ...change,
});
const column = (name: string) => ({ name });
const NODES: Parameters<typeof graph>[0] = [
  {
    id: 'wh.hr.payroll',
    stage: 'raw',
    domain: 'hr',
    owner: 'Hanna',
    sensitivity: 'secret',
    columns: [column('salary')],
  },
  {
    id: 'wh.hr.bonus',
    stage: 'mart',
    domain: 'hr',
    sensitivity: 'unclassified',
    sensitivity_inherited: 'secret',
    columns: [column('amount')],
  },
  { id: 'wh.hr.headcount', stage: 'mart', domain: 'staff', sensitivity_inherited: 'secret' },
];
const full = graph(NODES, ['wh.hr.payroll>wh.hr.bonus', 'wh.hr.payroll>wh.hr.headcount']);
const cut = graph(NODES.slice(2), []);
const PLACES = [
  at({ table: 'wh.hr.payroll' }),
  at({ table: 'wh.hr.headcount', follow: 'wh.hr.bonus' }),
  at({ follow: 'wh.hr.headcount', to: 'wh.hr.payroll' }),
  at({ column: 'wh.hr.payroll|salary' }),
  at({ run: 'of:wh.hr.payroll' }),
  at({ again: 'rows:wh.hr.payroll' }),
  at({ run: 'of:wh.hr.bonus@1234', table: 'wh.hr.bonus|amount' }),
];

test('an address never names a secret table or its columns, and still leads back to them', () => {
  const { hide, find } = veil(full);
  for (const place of PLACES) {
    const hidden = hide(place);
    expect(JSON.stringify(hidden)).not.toMatch(/payroll|bonus|salary|amount/);
    expect(find(hidden)).toEqual(place);
    expect(hide(hidden)).toEqual(hidden);
  }
});

test('an address of anything else stays as it is', () => {
  const { hide } = veil(full);
  for (const place of [
    at({ table: 'wh.hr.headcount', follow: 'wh.hr.headcount' }),
    at({ table: 'more|Hr|mart', run: 'abc' }),
    at({ table: 'step#payroll', again: 'gap:payroll' }),
  ])
    expect(hide(place)).toEqual(place);
});

test('someone who may see less learns nothing from a link, not even whether the table exists', () => {
  const { find } = veil(cut);
  const places = PLACES.map(veil(full).hide).filter((p) => p.table ?? p.to ?? p.follow ?? p.column);
  for (const place of places) expect(isLost(find(place), cut)).toBe(true);
  expect(isLost(at({ table: '~nonsense' }), cut)).toBe(true);
  expect(isLost(at({ table: 'wh.hr.headcount' }), cut)).toBe(false);
  for (const place of places) expect(nameFor(find(place), cut)).not.toMatch(/~|payroll|bonus/);
});

test('words that only secret tables have are pointed out before a link is shared', () => {
  expect(tells(at({ only: ['domain:HR'] }), full)).toEqual(['HR']);
  expect(tells(at({ only: ['owner:Hanna', ':pay', '-domain:HR'] }), full)).toEqual(['Hanna', 'pay', 'HR']);
  expect(tells(at({ only: ['stage:mart', ':wh', 'owner:Nobody'] }), full)).toEqual([]);
});

test('a map that was cut offers no word of a secret table in any filter, search or count', () => {
  const manifest = JSON.parse(
    readFileSync(new URL('../../../examples/corner_shop/dbt/manifest.json', import.meta.url), 'utf8'),
  );
  type Entry = {
    name: string;
    meta?: { sensitivity?: string };
    config?: { meta?: { sensitivity?: string } };
  };
  const secret = Object.values<Entry>({ ...manifest.nodes, ...manifest.sources, ...manifest.exposures })
    .filter((n) => (n.config?.meta?.sensitivity ?? n.meta?.sensitivity) === 'secret')
    .map((n) => n.name);
  expect(secret.length).toBeGreaterThan(0);
  const shop = example('corner-shop');
  expect(shop.tiles.some(isSecret)).toBe(false);
  const offered = FIELDS.flatMap((f) => choices(shop, [], f).map((c) => wordFor(c.rule).toLowerCase()));
  for (const name of secret) {
    expect(offered.filter((w) => w.includes(name.replaceAll('_', ' ')) || w.includes(name))).toEqual([]);
    expect(narrow(shop, [{ field: 'text', value: name }]).tiles).toEqual([]);
  }
});
