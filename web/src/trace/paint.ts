import { NAME, SLIM, type Box } from '../canvas/layout.ts';
import * as look from '../canvas/look.ts';
import { cut, isLive, line, onScreen, type Pen, type Scene } from '../canvas/paint.ts';
import type { Status, Tile } from '../graph/types.ts';
import { LEAST, PAD, type Bar, type Frame, type Piece, type TimePicture } from './timeline.ts';
import type { Run, State, Visit } from './types.ts';
import { paintWall } from './wall.ts';

/** One run shown on the map, up to a moment when someone drags through it. */
export interface OnMap {
  run: Run;
  /** Tables that decided how long the run took. */
  slow: ReadonlySet<string>;
  head: number | null;
}

const hueOf = (t: Tile, state: State = t.status as State) =>
  state === 'failed' ? look.FAILED : t.kind === 'step' ? look.DRY_INK : look.HUE[t.stage];

/** What a tile looks like while a run is on the map. */
export interface Mark {
  /** The run had nothing to do with it. */
  absent: boolean;
  status: Status;
  /** How far its work had come, 0 to 1. */
  share: number;
  visit?: Visit;
}

export function markOf({ run, head }: OnMap, t: Tile): Mark {
  if (t.more) {
    const visits = t.more.keys.map((k) => run.visits.get(k)).filter((v) => !!v);
    const failed = visits.some((v) => v.status === 'failed' && (head === null || v.end! <= head));
    const share = head === null || visits.some((v) => v.start !== undefined && v.start <= head) ? 1 : 0;
    return { absent: !visits.length, status: failed ? 'failed' : 'ok', share };
  }
  const visit = run.visits.get(t.key);
  if (!visit) return { absent: true, status: 'unknown', share: 0 };
  const { start, end = run.end, status } = visit;
  if (start === undefined) return { absent: false, status: 'blocked', share: 0, visit };
  const share = head === null ? 1 : Math.max(0, Math.min(1, (head - start) / Math.max(1, end - start)));
  return { absent: false, status: status === 'failed' && share === 1 ? 'failed' : 'ok', share, visit };
}

/** A notch in the lower edge of a plate. The plate is the whole run from left to right, the notch when this table was worked on. */
export function notch(pen: Pen, { run }: OnMap, visit: Visit, { width, height }: Box, hue: string) {
  const at = (ms: number) => ((ms - run.start) / Math.max(1, run.end - run.start) - 0.5) * width;
  const left = Math.min(at(visit.start!), width / 2 - 9);
  pen.fillStyle = look.mix(look.GROUND, hue, 0.62);
  pen.fillRect(-width / 2, height / 2 - 7, width, 7);
  pen.fillStyle = look.GROUND;
  pen.fillRect(left, height / 2 - 7, Math.max(9, at(visit.end!) - at(visit.start!)), 7);
}

/** What still runs has no end yet, so its bar runs out instead of stopping. */
export function unfinished(pen: Pen, left: number, right: number, y: number, height: number) {
  const out = pen.createLinearGradient(left, 0, right, 0);
  out.addColorStop(0.3, look.fade(look.GROUND, 0));
  out.addColorStop(1, look.GROUND);
  pen.fillStyle = out;
  pen.fillRect(left, y - height / 2, right - left, height);
}

