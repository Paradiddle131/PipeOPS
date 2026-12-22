import type { Tile } from '../graph/types.ts';
import { plural } from '../panels/Tips.tsx';
import type { Asked, How, Part, ValueFile } from './types.ts';

const HOW: Record<How, string> = {
  identity: 'Copied as it is',
  transformation: 'Calculated',
  aggregation: 'Added up over rows',
  conditional: 'Decides which value is taken',
  window: 'Decides which rows are the newest or first',
  filter: 'Decides which rows are kept',
  join: 'Matches rows of two tables',
  group_by: 'Decides which rows go together',
  sort: 'Puts rows in order',
};
export const howOf = ({ how, step, steers, unknown }: Part): string =>
  unknown
    ? 'Its table reads this one, but nobody could tell which columns'
    : how
      ? HOW[how]
      : steers
        ? 'Decides which rows count'
        : step?.ends === 'source'
          ? 'As it was loaded'
          : 'Where it comes in';

/** `10743.06` reads as `10,743.06`. Anything that is not a number stays as it is. */
export function neat(value?: string | null): string {
  if (value === undefined || value === null) return value === null ? 'empty' : 'not shown';
  if (!/^-?\d+(\.\d+)?$/.test(value)) return value;
  const [whole, rest] = value.split('.');
  const grouped = whole.replace(/\B(?=(\d{3})+$)/g, ',');
  return rest ? `${grouped}.${rest}` : grouped;
}

const DAY = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' });
/** Which row it is, such as `20 Dec, NL`. */
export const rowOf = (row: Asked['row']) =>
  Object.values(row)
    .map((v) => (v && /^\d{4}-\d\d-\d\d$/.test(v) ? DAY.format(new Date(v)) : (v ?? 'empty')))
    .join(', ');

/** Why the number is no longer right, or null when it is. */
export function doubt({ steps }: ValueFile, nameOf: (table: string) => string) {
  const [root] = steps[0].cells;
  const late = steps.find((s) => s.cells.some((c) => c.late));
  if (root.check !== 'different' && !late) return null;
  const now = root.check === 'different' ? `, now it would be ${neat(root.now)}` : '';
  if (!late) return { text: `Its sources or its SQL changed since${now}`, step: steps[0] };
  const rows = plural(late.cells.filter((c) => c.late).length, 'row');
  return { text: `${rows} of ${nameOf(late.table)} came too late for it${now}`, step: late };
}

/** How many columns are before and after it, in how many tables. */
export function reachOf(tiles: Tile[]): string {
  const tables = new Set(tiles.flatMap((t) => (t.part ? [t.part.table] : [])));
  return plural(tables.size, 'table');
}
