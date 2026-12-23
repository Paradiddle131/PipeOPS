import { lengthOf, NAME, READABLE, SLIM, type Box, type Picture, type Screen } from '../canvas/layout.ts';
import { connect } from '../graph/load.ts';
import type { Link, Status, Tile, View } from '../graph/types.ts';
import type { Period, Run, Span, State, Trace } from './types.ts';
import { scale } from '../size.ts';

/** One run laid along time: every table is a bar, as long as it took, and each task a frame around its tables. */
export interface Bar {
  span?: Span;
  tests: Span[];
  /** Milliseconds. `from` is when it could have started. */
  from: number;
  start: number;
  end: number;
  /** When nothing was done for it: its machine or its tool was still starting up. */
  idle: [from: number, to: number][];
  /** It only waited, for all of its time. */
  waits: boolean;
  /** How much of it a name can stand on, 0 to 1: its first try, and nothing when much of it was idle. */
  solid: number;
  /** Map units its name needs, and whether that goes before the bar because the run ends there. */
  name: number;
  before: boolean;
  /** Moves the plate of something without a place in time, so that it stays on the picture. */
  shift: number;
}
export interface Frame {
  id: string;
  /** Missing for steps that belong to no task with tables of its own. */
  span?: Span;
  y: number;
  height: number;
  /** When work on its first table started. */
  first: number;
}
export interface TimePicture extends Picture {
  trace: Trace;
  from: number;
  /** When the last step ended, which can be a moment after the run did. */
  to: number;
  zoom: number;
  /** Map units a second takes where nothing is folded. */
  perSecond: number;
  bars: Bar[];
  frames: Frame[];
  /** From a bar to the task that waited for it. */
  joins: { from: number; frame: number }[];
  /** Long periods in which nothing was done, drawn shorter than they were. */
  folds: Period[];
  /** Those, and shorter ones that are long enough to see. */
  still: Period[];
  height: number;
  /** Map units from the start of the run, with time stretched `k` times. */
  x(ms: number, k: number): number;
  at(k: number): Box[];
}
interface Block {
  /** The task it is the frame of. */
  span?: Span;
  items: Item[];
  /** Tables that never started. They have no place in time, so they stand together below the bars. */
  held: Item[];
  /** Its tests, folded into one tile until someone opens them. */
  tests: Item[];
}
interface Item extends Bar {
  key: string;
  tile: Tile;
  span: Span;
  urgency: number;
}

const ROW = SLIM + 4;
/** A bar is never thinner than this, so that work of a moment can still be seen and pressed. */
export const LEAST = 7;
/** Room around a name in its bar, icon included. */
export const PAD = 48;
const TITLE = 38;
const GAP = 12;
/** Rows for tables that never started, before the rest of them folds. */
const HELD = 2;
/** The least room they get, for two or three of them side by side. */
const ENOUGH = 620;
const APART = 8;
/** A period without work folds when it is longer than this share of the run. Below this many milliseconds it is none. */
const PAUSE = { share: 0.2, least: 20_000 };
/** Any other one shows when it takes this share of the picture. */
const SEEN = 0.05;
/** The least width of a folded period on screen, for its length in words. */
const FOLDED = 84;
/** The least a tile needs that stands for others. */
const FOLD = 150;
/** The largest a name gets when there is room to spare. */
const ROOMY = 0.68;

/** Work that belongs to something else: it shows in the bar or the card of its table, not as a bar of its own. */
const DETAIL = new Set(['test', 'unit_test', 'pod', 'operation', 'query', 'attempt']);
const STATUS: Record<Span['status'], Status> = {
  ok: 'ok',
  failed: 'failed',
  blocked: 'blocked',
  skipped: 'unknown',
  queued: 'blocked',
  running: 'ok',
  unknown: 'unknown',
};

/** Room for a name beside or in its bar where rows are scarce. A longer one goes without what the map leaves out. */
const LONG = 300;
/** Waiting shorter than this share of its task says nothing. */
const BRIEF = 0.04;
const waits = (s: Span) => s.kind === 'wait';