/** A run along time: tasks as frames, tables as bars with their names, and what waited for what. */
export function paintTime(pen: Pen, scene: Scene) {
  const { camera, view, boxes, density } = scene;
  const picture = scene.picture as TimePicture;
  const { trace } = picture;
  const x = (ms: number) => picture.x(ms, scene.stretch);
  const pixel = 1 / camera.zoom;
  pen.globalAlpha = scene.arrival;
  for (const f of picture.frames) if (f.span) frame(pen, scene, f, x);
  ribbons(pen, scene, picture, x);
  for (const { from, frame: f } of picture.joins) {
    const [span, a] = [picture.frames[f].span!, picture.bars[from]];
    if (span.start === undefined) continue;
    const slow = trace.slow.has(span.id) && (trace.slow.has(a.span?.id ?? '') || view.tiles[from].more);
    pen.globalAlpha = scene.arrival * (scene.lit ? 0.1 : slow ? 0.9 : 0.35);
    pen.strokeStyle = hueOf(view.tiles[from]);
    curve(
      pen,
      x(a.end),
      boxes[from].y,
      x(span.start),
      picture.frames[f].y + 22,
      Math.max(slow ? 3 : 1.4, 0) * pixel,
    );
  }
  pen.globalAlpha = 1;
  for (const t of view.tiles) {
    const box = boxes[t.index];
    if (!onScreen(scene, box)) continue;
    if (t.more) fold(pen, scene, picture, t, box);
    else bar(pen, scene, picture.bars[t.index], t, box, x);
  }
  if (scene.head !== null) {
    pen.fillStyle = look.INK;
    pen.fillRect(
      x(scene.head) - pixel,
      (scene.top - AXIS - camera.y) * pixel,
      2 * pixel,
      scene.height * pixel,
    );
  }
  axis(pen, scene, picture);
  pen.setTransform(density, 0, 0, density, 0, 0);
}

function frame(
  pen: Pen,
  { camera, width }: Scene,
  { span, y, height, first }: Frame,
  x: (ms: number) => number,
) {
  if (span!.start === undefined) return;
  const pixel = 1 / camera.zoom;
  const [left, right] = [x(span!.start), x(span!.end!)];
  pen.fillStyle = look.PANEL;
  pen.beginPath();
  pen.roundRect(left, y, Math.max(right - left, 24), height, 14);
  pen.fill();
  const failed = span!.status === 'failed';
  pen.font = `600 ${Math.max(NAME, 14 * pixel)}px ${look.FONT}`;
  // the name stays on the screen while any of the task does
  const last = (width - 8 - camera.x) * pixel - pen.measureText(span!.name).width;
  const from = Math.max(Math.min(left + 12, last), (14 - camera.x) * pixel);
  pen.textAlign = 'left';
  pen.textBaseline = 'middle';
  pen.fillStyle = failed ? look.FAILED_TEXT : look.INK_2;
  pen.fillText(span!.name, from, y + 22);
  // a line from its name to the first table shows how long it took to get going
  const line = from + pen.measureText(span!.name).width + 12;
  if (x(first) > line) pen.fillRect(line, y + 21, x(first) - line, Math.max(2, pixel));
}

/** From the end of one bar to the start of the next. The ones that decided how long the run took are thick. */
function ribbons(pen: Pen, scene: Scene, { bars, trace }: TimePicture, x: (ms: number) => number) {
  const { view, boxes, hovered, selected, camera, lit } = scene;
  for (const l of view.links) {
    const [from, to] = [view.tiles[l.from], view.tiles[l.to]];
    const [a, b] = [bars[l.from], bars[l.to]];
    const near = [l.from, l.to].some((i) => i === hovered || i === selected);
    // what never started has no place in time, so nothing leads there until someone points at it
    if (!near && [a, b].some((end) => end.span && end.span.start === undefined)) continue;
    const slow = !!a.span && !!b.span && trace.slow.has(a.span.id) && trace.slow.has(b.span.id);
    const live = isLive(scene, l.from) && isLive(scene, l.to);
    pen.globalAlpha = scene.arrival * (near ? 1 : !live ? 0.05 : lit ? 0.8 : slow ? 0.9 : 0.2);
    const [ax, bx] = [Math.max(x(a.end), x(a.start) + LEAST), x(b.start)];
    const [ay, by] = [boxes[l.from].y, boxes[l.to].y];
    pen.strokeStyle = !l.share ? look.DRY : look.mix(hueOf(from), hueOf(to));
    const thick = Math.max((slow ? 3 : near ? 2 : 1) / camera.zoom, 2);
    if (b.span && b.span.start === undefined) {
      drop(
        pen,
        a.span?.start === undefined ? boxes[l.from].x : (x(a.start) + ax) / 2,
        ay,
        boxes[l.to],
        thick,
      );
      continue;
    }
    curve(pen, ax, ay, bx, by, thick);
  }
}

