import { readFileSync } from 'node:fs';
import { describe, expect, test } from 'vitest';
import { lengthOf, type Box } from '../../src/canvas/layout.ts';
import { runView } from '../../src/graph/views.ts';
import { readRuns, readTrace, runOf } from '../../src/trace/load.ts';
import { lineOf, stack, timeline, walkAlong } from '../../src/trace/timeline.ts';
import type { ListFile, SpanFile, TraceFile } from '../../src/trace/types.ts';
import { about, brief, gist, ran, unlike, unusual } from '../../src/trace/words.ts';
import { example, graph } from './helpers.ts';

const SCREENS = { desktop: { width: 1392, height: 668 }, phone: { width: 374, height: 528 } };
const NONE = new Map<string, number>();
const read = <T>(path: string): T =>
  JSON.parse(readFileSync(new URL(`../../public/graphs/${path}.json`, import.meta.url), 'utf8'));
const runsOf = (id: string) => readRuns(read<ListFile>(`${id}/traces`));
const open = (id: string, run: string) => readTrace(read<TraceFile>(`${id}/traces/${run}`));

const at = (second: number) => new Date(Date.UTC(2026, 0, 1, 2, 0, second)).toISOString();
const moment = (second: number) => Date.parse(at(second));
/** A run of one task from `name from to` lines, all of them writing a table of that name. */
function trace(
  lines: string[],
  more: Record<string, Partial<SpanFile>> = {},
  analysis?: TraceFile['analysis'],
  seconds = 60,
) {
  const spans = lines.map((line): SpanFile => {
    const [name, from, to] = line.split(' ');
    const time = from ? { start: at(Number(from)), end: to && at(Number(to)) } : {};
    return {
      id: name,
      parent: 'task',
      name,
      kind: 'model',
      status: 'ok',
      writes: [name],
      ...time,
      ...more[name],
    };
  });
  const whole = { start: at(0), end: at(seconds), status: 'ok' as const };
  return readTrace({
    generated_at: at(seconds),
    summary: {
      id: 'run',
      name: 'test',
      ...whole,
      spans: spans.length,
      failed: 0,
      tables: spans.map((s) => ({ node: s.name, span: s.id, status: s.status, start: s.start, end: s.end })),
    },
    spans: [
      { id: 'root', name: 'test', kind: 'pipeline', ...whole },
      { id: 'task', parent: 'root', name: 'dbt_build', kind: 'task', ...whole },
      ...spans,
    ],
    analysis,
  });
}
const tables = (...ids: string[]) =>
  graph(
    ids.map((id) => ({ id, stage: 'mart' })),
    [],
  );

function apart(boxes: Box[]) {
  for (const [i, a] of boxes.entries())
    for (const b of boxes.slice(i + 1)) {
      const [x, y] = [Math.abs(a.x - b.x), Math.abs(a.y - b.y)];
      if (x - (a.width + b.width) / 2 < -0.01 && y - (a.height + b.height) / 2 < 0) return false;
    }
  return true;
}

describe.each(['pplk8s', 'made-up-130', 'made-up-700'])('every run of %s', (id) => {
  const all = example(id);
  const newest = [...new Map(runsOf(id).map((r) => [r.name, r])).values()];

  test.each(Object.entries(SCREENS))('along time on a %s', (_, screen) => {
    for (const run of newest) {
      const { view, picture } = timeline(open(id, run.id), all, screen, NONE);
      expect(apart(picture.boxes)).toBe(true);
      expect(apart(picture.at(30))).toBe(true);
      const right = Math.max(...picture.boxes.map((b) => b.x + b.width / 2));
      expect(right * picture.zoom).toBeLessThan(screen.width + 6);
      const there = new Set(view.tiles.flatMap((t) => t.more?.keys ?? [t.key]));
      for (const node of run.visits.keys()) expect(there).toContain(node);
    }
  });

  test('shows what failed before it folds the rest', () => {
    for (const run of newest) {
      const { view } = timeline(open(id, run.id), all, SCREENS.desktop, NONE);
      for (const v of run.visits.values())
        if (v.status === 'failed') expect(view.tiles.some((t) => t.key === v.node)).toBe(true);
    }
  });
});

