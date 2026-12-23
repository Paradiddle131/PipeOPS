import type { Order } from './arrange.ts';
import { tells } from './details.ts';
import { connect } from './load.ts';
import { isIn, type Picked } from '../trace/words.ts';
import { STAGES, type Link, type Status, type Tile, type View } from './types.ts';

/** Up to this many tables, domains get no lanes of their own. */
const FEW = 40;

/** A group of up to this many opens in one press. */
const AT_ONCE = 36;

/** How much of a cell is shown before the rest folds into one "+23" tile. */
export interface Room {
  slots: number;
  /** On a page of a phone a table that says what went wrong takes the place of two. */
  double?: boolean;
  /** How often someone asked for more, per cell. */
  opened: ReadonlyMap<string, number>;
  /** These states come first, because someone filters on them. */
  first?: ReadonlySet<Picked>;
  /** Folded away, each group in one tile. */
  shut?: ReadonlySet<string>;
  /** What comes first instead of trouble. */
  order?: Order;
  /** The order of an earlier picture of the same tables. They stay in it, so that nobody loses their place. */
  before?: View['order'];
  /** Always shown. */
  pinned?: readonly string[];
  /** These come before all others, because the other half of the screen shows them too. */
  ahead?: ReadonlySet<string>;
}

/** Everything reachable from one tile in one direction, with the number of steps to it. */
export function reach(view: View, start: number, way: 'in' | 'out', steps = Infinity): Map<number, number> {
  const found = new Map([[start, 0]]);
  for (const [i, depth] of found) {
    if (depth >= steps) continue;
    for (const j of view.tiles[i][way]) if (!found.has(j)) found.set(j, depth + 1);
  }
  return found;
}

/** Lanes tell nothing apart when there is one, or when there are few tables and nobody asked for lanes. */
export function plain(all: View, asked = false) {
  const own = all.tiles.filter((t) => !t.guest);
  return (!asked && all.tiles.length <= FEW) || own.every((t) => t.domain === own[0].domain);
}

/** The whole platform: one lane per domain, one column per stage. A small one is a single set of tables. */
export function platformView(all: View, room: Room, asked = false): View {
  const every = all.tiles.map((t) => t.index);
  if (plain(all, asked)) return fold(all, 'tables', every, byStage, room);
  const most = (t: Tile) => (room.shut?.has(t.stage) ? 0 : undefined);
  return fold(all, 'lanes', every, (t) => [`${t.domain}|${t.stage}`, STAGES.indexOf(t.stage), most(t)], room);
}

/** Only the tables of one run, plus, paler, the sources they were loaded from. */
export function runView(all: View, ran: ReadonlyMap<string, unknown>, room: Room): View {
  const own = all.tiles.filter((t) => ran.has(t.key)).map((t) => t.index);
  const mine = new Set(own);
  const before = own.flatMap((i) => all.tiles[i].in);
  const guests = new Set(before.filter((i) => !mine.has(i) && all.tiles[i].stage === 'source'));
  return fold(all, 'tables', [...own, ...guests], byStage, room, guests);
}

/** One table with a number of steps before and after it. */
export function followView(all: View, key: string, before: number, after: number, room: Room): View {
  const start = all.byKey.get(key)!;
  const keep = new Set([
    ...reach(all, start, 'in', before).keys(),
    ...reach(all, start, 'out', after).keys(),
  ]);
  return stepByStep(all, keep, [key], room);
}

/** Two tables and everything on a way from one to the other, whichever comes first. Null when there is none. */
export function between(all: View, one: string, two: string): Set<number> | null {
  const [a, b] = [all.byKey.get(one), all.byKey.get(two)];
  if (a === undefined || b === undefined || a === b) return null;
  const onTheWay = (from: number, to: number) => {
    const after = reach(all, from, 'out');
    return after.has(to) ? new Set([...reach(all, to, 'in').keys()].filter((i) => after.has(i))) : null;
  };
  return onTheWay(a, b) ?? onTheWay(b, a);
}