function curve(pen: Pen, ax: number, ay: number, bx: number, by: number, width: number) {
  const bend = Math.max(24, Math.min(160, Math.abs(bx - ax) / 2));
  pen.lineWidth = Math.max(width, 2);
  pen.beginPath();
  pen.moveTo(ax, ay);
  pen.bezierCurveTo(ax + bend, ay, bx - bend, by, bx, by);
  pen.stroke();
}

/** Down to a table that never started, which stands below the bars. */
function drop(pen: Pen, x: number, y: number, to: Box, width: number) {
  const top = to.y - to.height / 2;
  const bend = Math.max(12, (top - y) / 2);
  pen.lineWidth = width;
  pen.beginPath();
  pen.moveTo(x, y + SLIM / 2);
  pen.bezierCurveTo(x, y + bend, to.x, top - bend, to.x, top);
  pen.stroke();
}

function bar(pen: Pen, scene: Scene, b: Bar, t: Tile, box: Box, x: (ms: number) => number) {
  const { selected, hovered, camera } = scene;
  const span = b.span!;
  const hue = hueOf(t);
  const pixel = 1 / camera.zoom;
  const alpha = isLive(scene, t.index) ? 1 : 0.15;
  const [top, left] = [box.y - SLIM / 2, x(b.start)];
  const right = Math.max(x(b.end), left + LEAST);
  const ran = span.start !== undefined;
  const inside = ran && right - left >= b.name + PAD;
  const body = new Path2D();
  if (ran) body.roundRect(left, top, right - left, SLIM, Math.min(8, (right - left) / 2.5));
  else body.roundRect(box.x - box.width / 2, top, box.width, SLIM, 8);
  pen.globalAlpha = alpha;

  if (!ran) {
    pen.fillStyle = look.GROUND;
    pen.fill(body);
    pen.strokeStyle = look.DRY_INK;
    pen.lineWidth = Math.max(1.6, pixel);
    pen.stroke(body);
  } else {
    if (b.from < b.start) {
      pen.fillStyle = look.fade(hue, 0.45);
      pen.fillRect(x(b.from), box.y - 2, left - x(b.from), 4);
    }
    pen.save();
    pen.fillStyle = look.GROUND;
    pen.fill(body);
    pen.clip(body);
    pen.fillStyle = hue;
    // attempts that failed are red, and the pause before the next try is empty
    const tries = span.children.filter((c) => c.kind === 'attempt' && c.start !== undefined);
    if (tries.length)
      for (const a of tries) {
        pen.fillStyle = a.status === 'failed' ? look.FAILED : hue;
        pen.fillRect(x(a.start!), top, Math.max(x(a.end!) - x(a.start!), pixel), SLIM);
      }
    else pen.fillRect(left, top, right - left, SLIM);
    if (span.status === 'running') unfinished(pen, left, right, box.y, SLIM);
    pen.restore();
  }
  if (t.index === selected || t.index === hovered) {
    pen.globalAlpha = t.index === selected ? 1 : 0.6;
    pen.strokeStyle = look.INK;
    pen.lineWidth = Math.max(3.5, 2.2 * pixel);
    pen.stroke(body);
    pen.globalAlpha = alpha;
  }
  pen.font = `600 ${NAME}px ${look.FONT}`;
  pen.textAlign = 'left';
  pen.textBaseline = 'middle';
  const text = cut(pen, t.label, b.name + 6);
  const on = ran && inside;
  pen.fillStyle = on ? look.GROUND : ran ? look.mix(look.INK, hue, 0.25) : look.INK_2;
  if (on || !ran) {
    // a long bar keeps its name on screen while time is stretched
    const edge = Math.max(left, Math.min((12 - camera.x) * pixel, right - b.name - PAD));
    const from = (ran ? edge : box.x - box.width / 2) + 10;
    line(pen, look.iconOf(t), from, box.y - 11, 22 / 24, on ? look.GROUND : look.DRY_INK);
    pen.fillText(text, from + 29, box.y + 1.5);
  } else {
    const wide = pen.measureText(text).width;
    const from = b.before ? left - 8 - wide : right + 8;
    // ribbons pass behind a name
    pen.globalAlpha = alpha * 0.72;
    pen.fillStyle = look.PANEL;
    pen.fillRect(from - 3, top + 4, wide + 6, SLIM - 8);
    pen.globalAlpha = alpha;
    pen.fillStyle = look.mix(look.INK, hue, 0.25);
    pen.fillText(text, from, box.y + 1.5);
  }
}

