import { STAGES, type Link, type Stage, type Tile, type View } from '../graph/types.ts';

/**
 * Where everything sits. Pure functions: a view and a screen in, a picture out.
 * Inside this file `along` is the direction data flows and `across` is the other one. Wide screens flow to the
 * right and tall screens flow down.
 */
export interface Box {
  x: number;
  y: number;
  size: number;
}
/** A ribbon's own place on the edge of the tiles it joins. */
export interface Port {
  width: number;
  from: number;
  to: number;
}
export interface Region {
  stage: Stage;
  x: number;
  y: number;
  width: number;
  height: number;
}
export interface Picture {
  vertical: boolean;
  boxes: Box[];
  ports: Port[];
  regions: Region[];
  /** Where the middle of each domain's row or column runs, and how much room it has. */
  lanes: { domain: string; at: number; size: number }[];
}
export interface Screen {
  width: number;
  height: number;
}
interface Spot {
  along: number;
  across: number;
}

const TILE = 74;

export function layout(view: View, screen: Screen): Picture {
  return view.kind === 'lanes' ? lanes(view, screen) : folded(view, screen);
}

const clamp = (n: number, low: number, high: number) => Math.max(low, Math.min(high, n));
const average = (list: number[]) => list.reduce((a, b) => a + b, 0) / list.length;

function finish(view: View, spots: Spot[], size: number, vertical: boolean): Picture {
  const boxes = spots.map(({ along, across }): Box =>
    vertical ? { x: across, y: along, size } : { x: along, y: across, size },
  );
  return { vertical, boxes, ports: ports(view.links, spots, size), regions: [], lanes: [] };
}