/** A set of tables, one step after the other, around the one that is followed or between that and another. */
export function stepByStep(all: View, keep: Set<number>, [key, other]: string[], room: Room): View {
  const rank = ranks(all, keep);
  const byStep = (t: Tile): [string, number] => [`step ${rank.get(t.index)}`, rank.get(t.index)!];
  const pinned = [key, ...(other ? [other] : []), ...(room.pinned ?? [])];
  const view = fold(all, 'follow', keep, byStep, { ...room, pinned });
  return { ...view, centre: view.byKey.get(key), other: other ? view.byKey.get(other) : undefined };
}

/** The tiles that stand for a set of tables, whether those are shown or folded away. */
export function tilesOf(view: View, keys: ReadonlySet<string>): Set<number> {
  const holds = (t: Tile) => (t.more ? t.more.keys.some((k) => keys.has(k)) : keys.has(t.key));
  return new Set(view.tiles.filter(holds).map((t) => t.index));
}

/** Everything before and after one table. */
export function pathThrough(all: View, key: string): Set<string> {
  const start = all.byKey.get(key)!;
  const path = [...reach(all, start, 'in').keys(), ...reach(all, start, 'out').keys()];
  return new Set(path.map((i) => all.tiles[i].key));
}

/** What one page of a dashboard needs, all the way up, or what one table of a source system fills. */
export function pathOf(all: View, key: string, tables: string[]): Set<string> {
  const way = all.tiles[all.byKey.get(key)!].stage === 'source' ? 'out' : 'in';
  const starts = tables.map((t) => all.byKey.get(t)).filter((i) => i !== undefined);
  const path = starts.flatMap((i) => [...reach(all, i, way).keys()]);
  return new Set([key, ...path.map((i) => all.tiles[i].key)]);
}

const byStage = (t: Tile): [string, number] => [t.stage, STAGES.indexOf(t.stage)];

/** How many links lie between the start of the path and each table. Loops stop counting. */
export function ranks(all: View, keep: Set<number>): Map<number, number> {
  const rank = new Map([...keep].map((i) => [i, 0]));
  const links = all.links.filter((l) => keep.has(l.from) && keep.has(l.to));
  for (let round = 0, moved = true; moved && round < keep.size; round++) {
    moved = false;
    for (const l of links) {
      const next = rank.get(l.from)! + 1;
      if (rank.get(l.to)! >= next || next > keep.size) continue;
      rank.set(l.to, next);
      moved = true;
    }
  }
  return rank;
}

/** Names for one cell. Words that all its sources start with, such as the system, go too. Doubles stay whole. */
function labels(list: Tile[]): Map<Tile, string> {
  let names = list.map((t) => t.label);
  while (list[0].stage === 'source' && list.length > 1) {
    const word = names[0].match(/^\S+ (?=\S)/)?.[0];
    if (!word || !names.every((n) => n.startsWith(word) && n.length > word.length)) break;
    names = names.map((n) => n.slice(word.length));
  }
  const count = new Map<string, number>();
  for (const n of names) count.set(n, (count.get(n) ?? 0) + 1);
  return new Map(list.map((t, i) => [t, count.get(names[i])! > 1 ? t.name : names[i]]));
}

const URGENT: Status[] = ['failed', 'stale', 'blocked'];

/**
 * Puts tables in cells and shows the ones that matter most in each: trouble first, then what most others depend
 * on. The rest folds into a last tile that keeps their links.
 */
