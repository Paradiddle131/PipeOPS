import { expect, test } from 'vitest';
import type { Promised } from '../../src/graph/types.ts';
import { brokenTests } from '../../src/panels/Tips.tsx';
import { graph } from './helpers.ts';

const said = (is: string) => {
  const tests: Promised[] = [{ is, state: 'fail' }];
  const [tile] = graph([{ id: 'sales', stage: 'mart', status: 'failed', tests }], []).tiles;
  return brokenTests({ ...tile, tests: 13, failedTests: 1 });
};

test('a test with a name of its own is named when it fails, one of dbt itself is counted', () => {
  expect(said('totals_match_the_ledger')).toBe('totals_match_the_ledger');
  expect(said('unique')).toBe('1 of 13 tests');
});
