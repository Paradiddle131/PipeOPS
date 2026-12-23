import type { Tile } from '../graph/types.ts';
import type { Carried } from './types.ts';
import { lacking } from './words.ts';

/** A table that something is wrong with, and where that ends up in another one. */
export interface Touch {
  from: Tile;
  /** The charts of a dashboard, or else the columns, or else the tables it reads that hold it. Missing when it is all. */
  in?: ReadonlySet<string>;
  /** All of those: 5 columns. */
  of?: string;
  /** The columns are not its own, so its card has no other place for them. */
  tell?: true;
}

/** Lacking days come first, then rows. What a test only warns of was let through on purpose. */
const weight = ({ gap, odd }: Tile) => (gap ? 2 : odd ? 1 : 0);

/** Puts what is wrong further up on everything that is built on it, the worst in front. */
export function carry(tiles: Tile[], carried: ReadonlyMap<string, Carried[]>) {
  const by = new Map(tiles.map((t) => [t.key, t]));
  const into = (table: string, from: string) => carried.get(table)?.find((c) => c.from === from);
  for (const t of tiles) {
    const { parts, columns = [], kind } = t.node!;
    const reads = t.in.map((i) => tiles[i]);
    // who reads one table and says no more shows the columns of that one
    const only = !columns.length && reads.length === 1 ? reads[0].node!.columns : undefined;
    const found = (carried.get(t.key) ?? []).flatMap(({ from: key, columns: own }): Touch[] => {
      const from = by.get(key);
      if (!from) return [];
      if (t.stage === 'output') (from.spoils ??= []).push(t);
      const holds = (table: string) => table === key || !!into(table, key);
      const some = (word: string, names: string[] | undefined, of: number): Touch =>
        names && names.length < of ? { from, in: new Set(names), of: `${of} ${word}s` } : { from };
      if (parts) {
        const held = parts.filter((p) => p.tables?.some(holds)).map((p) => p.name);
        return [some(kind === 'report' ? 'page' : 'chart', held, parts.length)];
      }
      if (columns.length) return [some('column', own, columns.length)];
      if (only?.length)
        return [{ ...some('column', into(reads[0].key, key)?.columns, only.length), tell: true }];
      return [some('table', reads.map((r) => r.key).filter(holds), reads.length)];
    });
    if (found.length) t.touched = found.sort((a, b) => weight(b.from) - weight(a.from));
  }
}

/** What keeps someone from using all of it, if anything does. */
export const lacks = ({ touched: [first] = [] }: Tile) => (first && weight(first.from) ? first : undefined);

/** What its tile shows. Where data is delivered, what is wrong further up counts as well. */
export function marked(t: Tile): Pick<Tile, 'gap' | 'odd'> {
  const further = t.stage === 'output' ? lacks(t)?.from : undefined;
  const gap = t.gap ?? further?.gap;
  return { gap, odd: t.odd ?? (gap ? undefined : further?.odd) };
}

/** 8 days missing in 3 of 5 columns. */
export function holding({ from: { gap, odd }, in: some, of }: Touch): string {
  if (!some) {
    if (gap) return lacking(gap);
    return `Built on ${!odd!.rows ? 'an empty table' : odd!.rows < odd!.usual! ? 'too few rows' : 'too many rows'}`;
  }
  const what = gap
    ? `${gap.lacks.size} ${gap.every}${gap.lacks.size === 1 ? '' : 's'} missing`
    : !odd!.rows
      ? 'No data'
      : `Too ${odd!.rows < odd!.usual! ? 'few' : 'many'} rows`;
  return `${what} in ${some.size} of ${of}`;
}
