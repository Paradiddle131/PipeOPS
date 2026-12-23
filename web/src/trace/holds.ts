import type { Tile } from '../graph/types.ts';
import type { LateFile, Problem } from './types.ts';

/** Something that went wrong, or that makes tables late. */
export type Hold = { id: string; tiles: Tile[] } & (
  { problem: Problem; late?: undefined } | { late: LateFile; problem?: undefined }
);
/** One entry per thing that keeps some tables from being as they should, the one with most tables in front. */
export function holdsOf(some: Tile[], all: Tile[]): Hold[] {
  const by = new Map<string, Hold>();
  for (const { problem, late } of some) {
    if (problem && !by.has(problem.id)) {
      const tiles = all.filter((t) => t.problem === problem);
      tiles.sort((a, b) => Number(b.status === 'failed') - Number(a.status === 'failed'));
      by.set(problem.id, { id: problem.id, problem, tiles });
    } else if (late && !problem) {
      const id = holding(late);
      if (!by.has(id)) by.set(id, { id, late, tiles: some.filter((t) => t.late && holding(t.late) === id) });
    }
  }
  return [...by.values()].sort((a, b) => b.tiles.length - a.tiles.length);
}
const holding = ({ trace, span, text }: LateFile) => `${trace}|${span}|${text}`;
