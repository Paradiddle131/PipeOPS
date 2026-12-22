import { ribbonWidth } from '../design/Ribbon';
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

/** Tables nobody gave a domain take the one most of their neighbours have. */
function domains({ nodes, edges }: GraphFile): Map<string, string> {
  const known = new Map<string, string>();
  for (const n of nodes) if (n.domain && n.domain !== 'unassigned') known.set(n.id, tidy(n.domain));
  const near = new Map<string, string[]>(nodes.map((n) => [n.id, []]));
  for (const e of edges) {
    near.get(e.from)?.push(e.to);
    near.get(e.to)?.push(e.from);
  }
  for (let round = 0; round < 6; round++) {
    const found = new Map<string, string>();
    for (const n of nodes) {
      if (known.has(n.id)) continue;
      const votes = new Map<string, number>();
      for (const id of near.get(n.id)!) {
        const d = known.get(id);
        if (d) votes.set(d, (votes.get(d) ?? 0) + 1);
      }
      const best = [...votes].sort((a, b) => b[1] - a[1])[0];
      if (best) found.set(n.id, best[0]);
    }
    if (!found.size) break;
    for (const [id, d] of found) known.set(id, d);
  }
  return new Map(nodes.map((n) => [n.id, known.get(n.id) ?? 'Other']));
}

function toTile(n: GraphNode, index: number, domain: string): Tile {
  return {
    index,
    key: n.id,
    name: n.name,
    kind: n.kind,
    stage: n.stage,
    domain,
    status: n.status,
    guarded: !!n.restricted || GUARDED.has(n.sensitivity) || GUARDED.has(n.sensitivity_inherited),
    tests: n.tests_run ?? 0,
    failedTests: n.tests_failed ?? 0,
    runs: (n.history ?? [])
      .slice(-14)
      .map((h) => ({ at: h.at, size: h.duration_s ?? 0, state: RUN_STATE[h.state] ?? 'ok' })),
    seen: false,
    guest: false,
    fed: 0,
    feeds: 0,
    cell: '',
    column: 0,
    in: [],
    out: [],
    node: n,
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

/** graph.json to one tile per table. */
export function readGraph(file: GraphFile): View {
  const domain = domains(file);
  const tiles = file.nodes.map((n, i) => toTile(n, i, domain.get(n.id)!));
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
  const view = connect('tables', tiles, links);
  for (const t of tiles) {
    t.fed = t.in.length;
    t.feeds = t.out.length;
    t.seen =
      t.stage === 'source' &&
      t.status === 'unknown' &&
      t.out.some((i) => tiles[i].status === 'ok' || tiles[i].status === 'stale');
  }
  return view;
}
