import type { Tile } from '../graph/types.ts';
import { cut, type Pen } from '../canvas/paint.ts';
import * as look from '../canvas/look.ts';
import { neat } from './words.ts';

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
  const { part } = t;
  if (!part) return;
  const [left, room] = [inset - width / 2, width - 2 * inset];
  const small = Math.max(18, 11.1 * pixel);
  pen.textAlign = 'left';
  pen.textBaseline = 'middle';
  pen.fillStyle = look.fade(ink, 0.72);
  pen.font = `500 ${small}px ${look.FONT}`;
  pen.fillText(cut(pen, name, room), left, 47 - height / 2);
  const { step, shares = [], late } = part;
  if (!step) return;

  const base = height / 2 - 26;
  if (step.personal || step.restricted || !step.cells.length) {
    pen.fillText(step.personal ? 'Personal, left out' : step.restricted ? 'Hidden' : 'No rows', left, base);
    return;
  }
  const { cells } = step;
  const numbers = cells.every((c) => c.value && Number.isFinite(Number(c.value)));
  const [first] = cells;
  const big = Math.max(32, 15 * pixel);
  if (cells.length === 1 || !numbers) {
    pen.fillStyle = ink;
    pen.font = `600 ${big}px ${look.FONT}`;
    const text = cells.length > 1 ? `${cells.length} rows` : neat(first.value);
    const shown = cut(pen, text, room);
    pen.fillText(shown, left, base);
    if (first.check !== 'different' || cells.length > 1) return;
    // what it holds is no longer what its SQL gives
    const long = pen.measureText(shown).width;
    pen.fillRect(left - 3, base, long + 6, Math.max(3, 1.5 * pixel));
    const now = neat(first.now);
    if (long + 20 + pen.measureText(now).width < room) pen.fillText(now, left + long + 20, base);
    return;
  }
  // a part for every row, as wide as what it adds
  const total = cells.reduce((sum, c) => sum + Number(c.value), 0);
  pen.fillStyle = ink;
  pen.font = `600 ${Math.max(24, 13 * pixel)}px ${look.FONT}`;
  pen.fillText(neat(total.toFixed(decimals(first.value!))), left, base - 9);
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

const decimals = (text: string) => Math.min(6, text.split('.')[1]?.length ?? 0);