/** The spans below `span` that get a bar: those that write a table, waiting before them, and steps that hold nothing else. */
function bars(span: Span): Span[] {
  if (waits(span)) return [span];
  const inside = span.children.flatMap(bars);
  // where only the step as a whole says which tables it wrote, what is inside it would hide them
  if (span.writes.length && !inside.some((s) => s.writes.length)) return [span];
  if (inside.some((s) => !waits(s))) return inside;
  return span.writes.length || !DETAIL.has(span.kind) ? [span] : [];
}
const waitsIn = (span: Span): Span[] => span.children.flatMap((c) => (waits(c) ? [c] : waitsIn(c)));
/** Every time a task was tried, when that was more than once. */
export const triesOf = (span: Span): Span[] =>
  span.children.filter((c) => c.kind === 'attempt' && c.start !== undefined);
const long = (s: Period) => (s.start === undefined ? 0 : s.end! - s.start);

export interface Line {
  /** Long periods without work, drawn shorter than they were. */
  folds: Period[];
  /** All periods without work that are long enough to see, those included. */
  still: Period[];
  /** Milliseconds, with what is folded drawn shorter. */
  length: number;
  /** How far along a moment is, and which moment is that far along. */
  at: (ms: number) => number;
  back: (far: number) => number;
}

/** What stays of a time line once long periods without work are drawn shorter. */
function fold(run: Period & { waited: number }, busy: Period[], share: number, least = 0): Line {
  const [from, to] = [run.start!, run.end!];
  const gaps: Period[] = [];
  let done = from;
  for (const p of [...busy, { start: to, end: to }].sort((a, b) => a.start! - b.start!)) {
    if (p.start! - done > PAUSE.least) gaps.push({ start: done, end: p.start });
    done = Math.max(done, p.end!);
  }
  let folds = gaps.filter((g) => long(g) > (to - from) * PAUSE.share);
  let short = 0;
  // next to one that is drawn shorter, a pause that is not would look like the longest
  for (let count = 0; count < folds.length;) {
    count = folds.length;
    const worked = to - from - folds.reduce((sum, g) => sum + long(g), 0);
    const each = Math.min(share, 0.5 / count);
    short = Math.max(least, (worked * each) / (1 - each * count));
    folds = worked > 0 ? gaps.filter((g) => folds.includes(g) || long(g) > short) : [];
  }
  const at = (ms: number) =>
    folds.reduce((left, { start, end }) => {
      const inside = Math.max(0, Math.min(ms, end!) - start!);
      return left - inside * (1 - short / (end! - start!));
    }, ms - from);
  const back = (far: number) => {
    const inside = folds.find(({ start, end }) => at(start!) <= far && far < at(end!));
    if (inside) return inside.start! + ((far - at(inside.start!)) / short) * (inside.end! - inside.start!);
    const before = folds.filter(({ end }) => at(end!) <= far);
    return before.reduce((ms, { start, end }) => ms + end! - start! - short, from + far);
  };
  const length = Math.max(1, at(to));
  // without waiting in a run, what ran in such a period is hidden from this reader
  const visible = run.waited ? length * SEEN : Infinity;
  const still = gaps.filter((g) => folds.includes(g) || long(g) > visible);
  return { folds, still, length, at, back };
}

/** A whole run as one small picture, where long waiting takes little room. */
export const lineOf = (run: Run, least?: number) =>
  fold(
    run,
    [...run.visits.values(), ...run.steps.filter((s) => !s.waits)].filter((p) => p.start !== undefined),
    0.07,
    least,
  );

const TESTS = new Set(['test', 'unit_test']);
export const testsIn = (span: Span): Span[] =>
  span.children.flatMap((c) => (TESTS.has(c.kind) && c.start !== undefined ? [c] : testsIn(c)));

/** Room for what a run that is going will still do, so that its picture is not drawn anew every few seconds. */
function ahead(start: number, now: number) {
  const step = 1000 * 2 ** Math.max(3, Math.ceil(Math.log2((now - start) / 8000)));
  return start + Math.ceil((now - start) / step) * step;
}

