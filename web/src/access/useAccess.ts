import { useEffect, useState } from 'react';
import type { View } from '../graph/types.ts';
import { read } from '../trace/useRuns.ts';
import type { AccessFile } from './types.ts';

/** Who read and may read what. `ready` once it is there, or is known not to be. */
export function useAccess(graph: string | undefined): { access: AccessFile | null; ready: boolean } {
  const [found, setFound] = useState<{ graph: string; file: AccessFile | null }>({ graph: '', file: null });
  useEffect(() => {
    if (!graph) return;
    let current = true;
    const set = (file: AccessFile | null) => current && setFound({ graph, file });
    read(`./graphs/${encodeURIComponent(graph)}/access.json`).then(set, () => set(null));
    return () => void (current = false);
  }, [graph]);
  const ready = !graph || found.graph === graph;
  return { access: graph && ready ? found.file : null, ready };
}

/** Puts what is known about access on the tables it is about. */
export function withAccess(all: View, { closed, reads, given }: AccessFile): View {
  const tiles = all.tiles.map((t) => ({
    ...t,
    access: { closed: [], reads: [], gives: [] } as typeof t.access,
  }));
  const at = (key: string) => tiles[all.byKey.get(key) ?? -1]?.access;
  for (const [to, { tables, hidden }] of Object.entries(closed)) {
    const unknown = new Set(hidden);
    for (const key of tables) at(key)?.closed.push({ to, hidden: unknown.has(key) });
  }
  for (const r of [...reads].sort((a, b) => b.last.localeCompare(a.last))) at(r.table)?.reads.push(r);
  for (const { node, personal } of given) at(node)?.gives.push(...personal);
  return { ...all, tiles };
}
