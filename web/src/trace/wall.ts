import * as look from '../canvas/look.ts';
import type { Stage } from '../graph/types.ts';
import { stack, type Piece } from './timeline.ts';
import type { Step } from './types.ts';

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
  steps: Step[] = [],
) {
  const x = (ms: number) => ((ms - from) / Math.max(1, to - from)) * width;
  paintSteps(pen, visits, steps, x, height, head);
  const { rows, at } = stack(visits);
  const row = Math.min(height / rows, height / 3);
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

/** Tasks lie behind their tables. One is red when it failed and none of its tables did. */
function paintSteps(
  pen: Pen,
  visits: Piece[],
  steps: Step[],
  x: (ms: number) => number,
  height: number,
  head: number | null,
) {
  const failed = visits.filter((v) => v.status === 'failed');
  const { rows, at } = stack(steps);
  const row = Math.min(height / rows, height / 2);
  const top = (height - row * rows) / 2;
  for (const [s, r] of at as [Step, number][]) {
    const told = failed.some((v) => v.start! >= s.start! && v.end! <= s.end!);
    pen.globalAlpha = head !== null && s.start! > head ? 0.3 : 1;
    pen.fillStyle = s.waits
      ? look.hatch(pen, look.DRY)
      : s.status === 'failed' && !told
        ? look.FAILED
        : look.mix(look.GROUND, look.DRY, 0.6);
    pen.fillRect(x(s.start!), top + r * row, Math.max(1.5, x(s.end!) - x(s.start!) - 1), row - 1);
  }
  pen.globalAlpha = 1;
}