test.each([
  ['1440 x 860', 330],
  ['1280 x 720', 250],
  ['820 x 1106', 624],
])('all of a run with many short stages fits below its map at %s', (size, height) => {
  const all = example('pplk8s');
  const run = runsOf('pplk8s').find((r) => r.name === 'sales_elt')!;
  const width = Number(size.split(' ')[0]);
  const { picture } = timeline(open('pplk8s', run.id), all, { width: width - 48, height }, NONE);
  expect(picture.height * picture.zoom).toBeLessThan(height);
  expect(apart(picture.boxes)).toBe(true);
  // a task is never on the frame of another one
  const x = (ms: number) => picture.x(ms, 1);
  const frames = picture.frames.filter((f) => f.span?.start !== undefined);
  const boxes = frames.map(({ span, y, height }) => {
    const [left, right] = [x(span!.start!), x(span!.end!)];
    return { x: (left + right) / 2, y: y + height / 2, width: right - left, height };
  });
  expect(apart(boxes)).toBe(true);
});

test('waiting gets a bar of its own beside the tables it delayed', () => {
  const wait = { kind: 'wait', writes: [] };
  const run = trace(['starts 0 40', 'brief 40 41', 'orders 41 60', 'sales 41 50'], {
    starts: wait,
    brief: wait,
  });
  const { picture } = timeline(run, tables('orders', 'sales'), SCREENS.desktop, NONE);
  expect(picture.bars.map((b) => b.span!.name).sort()).toEqual(['orders', 'sales', 'starts']);
  expect(picture.bars.filter((b) => b.waits)).toHaveLength(1);
});

test('a task around one table is one bar that shows when nothing was done for it', () => {
  const run = trace(['orders 30 40']);
  const { picture } = timeline(run, tables('orders'), SCREENS.desktop, NONE);
  expect(picture.frames[0].span).toBeUndefined();
  expect(picture.bars[0].idle).toEqual([
    [moment(0), moment(30)],
    [moment(40), moment(60)],
  ]);
});

test('a step that wrote tables shows them, though something inside it wrote none', () => {
  const run = trace(['fetch 10 50', 'reads 50 50'], {
    fetch: { kind: 'task', writes: ['orders', 'sales'] },
    reads: { kind: 'command', writes: [], parent: 'fetch' },
  });
  const { view } = timeline(run, tables('orders', 'sales'), SCREENS.desktop, NONE);
  expect(view.tiles.map((t) => t.node?.id).sort()).toEqual(['orders', 'sales']);
});

test('a task that only tests is one bar, unless a test failed', () => {
  const check = { kind: 'test', writes: [], parent: 'dbt' };
  const barsOf = (status: SpanFile['status']) => {
    const run = trace(['dbt 10 50', 'unique 30 40'], {
      task: { status },
      dbt: { kind: 'command', writes: [], status },
      unique: { ...check, status },
    });
    return timeline(run, tables(), SCREENS.desktop, NONE).picture;
  };
  expect(barsOf('ok').frames[0].span).toBeUndefined();
  expect(barsOf('ok').bars.map((b) => [b.span?.name, b.idle])).toEqual([
    [
      'dbt_build',
      [
        [moment(0), moment(30)],
        [moment(40), moment(60)],
      ],
    ],
  ]);
  expect(barsOf('failed').frames[0].span?.name).toBe('dbt_build');
});

test('a step that ends after its run stays on the picture', () => {
  const run = trace(['orders 0 2', 'published 2 63'], { published: { kind: 'wait', writes: [] } });
  const { picture } = timeline(run, tables('orders'), SCREENS.desktop, NONE);
  expect(picture.to).toBe(moment(63));
  const right = Math.max(...picture.boxes.map((b) => b.x + b.width / 2));
  expect(right * picture.zoom).toBeLessThan(SCREENS.desktop.width + 6);
});

test('a task that is only known as a whole shows all of its tables', () => {
  const gold = { parent: 'root', kind: 'task', writes: ['sales', 'returns'] };
  const tilesOf = (line: string, more: Partial<SpanFile>) => {
    const run = trace(['orders 0 40', line], { gold: { ...gold, ...more } });
    const { view, picture } = timeline(run, tables('orders', 'sales', 'returns'), SCREENS.desktop, NONE);
    const shown = view.tiles.filter((t) => ['sales', 'returns'].includes(t.name));
    return { shown, titles: picture.frames.map((f) => f.span?.name) };
  };
  const missed = tilesOf('gold', { status: 'blocked' });
  expect(missed.shown.map((t) => [t.name, t.status])).toEqual([
    ['sales', 'blocked'],
    ['returns', 'blocked'],
  ]);
  const ran = tilesOf('gold 40 60', {});
  expect(ran.shown).toHaveLength(2);
  expect(ran.titles).toContain('gold');
});

