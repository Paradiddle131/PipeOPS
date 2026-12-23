import { BellOff } from 'lucide-react';
import { STATUS_LABEL, type Tile } from '../graph/types.ts';
import { looks } from '../trace/words.ts';
import { STATUS_ICON, wrongIcon } from './icons.ts';

export const UNWATCHED = 'No test would notice if its values stopped coming';

/** On the chart or column that waits, holds what is wrong further up, or is watched by nobody. */
export function Wrong({ tile, name }: { tile: Tile; name: string }) {
  const touch = tile.touched?.find((t) => t.in?.has(name));
  if (tile.waits?.in?.has(name)) {
    const Icon = STATUS_ICON[tile.status];
    return <Icon size={14} aria-label={STATUS_LABEL[tile.status]} role="img" />;
  }
  if (!touch)
    return tile.node!.columns?.find((c) => c.name === name)?.unwatched ? (
      <BellOff size={14} aria-label={UNWATCHED} role="img" />
    ) : null;
  const Icon = wrongIcon(touch.from);
  return <Icon size={14} aria-label={`${touch.from.name}, ${looks(touch.from)}`} role="img" />;
}
