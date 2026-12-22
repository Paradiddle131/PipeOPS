import type { View } from '../graph/types.ts';
import type { Run, Visit } from './types.ts';

/** One time a run worked on a table. */
export interface Write extends Visit {
  run: Run;
  /** A blocked table has no times of its own, so this is when its run was. */
  ended: number;
}

/** One table as it was when the next step read it. */
export interface Step {
  node: string;
  /** What wrote what is in it. Missing for a source, and for a table no known run wrote. */
  write?: Write;
  /** The newest run since then that should have replaced it and did not. */
  missed?: Write;
  /** The newest data in a table it reads that came after it had read, so it is not in here. */
  newer?: Write;
  /** Indexes of the steps it was built from. */
  from: number[];
}

export interface Journey {
  /** The table asked about comes first, and every step comes before what it was built from. */
  steps: Step[];
  /** The first load on the way that is longest ago: the table is only as new as that. */
  oldest?: number;
}

const landed = (w: Write) => w.status === 'ok' && w.start !== undefined && w.end !== undefined;

/** Every time a run worked on a table, in the order they ended. */
export function writesOf(runs: Run[], node: string): Write[] {
  const writes = runs.flatMap((run): Write[] => {
    const visit = run.visits.get(node);
    return visit ? [{ ...visit, run, ended: visit.end ?? visit.start ?? run.start }] : [];
  });
  return writes.sort((a, b) => a.ended - b.ended);
}
/** The times that left new data in a table. */
export const versionsOf = (runs: Run[], node: string) => writesOf(runs, node).filter(landed);

/**
 * How a table came to hold what it holds at a moment, back through every run that fed it.
 *
 * One table can be several steps, because two readers may have seen two versions of it.
 */
export function journey(all: View, runs: Run[], node: string, at: number): Journey {
  const steps: Step[] = [];
  const known = new Map<string, number>();
  const found = new Map<string, Write[]>();
  const writes = (table: string) => {
    if (!found.has(table)) found.set(table, writesOf(runs, table));
    return found.get(table)!;
  };
  const tile = (table: string) => all.tiles[all.byKey.get(table)!];
  const parents = (table: string) => tile(table).in.map((i) => all.tiles[i].key);
  const isView = (table: string) => tile(table).node?.materialized === 'view';

  /** A view holds nothing, so what is behind it counts. */
  function newerThan(table: string, read: number, done = new Set([table])): Write | undefined {
    let newest: Write | undefined;
    for (const parent of parents(table)) {
      if (done.has(parent)) continue;
      done.add(parent);
      const last = isView(parent)
        ? newerThan(parent, read, done)
        : writes(parent).findLast((w) => landed(w) && w.ended <= at && w.ended > read);
      if (last && last.ended > (newest?.ended ?? 0)) newest = last;
    }
    return newest;
  }

  function visit(table: string, moment: number, path: Set<string>): number {
    const list = writes(table).filter((w) => w.ended <= moment);
    const last = list.findLast(landed);
    // whoever reads a view sees its parents as they are then
    const read = last && !isView(table) ? last.start! : moment;
    const key = `${table} ${last?.run.id} ${last?.span} ${read}`;
    if (known.has(key)) return known.get(key)!;

    const stopped = (w: Write) => w.status === 'failed' || w.status === 'blocked';
    const missed = list.findLast((w) => stopped(w) && w.ended > (last?.ended ?? -Infinity));
    const newer = last && !isView(table) ? newerThan(table, read) : undefined;
    const step: Step = { node: table, write: last, missed, newer, from: [] };
    const index = steps.push(step) - 1;
    known.set(key, index);
    const further = new Set(path).add(table);
    for (const parent of parents(table))
      if (!further.has(parent)) step.from.push(visit(parent, read, further));
    return index;
  }

  visit(node, at, new Set());
  return inOrder(steps);
}

/** Readers before what they read, and the oldest load: the earliest run with no run before it. */
function inOrder(steps: Step[]): Journey {
  const order: number[] = [];
  const done = new Set<number>();
  const fed = steps.map(() => false);
  const walk = (index: number): boolean => {
    if (!done.has(index)) {
      done.add(index);
      fed[index] = steps[index].from.map((i) => walk(i) || steps[i].write !== undefined).some(Boolean);
      order.push(index);
    }
    return fed[index];
  };
  walk(0);
  order.reverse();
  const place = new Map(order.map((old, now) => [old, now]));
  const sorted = order.map((i) => ({ ...steps[i], from: steps[i].from.map((f) => place.get(f)!) }));
  const intakes = order.flatMap((i, now) => (steps[i].write && !fed[i] ? [now] : []));
  const oldest = intakes.sort((a, b) => sorted[a].write!.start! - sorted[b].write!.start!)[0];
  return { steps: sorted, oldest };
}
