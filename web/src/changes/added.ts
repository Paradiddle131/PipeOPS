import { connect, tidy } from '../graph/load.ts';
import type { Link, Tile, View } from '../graph/types.ts';
import type { Change } from './types.ts';

const NEW = 'new:';
/** A table that a change would add. There is nothing to open yet. */
export const isAdded = (key: string | null | undefined) => !!key?.startsWith(NEW);

/** The domain most of its neighbours have. */
function most(domains: string[]) {
  const counts = new Map<string, number>();
  for (const d of domains) counts.set(d, (counts.get(d) ?? 0) + 1);
  return [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))[0]?.[0];
}

/** Puts the tables that a change adds next to the ones they read. */
export function withAdded(view: View, change: Change): View {
  if (!change.adds?.length) return view;
  const tiles: Tile[] = view.tiles.map((t) => ({ ...t, in: [], out: [] }));
  const at = new Map(view.byKey);
  const adds = change.adds.filter((a) => !at.has(NEW + a.name));
  for (const { name, stage, domain, reads, after = [] } of adds) {
    const near = reads.flatMap((key) => (at.has(key) ? tiles[at.get(key)!].domain : []));
    const known = tiles.find((t) => t.node?.domain === domain);
    at.set(NEW + name, tiles.length);
    tiles.push({
      ...{ index: tiles.length, key: NEW + name, name, label: name, kind: 'model', stage },
      ...{
        domain: domain ? (known?.domain ?? tidy(domain)) : (most(near) ?? 'Other'),
        status: 'unknown',
        guarded: false,
      },
      ...{ tests: 0, failedTests: 0, runs: [], seen: false, guest: false },
      ...{ fed: reads.length + after.length, feeds: adds.filter((a) => a.after?.includes(name)).length },
      ...{ cell: '', column: 0, in: [], out: [], changes: [], turned: { change, added: true } },
    });
  }
  const links: Link[] = [...view.links];
  for (const { name, reads, after = [] } of adds)
    for (const key of [...reads, ...after.map((n) => NEW + n)]) {
      const [from, to] = [at.get(key), at.get(NEW + name)!];
      if (from !== undefined)
        links.push({ index: links.length, from, to, width: 2, count: 1, share: 0, restricted: false });
    }
  return connect(view.kind, tiles, links);
}