test('a long pause between two tries is drawn short, and all else keeps its scale', () => {
  const run = trace(['load 0 60', 'try1 0 2', 'try2 50 60'], {
    load: { parent: 'root', kind: 'task', writes: [] },
    try1: { parent: 'load', kind: 'attempt', status: 'failed', writes: [] },
    try2: { parent: 'load', kind: 'attempt', writes: [] },
  });
  run.root.children = run.root.children.filter((s) => s.name === 'load');
  const { picture } = timeline(run, tables(), SCREENS.desktop, NONE);
  const x = (second: number) => picture.x(moment(second), 1);
  expect(picture.folds).toHaveLength(1);
  expect(x(50) - x(2)).toBeLessThan(x(60) - x(50));
  expect((x(2) - x(0)) / 2).toBeCloseTo((x(60) - x(50)) / 10, 5);
});

/** One task tried three times, with pauses of 40 and 600 seconds, that never got to its last table. */
function threeTries() {
  const starts = [0, 50, 660];
  const spans: Record<string, Partial<SpanFile>> = { load: { parent: 'root', kind: 'task', writes: [] } };
  const lines = ['load 0 670'];
  starts.forEach((from, i) => {
    const [own, status] = [{ parent: `try${i}` }, 'failed' as const];
    lines.push(`try${i} ${from} ${from + 10}`, `orders${i} ${from + 1} ${from + 2}`);
    lines.push(`unique${i} ${from + 2} ${from + 3}`, `sales${i} ${from + 4} ${from + 9}`, `board${i}`);
    spans[`try${i}`] = { parent: 'load', kind: 'attempt', status, writes: [] };
    spans[`orders${i}`] = { ...own, writes: ['orders'] };
    spans[`unique${i}`] = { ...own, kind: 'test', writes: [], checks: ['orders'] };
    spans[`sales${i}`] = { ...own, status, writes: ['sales'], after: [{ span: `unique${i}`, why: 'order' }] };
    spans[`board${i}`] = { ...own, status: 'blocked', writes: ['board'] };
  });
  const run = trace(lines, spans, undefined, 670);
  run.root.children = run.root.children.filter((s) => s.name === 'load');
  const tablesOf = ['orders', 'sales', 'board'];
  run.run.visits = new Map(
    tablesOf.map((node) => {
      const span = run.byId.get(`${node}2`)!;
      return [node, { ...run.run.visits.get(span.id)!, node, span: span.id }];
    }),
  );
  run.run.waited = 640_000;
  return timeline(run, tables(...tablesOf), SCREENS.desktop, NONE);
}

test('every try keeps to its own tables, and what none of them got to is there once', () => {
  const { view, picture } = threeTries();
  const nameOf = (i: number) => picture.bars[i].span?.name;
  const links = view.links.map((l) => `${nameOf(l.from)} ${nameOf(l.to)}`);
  expect(links.sort()).toEqual(['orders0 sales0', 'orders1 sales1', 'orders2 sales2']);
  expect(view.tiles.filter((t) => t.name === 'board')).toHaveLength(1);
});

test('next to a pause that is drawn short, a shorter one is not the widest', () => {
  const { picture } = threeTries();
  const wide = picture.still.map((p) => picture.x(p.end!, 1) - picture.x(p.start!, 1));
  expect(wide).toHaveLength(2);
  expect(wide[0]).toBeCloseTo(wide[1]);
});

test('a "+350 more" tile opens in place', () => {
  const all = example('made-up-700');
  const run = open('made-up-700', runsOf('made-up-700')[0].id);
  const before = timeline(run, all, SCREENS.desktop, NONE).view.tiles;
  const more = before.find((t) => t.more && t.cell.startsWith('task'))!;
  const after = timeline(run, all, SCREENS.desktop, new Map([[more.cell, 1]])).view.tiles;
  expect(after.length).toBeGreaterThan(before.length + 20);
});

test('a table someone looks at comes out of a fold', () => {
  const all = example('made-up-700');
  const run = open('made-up-700', runsOf('made-up-700')[0].id);
  const before = timeline(run, all, SCREENS.desktop, NONE).view;
  const hidden = before.tiles.find((t) => t.more && t.cell.startsWith('task'))!.more!.keys[0];
  const after = timeline(run, all, SCREENS.desktop, NONE, [hidden]).view;
  expect(after.tiles[after.byKey.get(hidden)!].key).toBe(hidden);
  expect(after.tiles).toHaveLength(before.tiles.length);
  const crowd = before.tiles.find((t) => t.more?.keys.includes(hidden))!.more!.keys.slice(1);
  expect(timeline(run, all, SCREENS.desktop, NONE, [...crowd, hidden]).view.byKey.has(hidden)).toBe(true);
});

