import { took } from '../trace/words.ts';
import type { GraphNode, Spent, Tile } from './types.ts';

/** `4.2 TB`, as BigQuery bills it. */
export function amount(bytes: number): string {
  const units = ['B', 'kB', 'MB', 'GB', 'TB', 'PB'];
  const step = Math.min(units.length - 1, Math.floor(Math.log10(Math.max(bytes, 1)) / 3));
  const n = bytes / 1000 ** step;
  return `${n < 9.95 ? Math.round(n * 10) / 10 : Math.round(n)} ${units[step]}`;
}

/** What it took in a few letters: money goes by what BigQuery read, where that is known. */
export const cost = ({ seconds, bytes }: Pick<Spent, 'seconds' | 'bytes'>) =>
  bytes ? amount(bytes) : took(seconds * 1000);

/** What building all of these took together, or nothing when nobody knows. */
export function builtTogether(tiles: Tile[]): string | null {
  const known = tiles.flatMap((t) => t.node?.built ?? []);
  const sum = (key: 'seconds' | 'bytes') => known.reduce((all, b) => all + (b[key] ?? 0), 0);
  return known.length ? cost({ seconds: sum('seconds'), bytes: sum('bytes') }) : null;
}

export const UNUSED = 'nobody uses it';
/** Nobody read it or anything made from it, as far back as the query log goes. */
export const isUnused = (node?: GraphNode) => !!node?.unused_since;
