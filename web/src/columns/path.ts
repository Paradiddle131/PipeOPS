import { connect } from '../graph/load.ts';
import { STAGES, type Link, type Tile, type View } from '../graph/types.ts';
import { fold, ranks, type Room } from '../graph/views.ts';
import type { Against, Beside, Cell, ColumnsFile, How, Part, Takes, ValueFile } from './types.ts';
import { rowOf } from './words.ts';

/** These take the value along. The others only decide which rows count. */
const CARRIES = new Set<How>(['identity', 'transformation', 'aggregation']);
/** A column as one word: `warehouse.gold.daily_sales|revenue`. */
export const keyOf = (table: string, column: string) => `${table}|${column}`;
export const partOf = (key: string): [table: string, column: string] => {
  const at = key.lastIndexOf('|');
  return [key.slice(0, at), key.slice(at + 1)];
};

interface Hop {
  from: string;
  to: string;
  how: How | null;
  steers: boolean;
  /** Ribbon width, and the part of it that arrived in time. */
  width?: number;
  share?: number;
}

interface Hops {
  before: Map<string, Hop[]>;
  after: Map<string, Hop[]>;
  /** The tables of which it is known what a table uses. */
  known: Map<string, Set<string>>;
}
const read = new WeakMap<ColumnsFile, Hops>();
/** Every hop between two columns, by where it ends and by where it starts. */
function hops(file: ColumnsFile) {
  const done = read.get(file);
  if (done) return done;
  const known = new Map<string, Set<string>>();
  const [before, after] = [new Map<string, Hop[]>(), new Map<string, Hop[]>()];
  const add = (map: Map<string, Hop[]>, key: string, hop: Hop) =>
    map.has(key) ? map.get(key)!.push(hop) : map.set(key, [hop]);
  for (const [table, { from = {} }] of Object.entries(file.tables))
    for (const [column, origins] of Object.entries(from))
      for (const [t, c, how] of origins) {
        known.set(table, (known.get(table) ?? new Set()).add(t));
        if (c === '*' && column === '*') continue; // The lines between the tables say this already.
        const steers = column === '*' || !CARRIES.has(how);
        const hop: Hop = { from: keyOf(t, c), to: keyOf(table, column), how, steers };
        add(before, hop.to, hop);
        add(after, hop.from, hop);
      }
  const all = { before, after, known };
  read.set(file, all);
  return all;
}

/** Whether a table that reads this one may use the column, for all that is known. */
function maybe(file: ColumnsFile | null, table: string, column: string, reader: Tile) {
  if (!file) return true;
  const { from, unsure = [] } = file.tables[reader.key] ?? {};
  if (unsure.some(([t, c]) => t === table && (c === column || c === '*'))) return true;
  // the SQL of a table names all it reads, and a dashboard may show a part that nobody tells about
  return reader.stage === 'output' ? !hops(file).known.get(reader.key)?.has(table) : !from;
}

/** Those who use a column in the end, by their key, and the lines to them. */
class Readers {
  readonly found = new Map<string, Takes>();
  readonly lines: Hop[] = [];
  add(from: string, to: string, name?: string) {
    const known = this.found.get(to);
    if (!known || known.unsure) this.found.set(to, { names: [] });
    const { names } = this.found.get(to)!;
    if (name && name !== '*' && !names.includes(name)) names.push(name);
    if (!this.lines.some((l) => l.from === from && l.to === to))
      this.lines.push({ from, to, how: null, steers: false });
  }
  /** Says nothing new of someone who is known to use it. */
  addUnsure(from: string, to: string) {
    if (!this.found.has(to)) this.found.set(to, { names: [], unsure: true });
    if (this.found.get(to)!.unsure) this.lines.push({ from, to, how: null, steers: true });
  }
}