test('a table that never started stands below the bars, and what failed leads to it', () => {
  const after = [{ span: 'orders', why: 'data' as const }];
  const run = trace(['orders 5 10', 'sales'], {
    orders: { status: 'failed' },
    sales: { status: 'blocked', after },
  });
  const { view, picture } = timeline(run, tables('orders', 'sales'), SCREENS.desktop, NONE);
  const [orders, sales] = ['orders', 'sales'].map((k) => view.byKey.get(k)!);
  expect(picture.boxes[sales].y).toBeGreaterThan(picture.boxes[orders].y);
  expect(view.tiles[sales].status).toBe('blocked');
  expect(view.tiles[orders].out).toEqual([sales]);
});

test('a run of a single step that took no time still has a bar for each of its tables', () => {
  const now = { start: at(0), end: at(0), status: 'ok' as const };
  const writes = ['a', 'b'];
  const run = readTrace({
    generated_at: at(60),
    summary: {
      id: 'run',
      name: 'fetch',
      ...now,
      spans: 1,
      failed: 0,
      tables: writes.map((node) => ({ node, span: 'fetch', ...now })),
    },
    spans: [{ id: 'fetch', name: 'fetch', kind: 'command', ...now, writes }],
  });
  const { view, picture } = timeline(run, tables('a', 'b'), SCREENS.phone, NONE);
  expect(view.tiles.map((t) => t.name)).toEqual(['a', 'b']);
  expect(picture.boxes.every((b) => b.width > 0 && Number.isFinite(b.x))).toBe(true);
});

test('a long name is whole along time when nothing else needs the room in its row', () => {
  const name = 'chicago_contract_reconciliation_by_quarter';
  const roomBefore = (next: string) =>
    timeline(trace([`${name} 0 1`, next]), tables(name, 'b'), SCREENS.phone, NONE).picture.bars[0].name;
  expect(roomBefore('b 1 60')).toBe(lengthOf(name));
  expect(roomBefore('b 40 60')).toBeLessThan(lengthOf(name));
});

test('what still runs ends when the file was made', () => {
  const run = trace(['orders 5'], { orders: { status: 'running' } });
  expect(run.byId.get('orders')!.end).toBe(Date.parse(at(60)));
});

test('a task on the slow path of its table is on it too', () => {
  const run = trace(['raw 0 20', 'quick 0 5'], {}, { slow_path: [{ span: 'raw' }] });
  expect([...run.slow].sort()).toEqual(['raw', 'root', 'task']);
});

test('the map of a run holds its tables, their sources, and first what the other half shows', () => {
  const all = example('made-up-700');
  const { visits } = runsOf('made-up-700')[0];
  const last = all.tiles.filter((t) => t.stage === 'mart' && visits.has(t.key)).at(-1)!;
  const room = { slots: 4, opened: NONE };
  const holds = (ahead?: Set<string>) =>
    runView(all, visits, { ...room, ahead })
      .tiles.filter((t) => !t.more)
      .map((t) => t.key);
  const stage = (key: string) => all.tiles[all.byKey.get(key)!].stage;
  for (const key of holds()) expect(visits.has(key) || stage(key) === 'source').toBe(true);
  expect(holds()).not.toContain(last.key);
  expect(holds(new Set([last.key]))).toContain(last.key);
});

test('arrow keys walk along what waited for what, and between rows', () => {
  const run = trace(['raw 0 20', 'sales 21 50'], { sales: { after: [{ span: 'raw', why: 'data' }] } });
  const timed = timeline(run, tables('raw', 'sales'), SCREENS.desktop, NONE);
  const [raw, sales] = ['raw', 'sales'].map((k) => timed.view.byKey.get(k)!);
  expect(walkAlong(timed, raw, 'ArrowRight')).toBe(sales);
  expect(walkAlong(timed, sales, 'ArrowLeft')).toBe(raw);
  expect(walkAlong(timed, raw, 'ArrowUp')).toBe(null);
});

test('bricks of a small picture never overlap', () => {
  const { rows, at: places } = stack([...runsOf('made-up-700')[0].visits.values()]);
  expect(rows).toBeLessThan(20);
  for (let row = 0; row < rows; row++) {
    const own = places.filter(([, r]) => r === row).map(([v]) => v);
    for (const [i, v] of own.slice(1).entries()) expect(v.start! + 1).toBeGreaterThanOrEqual(own[i].end!);
  }
});