export function timeline(
  trace: Trace,
  all: View,
  screen: Screen,
  opened: ReadonlyMap<string, number>,
  /** Tables that stay out of folds, the last one first of all. */
  pinned: string[] = [],
): { view: View; picture: TimePicture } {
  const { run, byId } = trace;
  const last = [...byId.values()].reduce((last, s) => Math.max(last, s.end ?? 0), run.end);
  const until = run.status === 'running' ? ahead(run.start, last) : last;

  /** When something that never started would have: once what it waited for was over. */
  const known = new Map<Span, number>();
  const turn = (s: Span): number => {
    if (s.end !== undefined) return s.end;
    if (known.has(s)) return known.get(s)!;
    known.set(s, run.start);
    const before = s.after.map((l) => (l.span ? byId.get(l.span) : undefined)).filter((b) => !!b);
    const parent = s.parent && s.parent !== trace.root ? (s.parent.start ?? turn(s.parent)) : run.start;
    const at = Math.max(parent, ...before.map(turn));
    known.set(s, at);
    return at;
  };

  /** The tables of a step that reports several of them only as a whole, as one that never started does. */
  const tablesOf = (span: Span) => {
    const tables = span.writes.filter((n) => all.byKey.has(n));
    return tables.length > 1 ? tables : undefined;
  };

  // a run can be a single step
  const tops = trace.root.children.length ? trace.root.children : [trace.root];
  /** Whether another try got further with its table, or no further either. */
  const later = ({ span, tile: { key } }: Item) =>
    !run.visits.has(key) && span.writes.some((n) => byId.has(run.visits.get(n)?.span ?? ''));

  const blocks: Block[] = [];
  const barOf = new Map<Span, number | string>();
  for (const top of [...tops].sort((a, b) => (a.start ?? turn(a)) - (b.start ?? turn(b)))) {
    const spans = bars(top);
    if (!spans.length) continue;
    const tests = testsIn(top);
    const work = spans.filter((s) => !waits(s));
    // a task around a single step is one bar, and shows how little of its time that step took
    const alone = work.length === 1 && work[0] !== top && !tests.length ? work[0] : undefined;
    // so is one that only tests, unless there is something to see in it
    const calm = tests.length > 0 && [top, ...tests].every((s) => s.status !== 'failed');
    const quiet = work.length === 1 && calm && !work[0].writes.length ? top : undefined;
    const single = alone ?? quiet;
    const framed = (spans[0] !== top || (top.start !== undefined && !!tablesOf(top))) && !single;
    if (framed || !blocks.length || blocks[blocks.length - 1].span)
      blocks.push({ span: framed ? top : undefined, items: [], held: [], tests: [] });
    const block = blocks[blocks.length - 1];
    for (const span of single ? [single] : spans) {
      if (framed && waits(span) && long(span) < long(top) * BRIEF) continue;
      const items = (tablesOf(span) ?? [undefined]).map((n) => toItem(span, alone && top, n));
      if (quiet)
        items[0].idle = [
          [top.start!, Math.min(...tests.map((t) => t.start!))],
          [Math.max(...tests.map((t) => t.end ?? t.start!)), top.end!],
        ];
      if (span.start !== undefined) block.items.push(...items);
      // one that an earlier try did not get to shows by how the last try went
      else block.held.push(...items.filter((i) => !later(i)));
    }
    if (framed) block.tests.push(...tests.map((t) => toItem(t)));
  }
  /** `task` is there when the bar stands for all of the task around the step. */
  function toItem(span: Span, task?: Span, node = span.writes.find((n) => all.byKey.has(n))): Item {
    const known = node === undefined ? undefined : all.tiles[all.byKey.get(node)!];
    // a table can be worked on twice in one run, and the map means the last time
    const main = node !== undefined && run.visits.get(node)?.span === span.id;
    const key = main ? node : `${node ?? 'step'}#${span.id}`;
    const visit = main ? run.visits.get(node)! : undefined;
    const outer = task?.start === undefined ? span : task;
    const start = outer.start ?? turn(span);
    const name = known?.name ?? span.name;
    const label = known?.label ?? name;
    // what waits for a test waits for the table it checks
    if (!TESTS.has(span.kind)) for (const s of [span, outer]) barOf.set(s, key);
    return {
      key,
      span,
      tests: main ? (trace.tests.get(node) ?? []) : [],
      from: Math.max(run.start, Math.min(outer.queued ?? start, start)),
      start,
      end: outer.end ?? start,
      idle:
        outer === span
          ? waitsIn(span).map((s) => [s.start ?? start, s.end ?? start])
          : [
              [start, span.start ?? start],
              [span.end ?? start, outer.end ?? start],
            ],
      waits: waits(span),
      solid: 1,
      name: Math.min(LONG, lengthOf(lengthOf(name) > LONG ? label : name)),
      before: false,
      shift: 0,
      urgency: pinned.includes(key)
        ? 4 + pinned.lastIndexOf(key)
        : span.status === 'failed' || visit?.status === 'failed'
          ? 3
          : // where there is no room for all, a table says more than a pod that starts
            Number(span.writes.length > 0) + Number(trace.slow.has(span.id)) / 2,
      tile: {
        ...(known ?? step(span)),
        key,
        label,
        name,
        status: STATUS[visit?.status ?? span.status],
      },
    };
  }

  const started = tops.filter((s) => !waits(s) && s.start !== undefined);
  const worked = started.flatMap((s) => (triesOf(s).length ? triesOf(s) : [s]));
  const line = fold(
    { start: run.start, end: until, waited: run.waited },
    [...worked, { start: last, end: until }],
    Math.max(0.1, FOLDED / screen.width),
  );
  const wideAt = (zoom: number) => screen.width / zoom;
  /** How far into the picture a moment is, 0 to 1. */
  const along = (ms: number) => line.at(ms) / line.length;
  const share = (from: number, to: number) => along(to) - along(from);
  for (const i of blocks.flatMap((b) => b.items)) {
    const [first] = triesOf(i.span);
    const whole = share(i.start, i.end) || 1;
    const idle = i.idle.reduce((sum, [from, to]) => sum + share(from, to), 0);
    i.solid = idle / whole > 0.1 ? 0 : first ? share(i.start, first.end!) / whole : 1;
  }
  const least = READABLE / NAME;
  /** Rows on screen that no bar needs. */
  let spare = 0;
  /** Lines of tables that never started: side by side, as wide as the task or enough for a few of them. */
  function stand({ held, span }: Block, zoom: number): [Item | string, at: number, size: number][][] {
    if (!held.length) return [];
    const wide = wideAt(zoom);
    const long = share(Math.max(run.start, span?.start ?? run.start), span?.end ?? run.end);
    const width = Math.min(wide, Math.max(long * wide, ENOUGH)) - 2 * APART;
    const times = opened.get(`held ${blocks.findIndex((b) => b.held === held)}`) ?? 0;
    const most = HELD * (1 + 3 * times) + spare;
    const lines: [Item | string, number, number][][] = [[]];
    let at = 0;
    const put = (what: Item | string, size: number) => {
      if (at && at + size > width) {
        lines.push([]);
        at = 0;
      }
      lines[lines.length - 1].push([what, at, size]);
      at += size + APART;
    };
    // the ones most others depend on come first
    const order = [...held].sort((a, b) => b.tile.feeds - a.tile.feeds);
    let shown = 0;
    for (const item of order) {
      const size = item.name + PAD;
      const [next, left] = at && at + size > width ? [lines.length + 1, 0] : [lines.length, at];
      const last = next === most && left + size + APART + FOLD > width;
      if ((next > most || last) && shown < order.length - 1) break;
      put(item, size);
      shown++;
    }
    if (shown < order.length || times)
      put(
        `+${order.length - shown} ${order[shown]?.tile.status === 'unknown' ? 'skipped' : 'waiting'}`,
        FOLD,
      );
    return lines;
  }
  /** From where to where these run, with their names, and the name of their task. */
  const across = (
    span: Span | undefined,
    bars: Bar[],
    zoom: number,
    more: number[] = [],
  ): [number, number] => {
    const at = (ms: number) => along(ms) * wideAt(zoom);
    const ends = bars.flatMap((b) => [
      ...reach(b, at(b.start), at(b.end)),
      at(b.from),
      ...[b, ...b.tests].map((s) => at(s.end ?? b.end)),
    ]);
    if (span?.start !== undefined) {
      const title = lengthOf(span.name) * Math.max(1, 14 / zoom / NAME);
      const from = Math.min(at(span.start) + 12, wideAt(zoom) - title);
      ends.push(at(span.start), at(span.end!), from, from + title);
    }
    return [Math.min(...ends, ...more), Math.max(...ends, ...more)];
  };
  /** The same for lines of tables that never started: from the left of the task, or as far left of it as keeps them on the picture. */
  const aside = ({ held, span }: Block, lines: ReturnType<typeof stand>, zoom: number): [number, number] => {
    const start = Math.max(run.start, span ? (span.start ?? turn(span)) : held[0].start);
    const widest = Math.max(...lines.map((l) => l[l.length - 1][1] + l[l.length - 1][2]));
    const left = Math.min(along(start) * wideAt(zoom) + APART, wideAt(zoom) - widest);
    return [left, left + widest];
  };
  /** The room all tasks take, with so many rows for the bars of each. */
  const budget = (zoom: number) => {
    const wanted = blocks.map((b) => rowsOf(b.items, wideAt(zoom), along));
    const sides = blocks.map((b) => {
      const lines = stand(b, zoom);
      const from = Math.min(...b.tests.map((t) => along(t.start) * wideAt(zoom)), wideAt(zoom) - FOLD);
      const more = [
        ...(lines.length ? aside(b, lines, zoom) : []),
        ...(b.tests.length ? [from, from + FOLD] : []),
      ];
      return across(b.span, b.items, zoom, more);
    });
    return {
      wanted,
      sides,
      fits: (rows: number[], way: Way) =>
        place(
          blocks.map((b, i) => ({
            sides: sides[i],
            height:
              (b.span ? TITLE : 0) +
              ROW * (rows[i] + Number(b.tests.length > 0) + stand(b, zoom).length) +
              GAP +
              4,
          })),
          way,
          screen.height / zoom,
        ).height <=
        screen.height / zoom,
    };
  };
  // tasks go down like stairs, and where that is too high they go up again as soon as there is room beside the others
  const large = [ROOMY, 0.6, 0.52].slice(scale() < 1 ? 1 : 0);
  const ways: [number, Way][] = [
    ...large.map((zoom): [number, Way] => [zoom, 'stairs']),
    ...large.flatMap((zoom): [number, Way][] => [
      [zoom, 'turns'],
      [zoom, 'tight'],
    ]),
    [least, 'stairs'],
    [least, 'turns'],
  ];
  const budgets = new Map<number, ReturnType<typeof budget>>();
  const [zoom, way] = ways.find(([zoom, way]) => {
    const { wanted, fits } = budgets.get(zoom) ?? budgets.set(zoom, budget(zoom)).get(zoom)!;
    return fits(wanted, way);
  }) ?? [least, 'tight'];
  const wide = wideAt(zoom);
  const x = (ms: number, k: number) => along(ms) * wide * k;

  // what does not fit folds: every task gets rows by how many it needs
  const { wanted, sides, fits: room } = budgets.get(zoom)!;
  const rows = room(wanted, way) ? [...wanted] : wanted.map((n) => Math.min(n, 2));
  const full = new Set<number>();
  for (;;) {
    const short = wanted.flatMap((n, i) => (rows[i] < n && !full.has(i) ? [i] : []));
    if (!short.length) break;
    const next = short.reduce((a, i) => (wanted[i] / rows[i] > wanted[a] / rows[a] ? i : a));
    rows[next]++;
    if (room(rows, way)) continue;
    rows[next]--;
    full.add(next);
  }
  if (!full.size)
    while (spare < HELD) {
      spare++;
      if (room(rows, way)) continue;
      spare--;
      break;
    }

  const tiles: Tile[] = [];
  const list: Bar[] = [];
  const row: number[] = [];
  const frames: Frame[] = [];
  let y = 0;
  /** Bars for the items that fit, and one tile for the rest. Without `rows` everything folds. */
  const lay = (items: Item[], cell: string, column: number, rows: number, whole: number, what: string) => {
    const most = Math.min(
      whole,
      Math.max(rows, 2) * (rows ? 1 : 0) + 6 * Math.max(rows, 2) * (opened.get(cell) ?? 0),
    );
    const folds = rows < whole;
    const fits = folds && most < whole ? most - 1 : most;
    const { kept, rows: used } = fits > 0 ? pack(items, wide, along, fits) : EMPTY;
    // beside another task a name gets no more room than was counted on
    spell(kept, wide, along, way === 'stairs' ? undefined : sides[column]);
    for (const [item, at] of kept) {
      row.push(y + at * ROW + SLIM / 2);
      list.push(item);
      tiles.push({ ...item.tile, index: tiles.length, cell, column, in: [], out: [], guest: false });
    }
    y += used * ROW;
    if (!folds) return;
    const rest = items.filter((i) => !kept.has(i));
    const about = rest.length ? rest : items;
    const start = Math.min(...about.map((i) => i.start));
    const end = Math.max(...about.map((i) => i.end));
    row.push(y + SLIM / 2);
    const shift = Math.max(0, x(start, 1) + FOLD - wide);
    list.push({
      tests: [],
      from: start,
      start,
      end,
      idle: [],
      waits: false,
      solid: 1,
      name: FOLD,
      before: false,
      shift,
    });
    const all = rest.length === items.length ? '' : '+';
    tiles.push({ ...foldTile(rest, cell, column, `${all}${rest.length} ${what}`), index: tiles.length });
    y += ROW;
  };
  const hold = (block: Block, column: number) => {
    const lines = stand(block, zoom);
    if (!lines.length) return;
    const { held, span } = block;
    const cell = `held ${column}`;
    const start = Math.max(run.start, span ? (span.start ?? turn(span)) : held[0].start);
    const over = x(start, 1) - aside(block, lines, zoom)[0];
    const shown = new Set(lines.flat().map(([what]) => what));
    for (const line of lines) {
      for (const [what, at, size] of line) {
        const fold = typeof what === 'string';
        const rest = held.filter((i) => !shown.has(i));
        const bar = { ...(fold ? held[0] : what), from: start, start, end: start, shift: over - at };
        list.push(fold ? { ...bar, span: undefined, name: size } : bar);
        const tile = fold ? foldTile(rest, cell, column, what) : what.tile;
        tiles.push({ ...tile, index: tiles.length, cell, column, in: [], out: [], guest: false });
        row.push(y + SLIM / 2);
      }
      y += ROW;
    }
  };
  const sizes = blocks.map((b, column): Size => {
    const from = list.length;
    y = b.span ? TITLE : 0;
    lay(b.items, `task ${column}`, column, rows[column], wanted[column], 'more');
    hold(b, column);
    if (b.tests.length)
      lay(
        b.tests,
        `tests ${column}`,
        column,
        0,
        rowsOf(b.tests, wide, along),
        b.tests.length === 1 ? 'test' : 'tests',
      );
    const first = Math.min(...[...b.items, ...b.tests].map((i) => i.from));
    frames.push({ id: `task ${column}`, span: b.span, y: 0, height: y + 4, first });
    // the tile of a fold is the only thing that was not counted on
    const more = list.slice(from).filter((bar) => !bar.span && bar.name === FOLD);
    return {
      sides: more.length ? across(b.span, more, zoom, sides[column]) : sides[column],
      height: y + GAP + 4,
    };
  });
  const placed = place(sizes, way, screen.height / zoom);
  frames.forEach((f, i) => (f.y = placed.tops[i]));
  tiles.forEach((t, i) => (row[i] += placed.tops[t.column]));

  const index = new Map(tiles.map((t) => [t.key, t.index]));
  for (const t of tiles) for (const k of t.more?.keys ?? []) index.set(k, t.index);
  const links = new Map<string, Link>();
  const owner = (s?: Span): number | undefined => {
    for (let up = s; up; up = up.parent) if (barOf.has(up)) return index.get(String(barOf.get(up)));
    const about = s?.checks[0];
    if (about === undefined) return undefined;
    // tried more than once, a test belongs to what was built just before it
    const built = blocks
      .flatMap((b) => b.items)
      .filter((i) => i.span.writes.includes(about) && i.start <= (s!.start ?? run.end));
    const last = built.sort((a, b) => b.start - a.start)[0];
    return index.get(last?.key ?? about);
  };
  list.forEach((bar, to) => {
    for (const l of bar.span?.after ?? []) {
      const from = l.trace ? undefined : owner(byId.get(l.span ?? ''));
      if (from === undefined || from === to || links.has(`${from}>${to}`)) continue;
      const share = tiles[from].status === 'failed' || tiles[from].status === 'blocked' ? 0 : 1;
      links.set(`${from}>${to}`, {
        index: links.size,
        from,
        to,
        width: 2,
        count: 1,
        share,
        restricted: false,
      });
    }
  });

  const joins = blocks.flatMap((b, frame) =>
    (b.span?.after ?? []).flatMap((l) => {
      const before = l.trace ? undefined : byId.get(l.span ?? '');
      const last =
        before && blocks.find((o) => o.span === before)?.items.filter((i) => i.span.start !== undefined);
      const from = last ? index.get(last.reduce((a, c) => (c.end > a.end ? c : a)).key) : owner(before);
      return from === undefined ? [] : [{ from, frame }];
    }),
  );

  const at = (k: number) =>
    list.map((bar, i): Box => {
      const [left, right] = reach(bar, x(bar.start, k), x(bar.end, k));
      return { x: (left + right) / 2, y: row[i], width: right - left, height: SLIM };
    });
  return {
    view: connect('time', tiles, [...links.values()]),
    picture: {
      vertical: false,
      ports: [],
      regions: [],
      lanes: [],
      blocks: [],
      trace,
      from: run.start,
      to: until,
      zoom,
      perSecond: (wide / line.length) * 1000,
      bars: list,
      frames,
      joins,
      folds: line.folds,
      still: line.still,
      height: placed.height,
      boxes: at(1),
      x,
      at,
    },
  };
}

