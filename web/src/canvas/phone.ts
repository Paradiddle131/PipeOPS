import { tells } from '../graph/details.ts';
import { STAGES, type Link, type Stage, type Tile, type View } from '../graph/types.ts';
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
  type Port,
  type Screen,
} from './layout.ts';
import { scale } from '../size.ts';

/** A phone shows one domain per page, or the whole platform as numbers. */
export type Way = 'pages' | 'whole';
export interface Pages {
  /** At this zoom a thumb turns pages. */
  zoom: number;
  /** Where the middle of each page is. None: it is one page, and longer than the screen at most. */
  stops: number[];
  /** The page of each domain. Small ones share one. */
  of: number[];
  sheets: Sheet[];
}
/** Two of one name in a layer have their full names, as they come from different domains. */
interface Guest extends Box {
  label: string;
}
/** What is on one page. */
export interface Sheet {
  tiles: number[];
  /** Tables of other pages that feed one here or read it, and where they are shown on this one. */
  guests: Map<number, Guest>;
  links: Link[];
  ports: Port[];
}

/** A plate and the gap below it. */
const ROW = 42;
const GAP = 4;
/** Between two layers, where the label of the lower one goes: this where there is room, and that on a low screen. */
const LABEL = 72;
const LOW_LABEL = 60;
/** Names do not get larger than at this zoom. */
const CLOSEST = 0.62;
/** Two plates next to each other. */
const BESIDE = 10;
/** A domain that shares a page has at least this width. */
const SEAT = 150;
/** A table that says what went wrong is twice as high. */
const rowsOf = (t: Tile) => (tells(t) ? 2 : 1);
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

/** This much of the screen for each. */
const USUAL = 190;
/** So many tables fit next to each other. Where everything is drawn smaller they stand closer. */
const across = (width: number, each = scale() < 1 ? 165 : USUAL) => Math.max(2, Math.floor(width / each));
/** So many rows a domain on a shared page has at most, tried from the first on. */
const SHARED = [6, 5, 4, 3];

/** How many tables of a layer one page shows. The last row may touch the buttons before it gets fewer than three. */
export const pageSlots = ({ width, height }: Screen, layers: number = STAGES.length) => {
  const three = ((3 * ROW + LOW_LABEL) * layers - LOW_LABEL) * (READABLE / NAME) <= height + 16;
  const rows = Math.floor(((height * NAME) / READABLE / STAGES.length - LABEL) / ROW);
  return across(width) * Math.max(three ? 3 : 2, Math.min(6, rows));
};

/**
 * Domains next to each other share a page, with a column for each, where `fit` says so many of them can. Of all ways
 * to do that, the one where most tables are on the page of any table.
 */
function together(domains: string[], tables: Map<string, number>, fit: (on: string[]) => boolean) {
  const best = [{ seen: 0, pages: [] as string[][] }];
  domains.forEach((_, end) => {
    const ways = best.flatMap(({ seen, pages }, start) => {
      const on = domains.slice(start, end + 1);
      if (on.length > 1 && !fit(on)) return [];
      return [{ seen: seen + sum(on.map((d) => tables.get(d)!)) ** 2, pages: [...pages, on] }];
    });
    best.push(ways.reduce((a, b) => (b.seen > a.seen ? b : a)));
  });
  return best[domains.length];
}

/** All tables, with the guests of one page where that page shows them. */
export const withGuests = (boxes: Box[], guests: Sheet['guests']) =>
  boxes.map((box, i) => guests.get(i) ?? box);

/** What is on a page, with the links that begin or end there. */
export function sheet(view: View, boxes: Box[], on: Pick<Sheet, 'tiles' | 'guests'>): Sheet {
  const own = new Set(on.tiles);
  const links = view.links.filter((l) => own.has(l.from) || own.has(l.to));
  return { ...on, links, ports: ports(links, withGuests(boxes, on.guests), true) };
}

/** The tables of other pages that belong to what is on each page, by layer. What waits for a failure goes first. */
function neighbours({ tiles, links }: View, stages: Stage[], pageOf: (t: Tile) => number, count: number) {
  const near = Array.from({ length: count }, () => new Map<number, number>());
  for (const l of links) {
    const [from, to] = [tiles[l.from], tiles[l.to]];
    const [a, b] = [pageOf(from), pageOf(to)];
    if (a === b) continue;
    for (const [page, guest] of [
      [b, from],
      [a, to],
    ] as const)
      if (!guest.more)
        near[page].set(guest.index, (near[page].get(guest.index) ?? 0) + (l.held ? 1000 : l.count));
  }
  return near.map((page) => {
    const list = [...page].sort((a, b) => b[1] - a[1] || a[0] - b[0]).map(([guest]) => guest);
    return stages.map((stage) => list.filter((guest) => tiles[guest].stage === stage));
  });
}

