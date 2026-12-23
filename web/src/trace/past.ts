import type { Tile, View } from '../graph/types.ts';
import { journey, versionsOf, type Step, type Write } from './journey.ts';
import type { LinkFile, Past, Run, Span, Trace, Visit } from './types.ts';
import { when } from './words.ts';

/** In the address, `of:orders` stands for the data that is in a table now, `of:orders@<run>` for what a run left in it. */
const MARK = 'of:';
export const pastId = (node: string, run?: string) => MARK + node + (run ? `@${run}` : '');
export const isPast = (id: string | null) => !!id?.startsWith(MARK);

/** What is in a table, in a few facts. */
export function pastOf(all: View, runs: Run[], node: string): Past | null {
  const { steps, oldest } = journey(all, runs, node, Infinity);
  return oldest === undefined ? null : facts(all, steps, oldest);
}

function facts(all: View, steps: Step[], oldest: number): Past {
  const name = (key: string) => all.tiles[all.byKey.get(key)!].name;
  const last = steps.find((s) => s.newer);
  const [node, newer] = [last?.node, last?.newer];
  return {
    node: steps[0].node,
    asOf: steps[oldest].write!.start!,
    runs: new Set(steps.flatMap((s) => s.write?.run ?? [])).size,
    behind: newer && {
      node: node!,
      name: name(node!),
      by: newer.node,
      newer: name(newer.node),
      at: newer.ended,
    },
  };
}

/** Every version of a table, newest first, as runs to step through. */
export function versions(all: View, runs: Run[], node: string): Run[] {
  const tile = all.tiles[all.byKey.get(node)!];
  const list = versionsOf(runs, node).reverse();
  return list.map((w, i) => ({
    ...empty(tile, w.start!, w.ended),
    id: pastId(node, i ? w.run.id : undefined),
    past: { node, asOf: w.start!, runs: 1 },
  }));
}

const empty = (tile: Tile, start: number, end: number): Run => ({
  id: pastId(tile.key),
  name: tile.name,
  status: 'ok',
  start,
  end,
  waited: 0,
  spans: 0,
  steps: [],
  visits: new Map(),
});

/** The runs that led to what is in a table, as one trace, so that it opens the way a run does. */
export function readPast(all: View, runs: Run[], id: string): Trace | null {
  const [node, version] = id.slice(MARK.length).split(/@(?=[^@]*$)/);
  if (!all.byKey.has(node)) return null;
  const until = version ? versionsOf(runs, node).findLast((w) => w.run.id === version)?.ended : Infinity;
  if (until === undefined) return null;
  const { steps, oldest } = journey(all, runs, node, until);
  if (oldest === undefined) return null;

  const tile = all.tiles[all.byKey.get(node)!];
  const writes = steps.flatMap((s) => s.write ?? []);
  const start = Math.min(...writes.map((w) => w.start!));
  const run = { ...empty(tile, start, Math.max(...writes.map((w) => w.ended))), id };
  run.past = facts(all, steps, oldest);
  const root = toSpan({ id, name: tile.name, kind: 'run', start, end: run.end });
  const byId = new Map([[id, root]]);
  const tasks = new Map<Run, Span>();
  const spanId = (w: Write) => `${w.run.id}/${w.span}`;

  const put = (parent: Span, span: Span) => {
    span.parent = parent;
    parent.children.push(span);
    byId.set(span.id, span);
    return span;
  };
  /** Each run is a frame around its tables, only as wide as those. */
  const add = (w: Write): Span => {
    const known = byId.get(spanId(w));
    if (known) return known;
    const own = { id: w.run.id, name: `${w.run.name}, ${when(w.run)}`, kind: 'task' };
    const task = tasks.get(w.run) ?? put(root, toSpan({ ...own, start: w.start, end: w.ended }));
    tasks.set(w.run, task);
    task.start = Math.min(task.start!, w.start!);
    task.end = Math.max(task.end!, w.ended);
    const name = all.tiles[all.byKey.get(w.node)!].name;
    const { start, ended: end, rows } = w;
    return put(task, toSpan({ id: spanId(w), name, kind: 'model', start, end, rows, writes: [w.node] }));
  };
  const visit = (span: Span, of: string): Visit => ({
    node: of,
    span: span.id,
    status: 'ok',
    start: span.start,
    end: span.end,
    rows: span.rows,
  });

  /** What a step read, through views and anything else that no run wrote. */
  const read = (s: Step): Step[] => s.from.flatMap((i) => (steps[i].write ? [steps[i]] : read(steps[i])));
  for (const step of steps) {
    const { write } = step;
    if (!write) continue;
    const span = add(write);
    const seen = new Set(span.after.map((l) => l.span));
    const before = read(step).flatMap((s): LinkFile[] => {
      const from = spanId(s.write!);
      return seen.has(from) || !seen.add(from) ? [] : [{ span: from, why: 'data', node: s.node }];
    });
    span.after.push(...before);
    // the newest version is the one on the map
    const other = run.visits.get(step.node);
    if (!other || other.end! < span.end!) run.visits.set(step.node, visit(span, step.node));
  }
  // a dashboard shows new data from the moment the last table it reads is ready
  const first = steps[0];
  if (!first.write) {
    const from = read(first).map((s) => spanId(s.write!));
    const at = Math.max(...from.map((f) => byId.get(f)!.end!));
    const after = from.map((span): LinkFile => ({ span, why: 'data' }));
    const span = toSpan({
      id: 'shown',
      name: tile.name,
      kind: 'step',
      start: at,
      end: at,
      writes: [node],
      after,
    });
    run.visits.set(node, visit(put(root, span), node));
  }
  // newer data that nobody on the way has read yet stands apart
  const behind = new Map<string, string>();
  for (const { node: reader, newer } of steps) {
    if (!newer) continue;
    behind.set(reader, newer.node);
    if (byId.has(spanId(newer))) continue;
    add(newer).later = true;
    run.end = root.end = Math.max(run.end, newer.ended);
  }
  run.spans = byId.size - 1;

  // the way of the load that is longest ago
  const slow = new Set<string>();
  const next = new Map<number, number>();
  steps.forEach((s, i) => s.from.forEach((f) => next.set(f, next.get(f) ?? i)));
  for (let i: number | undefined = oldest; i !== undefined; i = next.get(i)) {
    const { write } = steps[i];
    if (write) for (const s of [spanId(write), write.run.id]) slow.add(s);
    else if (i === 0) slow.add('shown');
  }
  return {
    ...{ run, root, byId, slow, behind },
    ...{ tests: new Map(), causes: [], held: new Set(), changes: new Map(), spent: [] },
  };
}

const toSpan = (s: Partial<Span> & Pick<Span, 'id' | 'name' | 'kind'>): Span => ({
  status: 'ok',
  children: [],
  writes: [],
  checks: [],
  after: [],
  ...s,
});