interface Size {
  /** From left to right, with all names. */
  sides: [number, number];
  height: number;
}

/** How tasks stand: each below the one before, up again where the picture ends, or as high as there is room. */
type Way = 'stairs' | 'turns' | 'tight';

/** How far down each task goes. */
function place(sizes: Size[], way: Way, limit: number): { tops: number[]; height: number } {
  const done: (Size & { top: number })[] = [];
  let next = 0;
  for (const size of sizes) {
    const [left, right] = size.sides;
    const near = done
      .filter(({ sides }) => way === 'stairs' || (left < sides[1] + APART && right + APART > sides[0]))
      .sort((a, b) => a.top - b.top);
    /** The first place from there that nothing is in. */
    const free = (from: number) =>
      near.reduce(
        (top, o) => (top + size.height > o.top && top < o.top + o.height ? o.top + o.height : top),
        from,
      );
    const below = way === 'tight' ? Infinity : free(next);
    const top = way === 'stairs' || below + size.height <= limit ? below : free(0);
    done.push({ ...size, top });
    next = top + size.height;
  }
  return { tops: done.map((d) => d.top), height: Math.max(0, ...done.map((d) => d.top + d.height)) };
}

/** Whether the name can stand on a bar with these edges. */
export const fits = (bar: Bar, left: number, right: number): boolean =>
  Math.max(right - left, LEAST) * bar.solid >= bar.name + PAD;

