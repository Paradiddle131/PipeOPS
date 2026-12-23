import { ribbonWidth } from '../design/shapes';
import type { Gap, LateFile, Run as Traced } from '../trace/types.ts';
import type { GraphFile, GraphNode, Link, Run, Tile, View } from './types.ts';

const RUN_STATE: Record<string, Run['state']> = {
  error: 'failed',
  failed: 'failed',
  fail: 'failed',
  skipped: 'skipped',
  blocked: 'skipped',
};
const GUARDED = new Set(['confidential', 'secret']);

export const tidy = (domain: string) => {
  const words = domain.replace(/[_-]+/g, ' ');
  return words[0].toUpperCase() + words.slice(1);
};

/** It will not come until someone does something. */
const stuck = (late: LateFile) => !late.expected && !late.earliest;

function toTile(
  n: GraphNode,
  index: number,
  labelled: boolean,
  late?: LateFile,
  runs?: Run[],
  gap?: Gap,
): Tile {
  return {
    index,
    key: n.id,
    name: n.name,
    label: n.name,
    kind: n.kind,
    stage: n.stage,
    domain: n.domain ? tidy(n.domain) : 'Other',
    status:
      late && !['failed', 'blocked'].includes(n.status) ? (stuck(late) ? 'blocked' : 'stale') : n.status,
    guarded:
      !!n.restricted ||
      (labelled && GUARDED.has(n.sensitivity === 'unclassified' ? n.sensitivity_inherited : n.sensitivity)),
    tests: n.tests_run ?? 0,
    failedTests: n.tests_failed ?? 0,
    runs: (
      runs ??
      (n.history ?? []).map((h) => ({ at: h.at, size: h.duration_s ?? 0, state: RUN_STATE[h.state] ?? 'ok' }))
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
    gap,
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

export const stopsFlow = (t: Tile) => t.status === 'failed' || t.status === 'blocked';

/** What the known runs did to each table, oldest first. */
function historyOf(runs: Traced[]) {
  const history = new Map<string, Run[]>();
  for (const { visits } of [...runs].reverse())
    for (const { node, status, start, end } of visits.values()) {
      if (start === undefined) continue;
      const run = { at: new Date(start).toISOString(), size: ((end ?? start) - start) / 1000 };
      history.set(node, [...(history.get(node) ?? []), { ...run, state: RUN_STATE[status] ?? 'ok' }]);
    }
  return history;
}

/** graph.json to one tile per table. What will probably come late counts as late already. */
export function readGraph(
  file: GraphFile,
  late = new Map<string, LateFile>(),
  runs: Traced[] = [],
  gaps = new Map<string, Gap>(),
): View {
  const history = historyOf(runs);
  // where nobody labelled anything, a lock on every table would say nothing
  const labelled = file.nodes.some((n) => n.sensitivity !== 'unclassified');
  const tiles = file.nodes.map((n, i) =>
    toTile(n, i, labelled, late.get(n.id), history.get(n.id), gaps.get(n.id)),
  );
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
      width: ribbonWidth(tiles[from].node!.rows),
      count: 1,
      share: stopsFlow(tiles[from]) ? 0 : 1,
      restricted: !!e.restricted,
    });
  }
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
  return view;
}
