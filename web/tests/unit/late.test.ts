import { expect, test, vi } from 'vitest';
import { readGraph } from '../../src/graph/load.ts';
import type { GraphFile, GraphNode } from '../../src/graph/types.ts';
import { holdsOf } from '../../src/trace/holds.ts';
import type { LateFile, Problem } from '../../src/trace/types.ts';
import { lateness, watch } from '../../src/trace/words.ts';

const node = (id: string, status: GraphNode['status'] = 'ok'): GraphNode => ({
  id,
  status,
  name: id,
  kind: 'model',
  stage: 'mart',
  sensitivity: 'internal',
  sensitivity_inherited: 'internal',
});
const at = (time: string) => `2026-01-01T${time}:00`;
const late = (id: string, more: Partial<LateFile> = {}): LateFile => ({
  node: id,
  usual: at('02:06'),
  expected: at('02:19'),
  trace: 'night',
  span: 'build',
  sure: 'known',
  text: 'The build waited 8 min to start',
  ...more,
});
const read = (nodes: GraphNode[], list: LateFile[], problems: Problem[] = [], links: string[] = []) => {
  const file: GraphFile = {
    schema_version: '1',
    platform: 'test',
    generated_at: at('02:10'),
    nodes,
    edges: links.map((l) => ({ from: l[0], to: l[1] })),
  };
  return readGraph(file, {
    late: new Map(list.map((l) => [l.node, l])),
    problems: new Map(problems.map((p) => [p.id, p])),
  });
};
const problem = (id: string, failed: string[], held_up: string[], over?: string): Problem => ({
  ...{ id, failed, held_up, sure: 'known', text: id, trace: 'night', span: 'load', began: failed },
  times: [{ since: at('02:00'), last: at('02:00'), over, runs: ['night'] }],
});
const missing = { pipeline: 'ads', due: at('02:00'), since: at('01:00') };
const never = { expected: undefined, span: 'load', text: 'ads could not be loaded' };

test('a table whose next run will not come stays healthy until it is due, and is something to look at', () => {
  const never = { expected: undefined, earliest: undefined, latest: undefined };
  const { tiles } = read([node('a'), node('b')], [late('a', { ...never, ahead: true })]);
  expect(tiles.map((t) => [t.status, watch(t)])).toEqual([
    ['ok', 'The build waited 8 min to start'],
    ['ok', ''],
  ]);
});

test('what will come later than usual counts as late, and what will not come by itself as waiting', () => {
  const { tiles } = read(
    [node('a'), node('b'), node('c'), node('d', 'failed'), node('e', 'blocked'), node('f')],
    [late('a'), late('b', never), late('c', { ...never, earliest: at('02:30') }), late('d'), late('e')],
  );
  expect(tiles.map((t) => t.status)).toEqual(['stale', 'blocked', 'stale', 'failed', 'blocked', 'ok']);
});

test('tables held up by the same thing are one entry, the largest in front', () => {
  const { tiles } = read(
    [node('a'), node('b'), node('c'), node('d')],
    [late('a', never), late('b'), late('c')],
  );
  expect(holdsOf(tiles, tiles).map((h) => [(h.problem ?? h.late).text, h.tiles.map((t) => t.key)])).toEqual([
    ['The build waited 8 min to start', ['b', 'c']],
    ['ads could not be loaded', ['a']],
  ]);
});

test('what an open problem stopped is failed or waiting, whatever the tools that build tables say', () => {
  const problems = [problem('lock', ['c'], [], at('02:05')), problem('login', ['a'], ['b', 'd'])];
  const { tiles } = read([node('a'), node('b', 'unknown'), node('c'), node('d')], [late('d')], problems);
  expect(tiles.map((t) => t.status)).toEqual(['failed', 'blocked', 'ok', 'blocked']);
  const waiting = tiles.filter((t) => t.status === 'blocked');
  expect(holdsOf(waiting, tiles).map((h) => [h.id, h.tiles.map((t) => t.key)])).toEqual([
    ['login', ['a', 'b', 'd']],
  ]);
});

test('it says when something usually comes and when it is expected now', () => {
  expect(lateness(late('a'))).toBe('Usually there at 02:06, now expected at 02:19');
  expect(lateness(late('a', { expected: undefined, earliest: at('02:30') }))).toBe(
    'Usually there at 02:06, not before 02:30',
  );
  expect(lateness(late('a', never))).toBe('Usually there at 02:06, and will not come by itself');
});

test('the first table of a problem says why in a few words, and how many wait for it', () => {
  const said = (text: string, failed: string[], held_up: string[]) => {
    const tables = ['a', 'b', 'c'].map((id) => ({ ...node(id), name: `raw_${id}` }));
    const { tiles, links } = read(tables, [], [{ ...problem('p', failed, held_up), text }], ['ab', 'bc']);
    return [tiles.map((t) => t.why && [t.why.text, t.why.waits]), links.map((l) => l.held)];
  };
  expect(said('raw_b ran out of memory', ['b'], ['c'])).toEqual([
    [undefined, ['ran out of memory', 1], undefined],
    [false, true],
  ]);
  expect(said('raw_b could not be written: the server did not answer', ['b'], [])[0]).toEqual([
    undefined,
    ['the server did not answer', 0],
    undefined,
  ]);
  expect(said('The code of raw_a changed, and that broke it', ['b'], ['c'])[0][1]).toEqual([
    'Gold a changed',
    1,
  ]);
  // nothing on the map failed, so the first one that waits says it
  expect(said('shop.example did not answer', [], ['c', 'b'])[0]).toEqual([
    undefined,
    ['No answer from shop.example', 2],
    undefined,
  ]);
});

test('a run that never came makes tables late, not waiting, and says since when once that is long ago', () => {
  const paused = late('a', { ...never, missing, text: 'ads is paused in Airflow' });
  const { tiles } = read([node('a')], [paused]);
  expect(tiles[0].status).toBe('stale');
  expect(holdsOf(tiles, tiles).map((h) => [h.late?.text, h.tiles.length])).toEqual([
    ['ads is paused in Airflow', 1],
  ]);
  vi.useFakeTimers({ now: Date.parse(at('03:00')) });
  expect(lateness(paused)).toBe('Usually there at 02:06, and will not come by itself');
  vi.setSystemTime(Date.parse('2026-01-20T03:00:00'));
  expect(lateness(paused)).toBe('Due since 1 Jan 02:06, and will not come by itself');
  vi.useRealTimers();
});