/** What one column is made of, from the systems it came from, and everything that is made of it. */
export function columnPath(all: View, file: ColumnsFile, key: string, room: Room): View {
  const { before, after } = hops(file);
  const tableOf = (id: string) => all.tiles[all.byKey.get(id)!] as Tile | undefined;
  const [asked] = partOf(key);
  const isReader = (table: string) => table !== asked && tableOf(table)?.stage === 'output';
  const found = new Map<string, Hop>();
  const parts = new Map<string, Part>();
  const add = (key: string, how: How | null, steers: boolean) => {
    const [table, column] = partOf(key);
    const known = parts.get(key);
    if (known) known.steers &&= steers;
    else parts.set(key, { table, column, how, steers });
  };
  const follow = (start: string, way: 'from' | 'to') => {
    const seen = new Set([start]);
    for (const at of seen)
      for (const hop of (way === 'from' ? before : after).get(at) ?? []) {
        if (hop.steers) continue;
        found.set(`${hop.from}>${hop.to}`, hop);
        seen.add(hop[way]);
      }
    return seen;
  };
  const made = follow(key, 'from');
  const used = new Set([...follow(key, 'to')].filter((k) => !isReader(partOf(k)[0])));
  for (const k of [...made, ...used]) {
    const origins = (before.get(k) ?? []).filter((h) => !h.steers);
    const how = origins.map((h) => h.how!).sort((a, b) => STRONGEST.indexOf(a) - STRONGEST.indexOf(b))[0];
    add(k, how ?? null, false);
  }
  // which rows a table has, decides about its values too
  const steer = (hop: Hop, from: string, to: string) => {
    if (from === to || found.has(`${from}>${to}`)) return;
    found.set(`${from}>${to}`, { ...hop, from, to, steers: true });
  };
  for (const k of made) {
    const [table] = partOf(k);
    for (const hop of [...(before.get(keyOf(table, '*')) ?? []), ...(before.get(k) ?? [])])
      if (hop.steers) {
        add(hop.from, hop.how, true);
        steer(hop, hop.from, k);
      }
  }
  for (const k of used)
    for (const hop of after.get(k) ?? [])
      if (hop.steers && !isReader(partOf(hop.to)[0])) {
        // when the table is on the way already, the line goes there
        const [table] = partOf(hop.to);
        const there = [...used].find((u) => partOf(u)[0] === table);
        if (!there) add(hop.to, hop.how, true);
        steer(hop, k, there ?? hop.to);
      }
  const readers = new Readers();
  for (const k of used)
    for (const hop of after.get(k) ?? []) {
      const [table, name] = partOf(hop.to);
      if (isReader(table)) readers.add(k, table, name);
    }
  // where nobody could read the columns, they may use it too, and so may all that is made of them
  const has = new Set([...parts.values()].map((p) => p.table));
  const perhaps = new Map<string, Tile>();
  const look = (from: string, at: Tile | undefined, can: (next: Tile) => boolean) => {
    for (const next of (at?.out ?? []).map((i) => all.tiles[i])) {
      if (!can(next)) continue;
      if (next.stage === 'output') {
        readers.addUnsure(from, next.key);
        continue;
      }
      if (has.has(next.key)) continue;
      const to = keyOf(next.key, '?');
      perhaps.set(to, next);
      parts.set(to, { table: next.key, column: '?', how: null, steers: false, unknown: true });
      found.set(`${from}>${to}`, { from, to, how: null, steers: true });
    }
  };
  for (const k of used) {
    const [table, column] = partOf(k);
    look(k, tableOf(table), (next) => maybe(file, table, column, next));
  }
  for (const [k, at] of perhaps)
    look(k, at, (next) => !file.tables[next.key]?.from || hops(file).known.get(next.key)!.has(at.key));
  // what a file holds goes on to whoever gets the file
  for (const id of readers.found.keys()) look(id, tableOf(id), () => true);
  return toView(all, [...parts], [...found.values()], key, room, readers);
}
/** What says most about a column that is made in more than one way. */
const STRONGEST: How[] = ['aggregation', 'transformation', 'identity'];