test('the parts of a run add up to its length', () => {
  for (const run of runsOf('pplk8s').filter((r) => r.status !== 'running')) {
    const { spent } = open('pplk8s', run.id);
    const sum = spent.reduce((all, s) => all + s.seconds * 1000, 0);
    expect(Math.abs(sum - (run.end - run.start))).toBeLessThan(1500);
  }
});

test('a retry says why its first tries failed', () => {
  const text = 'time_spine does not exist';
  expect(unusual({ span: 'a', what: 'retry', usual: 1, now: 3, text, sure: 'likely' })).toBe(
    'Took 3 tries, usually 1. Likely: time_spine does not exist',
  );
});

test('a long error is cut to what matters in it', () => {
  const pool =
    "HTTPSConnectionPool(host='files.example', port=443): Max retries exceeded with url: /a.parquet";
  const inner =
    "HTTPSConnection(host='files.example', port=443): Failed to resolve 'files.example' (Name not known)";
  expect(gist(`${pool} (Caused by NameResolutionError("${inner}"))`)).toBe(
    "Failed to resolve 'files.example' (Name not known)",
  );
  expect(
    gist('Database Error in model orders (models/orders.sql)\n  column "status" does not exist\n  LINE 13:'),
  ).toBe('column "status" does not exist');
  expect(gist('The disk is full')).toBe('The disk is full');
});

test('a reason next to the same one says only what is new', () => {
  const stopped = (file: string) => `Stopped by hand. Before that, wait[${file}] got no answer`;
  expect(unlike(stopped('green'))).toBe(stopped('green'));
  expect(unlike(stopped('green'), stopped('green'))).toBe('');
  expect(unlike(stopped('yellow'), stopped('green'))).toBe('wait[yellow]');
  expect(unlike('The disk is full', stopped('green'))).toBe('The disk is full');
});

test('a run that ended stays the same while another one goes on', () => {
  const file = read<ListFile>('made-up-700/traces');
  const [going, ended] = file.traces;
  delete going.end;
  going.status = 'running';
  const known = new Map();
  const at = Date.parse(going.start!) + 60_000;
  const first = readRuns(file, at, known);
  const second = readRuns(file, at + 5000, known);
  const same = (id: string) => first.find((r) => r.id === id) === second.find((r) => r.id === id);
  expect([same(ended.id), same(going.id)]).toEqual([true, false]);
  expect(second.find((r) => r.id === going.id)!.end).toBe(at + 5000);
});

test('a run that stood still for long is told by how long it ran', () => {
  const runs = runsOf('pplk8s').filter((r) => r.name === 'sales_elt' && r.trigger === 'backfill');
  const minutes = (ms: number) => ms / 60_000;
  // it took up to 28 minutes, because it waited for its next try
  expect(Math.max(...runs.map((r) => minutes(r.end - r.start)))).toBeGreaterThan(28);
  expect(Math.max(...runs.map((r) => minutes(r.end - r.start - r.waited)))).toBeLessThan(5);
  const longest = runs.reduce((a, b) => (b.waited > a.waited ? b : a));
  expect(ran(longest)).toBe('2 min 10 s');
  expect(about(longest)).toContain('passed after running 2 min 10 s and waiting 26 min');
  const { folds, at } = lineOf(longest, 50_000);
  expect(folds.map((f) => brief(f.end! - f.start!))).toEqual(['26 min']);
  expect(at(folds[0].end!) - at(folds[0].start!)).toBeCloseTo(50_000);
});

test('a length in one number does not drop most of an hour', () => {
  expect([48, 117, 3874, 11_880].map((s) => brief(s * 1000))).toEqual(['48 s', '2 min', '65 min', '3.3 h']);
});

test('a link from Airflow finds its run, or the last one of its pipeline', () => {
  const like = readRuns(read<ListFile>('made-up-130/traces'))[0];
  const runs = ['scheduled__2026-12-20T00:00:00+00:00', 'manual'].map((runId, i) => ({
    ...{ ...like, id: `${i}`, name: 'sales', runId },
  }));
  expect(runOf(runs, 'sales', 'scheduled__2026-12-20T00:00:00 00:00')?.id).toBe('0');
  expect(runOf(runs, 'sales', 'manual')?.id).toBe('1');
  expect(runOf(runs, 'sales', null)?.id).toBe('0');
  expect(runOf(runs, 'sales', 'of a table nobody may know')).toBeUndefined();
  expect(runOf(runs, 'other', 'manual')).toBeUndefined();
});
