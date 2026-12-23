import { expect, test } from 'vitest';
import { readGraph } from '../../src/graph/load.ts';
import type { GraphFile, GraphNode } from '../../src/graph/types.ts';
import { holdsOf } from '../../src/trace/holds.ts';
import type { LateFile, Problem } from '../../src/trace/types.ts';
import { lateness } from '../../src/trace/words.ts';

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
const read = (nodes: GraphNode[], list: LateFile[], problems: Problem[] = []) => {
  const file: GraphFile = {
    schema_version: '1',
    platform: 'test',
    generated_at: at('02:10'),
    nodes,
    edges: [],
  };
  return readGraph(
    file,
    new Map(list.map((l) => [l.node, l])),
    [],
    undefined,
    new Map(problems.map((p) => [p.id, p])),
  );
};
const never = { expected: undefined, span: 'load', text: 'ads could not be loaded' };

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
  const problem = (id: string, failed: string[], held_up: string[], over?: string): Problem => ({
    ...{ id, failed, held_up, sure: 'known', text: id, trace: 'night', span: 'load', began: failed },
    times: [{ since: at('02:00'), last: at('02:00'), over, runs: ['night'] }],
  });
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