/** One domain fills the screen, with every layer in it, and the next one is a swipe away. */
export function pages(view: View, screen: Screen): Picture {
  const { cells, order, stages } = inOrder(view);
  const tables = new Map(
    order.map((d) => [d, sum(cells.filter(([t]) => t.domain === d).map((group) => group.length))]),
  );
  const at = (
    zoom: number,
    { width } = screen,
    most = across(width),
    shared = most > 2 ? 6 : 3,
    wide = 1,
  ) => {
    const page = width / zoom;
    const beside = (n: number) => (page - 24 / zoom - (n - 1) * BESIDE) / n;
    const sizes = cells.map((group) => ({
      domain: group[0].domain,
      widest: Math.max(...group.map((t) => fitting(t))),
      rows: sum(group.map(rowsOf)),
    }));
    const inside = page - 24 / zoom;
    /** How many columns a domain has on a shared page, and how wide its names make them. */
    const seats = new Map(
      order.map((domain) => {
        const own = sizes.filter((s) => s.domain === domain);
        const columns = Math.min(wide, Math.ceil(Math.max(...own.map((s) => s.rows)) / shared));
        return [domain, { columns, plate: Math.max(SEAT, ...own.map((s) => s.widest)) }];
      }),
    );
    const needs = (domain: string) => {
      const { columns, plate } = seats.get(domain)!;
      return columns * (plate + BESIDE) - BESIDE;
    };
    /** What is left of the page when every domain on it has the width that its names need. */
    const left = (on: string[]) => inside - (on.length - 1) * BESIDE - sum(on.map(needs));
    const { seen, pages } = together(
      order,
      tables,
      (on) =>
        left(on) >= 0 &&
        sizes.every((s) => !on.includes(s.domain) || s.rows <= shared * seats.get(s.domain)!.columns),
    );
    const places = pages.flatMap((on, at) => {
      const widths = on.map((domain) => (on.length > 1 ? needs(domain) + left(on) / on.length : inside));
      return widths.map((width, i) => ({
        page: at,
        mates: on.length,
        width,
        middle: (at + 0.5) * page - inside / 2 + sum(widths.slice(0, i)) + i * BESIDE + width / 2,
      }));
    });
    const packs = cells.map((group, c) => {
      const { widest, rows, domain } = sizes[c];
      const { mates, width: own } = places[order.indexOf(domain)];
      // one below the other, when that makes room for a long name
      const single = rows <= 3 && widest > beside(most);
      const seat = seats.get(domain)!.columns;
      const columns = mates > 1 ? Math.min(seat, group.length) : single ? 1 : Math.min(most, group.length);
      const width =
        mates > 1
          ? (own + BESIDE) / seat - BESIDE
          : Math.max(beside(most), Math.min(widest, beside(columns)));
      for (let high = Math.ceil(rows / columns); ; high++) {
        let [column, next] = [0, 0];
        const spots = group.map((t) => {
          if (next + rowsOf(t) > high) [column, next] = [column + 1, 0];
          next += rowsOf(t);
          return { column, row: next - rowsOf(t) };
        });
        if (column < columns) return { group, width, high, spots, columns, alone: mates === 1 };
      }
    });
    const high = stages.map((s) => Math.max(...packs.map((p) => (p.group[0].stage === s ? p.high : 1))));
    return {
      zoom,
      most,
      seen,
      page,
      inside,
      places,
      packs,
      high,
      tall: sum(high) * ROW + LABEL * stages.length,
    };
  };
  const least = READABLE / NAME;
  /** Names as large as they can be with all layers on the screen. */
  const largest = (screen: Screen, most?: number) => {
    let fit = at(CLOSEST, screen, most);
    while (fit.zoom > least && fit.tall * fit.zoom > screen.height)
      fit = at(Math.max(least, fit.zoom - 0.02), screen, most);
    return fit;
  };
  let fit = largest(screen);
  if (scale() < 1) {
    const large = { width: screen.width * scale(), height: screen.height * scale() };
    const usual = largest(large, across(large.width, USUAL)).zoom;
    for (const shared of SHARED)
      for (let zoom = usual; zoom <= usual / scale(); zoom += 0.02) {
        const next = at(zoom, screen, undefined, shared, fit.most);
        // names get smaller only for as many more tables on a page
        if (next.tall * zoom <= screen.height && next.seen * zoom > fit.seen * fit.zoom) fit = next;
      }
  }
  const { zoom, most, page, inside, places, packs, high } = fit;
  const sides = places[places.length - 1].page + 1;
  const pageOf = (t: Tile) => places[order.indexOf(t.domain)].page;
  const near = neighbours(view, stages, pageOf, sides);
  /** The rows that the tables of a page take in a layer, and the places left open between them. */
  const taken = near.map((_, at) =>
    stages.map((stage) => {
      const here = packs.filter((p) => p.group[0].stage === stage && pageOf(p.group[0]) === at);
      const rows = Math.max(0, ...here.map((p) => p.high));
      const full = here.length === 1 && here[0].alone && here[0].columns === most;
      const open = Array.from({ length: full ? rows * most : 0 }, (_, i) => ({
        column: i % most,
        row: Math.floor(i / most),
      })).filter(
        ({ column, row }) =>
          !here[0].spots.some(
            (s, i) => s.column === column && row >= s.row && row < s.row + rowsOf(here[0].group[i]),
          ),
      );
      return { rows, open, full };
    }),
  );
  /** Rows that a layer lacks to show all guests on every page. */
  const short = () =>
    stages.map((_, i) => {
      const needs = near.map((on, at) => {
        const { rows, open } = taken[at][i];
        return rows + Math.ceil(Math.max(0, on[i].length - open.length) / most);
      });
      return Math.max(...needs) - high[i];
    });
  // height that is left goes to them
  for (let left = Math.floor((screen.height / zoom - fit.tall) / ROW); left > 0; left--) {
    const lacks = short();
    const worst = lacks.indexOf(Math.max(...lacks));
    if (lacks[worst] <= 0) break;
    high[worst]++;
  }
  const gap = Math.max(LOW_LABEL, Math.min(120, (screen.height / zoom - sum(high) * ROW) / stages.length));
  const starts = high.map((_, i) => sum(high.slice(0, i)) * ROW + i * gap);
  const stops = Array.from({ length: sides }, (_, i) => (i + 0.5) * page);
  const guests = near.map((): Sheet['guests'] => new Map());
  /** Where the first row of a page is in a layer, so that what is there is in its middle. */
  const tops = near.map((on, at) =>
    stages.map((_, i) => {
      const { rows, open, full } = taken[at][i];
      const width = (inside - (most - 1) * BESIDE) / most;
      const list = on[i].slice(0, open.length + (high[i] - rows) * most);
      const more = Math.max(0, list.length - open.length);
      const top = starts[i] + ((high[i] - rows - Math.ceil(more / most)) * ROW) / 2;
      list.forEach((guest, n) => {
        const next = n - open.length;
        const { column, row } = open[n] ?? { column: next % most, row: rows + Math.floor(next / most) };
        // a last one stands in the middle, unless there are columns above it
        const beside = next < 0 || full ? most : Math.min(most, more - next + column);
        const { name, label } = view.tiles[guest];
        const twice = list.some((i) => i !== guest && view.tiles[i].label === label);
        const said = twice ? name : label;
        // alone in its row it can be as wide as its name
        const wide = beside > 1 ? width : Math.max(width, Math.min(inside, fitting(view.tiles[guest], said)));
        guests[at].set(guest, {
          label: said,
          x: stops[at] + (column - (beside - 1) / 2) * (width + BESIDE),
          y: top + row * ROW + (ROW - GAP) / 2,
          width: wide,
          height: ROW - GAP,
        });
      });
      return top;
    }),
  );
  const boxes: Box[] = [];
  for (const { group, width, high: rows, spots, columns } of packs) {
    const [s, d] = [stages.indexOf(group[0].stage), order.indexOf(group[0].domain)];
    const at = places[d].page;
    const top = tops[at][s] + ((taken[at][s].rows - rows) * ROW) / 2;
    group.forEach((t, i) => {
      const height = rowsOf(t) * ROW - GAP;
      boxes[t.index] = {
        x: places[d].middle + (spots[i].column - (columns - 1) / 2) * (width + BESIDE),
        y: top + spots[i].row * ROW + height / 2,
        width,
        height,
      };
    });
  }
  const sheets = guests.map((on, at) =>
    sheet(view, boxes, { tiles: view.tiles.filter((t) => pageOf(t) === at).map((t) => t.index), guests: on }),
  );
  return {
    vertical: true,
    boxes,
    brief: new Set(
      view.tiles.filter((t) => t.shared && fitting(t) > boxes[t.index].width).map((t) => t.stage),
    ),
    blocks: [],
    ports: [],
    regions: stages.map((stage, i) => ({
      stage,
      x: 0,
      y: starts[i] - 10,
      width: page * stops.length,
      height: high[i] * ROW + 16,
    })),
    lanes: order.map((domain, i) => ({ domain, at: places[i].middle, size: places[i].width })),
    pages: { zoom, stops, of: places.map((p) => p.page), sheets },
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
    pages: { zoom, stops: [], of: [], sheets: [] },
  };
}
