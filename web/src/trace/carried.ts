import { has } from '../graph/details.ts';
import type { Tile } from '../graph/types.ts';
import type { Carried, Rows } from './types.ts';
import { compared, lacking, looks, thenAndNow } from './words.ts';

/** Some of the charts or metrics of a dashboard, or else of the columns, or else of the tables it reads. */
export interface Some {
  /** Missing when it is all of them, or nobody can tell. */
  in?: ReadonlySet<string>;
  /** How many there are: 5 columns. */
  of?: string;
}
/** A table that something is wrong with, and where that ends up in another one. */
export interface Touch extends Some {
  from: Tile;
  /** What was wrong there when this was built, and is not any more. */
  was?: Rows;
  /** Nothing that this one reads holds it any more, so here is where to put it right. */
  first?: boolean;
  /** The columns are not its own, so its card has no other place for them. */
  tell?: true;
}

const some = (word: string, names: string[] | undefined, of: number): Some =>
  names?.length && names.length < of ? { in: new Set(names), of: `${of} ${word}s` } : {};

/** Which charts, metrics or tables of something that reads tables hold one of a kind. Null when it is no metric. */
function reading(t: Tile, tiles: Tile[], is: (table: string) => boolean, own?: string[]): Some | null {
  const { parts, kind } = t.node!;
  if (!parts) return some('table', t.in.map((i) => tiles[i].key).filter(is), t.in.length);
  // of a metric the columns are known, so not all that its tables hold counts
  const held = parts.filter((p) => (p.metric && own ? own.includes(p.name) : p.tables?.some(is)));
  const names = held.map((p) => p.name);
  if (parts.every((p) => p.metric)) return names.length ? some('metric', names, parts.length) : null;
  return some(kind === 'report' ? 'page' : 'chart', names, parts.length);
}

/** What of a delivery waits or is late, when the rest of it is as it should be. */
export function waiting(t: Tile, tiles: Tile[], byKey: ReadonlyMap<string, number>): Some | undefined {
  if (t.stage !== 'output' || (t.status !== 'blocked' && t.status !== 'stale')) return undefined;
  const has = (at: string) => {
    const status = tiles[byKey.get(at)!]?.status;
    return status === t.status || (t.status === 'blocked' && status === 'failed');
  };
  const held = reading(t, tiles, has);
  return held?.in?.size ? held : undefined;
}

/** What looks wrong with rows that came without a failure. */
export interface Marks extends Pick<Tile, 'gap'> {
  odd?: Rows;
}

/** Lacking days come first, then rows. What a test only warns of was let through on purpose. */
const weight = (touch: Touch) => {
  const { gap, odd } = wrongIn(touch);
  return gap ? 2 : odd ? 1 : 0;
};

/** What was wrong with the table when this was built on it. */
export const wrongIn = ({ from, was }: Touch): Marks => (was ? { odd: was } : from);

/** Puts what is wrong further up on everything that is built on it, the worst in front. */
export function carry(tiles: Tile[], carried: ReadonlyMap<string, Carried[]>) {
  const by = new Map(tiles.map((t) => [t.key, t]));
  const into = (table: string, from: string) => carried.get(table)?.find((c) => c.from === from);
  for (const t of tiles) {
    const { parts, columns = [] } = t.node!;
    // who reads one table and says no more shows the columns of that one
    const [read, ...more] = t.in.map((i) => tiles[i]);
    const only = !columns.length && !more.length ? read?.node!.columns : undefined;
    const found = (carried.get(t.key) ?? []).flatMap(
      ({ from: key, columns: own, rows, now, cut }): Touch[] => {
        const from = by.get(key);
        if (!from) return [];
        const was = rows === undefined && !cut ? undefined : { rows, usual: now, cut };
        const about = { from, was, first: !!was && !t.in.some((i) => into(tiles[i].key, key)) };
        if (columns.length && !parts) return [{ ...about, ...some('column', own, columns.length) }];
        if (only?.length && !parts)
          return [{ ...about, ...some('column', into(read.key, key)?.columns, only.length), tell: true }];
        const holds = (table: string) => (table === key ? !was : !!into(table, key));
        const held = reading(t, tiles, holds, own);
        return held ? [{ ...about, ...held }] : [];
      },
    );
    if (t.stage === 'output') for (const { from, was } of found) if (!was) (from.spoils ??= []).push(t);
    if (found.length) t.touched = found.sort((a, b) => weight(b) - weight(a));
  }
}

export const looked = ({ from, was }: Touch) => (was ? thenAndNow(was) : looks(from));

/** What keeps someone from using all of it, if anything does. */
export const lacks = ({ touched: [first] = [] }: Tile) => (first && weight(first) ? first : undefined);

/** What its tile shows. Where data is delivered or has to be put right, what is wrong further up counts too. */
export function marked(t: Tile): Marks {
  const touch = lacks(t);
  const further = touch && (t.stage === 'output' || touch.first) ? wrongIn(touch) : undefined;
  const gap = t.gap ?? further?.gap;
  return { gap, odd: t.odd ?? (gap ? undefined : further?.odd) };
}

/** The same, where someone wants such marks. */
export const shown = (t: Tile): Marks => (has(t, 'warnings') ? marked(t) : {});

const BUILT_ON = { none: 'an empty table', fewer: 'too few rows', more: 'too many rows' };
/** 8 days missing in 3 of 5 columns. */
export function holding(touch: Touch): string {
  const { in: held, of } = touch;
  const { gap, odd } = wrongIn(touch);
  if (!held) {
    if (gap) return lacking(gap);
    return `Built on ${odd!.cut === 'sample' ? 'a sample' : BUILT_ON[compared(odd!)]}`;
  }
  const what = gap
    ? `${gap.lacks.size} ${gap.every}${gap.lacks.size === 1 ? '' : 's'} missing`
    : odd!.cut === 'sample'
      ? 'Only a sample'
      : { none: 'No data', fewer: 'Too few rows', more: 'Too many rows' }[compared(odd!)];
  return `${what} in ${held.size} of ${of}`;
}