/** From where to where a bar and its name run. A name that does not fit in the bar goes beside it. */
function reach(bar: Bar, left: number, right: number): [number, number] {
  const end = Math.max(right, left + LEAST);
  if (!bar.span) return [left - bar.shift, Math.max(end, left + bar.name) - bar.shift];
  if (bar.span.start === undefined) return [left - bar.shift, left - bar.shift + bar.name + PAD];
  if (fits(bar, left, right)) return [left, end];
  return bar.before ? [left - bar.name - 10, end] : [left, end + bar.name + 10];
}

/** Arrow keys go to what waited for a bar and to what it waited for, and up and down to the nearest bar. */
export function walkAlong(
  { view, picture }: { view: View; picture: TimePicture },
  from: number | null,
  key: string,
): number | null {
  if (from === null) return (view.tiles.find((t) => t.status === 'failed') ?? view.tiles[0]).index;
  const t = view.tiles[from];
  if (key === 'ArrowRight') return t.out[0] ?? null;
  if (key === 'ArrowLeft') return t.in[0] ?? null;
  const [here, way] = [picture.boxes[from], key === 'ArrowDown' ? 1 : -1];
  const far = (b: Box) => Math.abs(b.y - here.y) * 1000 + Math.abs(b.x - here.x);
  const there = view.tiles.filter((o) => (picture.boxes[o.index].y - here.y) * way > 1);
  return there.sort((a, b) => far(picture.boxes[a.index]) - far(picture.boxes[b.index]))[0]?.index ?? null;
}

