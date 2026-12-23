import { expect, test } from 'vitest';
import { logOf, opens } from '../../src/trace/log.ts';
import type { Span } from '../../src/trace/types.ts';
import { whomOf } from '../../src/trace/whom.ts';
import { graph } from './helpers.ts';

const span = (name: string, kind: string, more: Partial<Span> = {}): Span =>
  ({ id: name, name, kind, status: 'failed', children: [], ...more }) as Span;

test('a step shows its own log, that of its last try, or that of the task it was part of', () => {
  const first = span('try 1', 'attempt', { log: { tail: ['first'] } });
  const last = span('try 2', 'attempt', { log: { tail: ['19:41:50  last', '  why'], of: 40 } });
  const task = span('build', 'task', { children: [first, last] });
  first.parent = last.parent = task;
  const model = span('fct_orders', 'model', { parent: last });
  const said = { lines: ['last', '  why'], of: 40, url: undefined, step: 'build' };
  expect(logOf(task)).toEqual(said);
  expect(logOf(model)).toEqual(said);
  expect(logOf(span('alone', 'task'))).toBeNull();
});

test('a log on someone’s own computer is no link for others', () => {
  expect(opens('http://localhost:8080/dags', 'pipeops.example.com')).toBe(false);
  expect(opens('http://localhost:8080/dags', 'localhost')).toBe(true);
  expect(opens('https://airflow.example.com/dags', 'pipeops.example.com')).toBe(true);
  expect(opens('javascript:alert(1)', 'localhost')).toBe(false);
});

test('a problem concerns the owners of its tables and of all that is delivered from them', () => {
  const all = graph(
    [
      { id: 'a', stage: 'raw', owner: 'Sales' },
      { id: 'b', stage: 'mart' },
      { id: 'c', owner: 'Finance', stage: 'output' },
      { id: 'd', owner: 'Other', stage: 'output' },
    ],
    ['a>b', 'b>c'],
  );
  const { ends, owners } = whomOf(all, [all.tiles[0], all.tiles[1]]);
  expect(ends.map((t) => t.key)).toEqual(['c']);
  expect(owners).toEqual([
    ['Sales', 1],
    ['Finance', 1],
    [null, 1],
  ]);
});