export function fold(
  all: View,
  kind: View['kind'],
  keep: Iterable<number>,
  /** Its cell, and how many of that cell are shown until someone asks for more, when that is less than usual. */
  place: (t: Tile) => [cell: string, column: number, most?: number | undefined],
  { slots, double, opened, first, order, before, pinned, ahead }: Room,
  guests = new Set(all.tiles.filter((t) => t.guest).map((t) => t.index)),
): View {
  const cells = new Map<string, { column: number; most: number; list: Tile[] }>();
  for (const i of keep) {
    const [cell, column, most = slots] = place(all.tiles[i]);
    if (!cells.has(cell)) cells.set(cell, { column, most, list: [] });
    cells.get(cell)!.list.push(all.tiles[i]);
  }
  const urgency = (t: Tile) => {
    if (first && isIn(t, first)) return -2;
    if (ahead?.has(t.key)) return -1;
    if (order) return 0;
    const at = URGENT.indexOf(t.status);
    return at < 0 ? URGENT.length : at;
  };

  const kept = new Map<string, string[]>();
  const tiles: Tile[] = [];
  const at = new Map<number, number>();
  for (const [cell, { column, most: places, list }] of cells) {
    const most = double && places ? places - Math.min(places / 2, list.filter(tells).length) : places;
    list.sort(
      (a, b) =>
        Number(guests.has(a.index)) - Number(guests.has(b.index)) ||
        urgency(a) - urgency(b) ||
        (order ? (order.value(b) ?? -Infinity) - (order.value(a) ?? -Infinity) : 0) ||
        b.feeds - a.feeds ||
        a.index - b.index,
    );
    const was = before?.get(cell);
    if (was) {
      const place = new Map(was.map((key, i) => [key, i]));
      const placeOf = (t: Tile) => place.get(t.key) ?? was.length;
      list.sort((a, b) => placeOf(a) - placeOf(b));
    }
    const times = opened.get(cell) ?? 0;
    const room = !times ? most : list.length <= AT_ONCE ? list.length : slots * (1 + 3 * times);
    if (was && room && list.length > room) {
      // trouble that is new comes out of the fold, in the last place without any
      for (let i = room - 1; i < list.length; i++) {
        if (urgency(list[i]) >= URGENT.length) continue;
        const to = list.findLastIndex((t, at) => at < room - 1 && urgency(t) >= URGENT.length);
        if (to < 0) break;
        [list[to], list[i]] = [list[i], list[to]];
      }
    }
    kept.set(
      cell,
      list.map((t) => t.key),
    );
    const shown = list.length > room ? list.slice(0, Math.max(0, room - 1)) : list;
    const hidden = list.slice(shown.length);
    for (const key of pinned ?? []) {
      const from = hidden.findIndex((t) => t.key === key);
      const to = shown.findLastIndex((t) => !pinned!.includes(t.key));
      if (from >= 0 && to >= 0) [shown[to], hidden[from]] = [hidden[from], shown[to]];
      else if (from >= 0 && !room) shown.push(...hidden.splice(from, 1));
    }
    const short = labels(list);
    for (const t of shown) {
      at.set(t.index, tiles.length);
      const guest = guests.has(t.index);
      const label = kind === 'follow' || kind === 'path' ? t.name : short.get(t)!;
      const value = order?.value(t);
      const say = value === undefined ? undefined : order!.say(value);
      tiles.push({ ...t, label, say, index: tiles.length, guest, cell, column, in: [], out: [] });
    }
    if (room ? list.length <= most : !hidden.length) continue;
    for (const t of hidden) at.set(t.index, tiles.length);
    tiles.push(moreTile(tiles.length, cell, column, list[0], hidden, !shown.length));
  }

  const links = new Map<string, Link & { flowing: number }>();
  for (const l of all.links) {
    const [from, to] = [at.get(l.from), at.get(l.to)];
    if (from === undefined || to === undefined || from === to) continue;
    const key = `${from}>${to}`;
    const known = links.get(key);
    if (!known) {
      links.set(key, { ...l, index: links.size, from, to, flowing: l.share });
      continue;
    }
    known.width = Math.min(14, Math.hypot(known.width, l.width));
    known.count++;
    known.flowing += l.share;
    known.share = known.flowing / known.count;
    known.restricted &&= l.restricted;
    known.held ||= l.held;
  }
  return { ...connect(kind, tiles, [...links.values()]), sorted: !!order, order: kept, lanes: all.lanes };
}

function moreTile(
  index: number,
  cell: string,
  column: number,
  like: Tile,
  hidden: Tile[],
  all: boolean,
): Tile {
  const statuses = new Map<Status, number>();
  for (const t of hidden) statuses.set(t.status, (statuses.get(t.status) ?? 0) + 1);
  return {
    index,
    key: `more|${cell}`,
    name: !hidden.length ? 'Show fewer' : `${hidden.length} ${all ? 'folded away' : 'more'}`,
    label: '',
    kind: 'more',
    stage: like.stage,
    domain: like.domain,
    status: 'ok',
    guarded: false,
    tests: 0,
    failedTests: 0,
    runs: [],
    seen: false,
    guest: false,
    fed: 0,
    feeds: 0,
    cell,
    column,
    in: [],
    out: [],
    details: like.details,
    more: { keys: hidden.map((t) => t.key), statuses, all },
  };
}
