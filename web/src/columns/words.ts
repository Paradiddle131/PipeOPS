import type { Tile } from '../graph/types.ts';
import { plural } from '../panels/Tips.tsx';
import type { Against, Asked, Beside, Cell, How, Part, Parting, Step, Takes, ValueFile } from './types.ts';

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

/** What someone uses it as, in a few words. */
export const takenAs = ({ names: [first, ...rest], unsure }: Takes) =>
  unsure ? 'not known' : !first ? 'to choose rows' : rest.length ? `${first} and ${rest.length} more` : first;

/** `10743.06` reads as `10,743.06`. Anything that is not a number stays as it is. */
export function neat(value?: string | null): string {
  if (value === undefined || value === null) return value === null ? 'empty' : 'not shown';
  if (!/^-?\d+(\.\d+)?$/.test(value)) return value;
  const exact = value.split('.')[1]?.length ?? 0;
  const [whole, rest] = (exact > 6 ? String(Number(Number(value).toFixed(4))) : value).split('.');
  const grouped = whole.replace(/\B(?=(\d{3})+$)/g, ',');
  return rest ? `${grouped}.${rest}` : grouped;
}

const DAY = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' });
/** Which row it is, such as `20 Dec, NL`. */
export const rowOf = (row: Asked['row']) =>
  Object.values(row)
    .map((v) => (v && /^\d{4}-\d\d-\d\d$/.test(v) ? DAY.format(new Date(v)) : (v ?? 'empty')))
    .join(', ');

const YEAR = new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeZone: 'UTC' });
/** Which number it is: that of one row, or for a total `NL, 20 Nov to 21 Dec`. */
export function whichOf({ row, over }: Pick<Asked, 'row' | 'over'>) {
  if (!over) return rowOf(row);
  const { from, to } = over;
  const day = from?.slice(0, 4) === to?.slice(0, 4) ? DAY : YEAR;
  const days = from && to ? `${day.format(new Date(from))} to ${day.format(new Date(to))}` : 'all rows';
  return [rowOf(row), days].filter(Boolean).join(', ');
}

/** Why the number is no longer right, or null when it is. */
export function doubt({ steps }: ValueFile, nameOf: (table: string) => string) {
  const old = steps[0].cells.some((c) => c.check === 'different' || c.check === 'gone');
  const has = (how: Cell['late']) => steps.find((s) => s.cells.some((c) => c.late === how));
  const [sure, maybe] = [has(true), has('maybe')];
  if (!old && !sure) return null;
  const step = sure ?? maybe;
  if (!step) return { text: 'Its sources or its SQL changed since', step: steps[0] };
  const rows = plural(step.cells.filter((c) => c.late === (sure ? true : 'maybe')).length, 'row');
  return { text: `${rows} of ${nameOf(step.table)} ${sure ? 'came' : 'may have come'} too late`, step };
}

/** How many columns are before and after it, in how many tables. */
export function reachOf(tiles: Tile[]): string {
  const tables = new Set(tiles.flatMap((t) => (t.part ? [t.part.table] : [])));
  return tables.size > 1 ? plural(tables.size, 'table') : 'no other column known';
}

/** Its rows can be added up. The numbers of customers and orders can't. */
export const isAmount = ({ column, cells }: Step) =>
  !isKey(column) && cells.every((c) => c.value && Number.isFinite(Number(c.value)));
const isKey = (column: string) => /(^|_)(id|key)$/i.test(column);
const decimals = (text: string) => Math.min(6, text.split('.')[1]?.length ?? 0);

/** What was in it here, all rows together, and whether its SQL no longer gives that. */
export function amountOf({ step, beside }: Part): { text: string; old: boolean } | null {
  if (!step || step.personal || step.restricted || !step.cells.length) return null;
  const { cells } = step;
  const [first] = cells;
  // a part of the rows would look like a loss
  if (step.partly || (beside && !beside.rows && cells.length > 1))
    return { text: `${plural(cells.length, 'row')} or more`, old: false };
  if (cells.length === 1) return { text: neat(first.value), old: first.check === 'different' };
  if (!isAmount(step)) return { text: `${cells.length} rows`, old: false };
  const total = cells.reduce((sum, c) => sum + Number(c.value), 0);
  return { text: neat(total.toFixed(Math.max(...cells.map((c) => decimals(c.value!))))), old: false };
}

/** The day in what names a row, if there is one. */
export const dayOf = (row: Asked['row']) =>
  Object.values(row)
    .find((v) => v && /^\d{4}-\d\d-\d\d/.test(v))
    ?.slice(0, 10) ?? null;
