import type { Tile, View } from './types.ts';

/** The last step along the flow: from which table, which way, and to which one. */
export interface Came {
  from: string;
  way: 'in' | 'out';
  to: string;
}

const TURNED: Record<string, string> = {
  ArrowDown: 'ArrowRight',
  ArrowUp: 'ArrowLeft',
  ArrowRight: 'ArrowDown',
  ArrowLeft: 'ArrowUp',
};

/** The tables that share the neighbour someone came from, in the order of the map. Null when that is not known. */
export function besides(view: View, tile: Tile, came: Came | null): Tile[] | null {
  const from = came?.to === tile.key ? view.byKey.get(came.from) : undefined;
  if (from === undefined || !view.tiles[from][came!.way].includes(tile.index)) return null;
  return neighbours(view, view.tiles[from], came!.way);
}
const neighbours = (view: View, tile: Tile, way: Came['way']) =>
  [...new Set(tile[way])].sort((a, b) => a - b).map((i) => view.tiles[i]);

/**
 * Arrow keys follow the flow: with it, against it, and sideways between the tables that share the neighbour someone
 * came from. Without such a neighbour, or when a table is the only one there, sideways goes through its layer.
 */
export function walk(
  view: View,
  from: number | null,
  key: string,
  vertical: boolean,
  came: Came | null,
): { to: Tile; came: Came | null } | null {
  if (from === null)
    return { to: view.tiles.find((t) => t.status === 'failed') ?? view.tiles[0], came: null };
  const tile = view.tiles[from];
  const turned = vertical ? TURNED[key] : key;
  if (turned === 'ArrowRight' || turned === 'ArrowLeft') {
    const way = turned === 'ArrowRight' ? 'out' : 'in';
    const next = neighbours(view, tile, way);
    // turning round leads back to where someone came from
    const back = came?.to === tile.key && came.way !== way && next.find((t) => t.key === came.from);
    const to = back || next[0];
    return to ? { to, came: { from: tile.key, way, to: to.key } } : null;
  }
  const near = besides(view, tile, came);
  const shared = !!near && near.length > 1;
  const list = shared ? near : view.tiles.filter((t) => t.stage === tile.stage);
  const to = list[(list.indexOf(tile) + (turned === 'ArrowDown' ? 1 : -1) + list.length) % list.length];
  return { to, came: shared ? { ...came!, to: to.key } : null };
}