function region(stage: Stage, along: [number, number], across: [number, number], vertical: boolean): Region {
  const [a, b] = [along[1] - along[0], across[1] - across[0]];
  return vertical
    ? { stage, x: across[0], y: along[0], width: b, height: a }
    : { stage, x: along[0], y: across[0], width: a, height: b };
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

const PITCH = { wide: 96, tall: 88 };

/** One lane per domain and one band per stage. Each cell holds a small grid of tables, two rows until opened. */
function lanes(view: View, screen: Screen): Picture {
  const vertical = screen.height > screen.width;
  const [long, wide] = vertical ? [screen.height, screen.width] : [screen.width, screen.height];
  const pitch = vertical ? PITCH.tall : PITCH.wide;
  const cells = new Map<string, Tile[]>();
  for (const t of view.tiles) cells.set(t.cell, [...(cells.get(t.cell) ?? []), t]);

  // an opened cell gets wider as well as taller, and the others keep their shape
  const base = vertical ? 3 : 4;
  const deepOf = (cell: Tile[]) => clamp(Math.ceil(Math.sqrt(cell.length * 1.4)), base, 8);
  const stages = STAGES.filter((s) => view.tiles.some((t) => t.stage === s));
  const order = domainOrder(view.tiles, view.links);
  const depth = new Map(stages.map((s) => [s, base]));
  const rows = new Map(order.map((d) => [d, 1]));
  for (const cell of cells.values()) {
    const [{ stage, domain }] = cell;
    depth.set(stage, Math.max(depth.get(stage)!, deepOf(cell)));
    rows.set(domain, Math.max(rows.get(domain)!, Math.ceil(cell.length / deepOf(cell))));
  }

  // the space between bands and lanes stretches until the picture has the shape of the screen
  const across = [...rows.values()].reduce((sum, n) => sum + n * pitch, 0);
  const along = [...depth.values()].reduce((sum, n) => sum + n * pitch, 0);
  const lane = vertical ? 22 : 48;
  const breadth = across + (order.length - 1) * lane;
  const gutter = clamp(((breadth * long) / wide - along) / Math.max(1, stages.length - 1), 150, 420);
  const length = along + (stages.length - 1) * gutter;
  const between = clamp((length * (wide / long) - across) / Math.max(1, order.length - 1), lane, lane * 3);

  const start = new Map<Stage, number>();
  let next = 0;
  for (const [stage, deep] of depth) {
    start.set(stage, next);
    next += deep * pitch + gutter;
  }
  const middle = new Map<string, number>();
  const named: Picture['lanes'] = [];
  next = 0;
  for (const domain of order) {
    const size = rows.get(domain)! * pitch;
    middle.set(domain, next + size / 2);
    named.push({ domain, at: next + size / 2, size: size + between });
    next += size + between;
  }
  const total = next - between;

  const spots: Spot[] = [];
  for (const cell of cells.values()) {
    const deep = deepOf(cell);
    const whole = depth.get(cell[0].stage)!;
    const used = Math.ceil(cell.length / deep);
    cell.forEach((t, i) => {
      const row = Math.floor(i / deep);
      const inRow = Math.min(deep, cell.length - row * deep);
      spots[t.index] = {
        along: start.get(t.stage)! + ((i % deep) + (whole - inRow) / 2 + 0.5) * pitch,
        across: middle.get(t.domain)! + (row - (used - 1) / 2) * pitch,
      };
    });
  }
  const picture = finish(view, spots, TILE, vertical);
  const edge = vertical ? 12 : 24;
  picture.regions = stages.map((s) =>
    region(
      s,
      [start.get(s)! - edge, start.get(s)! + depth.get(s)! * pitch + edge],
      [-edge, total + edge],
      vertical,
    ),
  );
  picture.lanes = named;
  return picture;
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

/**
 * Tables in columns, by stage or by distance when following one table. A long column folds into staggered
 * rows, and of all possible folds the one that shows the tiles largest on this screen is used.
 */
function folded(view: View, screen: Screen): Picture {
  const vertical = screen.height > screen.width;
  const [long, wide] = vertical ? [screen.height, screen.width] : [screen.width, screen.height];
  const follow = view.kind === 'follow';
  const columns: number[][] = [];
  view.tiles.forEach((t) => (columns[t.column] ??= []).push(t.index));
  const used = columns.filter(Boolean);
  untangle(view, used);

  const most = Math.max(...used.map((c) => c.length));
  const named = follow || view.tiles.length <= 40;
  const gap = named ? (vertical ? 138 : 152) : vertical ? 104 : 112;
  const row = named ? (vertical ? 150 : 190) : 118;
  const gutter = follow ? 70 : 150;
  let best = { per: most, scale: 0, length: 0, breadth: 0 };
  for (let per = most; per > 0; per--) {
    const rows = used.reduce((sum, c) => sum + Math.ceil(c.length / per), 0);
    const length = rows * row + (used.length - 1) * gutter;
    const breadth = per * gap;
    const scale = Math.min(long / length, wide / breadth);
    if (scale > best.scale * 1.04) best = { per, scale, length, breadth };
  }
  // what is left of the screen goes into longer ribbons
  const spare = Math.max(0, long / best.scale - best.length) / Math.max(1, used.length - 1);
  const space = gutter + Math.min(spare, follow ? 90 : gutter * 2.2);

  const spots: Spot[] = [];
  const bounds: [number, number][] = [];
  let start = 0;
  for (const column of used) {
    const folds = Math.ceil(column.length / best.per);
    column.forEach((tile, i) => {
      spots[tile] = {
        along: start + (i % folds) * row,
        across: ((i - (column.length - 1) / 2) * gap) / folds,
      };
    });
    const end = start + (folds - 1) * row;
    bounds.push([start - TILE / 2 - 36, end + TILE / 2 + 36]);
    start = end + row + space;
  }
  // rows on a phone use the whole width, which leaves room for names
  if (named && vertical) {
    const widest = Math.max(...spots.map((s) => Math.abs(s.across)));
    const stretch = clamp((wide / best.scale - 2 * 90) / (2 * widest || 1), 1, 1.6);
    for (const spot of spots) spot.across *= stretch;
  }
  const picture = finish(view, spots, TILE, vertical);
  if (follow) return picture;
  const all = spots.map((s) => s.across);
  const across: [number, number] = [
    Math.min(...all) - 76,
    Math.max(...all) + (named && !vertical ? 100 : 76),
  ];
  picture.regions = used.map((c, i) => region(view.tiles[c[0]].stage, bounds[i], across, vertical));
  return picture;
}

/** Ribbons share a tile's edge side by side, so none hides another. */
function ports(links: Link[], spots: Spot[], size: number): Port[] {
  const result = links.map((l): Port => ({ width: l.width, from: 0, to: 0 }));
  const squeeze = links.map(() => 1);
  const room = size - 12;
  for (const [near, far] of [
    ['from', 'to'],
    ['to', 'from'],
  ] as const) {
    const edges = new Map<number, Link[]>();
    for (const l of links) edges.set(l[near], [...(edges.get(l[near]) ?? []), l]);
    for (const list of edges.values()) {
      const total = list.reduce((sum, l) => sum + l.width, 0) + 2 * (list.length - 1);
      const scale = Math.min(1, room / total);
      let at = (-total * scale) / 2;
      list.sort((a, b) => spots[a[far]].across - spots[b[far]].across);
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

export function extent(boxes: Iterable<Box>): { x: number; y: number; width: number; height: number } {
  let [left, top, right, bottom] = [Infinity, Infinity, -Infinity, -Infinity];
  for (const { x, y, size } of boxes) {
    left = Math.min(left, x - size / 2);
    top = Math.min(top, y - size / 2);
    right = Math.max(right, x + size / 2);
    bottom = Math.max(bottom, y + size / 2);
  }
  return { x: left, y: top, width: right - left, height: bottom - top };
}
