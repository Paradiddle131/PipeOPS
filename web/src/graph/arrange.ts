import { ago } from '../panels/ago.ts';
import { brief, SHORT } from '../trace/words.ts';
import { valuesOf, wordFor } from './filter.ts';
import { amount } from './spent.ts';
import type { Tile, View } from './types.ts';

/** What lanes stand for. */
export const GROUPS = ['domain', 'owner', 'level'] as const;
export type Group = (typeof GROUPS)[number];
export const isGroup = (text: string | null): text is Group => GROUPS.some((g) => g === text);

/** How long the last run that went well took, in milliseconds. */
const took = (t: Tile) =>
  (t.runs.findLast((r) => r.state === 'ok' && r.size > 0)?.size ?? 0) * 1000 || undefined;
const reached = (t: Tile) => (t.node?.last_run_at ? Date.parse(t.node.last_run_at) : undefined);

export interface Order {
  /** The highest comes first. Tables without a value come last. */
  value: (t: Tile) => number | undefined;
  /** The value in a few letters, for on its tile. */
  say: (value: number) => string;
}
/** What comes first in each group. Trouble does, unless someone asks for one of these. */
export const ORDERS = {
  read: { value: (t) => t.feeds, say: (n) => SHORT.format(n) },
  slow: { value: took, say: brief },
  build: { value: (t) => t.node?.built?.seconds, say: (s) => brief(s * 1000) },
  ask: { value: (t) => t.node?.asked?.seconds, say: (s) => brief(s * 1000) },
  scan: {
    value: (t) => (t.node?.built?.bytes ?? 0) + (t.node?.asked?.bytes ?? 0) || undefined,
    say: amount,
  },
  large: { value: (t) => t.node?.rows, say: (n) => SHORT.format(n) },
  old: {
    value: (t) => reached(t) && -reached(t)!,
    say: (n) =>
      ago(new Date(-n).toISOString(), Date.now()).replace(/ ago$/, '').replace('less than an hour', '< 1 h'),
  },
} satisfies Record<string, Order>;
export type Sort = keyof typeof ORDERS;
export const SORTS = Object.keys(ORDERS) as Sort[];
export const isSort = (text: string | null): text is Sort => SORTS.some((s) => s === text);

/** With so many different values on its tiles an order says enough, or when every table has its own. */
const TELLS = 3;
/** Tables that were all filled within a day are not old or new. */
const DAY = 24 * 3600 * 1000;
/** The orders that tell these tables apart, and the one that is on. */
export const sortsFor = (all: View, on: Sort | null = null) => {
  const known = SORTS.filter((s) => {
    const { value, say }: Order = ORDERS[s];
    const values = all.tiles.map(value).filter((v) => v !== undefined);
    if (s === 'old' && s !== on && Math.max(...values) - Math.min(...values) < DAY) return false;
    const different = new Set(values.map(say)).size;
    const own = different > 1 && different === values.length;
    return s === on || (values.some(Boolean) && (own || different >= TELLS));
  });
  // the last run says little next to what all of them took
  return known.filter((s) => s !== 'slow' || s === on || !known.includes('build'));
};

const LEVELS = ['public', 'internal', 'confidential', 'secret'];

const groupOf = (t: Tile, by: Group): string => {
  if (by === 'domain') return t.domain;
  const [value] = valuesOf(t, by);
  return value ? wordFor({ field: by, value }) : 'No owner';
};

/** The ways to group that make more than one group, with the one that is on. Nothing when there is no choice. */
export const groupsFor = (all: View, on: Group): Group[] => {
  const found = GROUPS.filter(
    (by) => by === 'domain' || by === on || new Set(all.tiles.map((t) => groupOf(t, by))).size > 1,
  );
  return found.length > 1 ? found : [];
};

/** The same tables with something else than their domain as their lane. */
export const regroup = (all: View, by: Group): View => ({
  ...all,
  ...(by !== 'domain' && { tiles: all.tiles.map((t) => ({ ...t, home: t.domain, domain: groupOf(t, by) })) }),
  ...(by === 'level' && { lanes: LEVELS.map((value) => wordFor({ field: by, value })) }),
});