/** The tables without room for a bar, as a small picture of when they ran. */
function fold(pen: Pen, scene: Scene, { trace, bars }: TimePicture, t: Tile, box: Box) {
  const { hovered, stretch, camera } = scene;
  const { x } = scene.picture as TimePicture;
  const { start, end } = bars[t.index];
  const [left, wide] = [box.x - box.width / 2, box.width];
  const [top, pixel] = [box.y - SLIM / 2, 1 / camera.zoom];
  const pieces = t.more!.keys.map((key): Piece => {
    const visit = trace.run.visits.get(key);
    if (visit) return visit;
    const span = trace.byId.get(key.split('#')[1])!;
    return { ...span, node: span.checks[0] ?? span.writes[0] };
  });
  pen.globalAlpha = 1;
  pen.fillStyle = look.GROUND;
  pen.beginPath();
  pen.roundRect(left, top, wide, SLIM, 8);
  pen.fill();
  pen.strokeStyle = t.index === hovered ? look.INK : look.DRY_INK;
  pen.lineWidth = Math.max(1.6, pixel);
  pen.stroke();
  const text = t.label;
  pen.font = `600 ${NAME}px ${look.FONT}`;
  pen.textAlign = 'left';
  pen.textBaseline = 'middle';
  const from = Math.max(left, Math.min((12 - camera.x) * pixel, left + wide - 150)) + 12;
  const label = from + pen.measureText(text).width + 14;
  pen.save();
  pen.beginPath();
  pen.rect(label, top, left + wide - label - 8, SLIM);
  pen.clip();
  pen.translate(left, top + 6);
  paintWall(
    pen,
    pieces,
    { from: start, to: end },
    x(end, stretch) - x(start, stretch),
    SLIM - 12,
    scene.stageOf,
  );
  pen.restore();
  pen.fillStyle = look.INK;
  pen.fillText(text, from, box.y + 1.5);
}

/** The axis sits this far above the first row. */
const AXIS = 18;
const STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 21600, 43200, 86400];
const time = (options: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat('en-GB', options);
const MINUTES = time({ hour: '2-digit', minute: '2-digit' });
const SECONDS = time({ hour: '2-digit', minute: '2-digit', second: '2-digit' });

function axis(pen: Pen, { camera, width, stretch, top: room }: Scene, { from, x, trace }: TimePicture) {
  const pixel = 1 / camera.zoom;
  const perSecond = (x(from + 1000, 1) - x(from, 1)) * stretch * camera.zoom;
  const step = (STEPS.find((s) => s * perSecond > 76) ?? 86400) * 1000;
  const place = (ms: number) => x(ms, stretch) * camera.zoom + camera.x;
  const format = step < 60_000 ? SECONDS : MINUTES;
  // bars slide under the axis when a tall run is dragged up
  const top = -camera.y * pixel;
  const base = top + (room - AXIS) * pixel;
  pen.fillStyle = look.GROUND;
  pen.fillRect(-camera.x * pixel, top, width * pixel, base - top + 4 * pixel);
  pen.font = `500 ${12.5 * pixel}px ${look.FONT}`;
  pen.textAlign = 'center';
  pen.textBaseline = 'alphabetic';
  pen.fillStyle = look.INK_2;
  for (let ms = Math.ceil(from / step) * step; ms <= trace.run.end; ms += step) {
    const on = place(ms);
    if (on < 28 || on > width - 28) continue;
    pen.fillText(format.format(ms), (on - camera.x) * pixel, base - 6 * pixel);
    pen.fillRect((on - camera.x) * pixel - pixel / 2, base, pixel, 4 * pixel);
  }
}
