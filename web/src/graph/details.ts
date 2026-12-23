import { looks } from '../trace/words.ts';
import type { Tile, View } from './types.ts';

/** What the map can say about its tables beyond their name and state. All of it is off until someone wants it. */
export const DETAILS = ['reasons', 'waiting', 'warnings', 'runs'] as const;
export type Detail = (typeof DETAILS)[number];
export type Details = ReadonlySet<Detail>;

export const readDetails = (text: string): Details => {
  const asked = text.split(',');
  return new Set(DETAILS.filter((d) => asked.includes(d)));
};
export const writeDetails = (on: Details) => DETAILS.filter((d) => on.has(d)).join();

/** The same tables, showing only these. */
export const dress = (all: View, on: Details): View => ({
  ...all,
  tiles: all.tiles.map((t) => ({ ...t, details: on })),
});

/** Those that would add something to this map. */
export const detailsFor = ({ tiles }: View): Detail[] => {
  const any: Record<Detail, (t: Tile) => unknown> = {
    reasons: (t) => t.why,
    waiting: (t) => t.why?.waits,
    warnings: (t) => looks(t) || t.node?.carries || t.node?.source_unknown || t.node?.unused_since,
    runs: (t) => t.runs.length || t.late?.expected,
  };
  return DETAILS.filter((d) => tiles.some(any[d]));
};

/** A run or a number that someone opened shows all there is about it. */
export const has = ({ details }: Tile, detail: Detail) => !details || details.has(detail);
/** Its reason is on the map, which takes a higher tile. */
export const tells = (t: Tile) => !!t.why && has(t, 'reasons');
