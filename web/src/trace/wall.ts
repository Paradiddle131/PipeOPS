import * as look from '../canvas/look.ts';
import type { Stage } from '../graph/types.ts';
import { stack, type Piece } from './timeline.ts';

type Pen = CanvasRenderingContext2D;

/** A run as a small picture of itself: every table a brick, by when it ran and in the colour of its stage. */
export function paintWall(
  pen: Pen,
  visits: Piece[],
  { from, to }: { from: number; to: number },
  width: number,
  height: number,
  stageOf: (node: string) => Stage | undefined,
  head: number | null = null,
) {
  const { rows, at } = stack(visits);
  const row = Math.min(height / rows, height / 3);
  const x = (ms: number) => ((ms - from) / Math.max(1, to - from)) * width;
  const gap = row > 4 ? 1 : 0;
  const top = (height - row * rows) / 2;
  for (const [v, r] of at) {
    const stage = v.node && stageOf(v.node);
    pen.globalAlpha = head !== null && v.start! > head ? 0.3 : 1;
    pen.fillStyle = v.status === 'failed' ? look.FAILED : stage ? look.HUE[stage] : look.DRY_INK;
    pen.fillRect(
      x(v.start!),
      top + r * row,
      Math.max(1.5, x(v.end!) - x(v.start!) - gap),
      Math.max(1, row - gap),
    );
  }
  pen.globalAlpha = 1;
}
