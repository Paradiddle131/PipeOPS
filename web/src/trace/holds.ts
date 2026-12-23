import { STAGE_LABEL, type Tile } from '../graph/types.ts';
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

/** The reason of each problem without what its place on the map says already, for the table where it shows first. */
export function reasons(all: Tile[]): Map<Tile, NonNullable<Tile['why']>> {
  const found = new Map<Tile, NonNullable<Tile['why']>>();
  const wrong = all.filter((t) => t.problem);
  for (const { problem, tiles } of holdsOf(wrong, all)) {
    const own = new Set(tiles.map((t) => t.index));
    const first = tiles.find((t) => !t.in.some((i) => own.has(i))) ?? tiles[0];
    const at = tiles[0].status === 'failed' ? tiles[0] : first;
    found.set(at, {
      text: brief(problem!.text, at, all),
      waits: tiles.filter((t) => t.status === 'blocked').length,
    });
  }
  return found;
}

function brief(text: string, { name }: Tile, all: Tile[]): string {
  const code = /^Broken by a change to (\S+)/.exec(text)?.[1];
  const other = code !== name && all.find((t) => t.name === code);
  // as the map calls it, and other layers can have a table of that name
  if (other) return `${STAGE_LABEL[other.stage]} ${other.label} changed`;
  if (code) return `${code === name ? 'its code' : code} changed`;
  // the end of a long line is what gets cut
  const silent = /^(\S+\.\S+) did not answer$/.exec(text)?.[1];
  if (silent) return `No answer from ${silent}`;
  return text.startsWith(name) ? text.slice(name.length).split(': ').at(-1)!.trim() : text;
}
