import { STAGES, type Link, type Stage, type Tile, type View } from '../graph/types.ts';
import { has, tells } from '../graph/details.ts';
import { briefOf } from '../graph/names.ts';
import { ranks } from '../graph/views.ts';
import { shown } from '../trace/carried.ts';
import { isPlain } from './icons.ts';
import { pages, sheet, whole, type Pages, type Way } from './phone.ts';
import { scale } from '../size.ts';

/**
 * Where everything sits. Pure functions: a view and a screen in, a picture out. A table is a plate with its name on
 * it, so plates are always wider than high. Wide screens flow to the right and tall screens flow down.
 */
export interface Box {
  /** The middle of the plate. */
  x: number;
  y: number;
  width: number;
  height: number;
}
/** A ribbon's own place on the edge of the plates it joins. */
export interface Port {
  width: number;
  from: number;
  to: number;
}
interface Region {
  stage: Stage;
  x: number;
  y: number;
  width: number;
  height: number;
}
/** One domain in one stage as a whole, for when the names in it would be too small to read. */
export interface Block {
  cell: string;
  stage: Stage;
  domain: string;
  box: Box;
}
export interface Picture {
  vertical: boolean;
  boxes: Box[];
  ports: Port[];
  regions: Region[];
  /** Where the middle of each domain's row or column runs, and how much room it has. */
  lanes: { domain: string; at: number; size: number }[];
  blocks: Block[];
  /** Beside each region: how wide its plates are, how many are side by side, and how wide they would hold every name. */
  layers?: Layer[];
  /** Stages without the room for what most of their names start with. */
  brief?: Set<Stage>;
  /** Links that come only when someone points at a table or selects one. */
  quiet?: Set<number>;
  pages?: Pages;
  /** Drawn smaller, it does not come closer than this. */
  closest?: number;
}
interface Layer {
  stage: Stage;
  width: number;
  beside: number;
  fits: number;
  shut: boolean;
}
/** Widths someone gave to stages. */
export type Widths = Partial<Record<Stage, number>>;
/** From its left upper corner. */
interface Extent {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface Screen {
  width: number;
  height: number;
  /** Held upright, where something over the map leaves less height than width. */
  tall?: boolean;
}

/** Names are this high on the map, and a view opens at a zoom where that is at least READABLE pixels. */
export const NAME = 25;
export const READABLE = 11.1;
/** A slim plate holds a name. A full one also shows runs and tests. */
export const SLIM = 38;
export const FULL = 98;
/** One with nothing but a name, which can take two lines. */
const NAMED = 64;
/** How many slim plates high a table is that says what went wrong. */
const TELLS = 2;
/** What buttons below the map take of its height, in pixels. */
export const BUTTONS = 76;
/** Where the buttons are all at the top, this much stays free below the map. */
export const EDGE = 12;
/** What the buttons and the names of layers take above the map. On a low screen they are closer together. */
export const HEAD = { usual: 100, flat: 88 };
/** So many pixels of the margins above and below the map can be used. */
const MARGINS = 22;
const CLOSEST = 1.15;
/** A layer is never narrower than this, for a dozen letters of a name. */
export const THIN = 190;
/** And a domain on a tall screen is never wider, for two dozen letters. */
const BROAD = 330;
/** And one that is folded away is this wide, for a number and a mark. */
const SHUT = 84;
/** Between two domains, where not all of them fit. Their names need as much to be pressed. */
const CLOSE = 14;
/** Ribbons between two stages need this much to be told apart. */
const LEAST_GUTTER = 110;
/** And where names would be cut, this has to do. */
const NARROW_GUTTER = 72;

/** From this width on it is a tablet, where a map from left to right has room for its names. */
export const TABLET = 760;
/** Screens lower than this have no room for two halves. */
export const TALL = 600;
/** On a low screen that map needs less width, because a phone held sideways has no height for the other one. */
const SIDEWAYS = 600;
/** The card is below the map on a phone and on a tablet that is held upright, as `app.css` also has it. */
export const isNarrow = ({ width, height }: Screen) =>
  width < (height < TALL ? SIDEWAYS : TABLET) || (width < 1100 && height >= width);
/** A phone held sideways, or a low window. */
export const isFlat = (screen: Screen) => screen.height < TALL && !isNarrow(screen);
/** Whether all buttons are in one row at the top. A phone held upright has no room for that. */
export const isTopped = (screen: Screen) => screen.width >= TABLET || isFlat(screen);
/** What the buttons take below the map. */
export const below = (screen: Screen) => (isTopped(screen) ? EDGE : BUTTONS);

const clamp = (n: number, low: number, high: number) => Math.max(low, Math.min(high, n));
/** How close this much of a map comes when it fills the screen. */
const fill = (screen: Screen, width: number, height: number) =>
  Math.min(screen.width / width, screen.height / height);
/**
 * The same, but where everything is drawn smaller the tables get smaller too, instead of filling what that leaves. They
 * can still show what a full one shows.
 */
export function near(screen: Screen, width: number, height: number): number {
  const most = fill(screen, width, height);
  return scale() < 1 ? Math.min(most, Math.max((READABLE + 1) / NAME, most * scale())) : most;
}

const average = (list: number[]) => list.reduce((a, b) => a + b, 0) / list.length;
const total = (list: number[]) => list.reduce((a, b) => a + b, 0);

export function layout(view: View, screen: Screen, chosen: Widths = {}, way?: Way): Picture {
  if (view.kind !== 'lanes') return columns(view, screen);
  if (way === 'whole') return whole(view, screen);
  const picture = lanes(view, screen, chosen);
  // what fits on one screen needs no pages
  return way && spread(picture, screen).zoom < READABLE / NAME ? pages(view, screen) : picture;
}

/** About how wide a text gets, a little too wide rather than too narrow. */
export const lengthOf = (text: string) => {
  const wide = (c: string) =>
    'mwMW'.includes(c)
      ? 18.5
      : 'ijl. '.includes(c)
        ? 6
        : 'frt1-'.includes(c)
          ? 8.6
          : c < 'a' && c > '@' && c !== '_'
            ? 13.8
            : 12.3;
  return [...text].reduce((sum, c) => sum + wide(c), 0);
};

/** About how wide a plate has to be for the whole name, with its icon, its marks and when it is due. */
export function fitting(t: Tile, label = t.label): number {
  if (t.more) return 0;
  const { gap, odd } = shown(t);
  const marks = [
    (t.status === 'failed' && !tells(t)) || t.status === 'stale',
    gap,
    odd,
    t.warnedTests && has(t, 'warnings'),
    t.locked || (t.node?.carries && has(t, 'warnings')),
  ];
  // the ends of a system or a delivery are not straight
  const edges = t.stage === 'source' || t.stage === 'output' ? 36 : 24;
  return (
    edges +
    (isPlain(t) ? 0 : 29) +
    lengthOf(label) +
    marks.filter(Boolean).length * 27 +
    (t.stage === 'output' && t.late?.expected && has(t, 'runs') ? 54 : 0) +
    // a frayed edge takes room as well
    (t.busy ? 30 : 0)
  );
}

/** The same for a high plate, which breaks a name over two lines. */
function broken(t: Tile, label: string): number {
  const words = label.match(/[^_\s-]+[_\s-]*|[_\s-]+/g) ?? [];
  const halves = words.map((_, i) => [words.slice(0, i).join(''), words.slice(i).join('')]);
  return Math.min(...halves.map(([a, b]) => Math.max(fitting(t, a), fitting(t, b))));
}

/** Plates get wider in steps of this much. */
const STEP = 6;

/**
 * Shares out a width over the stages, so that as few names as possible are cut and those lose little. Every stage
 * gives how wide each of its names is, and how many plates stand beside each other.
 */
function allot(needs: number[][], beside: number[], width: number): number[] {
  const widest = needs.map((names) => Math.max(...names));
  if (total(widest.map((plate, s) => plate * beside[s])) <= width) return widest;
  const room = Math.floor(width / STEP);
  // for every width that is used: what the cut names cost at best, and the plates for that
  let best: { cost: number; plates: number[] }[] = [{ cost: 0, plates: [] }];
  needs.forEach((names, s) => {
    const next: typeof best = [];
    for (let plate = Math.min(widest[s], THIN); ; plate = Math.min(widest[s], plate + STEP)) {
      const cost = total(names.map((need) => (need > plate ? 1 + (6 * (1 - plate / need)) ** 2 : 0)));
      const takes = Math.ceil((plate * beside[s]) / STEP);
      best.forEach((was, used) => {
        const at = used + takes;
        if (at <= room && !(next[at]?.cost <= was.cost + cost))
          next[at] = { cost: was.cost + cost, plates: [...was.plates, plate] };
      });
      if (plate === widest[s]) break;
    }
    best = next;
  });
  return best.reduce((a, b) => (b.cost < a.cost ? b : a)).plates;
}

/**
 * How many plates of one group the platform view shows while every name can still be read. Goes by the largest group
 * of each domain, as a domain of a few tables leaves its room to the others, and by the largest with a table that says
 * what went wrong, which is higher.
 */
export function slotsFor(largest: number[], { width, height }: Screen, telling: number[] = []): number {
  const high = height * (NAME / READABLE);
  const row = SLIM + 4;
  if (height > width) return clamp(Math.floor((high / STAGES.length - 90) / row), 3, 6);
  const rows = (slots: number, i: number) =>
    Math.max(Math.min(largest[i], slots), telling[i] ? Math.min(telling[i], slots) + TELLS - 1 : 0);
  // a little of the margins is better than one name less in every group
  const most = high + MARGINS * (NAME / READABLE);
  const need = (slots: number, lane: number) => total(largest.map((_, i) => rows(slots, i) * row + lane));
  const fit = [...(scale() < 1 ? [9] : []), 8, 7, 6, 5, 4].find((slots) => need(slots, 20) <= most);
  // with many domains a name less in every group brings the last ones into sight
  return fit ?? (need(3, CLOSE) > most * 1.05 && need(2, CLOSE) < most * 1.15 ? 2 : 3);
}

/** How many plates fit below each other while every name can still be read. */
export const rowsFor = ({ height }: Screen) =>
  Math.max(2, Math.floor((height * (NAME / READABLE) - 40) / (SLIM + 8)));

/** Lays tracks of different sizes one after the other and gives the start of each. */
function tracks(sizes: number[], gap: number): number[] {
  let next = 0;
  return sizes.map((size) => (next += size + gap) - size - gap);
}

/** Domains that exchange many links go next to each other, starting from the largest. */
export function domainOrder(tiles: Tile[], links: Link[]): string[] {
  const size = new Map<string, number>();
  for (const t of tiles) size.set(t.domain, (size.get(t.domain) ?? 0) + (t.more ? t.more.keys.length : 1));
  const shared = new Map<string, number>();
  for (const l of links) {
    const [a, b] = [tiles[l.from].domain, tiles[l.to].domain];
    if (a === b) continue;
    for (const key of [`${a}|${b}`, `${b}|${a}`]) shared.set(key, (shared.get(key) ?? 0) + l.count);
  }
  const left = [...size.keys()].sort((a, b) => size.get(b)! - size.get(a)! || a.localeCompare(b));
  const order = left.splice(0, 1);
  while (left.length) {
    let best = { pull: 0, index: 0, atEnd: true };
    left.forEach((d, index) => {
      for (const atEnd of [true, false]) {
        const neighbour = atEnd ? order[order.length - 1] : order[0];
        const pull = (shared.get(`${d}|${neighbour}`) ?? 0) / Math.sqrt(size.get(d)!);
        if (pull > best.pull) best = { pull, index, atEnd };
      }
    });
    const [d] = left.splice(best.index, 1);
    if (best.atEnd) order.push(d);
    else order.unshift(d);
  }
  return order;
}

/** One lane per domain, one band per stage, and in each crossing a short stack of plates. */
function lanes(view: View, screen: Screen, chosen: Widths): Picture {
  const vertical = screen.tall ?? screen.height > screen.width;
  const row = SLIM + 4;
  const cells = new Map<string, Tile[]>();
  for (const t of view.tiles) cells.set(t.cell, [...(cells.get(t.cell) ?? []), t]);
  for (const [cell, group] of cells) {
    const order = feedersFirst(
      view,
      group.map((t) => t.index),
    );
    cells.set(
      cell,
      order.map((i) => view.tiles[i]),
    );
  }
  const stages = STAGES.filter((s) => view.tiles.some((t) => t.stage === s));
  const rank = (lane: string) => view.lanes?.indexOf(lane) ?? 0;
  const order = domainOrder(view.tiles, view.links).sort((a, b) => rank(a) - rank(b));
  // an opened group gets more columns, so that it does not become one endless stack
  const shapeOf = (n: number) => {
    const wide = n > 9 ? Math.min(4, Math.ceil(n / 8)) : 1;
    return { wide, high: Math.ceil(n / wide) };
  };
  const rowsOf = (t: Tile) => (tells(t) ? TELLS : 1);
  /** Which column of its group each plate is in, and from which row on. None is cut in two. */
  const pack = (cell: Tile[]) => {
    const { wide, high: least } = shapeOf(total(cell.map(rowsOf)));
    for (let high = least; ; high++) {
      let [column, next] = [0, 0];
      const at = cell.map((t) => {
        if (next + rowsOf(t) > high) [column, next] = [column + 1, 0];
        next += rowsOf(t);
        return { column, from: next - rowsOf(t) };
      });
      if (column < wide) return { wide, high, at };
    }
  };
  const most = (where: (t: Tile) => boolean, side: 'wide' | 'high') =>
    Math.max(1, ...[...cells.values()].filter((c) => where(c[0])).map((c) => pack(c)[side]));

  const across = order.map((d) => most((t) => t.domain === d, vertical ? 'wide' : 'high'));
  const along = stages.map((s) => most((t) => t.stage === s, vertical ? 'high' : 'wide'));
  const shut = stages.map((s) => view.tiles.every((t) => t.stage !== s || t.more?.all));
  const needs = (stage: Stage, say: (t: Tile) => string) =>
    shut[stages.indexOf(stage)]
      ? [SHUT]
      : view.tiles.filter((t) => t.stage === stage).map((t) => clamp(fitting(t, say(t)), THIN, 480));
  const whole = stages.map((s) => needs(s, (t) => t.label));
  const brief = new Set<Stage>();
  /** Finds the stages that are too narrow for names with the same start, and says whether there are more now. */
  const shorten = () => {
    const before = brief.size;
    for (const t of view.tiles)
      if (t.shared && fitting(t) > plates[stages.indexOf(t.stage)]) brief.add(t.stage);
    return brief.size > before;
  };
  let plates = stages.map(() => 236);
  let lane = 20;
  let gutter = 84;
  let least = LEAST_GUTTER;
  let closest = Infinity;
  if (vertical)
    gutter = clamp(
      (screen.height * (NAME / READABLE) - total(along) * row) / (stages.length - 1 || 1),
      84,
      150,
    );
  else {
    // names come first: rather a little smaller than cut short, and ribbons get what is left
    const high = total(across) * row + order.length * lane;
    const gaps = stages.length - 1 || 1;
    const named = total(whole.map((names, i) => Math.max(...names) * along[i]));
    const zoom = Math.max(READABLE / NAME, near(screen, named + gaps * LEAST_GUTTER + 32, high));
    closest = zoom;
    const free = screen.width / zoom - 32;
    least = clamp((free - named) / gaps, NARROW_GUTTER, LEAST_GUTTER);
    const names = Math.max(236 * total(along), free - gaps * least);
    const said = () => stages.map((s, i) => (brief.has(s) ? needs(s, briefOf) : whole[i]));
    plates = allot(whole, along, names);
    // what one stage saves by it is there for the others
    if (shorten()) plates = allot(said(), along, names);
    // and where that is not enough, every stage with such names helps
    if (said().some((of, i) => of.some((need) => need > plates[i]))) {
      for (const t of view.tiles) if (t.shared) brief.add(t.stage);
      plates = allot(said(), along, names);
    }
    const taken = total(plates.map((plate, i) => plate * along[i]));
    gutter = clamp((free - taken) / gaps, least, 460);
    const long = taken + (stages.length - 1) * gutter;
    const spare = (long * screen.height) / screen.width - high;
    lane = clamp(lane + spare / order.length, lane, 90);
    // where even the least number of names runs past the edge, lanes move together first
    const over = high - (screen.height + MARGINS) * (NAME / READABLE);
    if (over > 0) lane = Math.max(CLOSE, lane - over / order.length);
  }
  // the others keep theirs, so that only what comes after it moves
  if (!vertical)
    plates = plates.map((plate, i) => (shut[i] ? SHUT : Math.max(THIN, chosen[stages[i]] ?? plate)));
  brief.clear();
  shorten();
  // on a tall screen each domain is as wide as its own name and those of its tables
  const nameOf = (t: Tile) => (brief.has(t.stage) ? briefOf(t) : t.label);
  const broad = order.map((d) =>
    clamp(
      Math.max(
        1.25 * lengthOf(d),
        ...view.tiles.filter((t) => t.domain === d).map((t) => fitting(t, nameOf(t))),
      ),
      THIN,
      BROAD,
    ),
  );
  const acrossSizes = across.map((n, i) => n * (vertical ? broad[i] + 10 : row) + lane - (vertical ? 10 : 4));
  const alongSizes = along.map((n, i) => n * (vertical ? row : plates[i] + 10) - (vertical ? 4 : 10));
  const acrossAt = tracks(acrossSizes, 0);
  const alongAt = tracks(alongSizes, gutter);

  const boxes: Box[] = [];
  const blocks: Block[] = [];
  for (const [cell, group] of cells) {
    const { stage, domain } = group[0];
    const [s, d] = [stages.indexOf(stage), order.indexOf(domain)];
    const middle = {
      along: alongAt[s] + alongSizes[s] / 2,
      across: acrossAt[d] + acrossSizes[d] / 2,
    };
    const [x, y] = vertical ? [middle.across, middle.along] : [middle.along, middle.across];
    const { wide, high, at } = pack(group);
    const plate = vertical ? broad[d] : plates[s];
    group.forEach((t, i) => {
      const rows = rowsOf(t);
      boxes[t.index] = {
        x: x + (at[i].column - (wide - 1) / 2) * (plate + 10),
        y: y + (at[i].from + (rows - high) / 2) * row,
        width: plate,
        height: rows * row - 4,
      };
    });
    const box = { x, y, width: wide * (plate + 10) - 10, height: high * row - 4 };
    // on a tall screen a block leaves room above it for the name of its stage
    if (vertical) Object.assign(box, { y: y + box.height * 0.2, height: box.height * 0.6 });
    blocks.push({ cell, stage, domain, box });
  }
  const end = acrossAt[order.length - 1] + acrossSizes[order.length - 1];
  return {
    vertical,
    boxes,
    blocks,
    brief,
    quiet: quiet(view),
    closest: scale() < 1 ? closest : undefined,
    ports: ports(view.links, boxes, vertical),
    regions: stages.map((stage, i) =>
      vertical
        ? { stage, x: 0, y: alongAt[i] - 10, width: end, height: alongSizes[i] + 20 }
        : { stage, x: alongAt[i] - 16, y: 0, width: alongSizes[i] + 32, height: end },
    ),
    lanes: order.map((domain, i) => ({
      domain,
      at: acrossAt[i] + acrossSizes[i] / 2,
      size: acrossSizes[i],
    })),
    layers: vertical
      ? undefined
      : stages.map((stage, i) => ({
          stage,
          width: plates[i],
          beside: along[i],
          fits: Math.max(...whole[i]),
          shut: shut[i],
        })),
  };
}

/**
 * Links from one domain to another, where most groups are folded: they would be a tangle between a few tables and the
 * rest of them. One that is all a table reads, or all that reads it, stays, or it would look like a loose end.
 */
export function quiet({ tiles, links }: View): Set<number> {
  const cells = new Set(tiles.map((t) => t.cell));
  if (tiles.filter((t) => t.more?.keys.length && !t.more.all).length * 2 < cells.size) return new Set();
  const home = (t: Tile, way: 'in' | 'out') => t[way].some((i) => tiles[i].domain === t.domain);
  const goes = ({ from, to, held }: Link) =>
    !(held && has(tiles[from], 'waiting')) &&
    tiles[from].domain !== tiles[to].domain &&
    home(tiles[from], 'out') &&
    home(tiles[to], 'in');
  return new Set(links.filter(goes).map((l) => l.index));
}

/** Sorts every column so that linked tables sit level with each other. */
function untangle(view: View, columns: number[][]): void {
  const place = new Map<number, number>();
  const settle = (column: number[]) =>
    column.forEach((tile, i) => place.set(tile, i - (column.length - 1) / 2));
  columns.forEach(settle);
  for (let sweep = 0; sweep < 8; sweep++) {
    const way = sweep % 2 ? 'out' : 'in';
    for (const column of sweep % 2 ? [...columns].reverse() : columns) {
      const pull = new Map(
        column.map((tile) => {
          const near = view.tiles[tile][way].map((i) => place.get(i)!);
          return [tile, near.length ? average(near) : place.get(tile)!];
        }),
      );
      const last = (tile: number) => Number(!!view.tiles[tile].more);
      column.sort((a, b) => last(a) - last(b) || pull.get(a)! - pull.get(b)!);
      settle(column);
    }
  }
}

const cut = (list: number[], size: number) =>
  Array.from({ length: Math.ceil(list.length / size) }, (_, i) => list.slice(i * size, (i + 1) * size));
const deal = (list: number[], hands: number) =>
  Array.from({ length: hands }, (_, i) => list.filter((_, k) => k % hands === i));

/** How many tables of the same group come before each. The tile for the rest is last, as it is before and after all. */
function steps(view: View, group: number[]): (tile: number) => number {
  const rank = ranks(view, new Set(group.filter((tile) => !view.tiles[tile].more)));
  const last = Math.max(0, ...rank.values());
  return (tile) => rank.get(tile) ?? last;
}

/** What feeds others in the same group comes before them. */
export function feedersFirst(view: View, group: number[]): number[] {
  if (view.sorted) return group;
  const step = steps(view, group);
  const more = (tile: number) => Number(!!view.tiles[tile].more);
  return [...group].sort((a, b) => step(a) - step(b) || more(a) - more(b));
}

/** Splits a stage whose tables feed each other, so that they follow one another as stages do. */
function inOrder(view: View, columns: number[][]): number[][] {
  return columns.flatMap((column) => {
    const step = steps(view, column);
    const found: number[][] = [];
    for (const tile of column) (found[step(tile)] ??= []).push(tile);
    return found.filter(Boolean);
  });
}

/**
 * Tables by stage, or by distance when following one table. Of all ways to fold them, the one that shows the
 * plates largest on this screen is used.
 */
function columns(view: View, screen: Screen): Picture {
  const vertical = screen.tall ?? screen.height > screen.width;
  const path = view.kind === 'path';
  const follow = view.kind === 'follow' || path;
  const says = view.tiles.some((t) => tells(t) || (t.runs.length > 0 && has(t, 'runs')));
  const plain = view.high ?? (says ? FULL : NAMED);
  const found: number[][] = [];
  view.tiles.forEach((t) => (found[t.column] ??= []).push(t.index));
  let used = found.filter(Boolean);

  const least = path ? view.least! : follow ? 270 : 220;
  const widest = follow ? 380 : 410;
  const gutter = vertical ? (follow && !path ? 104 : 84) : path ? 84 : 110;
  const named = !follow && !view.mixed;
  const fit = (used: number[][]) => {
    const gaps = used.length - 1;
    const longest = Math.max(...used.map((c) => c.length));
    /** How wide the plates of each stage get when none is wider than `most`, and which part of the names is cut. */
    const plates = (high: number, short: boolean, most: number) => {
      const needs = used.map((column) =>
        column.map((i) => {
          const t = view.tiles[i];
          const label = short ? briefOf(t) : t.label;
          return high === SLIM ? fitting(t, label) : broken(t, label);
        }),
      );
      const own = needs.map((list) => clamp(Math.max(...list), least, most));
      const widths = vertical ? own.map(() => Math.max(...own)) : own;
      const whole = needs.flatMap((list, c) => list.map((need) => Number(need <= widths[c])));
      return { widths, short, whole: average(whole) };
    };
    const limits = path ? [least] : Array.from({ length: 8 }, (_, i) => least + ((widest - least) * i) / 7);
    const options = [plain, SLIM].flatMap((high) => {
      const row = high + (high === SLIM ? 8 : 22);
      const wants = (named ? [false, true] : [false]).flatMap((short) =>
        limits.map((most) => plates(high, short, most)),
      );
      return Array.from({ length: longest }, (_, i) => {
        // tall screens fold a stage into so many columns, wide ones into so many rows
        const shape = used.map(({ length: n }) => {
          const wide = vertical ? Math.min(n, i + 1) : Math.ceil(n / (i + 1));
          return { wide, high: Math.ceil(n / wide) };
        });
        const rows = shape.map((s) => s.high * row);
        const height = vertical ? total(rows) + gaps * gutter : Math.max(...rows);
        const ways = wants.map(({ widths, whole, short }) => {
          const wide = shape.map((s, c) => s.wide * (widths[c] + 14));
          // ribbons give way where names would get too small to read
          const left = screen.width / (READABLE / NAME) - total(wide);
          const gap = vertical ? gutter : clamp(left / (gaps || 1), path ? 48 : 64, gutter);
          const width = vertical ? Math.max(...wide) : total(wide) + gaps * gap;
          const zoom = Math.min(CLOSEST, near(screen, width, height));
          // the map fits where names can still be read, then names are whole, and then they are large
          const small = Math.min(1, (zoom * NAME) / READABLE) ** 8;
          // in a single column links hide each other
          const single = vertical && follow && !i && longest > 1 ? 0.6 : 1;
          const worth = path ? zoom : zoom * small * single * whole ** 2 * (short ? 0.95 : 1);
          return { high, row, shape, widths, gap, zoom, worth };
        });
        return ways.reduce((a, b) => (b.worth > a.worth ? b : a));
      });
    });
    const best = (list: typeof options) => list.reduce((a, b) => (b.worth > a.worth * 1.04 ? b : a));
    const full = best(options.filter((o) => o.high !== SLIM));
    // where a path is only too long, slim plates would say less and gain nothing. What says more about it lies below
    const highest = Math.max(...full.shape.map((s) => s.high)) * full.row * (READABLE / NAME);
    if (path && !vertical && highest < screen.height * 0.35) return full;
    // on a wide screen one column may run on past the edge, because it is read from one end to the other
    return full.zoom * NAME >= (!path ? READABLE + 1 : vertical ? READABLE : 0.7 * READABLE)
      ? full
      : best(options.filter((o) => o.high === SLIM));
  };
  let best = fit(used);
  if (!follow && !view.sorted) {
    const split = inOrder(view, used);
    const fits = fit(split);
    // only where every table keeps its size, or nearly
    if (fits.high === best.high && fits.zoom * NAME >= READABLE + 1 && fits.zoom > best.zoom * 0.75)
      [used, best] = [split, fits];
  }

  // what is left of the screen goes into longer names first, and then into longer ribbons
  const { row, high, shape, gap } = best;
  if (!view.sorted) untangle(view, used);
  // each stage in lines across the way the data flows
  const lines = used.map((column, c) => {
    const { wide, high } = shape[c];
    const mine = new Set(column);
    const feeds =
      !follow && !view.sorted && column.some((tile) => view.tiles[tile].out.some((i) => mine.has(i)));
    if (feeds) return cut(feedersFirst(view, column), vertical ? wide : high);
    return vertical ? cut(column, wide) : deal(column, wide);
  });
  if (!view.sorted) untangle(view, lines.flat());
  const zoom = path ? Math.max(best.zoom, READABLE / NAME) : best.zoom;
  const [free, tall] = [screen.width / zoom, screen.height / zoom];
  const across = (plates: number[]) => {
    const wide = shape.map((s, c) => s.wide * (plates[c] + 14));
    return vertical ? Math.max(...wide) : total(wide);
  };
  const side = vertical ? Math.max(...shape.map((s) => s.wide)) : total(shape.map((s) => s.wide));
  const extra = Math.max(0, free - (vertical ? 0 : (used.length - 1) * gap) - across(best.widths)) / side;
  const plates = best.widths.map((width) => Math.max(width, Math.min(width + extra, follow ? 380 : 330)));
  const left = vertical ? tall - total(shape.map((s) => s.high * row)) : free - across(plates);
  const space = clamp(left / Math.max(1, used.length - 1), gap, vertical ? 190 : 330);

  const sizes = shape.map((s, c) =>
    vertical ? s.high * row - (row - high) : s.wide * (plates[c] + 14) - 14,
  );
  const starts = tracks(sizes, space);
  const boxes: Box[] = [];
  lines.forEach((list, c) => {
    const middle = starts[c] + sizes[c] / 2;
    list.forEach((line, i) =>
      line.forEach((tile, k) => {
        const [col, at] = vertical ? [k, i] : [i, k];
        const [beside, below] = vertical ? [line.length, list.length] : [list.length, line.length];
        const x = (col - (beside - 1) / 2) * (plates[c] + 14);
        const y = (at - (below - 1) / 2) * row;
        boxes[tile] = {
          x: vertical ? x : middle + x,
          y: vertical ? middle + y : y,
          width: plates[c],
          height: high,
        };
      }),
    );
  });
  const closest = scale() < 1 ? zoom : undefined;
  const picture = {
    ...{ vertical, boxes, closest, lanes: [], blocks: [] },
    ports: ports(view.links, boxes, vertical),
  };
  if (view.kind === 'follow' || view.mixed) return { ...picture, regions: [] };
  const all = extent(boxes);
  const regions: Region[] = [];
  used.forEach((column, c) => {
    const { stage } = view.tiles[column[0]];
    const last = regions[regions.length - 1];
    // a stage whose tables feed each other has several columns, and one band around them
    if (last?.stage === stage) {
      if (vertical) last.height = starts[c] + sizes[c] + 12 - last.y;
      else last.width = starts[c] + sizes[c] + 18 - last.x;
    } else
      regions.push(
        vertical
          ? { stage, x: all.x - 14, y: starts[c] - 12, width: all.width + 28, height: sizes[c] + 24 }
          : { stage, x: starts[c] - 18, y: all.y - 20, width: sizes[c] + 36, height: all.height + 40 },
      );
  });
  const needs = high === SLIM ? fitting : broken;
  const short = view.tiles.filter((t) => t.shared && needs(t, t.label) > boxes[t.index].width);
  return { ...picture, regions, brief: new Set(short.map((t) => t.stage)) };
}

/**
 * The picture of the same places with other news in them, or null when there are more or fewer places than before. A
 * new mark makes a name need more room, and that is no reason to move everything.
 */
export function renew(before: Picture, was: View, view: View): Picture | null {
  const same = was.kind === view.kind && was.tiles.length === view.tiles.length;
  if (!same || view.tiles.some((t, i) => t.cell !== was.tiles[i].cell)) return null;
  const { boxes, vertical, pages } = before;
  const sheets = pages?.sheets.map((old) => sheet(view, boxes, old));
  return sheets?.length
    ? { ...before, pages: { ...pages!, sheets } }
    : { ...before, ports: ports(view.links, boxes, vertical) };
}

/** Ribbons share a plate's edge side by side, so none hides another. */
export function ports(links: Link[], boxes: Box[], vertical: boolean): Port[] {
  const result: Port[] = [];
  const squeeze: number[] = [];
  for (const l of links) [result[l.index], squeeze[l.index]] = [{ width: l.width, from: 0, to: 0 }, 1];
  const across = (i: number) => (vertical ? boxes[i].x : boxes[i].y);
  const room = (i: number) => (vertical ? boxes[i].width * 0.5 : boxes[i].height - 10);
  for (const [near, far] of [
    ['from', 'to'],
    ['to', 'from'],
  ] as const) {
    const edges = new Map<number, Link[]>();
    for (const l of links) edges.set(l[near], [...(edges.get(l[near]) ?? []), l]);
    for (const [tile, list] of edges) {
      const sum = list.reduce((all, l) => all + l.width, 0) + 2 * (list.length - 1);
      const scale = Math.min(1, room(tile) / sum);
      let at = (-sum * scale) / 2;
      list.sort((a, b) => across(a[far]) - across(b[far]));
      for (const l of list) {
        result[l.index][near] = at + (l.width * scale) / 2;
        squeeze[l.index] = Math.min(squeeze[l.index], scale);
        at += (l.width + 2) * scale;
      }
    }
  }
  result.forEach((p, i) => (p.width *= squeeze[i]));
  return result;
}

/** What a picture covers with the plates of its stages, and how close the camera comes to show all of it. */
export function spread(
  { boxes, regions, closest = Infinity }: Picture,
  free: Screen,
): { all: Extent; zoom: number } {
  const plates = regions.map((r) => ({ ...r, x: r.x + r.width / 2, y: r.y + r.height / 2 }));
  const all = extent([...boxes, ...plates]);
  // a table or two would fill the screen
  const most = Math.min(closest, boxes.length < 6 ? 0.9 : 1.3);
  return { all, zoom: Math.min(most, fill(free, all.width, all.height)) };
}

export function extent(boxes: Iterable<Box>): Extent {
  let [left, top, right, bottom] = [Infinity, Infinity, -Infinity, -Infinity];
  for (const { x, y, width, height } of boxes) {
    left = Math.min(left, x - width / 2);
    top = Math.min(top, y - height / 2);
    right = Math.max(right, x + width / 2);
    bottom = Math.max(bottom, y + height / 2);
  }
  return { x: left, y: top, width: right - left, height: bottom - top };
}
