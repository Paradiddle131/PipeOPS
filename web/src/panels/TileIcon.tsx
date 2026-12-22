import type { Tile } from '../graph/types.ts';
import { DRY_INK, FAILED, GROUND, HUE, iconOf, outline } from '../canvas/look.ts';

/** The painted tile as a small picture for the panels. */
export function TileIcon({ tile, size }: { tile: Tile; size: number }) {
  const dry = tile.status === 'blocked' || tile.status === 'unknown';
  const ink = dry ? DRY_INK : GROUND;
  const { path, solid } = iconOf(tile);
  return (
    <svg width={size} height={size} viewBox="0 0 84 84" aria-hidden="true">
      <path
        d={outline(tile.stage)}
        fill={dry ? GROUND : tile.status === 'failed' ? FAILED : HUE[tile.stage]}
        stroke={dry ? DRY_INK : 'none'}
        strokeWidth="3"
        strokeDasharray={tile.status === 'unknown' ? '5 6' : undefined}
      />
      <path
        d={path}
        transform="translate(20 20) scale(1.84)"
        fill={solid ? ink : 'none'}
        stroke={solid ? 'none' : ink}
        strokeWidth="1.9"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
