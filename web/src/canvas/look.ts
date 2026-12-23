import { STAGES, type Stage } from '../graph/types.ts';

export { outline, plate } from '../design/shapes';
export * from './icons.ts';

/**
 * What the painted canvas needs from the look: the tokens of src/design/tokens.css, and an icon as a path.
 * Shapes come from src/design/shapes.ts, so a new look there changes the canvas too.
 */
const css = getComputedStyle(document.documentElement);
const token = (name: string) => css.getPropertyValue(`--${name}`).trim();

export const GROUND = token('ground');
export const DOT = token('ground-dot');
export const PANEL = token('panel');
export const INK = token('ink');
export const INK_2 = token('ink-2');
export const FAILED = token('failed');
export const FAILED_TEXT = token('failed-text');
export const DRY = token('dry');
export const DRY_INK = token('dry-ink');
export const FONT = token('font');
export const HUE = Object.fromEntries(STAGES.map((s) => [s, token(s)])) as Record<Stage, string>;

const channels = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
export const fade = (hex: string, alpha: number) => `rgba(${channels(hex).join(',')},${alpha})`;
export function mix(a: string, b: string, t = 0.5): string {
  const to = channels(b);
  return `rgb(${channels(a)
    .map((v, i) => Math.round(v + (to[i] - v) * t))
    .join(',')})`;
}

const hatches = new Map<string, CanvasPattern>();
/** Diagonal lines, for time in which nothing was done. */
export function hatch(pen: CanvasRenderingContext2D, colour: string): CanvasPattern {
  const known = hatches.get(colour);
  if (known) return known;
  const [size, sharp] = [9, 4];
  const tile = Object.assign(document.createElement('canvas'), { width: size * sharp, height: size * sharp });
  const lines = tile.getContext('2d')!;
  lines.scale(sharp, sharp);
  lines.strokeStyle = colour;
  lines.lineWidth = 2;
  for (const x of [-size, 0, size]) lines.stroke(new Path2D(`M${x - 1} ${size + 1}L${x + size + 1} -1`));
  const pattern = pen.createPattern(tile, 'repeat')!;
  pattern.setTransform(new DOMMatrix().scale(1 / sharp));
  hatches.set(colour, pattern);
  return pattern;
}