export const daysBetween = (one: Asked['row'], other: Asked['row']) =>
  (Date.parse(dayOf(one)!) - Date.parse(dayOf(other)!)) / 86_400_000;

export interface Length {
  size: number;
  stayed: number;
  text: string;
  /** It is as long as there are rows. */
  rows?: true;
}
/** How long the bars of both days are: by what the rows hold, or else by how many there are. */
export function lengthsOf(column: string, { rows, totals, stayed }: Beside): Length[] | null {
  const own = stayed.filter((p) => !p.wider);
  const known = totals?.filter((t) => t !== undefined) ?? [];
  if (totals && !isKey(column) && known.every((t) => Number.isFinite(Number(t))))
    return totals.map((t, i) => ({
      size: Math.abs(Number(t ?? 0)),
      stayed: own.reduce((sum, p) => sum + Math.abs(Number(p.holds?.[i] ?? 0)), 0),
      text: t === undefined ? 'empty' : neat(cents(Number(t), known)),
    }));
  if (!rows) return null;
  return rows.map((n, i) => ({
    size: n,
    stayed: own.reduce((sum, p) => sum + (p.rows?.[i] ?? 0), 0),
    text: plural(n, 'row'),
    rows: true,
  }));
}
/** How many rows there were on both days, short enough for a tile. A single one says nothing. */
export const rowsOf = ({ beside, step }: Part) => {
  const [now, then] = beside?.rows ?? [1, 1];
  if (step?.personal || (now === 1 && then === 1)) return '';
  return now === then ? plural(now, 'row') : `${now} and ${then} rows`;
};

/** Written as exactly as what it was worked out from. */
const cents = (number: number, from: string[]) =>
  number.toFixed(Math.min(2, Math.max(...from.map(decimals))));

/** Less of the difference than this is not worth a line. */
const WORTH = 0.2;
const BROKEN = new Set<Parting['how']>(['lost', 'repeated', 'not_built']);
export interface Told {
  part: Parting;
  text: string;
  /** How much of the difference it makes, such as `−4,414.44`. */
  adds: string | null;
  /** Something went wrong here, and not only other data came in. */
  broken: boolean;
}

/** What happened there, on both days. */
export function told({ how, table, rows, adds }: Parting, day: string, nameOf: (table: string) => string) {
  const [now, then] = rows ?? [0, 0];
  const name = nameOf(table);
  const off = Math.abs(now - then);
  /** `10 rows`, `10 rows, and 2 on 20 Dec` or, when it was only the other day, `2 rows on 20 Dec`. */
  const both = now
    ? plural(now, 'row') + (then ? `, and ${then} on ${day}` : '')
    : `${plural(then, 'row')} on ${day}`;
  switch (how) {
    case 'came_in':
      if (!rows) return `Other rows came in from ${name}`;
      return off
        ? `${off} ${now < then ? 'fewer' : 'more'} ${off === 1 ? 'row' : 'rows'} came in from ${name}`
        : `${plural(now, 'row')} on both days came in from ${name}, with other amounts`;
    case 'lost':
      return `Never reached ${name}: ${both}`;
    case 'left_out':
      return `Left out by ${name}: ${both}`;
    case 'repeated':
      return `More than once in ${name}: ${both}`;
    case 'not_built':
      return Number(adds?.[0]) === 0
        ? `${name} of ${day} was not built again since`
        : `${name} was not built again since`;
  }
}

/** Where the two numbers part, in the order of the flow, as few lines as say it. */
export function partings(against: Against, nameOf: (table: string) => string): Told[] {
  const day = rowOf(against.row);
  const apart = (p: Parting) => (p.adds ? Number(p.adds[0]) - Number(p.adds[1]) : NaN);
  const all = against.parted.reduce((sum, p) => sum + Math.abs(apart(p) || 0), 0);
  return against.parted.flatMap((part) => {
    const much = apart(part);
    const broken = BROKEN.has(part.how);
    const same = part.rows?.[0] === part.rows?.[1] && !much;
    if (!broken && (same || Math.abs(much) < all * WORTH)) return [];
    const adds = much ? `${much < 0 ? '−' : '+'}${neat(cents(Math.abs(much), part.adds!))}` : null;
    return [{ part, text: told(part, day, nameOf), adds, broken }];
  });
}

/** Whether it is known that no row was lost, on any step. */
export function nothingLost(
  { parted, not_known }: Against,
  nameOf: (table: string) => string,
): string | null {
  if (parted.some((p) => BROKEN.has(p.how))) return null;
  if (!not_known.length) return 'Nothing lost';
  const [{ table, from }] = not_known;
  return `Not known whether rows got lost between ${nameOf(from)} and ${nameOf(table)}`;
}
