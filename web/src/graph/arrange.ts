import { ago } from '../panels/ago.ts';
import { took as lasted } from '../trace/words.ts';
import { valuesOf, wordFor } from './filter.ts';
import { amount } from './spent.ts';
import type { Tile, View } from './types.ts';

/** What lanes stand for. Without one, everything is a single set of tables by layer. */
export const GROUPS = ['domain', 'owner', 'level', 'none'] as const;
export type Group = (typeof GROUPS)[number];
export const isGroup = (text: string | null): text is Group => GROUPS.some((g) => g === text);

const short = new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 1 });
/** How long the last run that went well took, in milliseconds. */
const took = (t: Tile) =>
  (t.runs.findLast((r) => r.state === 'ok' && r.size > 0)?.size ?? 0) * 1000 || undefined;
const brief = (ms: number) => lasted(ms).split(' ').slice(0, 2).join(' ');
const reached = (t: Tile) => (t.node?.last_run_at ? Date.parse(t.node.last_run_at) : undefined);

export interface Order {
  /** The highest comes first. Tables without a value come last. */
  value: (t: Tile) => number | undefined;
  /** The value in a few letters, for on its tile. */
  say: (value: number) => string;
}
/** What comes first in each group. Trouble does, unless someone asks for one of these. */
export const ORDERS = {
  read: { value: (t) => t.feeds, say: (n) => short.format(n) },
  slow: { value: took, say: brief },
  build: { value: (t) => t.node?.built?.seconds, say: (s) => brief(s * 1000) },
  ask: { value: (t) => t.node?.asked?.seconds, say: (s) => brief(s * 1000) },
  scan: {
    value: (t) => (t.node?.built?.bytes ?? 0) + (t.node?.asked?.bytes ?? 0) || undefined,
    say: amount,
  },
  large: { value: (t) => t.node?.rows, say: (n) => short.format(n) },
  old: {
    value: (t) => reached(t) && -reached(t)!,
    say: (n) =>
      ago(new Date(-n).toISOString(), Date.now()).replace(/ ago$/, '').replace('less than an hour', '< 1 h'),
  },
} satisfies Record<string, Order>;
export type Sort = keyof typeof ORDERS;
export const SORTS = Object.keys(ORDERS) as Sort[];
export const isSort = (text: string | null): text is Sort => SORTS.some((s) => s === text);

/** The orders that tell these tables apart, and the one that is on. */
export const sortsFor = (all: View, on: Sort | null = null) => {
  const known = SORTS.filter((s) => all.tiles.some((t) => ORDERS[s].value(t)));
  // the last run says little next to what all of them took
  return known.filter((s) => s !== 'slow' || s === on || !known.includes('build'));
};

const LEVELS = ['public', 'internal', 'confidential', 'secret'];

export const groupOf = (t: Tile, by: Group): string => {
  if (by === 'domain') return t.domain;
  if (by === 'none') return '';
  const [value] = valuesOf(t, by);
  return value ? wordFor({ field: by, value }) : 'No owner';
};

/** The same tables with something else than their domain as their lane. */
export const regroup = (all: View, by: Group): View => ({
  ...all,
  ...(by !== 'domain' && { tiles: all.tiles.map((t) => ({ ...t, domain: groupOf(t, by) })) }),
  ...(by === 'level' && { lanes: LEVELS.map((value) => wordFor({ field: by, value })) }),
});

/** Two letters for each name that tell them apart. What all of them end in, such as "team", says nothing. */
export function initials(names: string[]): Map<string, string> {
  const words = names.map((n) => n.split(/[\s._@-]+/).filter(Boolean));
  const same = words.length > 1 && words.every((w) => w.length > 1 && w.at(-1) === words[0].at(-1));
  return new Map(
    names.map((name, i) => {
      const [first = '?', second] = same ? words[i].slice(0, -1) : words[i];
      return [
        name,
        second
          ? first[0].toUpperCase() + second[0].toUpperCase()
          : first[0].toUpperCase() + first.slice(1, 2),
      ];
    }),
  );
}