/** One number, with what was in every column on its way. */
export function valuePath(
  all: View,
  { asked, steps: own, against }: ValueFile,
  file: ColumnsFile | null,
  room: Room,
): View {
  // what only the other number is made of has no rows here
  const has = new Set(own.map((s) => keyOf(s.table, s.column)));
  const other = against?.steps.filter((s) => !has.has(keyOf(s.table, s.column))) ?? [];
  const steps = [...own, ...other.map(({ table, column }) => ({ table, column, cells: [] }))];
  const cells = new Map<number, Cell>();
  const stepOf = new Map<number, string>();
  for (const s of steps)
    for (const c of s.cells) {
      cells.set(c.id, c);
      stepOf.set(c.id, keyOf(s.table, s.column));
    }
  /** What was asked about: one cell, or every row of a total. */
  const roots = new Set(steps[0].cells);
  const missed = new Map<Cell, boolean>();
  /** Everything it is made of came too late. */
  const isLate = (c: Cell): boolean => {
    if (!missed.has(c)) {
      missed.set(c, false);
      const from = (c.from ?? []).map((f) => cells.get(f.cell)).filter((f) => !!f);
      missed.set(c, c.late === true || (!roots.has(c) && from.length > 0 && from.every(isLate)));
    }
    return missed.get(c)!;
  };
  const size = (text?: string | null) => Math.abs(Number(text ?? NaN)) || 0;
  const whole = size(asked.value ?? steps[0].cells[0].value) || 1;

  const found = new Map<string, Hop & { parts: number; all: number; late: number }>();
  const parts: [string, Part][] = steps.map((step) => {
    const key = keyOf(step.table, step.column);
    let how: How | null = null;
    for (const cell of step.cells) {
      const from = cell.from ?? [];
      if (from.length) how = from.length > 1 ? 'aggregation' : (how ?? 'identity');
      for (const { cell: id, part } of from) {
        const origin = cells.get(id);
        if (!origin) continue;
        if (from.length === 1 && origin.value !== cell.value && how === 'identity') how = 'transformation';
        const hop = `${stepOf.get(id)}>${key}`;
        const known = found.get(hop) ?? {
          ...{ from: stepOf.get(id)!, to: key, how: null, steers: false },
          ...{ parts: 0, all: 0, late: 0 },
        };
        const share = size(part ?? origin.value);
        known.parts += share;
        known.all++;
        known.late += Number(isLate(origin));
        found.set(hop, known);
      }
    }
    const shares = step.cells.map((c) => ({ size: size(c.value), late: isLate(c) }));
    shares.sort((a, b) => b.size - a.size);
    const late = step.cells.length > 0 && step.cells.every(isLate);
    const beside = against && besideOf(step, against, step === steps[0] ? asked.value : undefined);
    return [key, { table: step.table, column: step.column, how, steers: false, step, shares, late, beside }];
  });
  for (const { table, column, into } of other)
    for (const to of into) {
      const [from, next] = [keyOf(table, column), keyOf(...to)];
      const hop = { from, to: next, how: null, steers: false, parts: 0, all: 1, late: 1 };
      found.set(`${from}>${next}`, hop);
    }
  const links = [...found.values()].map((h) => ({
    ...h,
    width: 2.5 + 11 * Math.min(1, h.parts / whole),
    share: 1 - h.late / h.all,
  }));
  const key = keyOf(asked.table, asked.column);
  const readers = new Readers();
  for (const hop of (file && hops(file).after.get(key)) ?? []) {
    const [table, name] = partOf(hop.to);
    if (all.tiles[all.byKey.get(table)!]?.stage === 'output') readers.add(key, table, name);
  }
  // it was seen there
  if (asked.through && all.byKey.has(asked.through)) readers.add(key, asked.through);
  for (const next of (all.tiles[all.byKey.get(asked.table)!]?.out ?? []).map((i) => all.tiles[i]))
    if (next.stage === 'output' && maybe(file, asked.table, asked.column, next))
      readers.addUnsure(key, next.key);
  return toView(all, parts, links, key, room, readers);
}

