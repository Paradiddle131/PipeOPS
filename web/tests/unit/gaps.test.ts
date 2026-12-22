import { expect, test } from 'vitest';
import { readGaps } from '../../src/trace/load.ts';
import type { GapFile, SummaryFile } from '../../src/trace/types.ts';
import { holes, lacking, stretches } from '../../src/trace/words.ts';

const run = (data_from: string, node?: string): SummaryFile => ({
  id: data_from,
  name: 'shop',
  status: 'ok',
  data_from,
  spans: 1,
  failed: 0,
  tables: node ? [{ node, span: '', status: 'ok' }] : [],
});
const days = (...list: string[]) => list.map((d) => `2026-${d}T00:00:00Z`);
const read = (ran: SummaryFile[], none: string[], more: Partial<GapFile> = {}) =>
  readGaps({
    generated_at: '2026-12-31T00:00:00Z',
    traces: ran,
    gaps: [{ pipeline: 'shop', every: 'day', none, tables: [], ...more }],
  });

test('days left out stand among the days that ran, neighbours together', () => {
  const ran = days('11-29', '12-03', '12-04').map((d) => run(d));
  const gap = read(ran, days('11-30', '12-01', '12-02')).pipelines.get('shop')!;
  expect(lacking(gap)).toBe('3 of 6 days missing');
  expect(stretches(gap)).toHaveLength(1);
  expect(holes(gap)).toBe('30 Nov–2 Dec');
});

test('a month is said once for the days in it', () => {
  const ran = days('11-21', '11-26', '12-01').map((d) => run(d));
  const none = days('11-22', '11-23', '11-24', '11-25', '11-27', '11-28', '11-29', '11-30');
  expect(holes(read(ran, none).pipelines.get('shop')!)).toBe('22–25, 27–30 Nov');
});

test('months, and more holes than anyone wants to read', () => {
  const month = read([run('2026-01-01T00:00:00Z'), run('2026-05-01T00:00:00Z')], days('02-01', '03-01'), {
    every: 'month',
  });
  expect(holes(month.pipelines.get('shop')!)).toBe('Feb–Mar');
  const every = (n: number) =>
    days(...[1, 3, 5, 7, 9, 11].map((d) => `12-${String(d + n).padStart(2, '0')}`));
  const many = read(
    every(0).map((d) => run(d)),
    every(1),
  );
  expect(holes(many.pipelines.get('shop')!)).toBe('2, 4, 6, 8 Dec and 2 more times');
});

test('a table is held to the days since it was first written', () => {
  const [first, ...later] = days('12-01', '12-02', '12-04', '12-05');
  const gaps = read([run(first), ...later.map((d) => run(d, 'orders'))], days('12-03'), {
    tables: [{ node: 'orders', lacks: days('12-03') }],
  });
  expect(lacking(gaps.pipelines.get('shop')!)).toBe('1 of 5 days missing');
  expect(lacking(gaps.tables.get('orders')!)).toBe('1 of 4 days missing');
});
