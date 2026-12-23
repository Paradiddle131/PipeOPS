import { shortNames } from './names.ts';
import { ribbonWidth } from '../design/shapes';
import { carry, waiting } from '../trace/carried.ts';
import { reasons } from '../trace/holds.ts';
import type { Carried, Gap, LateFile, OddRows, Problem, Run as Traced, Warning } from '../trace/types.ts';
import type { GraphFile, GraphNode, Link, Run, Status, Tile, View } from './types.ts';

const RUN_STATE: Record<string, Run['state']> = {
  error: 'failed',
  failed: 'failed',
  fail: 'failed',
  skipped: 'skipped',
  blocked: 'skipped',
};
const GUARDED = new Set(['confidential', 'secret']);

/** What names and descriptions write in capitals, such as CRM. Nothing else says that "crm" is an abbreviation. */
function abbreviated(nodes: GraphNode[]) {
  // code between backticks is in small letters whatever it means
  const prose = nodes.map((n) => n.description?.replace(/`[^`]*`/g, '') ?? '').join('\n');
  const small = new Set(prose.match(/\b[a-z]{2,5}\b/g));
  const large = [prose, ...nodes.map((n) => n.name)].join('\n').match(/\b[A-Z]{2,5}\b/g) ?? [];
  return new Set(large.filter((w) => !small.has(w.toLowerCase())));
}

const LITTLE = new Set(['of', 'in', 'to', 'by', 'on', 'at', 'or', 'as']);

export const tidy = (domain: string, abbreviations = new Set<string>()) => {
  // two letters are an abbreviation too, such as nl or hr
  const short = (w: string) => /^[a-z]{2}$/.test(w) && !LITTLE.has(w);
  const upper = (w: string) => (abbreviations.has(w.toUpperCase()) || short(w) ? w.toUpperCase() : w);
  const words = domain.split(/[_-]+/).map(upper).join(' ');
  return words[0].toUpperCase() + words.slice(1);
};

/** Something before it failed. A run that never started is only late, though it will not come by itself either. */
const stuck = (late: LateFile) => !late.ahead && !late.missing && !late.expected && !late.earliest;

/** Only tools that build tables report on them. A load that failed, and what waits for it, is known from the runs. */
function statusOf({ id, status }: GraphNode, late?: LateFile, problem?: Problem): Status {
  if (status === 'failed' || problem?.failed.includes(id)) return 'failed';
  if (status === 'blocked' || problem || (late && stuck(late))) return 'blocked';
  return late && !late.ahead ? 'stale' : status;
}

function toTile(
  n: GraphNode,
  index: number,
  { labelled, abbreviations }: { labelled: boolean; abbreviations: Set<string> },
  {
    label,
    shared,
    late,
    runs,
    gap,
    odd,
    warnings,
    problem,
  }: Pick<Tile, 'label' | 'shared' | 'late' | 'gap' | 'odd' | 'warnings' | 'problem'> & { runs?: Run[] },
): Tile {
  return {
    index,
    key: n.id,
    name: n.name,
    label,
    shared,
    kind: n.kind,
    stage: n.stage,
    domain: n.domain ? tidy(n.domain, abbreviations) : 'Other',
    status: statusOf(n, late, problem),
    guarded:
      !!n.restricted ||
      (labelled && GUARDED.has(n.sensitivity === 'unclassified' ? n.sensitivity_inherited : n.sensitivity)),
    locked: n.restricted,
    tests: n.tests_run ?? 0,
    failedTests: n.tests_failed ?? 0,
    warnedTests: warnings?.length ?? n.tests_warned,
    runs: (
      runs ??
      (n.history ?? [])
        .filter((h) => h.state !== 'unknown')
        .map((h) => ({ at: h.at, size: h.duration_s ?? 0, state: RUN_STATE[h.state] ?? 'ok' }))
    ).slice(-14),
    seen: false,
    guest: false,
    fed: 0,
    feeds: 0,
    cell: '',
    column: 0,
    in: [],
    out: [],
    node: n,
    late,
    problem,
    gap,
    odd,
    warnings,
  };
}

/** Fills in both ends of every link and the lookup by key. */
export function connect(kind: View['kind'], tiles: Tile[], links: Link[]): View {
  for (const l of links) {
    tiles[l.from].out.push(l.to);
    tiles[l.to].in.push(l.from);
  }
  return { kind, tiles, links, byKey: new Map(tiles.map((t) => [t.key, t.index])) };
}

const stopsFlow = (t: Tile) => t.status === 'failed' || t.status === 'blocked';

/** How much of what usually flows on is there. */
const filled = (odd?: OddRows) =>
  odd?.cut === 'empty' ? 0 : odd?.rows === undefined ? 1 : Math.min(1, odd.rows / (odd.usual ?? 1));

/** What the known runs did to each table, oldest first. */
function historyOf(runs: Traced[]) {
  const history = new Map<string, Run[]>();
  for (const { visits } of [...runs].reverse())
    for (const { node, status, start, end } of visits.values()) {
      if (start === undefined || status === 'unknown') continue; // a bar would look like a good run
      const before = history.get(node) ?? [];
      // two clocks can differ, and then a step that just began ends before that
      let size = Math.max(0, (end ?? start) - start) / 1000;
      // while it runs that can be all of its task, which would dwarf the ones before
      if (status === 'running' && before.length)
        size = Math.min(size, Math.max(...before.map((r) => r.size)));
      const run = { at: new Date(start).toISOString(), size, state: RUN_STATE[status] ?? 'ok' };
      history.set(node, [...before, run]);
    }
  return history;
}

/** What keeps a table from being as it should. Where it failed itself comes before what it waits for. */
function problemsOf(problems: Iterable<Problem>) {
  const open = [...problems].filter((p) => !p.times[0].over);
  const by = new Map<string, Problem>();
  for (const at of ['failed', 'held_up'] as const)
    for (const p of open) for (const node of p[at]) if (!by.has(node)) by.set(node, p);
  return by;
}

/** What the runs say, by table. The problems are by their own ids. */
export interface Said {
  runs?: Traced[];
  late?: Map<string, LateFile>;
  gaps?: Map<string, Gap>;
  odd?: Map<string, OddRows>;
  warnings?: Map<string, Warning[]>;
  carried?: Map<string, Carried[]>;
  problems?: Map<string, Problem>;
}

/** graph.json to one tile per table. What will probably come late counts as late already. */
export function readGraph(
  file: GraphFile,
  { runs = [], late, gaps, odd, warnings, carried, problems }: Said = {},
): View {
  const [history, wrong] = [historyOf(runs), problemsOf(problems?.values() ?? [])];
  // where nobody labelled anything, a lock on every table would say nothing
  const labelled = file.nodes.some((n) => n.sensitivity !== 'unclassified');
  const all = { labelled, abbreviations: abbreviated(file.nodes) };
  const short = shortNames(file.nodes);
  const tiles = file.nodes.map((n, i) => {
    const about = {
      ...short.get(n.id)!,
      late: late?.get(n.id),
      gap: gaps?.get(n.id),
      odd: odd?.get(n.id),
    };
    const of = { ...about, warnings: warnings?.get(n.id), problem: wrong.get(n.id) };
    return toTile(n, i, all, { ...of, runs: history.get(n.id) });
  });
  const at = new Map(tiles.map((t) => [t.key, t.index]));
  const links: Link[] = [];
  for (const e of file.edges) {
    const from = at.get(e.from);
    const to = at.get(e.to);
    if (from === undefined || to === undefined || from === to) continue;
    links.push({
      index: links.length,
      from,
      to,
      width: ribbonWidth(Math.max(tiles[from].node!.rows ?? 0, tiles[from].odd?.usual ?? 0)),
      count: 1,
      share: stopsFlow(tiles[from]) ? 0 : filled(tiles[from].odd),
      restricted: !!e.restricted,
    });
  }
  for (const l of links) l.held = !!tiles[l.from].problem && tiles[l.from].problem === tiles[l.to].problem;
  const busy = new Set(
    runs
      .flatMap((r) => (r.status === 'running' ? [...r.visits.values()] : []))
      .filter((v) => v.status === 'running')
      .map((v) => v.node),
  );
  const view = connect('tables', tiles, links);
  for (const t of tiles) {
    t.fed = t.in.length;
    t.feeds = t.out.length;
    t.busy = busy.has(t.key);
    t.seen =
      t.stage === 'source' &&
      t.status === 'unknown' &&
      t.out.some((i) => tiles[i].status === 'ok' || tiles[i].status === 'stale');
  }
  for (const [t, why] of reasons(tiles)) t.why = why;
  for (const t of tiles) t.waits = waiting(t, tiles, view.byKey);
  if (carried) carry(tiles, carried);
  return view;
}