const EMPTY = { kept: new Map<Item, number>(), rows: 0 };

/** The room each bar takes from left to right, with its name, the wait before it and the tests after it. */
function sidesOf(items: Item[], wide: number, along: (ms: number) => number) {
  const x = (ms: number) => along(ms) * wide;
  const side = new Map<Item, [number, number]>();
  for (const i of items) {
    i.before = false;
    if (reach(i, x(i.start), x(i.end))[1] > wide + 1) i.before = true;
    // in front of a bar there is only the room up to the edge of the screen
    if (i.before) i.name = Math.min(i.name, Math.max(0, x(i.start) - 10));
    const [left, right] = reach(i, x(i.start), x(i.end));
    const tested = Math.max(i.end, ...i.tests.map((t) => t.end ?? 0));
    side.set(i, [Math.min(left, x(i.from)), Math.max(right, x(tested)) + 12]);
  }
  return side;
}

/** Long names are whole where nothing else is in their row. */
function spell(
  rows: Map<Item, number>,
  wide: number,
  along: (ms: number) => number,
  [least, most]: [number, number] = [0, Infinity],
) {
  const side = sidesOf([...rows.keys()], wide, along);
  for (const [i, row] of rows) {
    const short = i.name;
    i.name = lengthOf(i.tile.name);
    if (i.name <= short) continue;
    const [left, right] = sidesOf([i], wide, along).get(i)!;
    const near = [...rows].filter(([o, at]) => o !== i && at === row).map(([o]) => side.get(o)!);
    if (
      left >= Math.max(0, least) &&
      right <= most &&
      near.every(([from, to]) => right <= from || left >= to)
    )
      side.set(i, [left, right]);
    else {
      i.name = short;
      sidesOf([i], wide, along);
    }
  }
}