/** Both numbers in one step. */
function besideOf({ table, column }: { table: string; column: string }, against: Against, value?: string) {
  const step = against.steps.find((s) => s.table === table && s.column === column);
  const stayed = against.parted.filter((p) => p.from === table && p.how !== 'repeated');
  const totals = step?.totals ?? (value === undefined ? undefined : ([value, against.value] as const));
  return { day: rowOf(against.row), rows: step?.rows, totals, stayed } as Beside;
}

/** A tile for every column, placed under the stage of its table, with the systems before it and its readers after. */
function toView(
  all: View,
  parts: [string, Part][],
  list: Hop[],
  key: string,
  room: Room,
  readers: Readers,
): View {
  const tiles: Tile[] = [];
  const at = new Map<string, number>();
  const put = (id: string, like: Tile, part?: Part, takes?: Takes) => {
    if (at.has(id)) return;
    at.set(id, tiles.length);
    const name = !part ? like.name : part.unknown ? 'not known' : part.column === '*' ? 'rows' : part.column;
    const status = part?.unknown || takes?.unsure ? 'unknown' : part?.late ? 'blocked' : 'ok';
    const guest = !!part?.steers;
    tiles.push({
      ...like,
      index: tiles.length,
      key: id,
      name,
      label: name,
      status,
      guest,
      in: [],
      out: [],
      part,
      takes,
    });
  };
  const tableOf = (id: string) => all.tiles[all.byKey.get(id)!];
  for (const [id, part] of parts) if (tableOf(part.table)) put(id, tableOf(part.table), part);
  for (const [id, takes] of readers.found) put(id, tableOf(id), undefined, takes);
  const sure = readers.lines.filter((l) => !l.steers || readers.found.get(l.to)!.unsure);
  const hops = [...list, ...sure].filter((h) => at.has(h.from) && at.has(h.to));
  for (const [id, part] of parts) {
    const like = tableOf(part.table);
    if (!like || part.steers || part.unknown) continue;
    const ends = !hops.some((h) => h.to === id && !h.steers);
    for (const i of ends ? like.in : []) {
      const source = all.tiles[i];
      if (source.stage !== 'source') continue;
      put(source.key, source);
      hops.push({ from: source.key, to: id, how: null, steers: false, share: part.late ? 0 : 1 });
    }
  }
  const links = hops.map(({ from, to, steers, width = 5, share = 1 }, index): Link => ({
    ...{ index, from: at.get(from)!, to: at.get(to)!, width: steers ? 1.2 : width, share },
    ...{ count: 1, restricted: false },
  }));
  const whole = connect('path', tiles, links);

  // tables of one stage that feed each other stand in the order of the flow, and so does everything once a table
  // reads from a later stage
  const depth = new Map<number, number>();
  const stageOf = (i: number) => STAGES.indexOf(tiles[i].stage);
  const mixed = links.some((l) => stageOf(l.from) > stageOf(l.to));
  const groups = mixed ? [tiles] : STAGES.map((stage) => tiles.filter((t) => t.stage === stage));
  for (const own of groups)
    for (const [i, d] of ranks(whole, new Set(own.map((t) => t.index)))) depth.set(i, d);
  const place = (t: Tile): [string, number, number?] => {
    const column = (mixed ? 0 : stageOf(t.index) * 100) + depth.get(t.index)!;
    return t.guest ? [`${column}|rows`, column, 1] : [`${column}`, column];
  };
  const every = tiles.map((t) => t.index);
  const view = fold(whole, 'path', every, place, { ...room, pinned: [key] });
  for (const t of view.tiles) if (t.more && t.cell.endsWith('rows')) t.more.word = 'conditions';
  return Object.assign(view, { mixed }, parts.some(([, p]) => p.step) ? NUMBER : COLUMN);
}
const COLUMN = { high: 72, least: 236 };
const NUMBER = { high: 124, least: 284 };
