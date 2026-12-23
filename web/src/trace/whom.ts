import type { Tile, View } from '../graph/types.ts';

export interface Whom {
  /** Dashboards, files and others at the end that are made from these tables. */
  ends: Tile[];
  /** Whose tables and ends these are, most in front. Null stands for those without an owner. */
  owners: [name: string | null, count: number][];
}

/** Whom it concerns when these tables are not as they should be. */
export function whomOf(all: View, tiles: Tile[]): Whom {
  const hit = tiles.map((t) => all.tiles[all.byKey.get(t.key)!]);
  const after = new Set(hit);
  // a set also goes through what is added on the way
  for (const t of after) for (const i of t.out) after.add(all.tiles[i]);
  const ends = [...after].filter((t) => t.stage === 'output');
  const counts = new Map<string | null, number>();
  for (const t of new Set([...hit, ...ends]))
    counts.set(t.node?.owner ?? null, (counts.get(t.node?.owner ?? null) ?? 0) + 1);
  const owners = [...counts].sort(([a, m], [b, n]) => Number(!a) - Number(!b) || n - m);
  return { ends, owners };
}
