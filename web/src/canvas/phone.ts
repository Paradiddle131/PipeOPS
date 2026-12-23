import { STAGES, type Tile, type View } from '../graph/types.ts';
import {
  domainOrder,
  feedersFirst,
  fitting,
  NAME,
  ports,
  READABLE,
  type Block,
  type Box,
  type Picture,
  type Screen,
} from './layout.ts';

/** A phone shows one domain per page, or the whole platform as numbers. */
export type Way = 'pages' | 'whole';
export interface Pages {
  /** At this zoom a thumb turns pages. */
  zoom: number;
  /** Where the middle of each page is. None: it is one page, and longer than the screen at most. */
  stops: number[];
  /** The page of each domain. Small ones share one. */
  of: number[];
}

/** A plate and the gap below it. */
const ROW = 42;
const GAP = 4;
/** Two plates next to each other. */
const BESIDE = 10;
/** A table that says what went wrong is twice as high. */
const rowsOf = (t: Tile) => (t.why ? 2 : 1);
const sum = (list: number[]) => list.reduce((a, b) => a + b, 0);

const inOrder = (view: View) => {
  const cells = new Map<string, Tile[]>();
  for (const t of view.tiles) cells.set(t.cell, [...(cells.get(t.cell) ?? []), t]);
  const sorted = [...cells.values()].map((group) =>
    feedersFirst(
      view,
      group.map((t) => t.index),
    ).map((i) => view.tiles[i]),
  );
  const rank = (lane: string) => view.lanes?.indexOf(lane) ?? 0;
  return {
    cells: sorted,
    order: domainOrder(view.tiles, view.links).sort((a, b) => rank(a) - rank(b)),
    stages: STAGES.filter((s) => view.tiles.some((t) => t.stage === s)),
  };
};

/** So many tables fit next to each other. */
const across = (width: number) => Math.max(2, Math.floor(width / 190));

/** How many tables of a layer one page shows. */
export const pageSlots = ({ width, height }: Screen) =>
  across(width) *
  Math.max(3, Math.min(6, Math.floor(((height * NAME) / READABLE / STAGES.length - 72) / ROW)));

/** Domains next to each other share a page, with a column for each, as long as `fit` says so many of them can. */
function seats(domains: string[], fit: (together: string[]) => boolean) {
  const pages: string[][] = [];
  for (const domain of domains) {
    const last = pages[pages.length - 1];
    if (last && fit([...last, domain])) last.push(domain);
    else pages.push([domain]);
  }
  return pages.flatMap((on, page) => on.map((_, seat) => ({ page, seat, mates: on.length })));
}

