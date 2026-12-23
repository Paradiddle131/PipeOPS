import type { Tile } from '../graph/types.ts';
import { cut, type Pen } from '../canvas/paint.ts';
import * as look from '../canvas/look.ts';
import { amountOf, isAmount, lengthsOf, neat, rowsOf, takenAs, type Length } from './words.ts';

interface Plate {
  width: number;
  height: number;
  /** Room from the edge to what is on it. */
  inset: number;
  ink: string;
  /** One pixel on the screen. */
  pixel: number;
}

/** Below the name of a column: its table and, when a number is followed, what was in it here. */
export function paintPart(pen: Pen, t: Tile, name: string, { width, height, inset, ink, pixel }: Plate) {
  const { part, takes } = t;
  const [left, room] = [inset - width / 2, width - 2 * inset];
  const small = Math.max(18, 11.1 * pixel);
  pen.textAlign = 'left';
  pen.textBaseline = 'middle';
  pen.fillStyle = look.fade(ink, 0.72);
  pen.font = `500 ${small}px ${look.FONT}`;
  if (!part) return pen.fillText(cut(pen, takenAs(takes!), room), left, 47 - height / 2);
  const { step, shares = [], late, beside } = part;
  const lengths = beside && !step?.personal && !step?.restricted && lengthsOf(part.column, beside);
  const both = lengths && !lengths[0].rows ? rowsOf(part) : '';
  const taken = both && pen.measureText(both).width + 10;
  pen.fillText(cut(pen, name, room - Number(taken)), left, 47 - height / 2);
  if (both) {
    pen.textAlign = 'right';
    pen.fillText(both, left + room, 47 - height / 2);
    pen.textAlign = 'left';
  }
  if (!step) return;
  if (lengths) return paintBoth(pen, lengths, { left, room, high: height, ink, pixel });

  const base = height / 2 - 26;
  if (step.personal || step.restricted || !step.cells.length) {
    pen.fillText(step.personal ? 'Personal, left out' : step.restricted ? 'Hidden' : 'No rows', left, base);
    return;
  }
  const { cells } = step;
  const [first] = cells;
  const { text, old } = amountOf(part)!;
  if (cells.length === 1 || !isAmount(step) || step.partly || beside) {
    pen.fillStyle = ink;
    pen.font = `600 ${Math.max(32, 15 * pixel)}px ${look.FONT}`;
    const shown = cut(pen, text, room);
    pen.fillText(shown, left, base);
    if (!old) return;
    // what it holds is no longer what its SQL gives
    const long = pen.measureText(shown).width;
    pen.fillRect(left - 3, base, long + 6, Math.max(3, 1.5 * pixel));
    const now = neat(first.now);
    if (long + 20 + pen.measureText(now).width < room) pen.fillText(now, left + long + 20, base);
    return;
  }
  // a part for every row, as wide as what it adds
  pen.fillStyle = ink;
  pen.font = `600 ${Math.max(24, 13 * pixel)}px ${look.FONT}`;
  pen.fillText(text, left, base - 9);
  pen.font = `500 ${small}px ${look.FONT}`;
  pen.textAlign = 'right';
  pen.fillStyle = look.fade(ink, 0.72);
  pen.fillText(`${cells.length} rows`, left + room, base - 9);
  const whole = shares.reduce((sum, s) => sum + s.size, 0) || 1;
  const gap = Math.min(3, room / shares.length / 3);
  const free = room - gap * (shares.length - 1);
  let at = left;
  pen.fillStyle = look.fade(ink, late ? 0.55 : 0.8);
  for (const { size } of shares) {
    const wide = (size / whole) * free;
    pen.fillRect(at, base + 8, Math.max(wide, 0.6 * pixel), 11);
    at += wide + gap;
  }
}

/** One bar for each day, both to the same scale. The open part was there and got no further. */
function paintBoth(
  pen: Pen,
  bars: Length[],
  { left, room, high, ink, pixel }: { left: number; room: number; high: number; ink: string; pixel: number },
) {
  const longest = Math.max(...bars.map((b) => b.size + b.stayed)) || 1;
  const wide = room * 0.56;
  pen.textBaseline = 'middle';
  bars.forEach(({ size, stayed, text }, i) => {
    const y = high / 2 - (i ? 21 : 49);
    pen.fillStyle = look.fade(ink, i ? 0.42 : 0.88);
    const solid = (size / longest) * wide;
    pen.fillRect(left, y - 7, Math.max(solid, 1.5 * pixel), 14);
    if (stayed) {
      const line = Math.max(1.5, 1.2 * pixel);
      pen.strokeStyle = pen.fillStyle;
      pen.lineWidth = line;
      const long = Math.max((stayed / longest) * wide, 3 * line);
      pen.strokeRect(left + solid + 2 + line / 2, y - 7 + line / 2, long - line, 14 - line);
    }
    pen.fillStyle = look.fade(ink, i ? 0.72 : 1);
    pen.textAlign = 'right';
    pen.font = `${i ? 500 : 600} ${Math.max(22, 12.5 * pixel)}px ${look.FONT}`;
    pen.fillText(cut(pen, text, room - wide - 10), left + room, y + 1);
  });
}
