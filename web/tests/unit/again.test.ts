import { expect, test } from 'vitest';
import { command, doing, findPlan, periodsOf, planFor, planView } from '../../src/again/plans.ts';
import type { Plan, Redo } from '../../src/again/types.ts';
import type { Tile } from '../../src/graph/types.ts';
import { graph } from './helpers.ts';

const step = (pipeline: string, more: Partial<Redo> = {}): Redo => ({ pipeline, how: 'again', ...more });
const days = (...list: string[]) => list.map((d) => `2026-${d}T00:00:00Z`);
const SHOP: Plan = {
  for: [{ problem: 'p1' }, { gap: 'shop' }],
  steps: [
    step('shop', { tables: ['raw', 'orders'] }),
    step('report', { tables: ['sales'] }),
    step('shop', { tables: ['orders'] }),
  ],
};
const OTHER: Plan = { for: [{ gap: 'returns' }], steps: [step('returns')] };

test('a plan is found by everything it puts right', () => {
  const plans = [OTHER, SHOP];
  expect(findPlan(plans, 'gap:shop')).toBe(SHOP);
  expect(findPlan(plans, 'problem:p1')).toBe(SHOP);
  expect(findPlan(plans, 'problem:gone')).toBeUndefined();
  expect(findPlan(plans, null)).toBeUndefined();
});

test('what is wrong with a table now comes before the days it lacks', () => {
  const tile = (problem?: string, gap?: string) =>
    ({ problem: problem && { id: problem }, gap: gap && { pipeline: gap } }) as unknown as Tile;
  expect(planFor([OTHER, SHOP], tile('p1', 'returns'))).toBe(SHOP);
  expect(planFor([OTHER, SHOP], tile(undefined, 'returns'))).toBe(OTHER);
  expect(planFor([OTHER, SHOP], tile('fixed'))).toBeUndefined();
});

test('a thin load and all that is built on it lead to the same steps', () => {
  const plan: Plan = { for: [{ rows: 'orders' }], steps: [step('shop')] };
  const { tiles } = graph(
    ['orders', 'sales', 'other'].map((id) => ({ id, stage: 'mart' as const })),
    ['orders>sales'],
    { carried: new Map([['sales', [{ node: 'sales', from: 'orders', rows: 8, now: 39 }]]]) },
  );
  expect(tiles.map((t) => planFor([OTHER, plan], t))).toEqual([plan, plan, undefined]);
  expect(findPlan([OTHER, plan], 'rows:orders')).toBe(plan);
});

test('only the tables of the plan stay, with the number of each step', () => {
  const all = graph(
    [
      { id: 'raw', stage: 'raw' },
      { id: 'orders', stage: 'staging' },
      { id: 'sales', stage: 'mart' },
      { id: 'other', stage: 'mart' },
    ],
    ['raw>orders', 'orders>sales', 'raw>other'],
  );
  const view = planView(all, SHOP);
  expect(Object.fromEntries(view.tiles.map((t) => [t.key, t.nth]))).toEqual({
    raw: '1',
    orders: '1 3',
    sales: '2',
  });
});

test('days next to each other are said together', () => {
  expect(periodsOf(step('shop', { periods: days('11-21', '11-22', '11-24') }))).toBe('21–22, 24 Nov');
  expect(doing(step('shop', { periods: days('12-09') }))).toBe('Run shop again for 9 Dec');
  expect(doing(step('files', { how: 'send' }))).toBe('Get the files that start files');
});

test('two commands of one step are pasted as one', () => {
  expect(command(step('shop', { commands: ['clear one', 'clear two'] }))).toBe('clear one &&\nclear two');
});