/** One domain fills the screen, with every layer in it, and the next one is a swipe away. */
export function pages(view: View, screen: Screen): Picture {
  const { cells, order, stages } = inOrder(view);
  /** The label of a layer goes between the layers. */
  const least = 72;
  const most = across(screen.width);
  const at = (zoom: number) => {
    const page = screen.width / zoom;
    const beside = (n: number) => (page - 24 / zoom - (n - 1) * BESIDE) / n;
    const sizes = cells.map((group) => ({
      domain: group[0].domain,
      widest: Math.max(...group.map((t) => fitting(t))),
      rows: sum(group.map(rowsOf)),
    }));
    const places = seats(
      order,
      (on) =>
        on.length <= most &&
        sizes.every((s) => !on.includes(s.domain) || (s.rows <= 3 && s.widest <= beside(on.length))),
    );
    const packs = cells.map((group, c) => {
      const { widest, rows, domain } = sizes[c];
      const { mates } = places[order.indexOf(domain)];
      // one below the other, when that makes room for a long name
      const single = mates > 1 || (rows <= 3 && widest > beside(most));
      const columns = single ? 1 : Math.min(most, group.length);
      const width = mates > 1 ? beside(mates) : Math.max(beside(most), Math.min(widest, beside(columns)));
      for (let high = Math.ceil(rows / columns); ; high++) {
        let [column, next] = [0, 0];
        const spots = group.map((t) => {
          if (next + rowsOf(t) > high) [column, next] = [column + 1, 0];
          next += rowsOf(t);
          return { column, row: next - rowsOf(t) };
        });
        if (column < columns) return { group, width, high, spots, columns };
      }
    });
    const high = stages.map((s) => Math.max(...packs.map((p) => (p.group[0].stage === s ? p.high : 1))));
    const middles = places.map(
      ({ page: at, seat, mates }) => (at + 0.5) * page + (seat - (mates - 1) / 2) * (beside(mates) + BESIDE),
    );
    return { zoom, page, places, middles, packs, high, tall: sum(high) * ROW + least * stages.length };
  };
  let fit = at(0.62);
  while (fit.zoom > READABLE / NAME && fit.tall * fit.zoom > screen.height)
    fit = at(Math.max(READABLE / NAME, fit.zoom - 0.02));
  const { zoom, page, places, middles, packs, high } = fit;
  const gap = Math.max(least, Math.min(120, (screen.height / zoom - sum(high) * ROW) / stages.length));
  const starts = high.map((_, i) => sum(high.slice(0, i)) * ROW + i * gap);
  const boxes: Box[] = [];
  for (const { group, width, high: rows, spots, columns } of packs) {
    const [s, d] = [stages.indexOf(group[0].stage), order.indexOf(group[0].domain)];
    const top = starts[s] + ((high[s] - rows) * ROW) / 2;
    group.forEach((t, i) => {
      const height = rowsOf(t) * ROW - GAP;
      boxes[t.index] = {
        x: middles[d] + (spots[i].column - (columns - 1) / 2) * (width + BESIDE),
        y: top + spots[i].row * ROW + height / 2,
        width,
        height,
      };
    });
  }
  const last = places[places.length - 1].page;
  const stops = Array.from({ length: last + 1 }, (_, i) => (i + 0.5) * page);
  return {
    vertical: true,
    boxes,
    brief: new Set(
      view.tiles.filter((t) => t.shared && fitting(t) > boxes[t.index].width).map((t) => t.stage),
    ),
    blocks: [],
    ports: ports(view.links, boxes, true),
    regions: stages.map((stage, i) => ({
      stage,
      x: 0,
      y: starts[i] - 10,
      width: page * stops.length,
      height: high[i] * ROW + 16,
    })),
    lanes: order.map((domain, i) => ({ domain, at: middles[i], size: page / places[i].mates })),
    pages: { zoom, stops, of: places.map((p) => p.page) },
  };
}

/** Every domain is a row and every layer a column, with how many tables there are. */
export function whole(view: View, screen: Screen): Picture {
  const { cells, order, stages } = inOrder(view);
  const zoom = READABLE / NAME;
  const [least, most, between] = [34 / zoom, 76 / zoom, 8 / zoom];
  const wide = (screen.width / zoom - between * (stages.length - 1)) / stages.length;
  const high = Math.max(least, Math.min(most, screen.height / zoom / order.length)) - between;
  const middle = (i: number) => (i + 0.5) * (high + between);
  const boxes: Box[] = [];
  const blocks = cells.map((group): Block => {
    const { cell, stage, domain } = group[0];
    const x = stages.indexOf(stage) * (wide + between) + wide / 2;
    const y = middle(order.indexOf(domain));
    // the tables share their number, so that a link still ends at its own
    const height = high / group.length;
    group.forEach((t, i) => {
      boxes[t.index] = { x, y: y - high / 2 + (i + 0.5) * height, width: wide, height };
    });
    return { cell, stage, domain, box: { x, y, width: wide, height: high } };
  });
  return {
    vertical: false,
    boxes,
    blocks,
    ports: ports(view.links, boxes, false),
    regions: stages.map((stage, i) => ({
      stage,
      x: i * (wide + between),
      y: 0,
      width: wide,
      height: order.length * (high + between),
    })),
    lanes: order.map((domain, i) => ({ domain, at: middle(i), size: high + between })),
    pages: { zoom, stops: [], of: [] },
  };
}
