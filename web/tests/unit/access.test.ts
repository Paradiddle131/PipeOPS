import { expect, test } from 'vitest';
import type { AccessFile, Read, Rights } from '../../src/access/types.ts';
import { crowdOf } from '../../src/access/crowd.ts';
import { withAccess } from '../../src/access/useAccess.ts';
import { choices, fromText, narrow, saying } from '../../src/graph/filter.ts';
import { tells } from '../../src/views/veil.ts';
import { graph } from './helpers.ts';

const read = (who: string, table: string, last: string): Read => ({
  ...{ who, table, columns: ['id'], days: { [last]: 1 }, first: last, last },
});
const file: AccessFile = {
  closed: { internal: { tables: ['pay', 'crm'], hidden: ['pay'] } },
  personal: { crm: ['email'] },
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
  expect(left('known:personal data')).toEqual(['crm', 'report']);
  expect(saying(fromText('-closed:internal')!)).toEqual({ text: 'Open to internal', struck: false });
});

test('without the file nobody can filter on people, and a link with a name in it gives a warning', () => {
  expect(choices(plain, [], 'reader')).toEqual([]);
  expect(choices(plain, [], 'closed')).toEqual([]);
  const place = { only: ['reader:ada'] } as unknown as Parameters<typeof tells>[0];
  expect(tells(place, all)).toEqual(['ada']);
});

const rights: Rights = {
  asked_at: '2026-01-06',
  everything: ['root'],
  groups: ['staff'],
  given: [
    { who: 'ada', tables: ['crm', 'pay'] },
    { who: 'cy', tables: ['crm'], by: ['analysts'] },
    { who: 'robot', tables: ['crm'], columns: ['id'] },
    { who: 'staff', tables: ['crm'], unsure: ['email'] },
  ],
  above: [['pay', 'ada']],
};
const saw = { ...read('ada', 'crm', '2026-01-02'), personal: ['email'], node: 'report' };
const known = withAccess(plain, { ...file, reads: [saw, read('bo', 'crm', '2026-01-05')], rights });

test('who saw personal columns, and who else may', () => {
  const { people, rows, everything } = crowdOf(known.tiles);
  expect(rows.map((r) => r.tile.key)).toEqual(['crm']);
  expect([...rows[0].marks].map(([who, m]) => `${who} ${m.did}`).sort()).toEqual([
    'ada saw',
    'cy may',
    'staff unsure',
  ]);
  expect(people[0]).toEqual({ who: 'ada', saw: 1, may: 0 });
  expect(everything).toEqual(['root']);
  expect(known.tiles[2].access!.did).toEqual([saw]);
});

test('a table that is open to more than its label names them', () => {
  const { people, rows } = crowdOf(
    narrow(known, [fromText('known:open to more than its label')!]).tiles,
    true,
  );
  expect([rows.length, people.map((p) => p.who)]).toEqual([1, ['ada']]);
});

test('without rights nobody is said to be able to read', () => {
  expect(all.tiles[1].access!.may).toBeUndefined();
  expect(crowdOf(all.tiles).people).toEqual([]);
});