/** How many rows `pack` needs for all of them: the most bars side by side at one moment. */
function rowsOf(items: Item[], wide: number, along: (ms: number) => number): number {
  const sides = [...sidesOf(items, wide, along).values()];
  const [starts, ends] = [0, 1].map((n) => sides.map((s) => s[n]).sort((a, b) => a - b));
  let [over, most] = [0, 0];
  starts.forEach((start, i) => {
    while (ends[over] <= start) over++;
    most = Math.max(most, i + 1 - over);
  });
  return most;
}

/**
 * Puts bars in as few rows as possible, each close to what it waited for. With too few rows the ones that failed, that
 * decided the length of the run, or that took longest are kept.
 */
function pack(items: Item[], wide: number, along: (ms: number) => number, most = Infinity) {
  const side = sidesOf(items, wide, along);
  const place = (list: Item[], beside?: boolean) => {
    const taken: [number, number][][] = [];
    const rows = new Map<Item, number>();
    const byId = new Map(list.map((i) => [i.span.id, i]));
    for (const i of list) {
      const [left, right] = side.get(i)!;
      const free = (n: number) => taken[n]?.every(([a, b]) => right <= a || left >= b);
      const near = i.span.after.map((l) => rows.get(byId.get(l.span ?? '')!)).filter((n) => n !== undefined);
      const wish = beside && near.length ? Math.round(near.reduce((a, b) => a + b, 0) / near.length) : 0;
      const order = taken.map((_, n) => n).sort((a, b) => Math.abs(a - wish) - Math.abs(b - wish));
      let at = order.find(free);
      if (at === undefined) {
        if (taken.length >= most) continue;
        at = taken.push([]) - 1;
      }
      taken[at].push([left, right]);
      rows.set(i, at);
    }
    return { kept: rows, rows: taken.length };
  };
  const byLeft = (list: Item[]) => list.sort((a, b) => side.get(a)![0] - side.get(b)![0]);
  if (most === Infinity) return place(byLeft([...items]), true);
  const first = [...items].sort((a, b) => b.urgency - a.urgency || b.end - b.from - (a.end - a.from));
  return place(byLeft([...place(first).kept.keys()]), true);
}

