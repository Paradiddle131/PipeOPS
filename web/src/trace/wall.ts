import * as look from '../canvas/look.ts';
import type { Stage } from '../graph/types.ts';
import { stack, type Line, type Piece } from './timeline.ts';
import type { Step } from './types.ts';
import { brief } from './words.ts';

type Pen = CanvasRenderingContext2D;

/**
 * A run as a small picture of itself: every table a brick, by when it ran and in the colour of its stage. Long
 * waiting is hatched and says how long it was, where there is room for that.
 */
export function paintWall(
  pen: Pen,
  visits: Piece[],
  line: Pick<Line, 'folds' | 'at'>,
  /** Milliseconds from side to side. */
  span: number,
  width: number,
  height: number,
  stageOf: (node: string) => Stage | undefined,
  head: number | null = null,
  steps: Step[] = [],
) {
  const x = (ms: number) => (line.at(ms) / Math.max(1, span)) * width;
  const waits = line.folds.map(({ start, end }) => ({
    ...{ left: x(start!), wide: x(end!) - x(start!) - 1 },
    long: brief(end! - start!),
  }));
  pen.font = `600 11px ${look.FONT}`;
  const told = waits.filter(({ long, wide }) => height > 40 && pen.measureText(long).width <= wide);
  for (const wait of waits) {
    pen.fillStyle = look.hatch(pen, look.DRY);
    const share = told.includes(wait) ? 0.7 : 0.3;
    pen.fillRect(wait.left, (height * (1 - share)) / 2, wait.wide, height * share);
  }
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
  pen.textAlign = 'center';
  pen.textBaseline = 'middle';
  for (const { left, wide, long } of told) {
    pen.fillStyle = look.PANEL;
    pen.fillRect(left, height / 2 - 8, wide, 16);
    pen.fillStyle = look.INK_2;
    pen.fillText(long, left + wide / 2, height / 2 + 0.5);
  }
}

/** A red upper edge: a try that failed, after which it was tried again. */
export function lost(pen: Pen, x: number, y: number, width: number, height: number) {
  pen.fillStyle = look.FAILED;
  pen.fillRect(x, y, width, height);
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
    const again = steps.some((o) => o.name === s.name && o.start! >= s.end! && o !== s);
    const told = again || failed.some((v) => v.start! >= s.start! && v.end! <= s.end!);
    pen.globalAlpha = head !== null && s.start! > head ? 0.3 : 1;
    const red = s.status === 'failed' && !told;
    pen.fillStyle = s.waits
      ? look.hatch(pen, red ? look.FAILED : look.DRY)
      : red
        ? look.FAILED
        : look.mix(look.GROUND, look.DRY, 0.6);
    const [left, wide] = [x(s.start!), Math.max(1.5, x(s.end!) - x(s.start!) - 1)];
    pen.fillRect(left, top + r * row, wide, row - 1);
    if (again && s.status === 'failed') lost(pen, left, top + r * row, wide, 3);
  }
  pen.globalAlpha = 1;
}
