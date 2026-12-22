import { expect, test } from 'vitest';
import type { AccessFile, Read } from '../../src/access/types.ts';
import { withAccess } from '../../src/access/useAccess.ts';
import { choices, fromText, narrow, saying } from '../../src/graph/filter.ts';
import { tells } from '../../src/views/veil.ts';
import { graph } from './helpers.ts';

const read = (who: string, table: string, last: string): Read => ({
  ...{ who, table, columns: ['id'], days: { [last]: 1 }, first: last, last },
});
const file: AccessFile = {
  closed: { internal: { tables: ['pay', 'crm'], hidden: ['pay'] } },
  given: [{ node: 'report', personal: [['crm', 'email']], to: [] }],
  reads: [
    read('ada', 'crm', '2026-01-02'),
    read('bo', 'crm', '2026-01-05'),
    read('bo', 'gone', '2026-01-01'),
  ],
};
const plain = graph(
  [
    { id: 'pay', stage: 'raw', sensitivity: 'secret' },
    { id: 'crm', stage: 'mart', sensitivity: 'confidential' },
    { id: 'report', stage: 'output' },
  ],
  ['pay>crm', 'crm>report'],
);
const all = withAccess(plain, file);
const left = (rule: string) => narrow(all, [fromText(rule)!]).tiles.map((t) => t.key);

test('who read a table, the last one first, and who may not open it', () => {
  const crm = all.tiles[1].access!;
  expect(crm.reads.map((r) => r.who)).toEqual(['bo', 'ada']);
  expect(all.tiles.map((t) => t.access!.closed.map((c) => c.hidden))).toEqual([[true], [false], []]);
});

test('the map can be cut to what someone read, or to what an audience can open', () => {
  expect(left('reader:ada')).toEqual(['crm']);
  expect(left('closed:internal')).toEqual(['pay', 'crm']);
  expect(left('-closed:internal')).toEqual(['report']);
  expect(left('known:gives personal data')).toEqual(['report']);
  expect(saying(fromText('-closed:internal')!)).toEqual({ text: 'Open to internal', struck: false });
});

test('without the file nobody can filter on people, and a link with a name in it gives a warning', () => {
  expect(choices(plain, [], 'reader')).toEqual([]);
  expect(choices(plain, [], 'closed')).toEqual([]);
  const place = { domain: null, only: ['reader:ada'] } as unknown as Parameters<typeof tells>[0];
  expect(tells(place, all)).toEqual(['ada']);
});