const step = (span: Span): Omit<Tile, 'key' | 'name' | 'label' | 'status'> => ({
  index: 0,
  kind: waits(span) ? 'wait' : 'step',
  stage: 'raw',
  domain: '',
  guarded: false,
  tests: 0,
  failedTests: 0,
  runs: [],
  seen: false,
  guest: false,
  fed: span.after.length,
  feeds: 0,
  cell: '',
  column: 0,
  in: [],
  out: [],
});

function foldTile(rest: Item[], cell: string, column: number, text: string): Tile {
  const statuses = new Map<Status, number>();
  for (const { tile } of rest) statuses.set(tile.status, (statuses.get(tile.status) ?? 0) + 1);
  return {
    ...step({ kind: 'step', after: [] } as unknown as Span),
    kind: 'more',
    key: `more|${cell}`,
    name: rest.length ? text : 'Show fewer',
    label: rest.length ? text : 'Show fewer',
    status: 'ok',
    cell,
    column,
    more: { keys: rest.map((i) => i.key), statuses },
  };
}

/** One brick. */
export interface Piece extends Period {
  status: State;
  node?: string;
}

/** Bars put in as few rows as possible, without names. */
export function stack(visits: Piece[]): { rows: number; at: [Piece, number][] } {
  const ends: number[] = [];
  const ran = visits.filter((v) => v.start !== undefined).sort((a, b) => a.start! - b.start!);
  const at = ran.map((v): [Piece, number] => {
    let row = ends.findIndex((end) => end <= v.start! + 1);
    if (row < 0) row = ends.length;
    ends[row] = v.end!;
    return [v, row];
  });
  return { rows: Math.max(1, ends.length), at };
}
