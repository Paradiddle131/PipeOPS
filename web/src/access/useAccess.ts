import { useEffect, useState } from 'react';
import type { Tile, View } from '../graph/types.ts';
import { load, type Live } from '../live/useLive.ts';
import type { Access, AccessFile, May, Rights } from './types.ts';

/** Who read and may read what. `ready` once it is there, or is known not to be. */
export function useAccess(
  graph: string | undefined,
  live: Live | null,
): { access: AccessFile | null; ready: boolean } {
  const version = live?.files.access;
  const [found, setFound] = useState<{ graph: string; file: AccessFile | null }>({ graph: '', file: null });
  useEffect(() => {
    if (!graph) return;
    const path = `./graphs/${encodeURIComponent(graph)}/access.json`;
    return load<AccessFile>(path, version, (file) => setFound({ graph, file }));
  }, [graph, version]);
  const ready = !graph || found.graph === graph;
  return { access: graph && ready ? found.file : null, ready };
}

/** Puts what is known about access on the tables it is about. */
export function withAccess(
  all: View,
  { closed, reads, given, personal, rights, since, answered = [] }: AccessFile,
): View {
  const tiles = all.tiles.map((t) => ({
    ...t,
    access: { closed: [], reads: [], gives: [], personal: personal[t.key] ?? [], did: [], since } as Access,
  }));
  const at = (key: string) => tiles[all.byKey.get(key) ?? -1]?.access;
  for (const [to, { tables, hidden }] of Object.entries(closed)) {
    const unknown = new Set(hidden);
    for (const key of tables) at(key)?.closed.push({ to, hidden: unknown.has(key) });
  }
  for (const r of [...reads].sort((a, b) => b.last.localeCompare(a.last))) {
    at(r.table)?.reads.push(r);
    if (r.node) at(r.node)?.did.push(r);
  }
  for (const { node, personal } of given) at(node)?.gives.push(...personal);
  for (const { node, ...said } of answered) {
    const access = at(node);
    if (access) access.answered = said;
  }
  if (rights) allow(tiles, rights);
  return { ...all, tiles };
}

function allow(tiles: Tile[], { given, everything, groups, above }: Rights) {
  const over = new Set(above.map(([table, who]) => `${table}|${who}`));
  const more = new Set(groups);
  const byTable = new Map<string, May[]>();
  for (const { tables, ...right } of given)
    for (const table of tables) {
      const may = {
        ...right,
        ...(more.has(right.who) && { group: true as const }),
        ...(over.has(`${table}|${right.who}`) && { above: true as const }),
      };
      byTable.set(table, [...(byTable.get(table) ?? []), may]);
    }
  for (const t of tiles)
    if (t.stage !== 'source' && t.stage !== 'output')
      t.access!.may = [
        ...(byTable.get(t.key) ?? []).sort((a, b) => Number(!!b.above) - Number(!!a.above)),
        ...everything.map((who) => ({ who, everything: true as const })),
      ];
}
