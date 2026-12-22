import type { Link, Tile, View } from '../graph/types.ts';
import type { Box, Picture } from './layout.ts';
import * as look from './look.ts';

export interface Camera {
  x: number;
  y: number;
  zoom: number;
}
/** Everything needed to paint one moment. */
export interface Scene {
  view: View;
  picture: Picture;
  /** Where the tiles are right now, which differs from the picture while one view turns into the next. */
  boxes: Box[];
  camera: Camera;
  width: number;
  height: number;
  density: number;
  selected: number | null;
  hovered: number | null;
  /** Tiles on the selected path. Null lights everything. */
  lit: Set<number> | null;
  /** Tiles that pass the filter. Null passes everything. */
  hits: Set<number> | null;
  /** Fades the frame around the tiles in while a view opens, 0 to 1. */
  arrival: number;
}
type Curve = [number, number, number, number, number, number, number, number];
type Pen = CanvasRenderingContext2D;

/** Over this many links, ribbons get one flat colour instead of a gradient each. */
const RICH = 600;

const paths = new Map<string, Path2D>();
function shape(d: string): Path2D {
  let p = paths.get(d);
  if (!p) paths.set(d, (p = new Path2D(d)));
  return p;
}
/** No text gets smaller than this on screen, in pixels. */
const SMALLEST = 11.2;
const CROSS = 'M-4.5-4.5 4.5 4.5M4.5-4.5-4.5 4.5';
const CLOCK = 'M0-6v6l4 3';
const LOCK = 'M-4.5-1h9v6h-9z M-2.7-1v-2.5a2.7 2.7 0 0 1 5.4 0V-1';

const isLive = ({ lit, hits }: Scene, i: number) => (!lit || lit.has(i)) && (!hits || hits.has(i));
const isDry = (t: Tile) => t.status === 'blocked' || t.status === 'unknown';

function curveOf(l: Link, boxes: Box[], { ports, vertical }: Picture): Curve {
  const [a, b, port] = [boxes[l.from], boxes[l.to], ports[l.index]];
  const [ax, ay, bx, by] = vertical
    ? [a.y + a.size / 2 - 3, a.x + port.from, b.y - b.size / 2 + 3, b.x + port.to]
    : [a.x + a.size / 2 - 3, a.y + port.from, b.x - b.size / 2 + 3, b.y + port.to];
  const bend = Math.max(Math.abs(bx - ax) / 2, bx < ax ? 60 : 0);
  return vertical
    ? [ay, ax, ay, ax + bend, by, bx - bend, by, bx]
    : [ax, ay, ax + bend, ay, bx - bend, by, bx, by];
}

/** Ground, ribbons, tiles and names. Painted again only when something changes, so nothing moves on its own. */
export function paint(pen: Pen, scene: Scene): void {
  const { camera, density, width, height } = scene;
  pen.setTransform(density, 0, 0, density, 0, 0);
  pen.fillStyle = look.GROUND;
  pen.fillRect(0, 0, width, height);
  dots(pen, camera, width, height);
  pen.setTransform(
    camera.zoom * density,
    0,
    0,
    camera.zoom * density,
    camera.x * density,
    camera.y * density,
  );
  ribbons(pen, scene, scene.view.links);
  bands(pen, scene);
  const { hovered } = scene;
  if (hovered !== null)
    ribbons(
      pen,
      scene,
      scene.view.links.filter((l) => l.from === hovered || l.to === hovered),
    );
  const seen = scene.view.tiles.filter((t) => onScreen(scene, scene.boxes[t.index]));
  for (const t of seen) tile(pen, scene, t);
  breaks(pen, scene, seen);
  pen.globalAlpha = 1;
  pen.setTransform(density, 0, 0, density, 0, 0);
  names(pen, scene);
}

/** One tinted band per stage. Between lanes it also quiets the ribbons that pass behind tables of others. */
function bands(pen: Pen, { picture, camera, view, lit, arrival }: Scene) {
  for (const r of picture.regions) {
    pen.beginPath();
    pen.roundRect(r.x, r.y, r.width, r.height, Math.min(60, 22 / camera.zoom));
    if (view.kind === 'lanes' && !lit) {
      pen.fillStyle = look.fade(look.GROUND, 0.72);
      pen.fill();
    }
    pen.fillStyle = look.fade(look.HUE[r.stage], 0.075 * arrival);
    pen.fill();
  }
}

function onScreen({ camera, width, height }: Scene, b: Box): boolean {
  const reach = b.size + 40 / camera.zoom;
  const [x, y] = [b.x * camera.zoom + camera.x, b.y * camera.zoom + camera.y];
  const margin = reach * camera.zoom;
  return x > -margin && x < width + margin && y > -margin && y < height + margin;
}

function dots(pen: Pen, { x, y, zoom }: Camera, width: number, height: number) {
  const step = 44 * zoom * 2 ** Math.max(0, Math.ceil(Math.log2(20 / (44 * zoom))));
  pen.fillStyle = look.DOT;
  for (let a = ((x % step) + step) % step; a < width; a += step)
    for (let b = ((y % step) + step) % step; b < height; b += step) pen.fillRect(a, b, 1.6, 1.6);
}

function ribbons(pen: Pen, scene: Scene, links: Link[]) {
  const { view, boxes, picture, camera, lit, hovered } = scene;
  const rich = view.links.length <= RICH;
  const near = (l: Link) => l.from === hovered || l.to === hovered;
  for (const l of links) {
    const [a, b] = [boxes[l.from], boxes[l.to]];
    const [from, to] = [view.tiles[l.from], view.tiles[l.to]];
    const live = near(l) || (isLive(scene, l.from) && isLive(scene, l.to));
    const side = view.kind === 'lanes' && from.domain !== to.domain;
    const width = Math.max(
      picture.ports[l.index].width * (from.stage === to.stage ? 0.6 : 1),
      1.1 / camera.zoom,
    );
    const curve = curveOf(l, boxes, picture);
    const line = new Path2D();
    line.moveTo(curve[0], curve[1]);
    line.bezierCurveTo(curve[2], curve[3], curve[4], curve[5], curve[6], curve[7]);
    pen.setLineDash(l.restricted ? [width * 1.5 + 4, width + 4] : []);
    // a dry bed under the part that no longer carries fresh data
    if (l.share < 1) {
      pen.globalAlpha = !live ? 0.08 : near(l) || lit ? 0.95 : side ? 0.3 : 0.6;
      pen.strokeStyle = look.DRY;
      pen.lineWidth = width;
      pen.stroke(line);
      pen.strokeStyle = look.GROUND;
      pen.lineWidth = Math.max(width - 2.4 / Math.max(camera.zoom, 0.5), width * 0.35);
      pen.stroke(line);
    }
    if (!l.share) continue;
    const end = to.status === 'failed' ? look.FAILED : look.HUE[to.stage];
    if (rich) {
      const flow = picture.vertical
        ? pen.createLinearGradient(0, a.y, 0, b.y)
        : pen.createLinearGradient(a.x, 0, b.x, 0);
      flow.addColorStop(0.1, look.HUE[from.stage]);
      flow.addColorStop(0.9, end);
      pen.strokeStyle = flow;
    } else pen.strokeStyle = look.mix(look.HUE[from.stage], end);
    pen.globalAlpha = !live ? 0.05 : near(l) ? 1 : lit ? 0.85 : side ? 0.2 : 0.5;
    pen.lineWidth = Math.max(width * l.share, 1 / camera.zoom);
    pen.stroke(line);
  }
  pen.setLineDash([]);
  pen.globalAlpha = 1;
}

let halo: HTMLCanvasElement | undefined;
/** The red light behind a failure, painted once and reused. */
function redLight(): HTMLCanvasElement {
  if (halo) return halo;
  halo = document.createElement('canvas');
  halo.width = halo.height = 128;
  const pen = halo.getContext('2d')!;
  const light = pen.createRadialGradient(64, 64, 0, 64, 64, 64);
  light.addColorStop(0, look.fade(look.FAILED, 0.8));
  light.addColorStop(0.35, look.fade(look.FAILED, 0.26));
  light.addColorStop(1, look.fade(look.FAILED, 0));
  pen.fillStyle = light;
  pen.fillRect(0, 0, 128, 128);
  return halo;
}

/** Tiles are drawn on an 84 by 84 box, and gain detail as they get larger on screen. */
function tile(pen: Pen, scene: Scene, t: Tile) {
  const { camera, selected, lit } = scene;
  const box = scene.boxes[t.index];
  const live = isLive(scene, t.index);
  const onscreen = box.size * camera.zoom;
  const failed = t.status === 'failed';
  pen.globalAlpha = !live ? 0.13 : t.guest && !lit ? 0.42 : 1;
  if (failed && live) {
    const r = Math.max(box.size * 1.7, 34 / camera.zoom);
    pen.drawImage(redLight(), box.x - r, box.y - r, 2 * r, 2 * r);
  }
  const scale = box.size / 76;
  const pixel = 1 / (camera.zoom * scale);
  const body = shape(look.outline(t.stage));
  pen.save();
  pen.translate(box.x, box.y);
  pen.scale(scale, scale);
  pen.translate(-42, -42);
  if (t.more) moreBody(pen, t, body, pixel);
  else tableBody(pen, t, body, onscreen, pixel);
  if (onscreen > 34 && t.tests) testRing(pen, t, body);
  if (onscreen > 26) {
    if (failed || t.more?.statuses.has('failed')) badge(pen, 75, 9, look.FAILED, CROSS);
    else if (t.status === 'stale') badge(pen, 75, 9, look.INK, CLOCK);
    if (t.guarded) badge(pen, 10, 10, look.INK, LOCK);
  }
  if (t.index === selected || t.index === scene.hovered) {
    around(pen, 1.34);
    pen.globalAlpha = t.index === selected ? 1 : 0.5;
    pen.strokeStyle = look.INK;
    pen.lineWidth = Math.max(3, 2.2 * pixel);
    pen.stroke(body);
  }
  pen.restore();
}

function around(pen: Pen, scale: number) {
  pen.translate(42, 42);
  pen.scale(scale, scale);
  pen.translate(-42, -42);
}

function icon(pen: Pen, t: Tile, x: number, y: number, scale: number, colour: string) {
  const { path, solid } = look.iconOf(t);
  pen.save();
  pen.translate(x, y);
  pen.scale(scale, scale);
  pen.fillStyle = pen.strokeStyle = colour;
  pen.lineWidth = 1.9;
  pen.lineCap = pen.lineJoin = 'round';
  if (solid) pen.fill(shape(path));
  else pen.stroke(shape(path));
  pen.restore();
}

/** "+23" on a hollow stack: more tables that open with a tap. A minus once they are all shown. */
function moreBody(pen: Pen, t: Tile, body: Path2D, pixel: number) {
  const hue = look.HUE[t.stage];
  const count = t.more!.keys.length;
  pen.lineWidth = 2.5;
  pen.strokeStyle = hue;
  for (const shift of count ? [9, 0] : [0]) {
    pen.save();
    pen.translate(shift, shift);
    pen.fillStyle = look.mix(look.GROUND, hue, shift ? 0.3 : 0.14);
    pen.fill(body);
    pen.stroke(body);
    pen.restore();
  }
  pen.font = `600 ${Math.max(count > 99 ? 27 : 34, SMALLEST * pixel)}px ${look.FONT}`;
  pen.textAlign = 'center';
  pen.textBaseline = 'middle';
  pen.fillStyle = look.INK;
  const label = count ? `+${count}` : '−';
  // on a small tile the number matters more than the plus
  pen.fillText(pen.measureText(label).width > 76 ? String(count) : label, 42, 44);
}

function tableBody(pen: Pen, t: Tile, body: Path2D, onscreen: number, pixel: number) {
  const failed = t.status === 'failed';
  const hue = failed ? look.FAILED : look.HUE[t.stage];
  const dry = isDry(t);
  if (dry) {
    pen.fillStyle = t.seen ? look.mix(look.GROUND, hue, 0.5) : look.GROUND;
    pen.fill(body);
    pen.strokeStyle = t.status === 'blocked' ? look.DRY_INK : look.fade(hue, 0.75);
    pen.lineWidth = Math.max(2.5, 1.1 * pixel);
    if (t.status === 'unknown' && onscreen > 14) pen.setLineDash([5, 6]);
    pen.stroke(body);
    pen.setLineDash([]);
  } else {
    pen.fillStyle = hue;
    pen.fill(body);
  }
  if (t.status === 'stale' && onscreen <= 26) {
    pen.strokeStyle = look.INK;
    pen.lineWidth = 1.5 * pixel;
    pen.stroke(body);
  }
  if (onscreen <= 15) return;
  const ink = t.seen ? look.INK : dry ? look.DRY_INK : look.GROUND;
  const bars = onscreen > 46 && t.runs.length > 1;
  if (!bars) return icon(pen, t, 22, 22, 1.67, ink);
  if (!dry) {
    pen.save();
    pen.clip(body);
    pen.fillStyle = 'rgba(0,0,0,.16)';
    pen.fillRect(0, 56, 84, 28);
    pen.restore();
  }
  icon(pen, t, 25, 14, 1.42, ink);
  const runs = t.runs.slice(-7);
  const tallest = Math.max(...runs.map((r) => r.size)) || 1;
  const left = 42 - (runs.length * 5.6) / 2;
  runs.forEach((run, i) => {
    const height = 2 + (14 * run.size) / tallest;
    const last = i === runs.length - 1;
    pen.fillStyle =
      run.state !== 'ok' && !failed
        ? look.FAILED
        : dry
          ? look.DRY_INK
          : look.fade(look.GROUND, last ? 1 : 0.55);
    pen.fillRect(left + i * 5.6, 76 - height, 4, height);
  });
}

/** One dash per test around the tile, red where it failed. */
function testRing(pen: Pen, t: Tile, body: Path2D) {
  const count = Math.min(t.tests, 12);
  const step = look.around(t.stage) / count;
  const dash = [step * 0.62, step * 0.38];
  pen.save();
  around(pen, 1.17);
  pen.lineWidth = 3.6;
  pen.lineCap = 'round';
  pen.strokeStyle = look.fade(isDry(t) ? look.DRY_INK : look.HUE[t.stage], 0.8);
  pen.setLineDash(dash);
  pen.stroke(body);
  const failed = Math.min(count, t.failedTests);
  if (failed) {
    pen.strokeStyle = look.FAILED;
    pen.setLineDash([...Array.from({ length: failed }, () => dash).flat(), 0, look.around(t.stage)]);
    pen.stroke(body);
  }
  pen.setLineDash([]);
  pen.restore();
}

function badge(pen: Pen, x: number, y: number, colour: string, mark: string) {
  for (const [radius, fill] of [
    [16, look.GROUND],
    [12.5, colour],
  ] as const) {
    pen.fillStyle = fill;
    pen.beginPath();
    pen.arc(x, y, radius, 0, 7);
    pen.fill();
  }
  pen.save();
  pen.translate(x, y);
  pen.strokeStyle = look.GROUND;
  pen.lineWidth = 2.6;
  pen.lineCap = pen.lineJoin = 'round';
  pen.stroke(shape(mark));
  pen.restore();
}

type Area = [number, number, number, number];
/** How much two areas share, in square pixels. */
const shared = (a: Area, b: Area) =>
  Math.max(0, Math.min(a[2], b[2]) - Math.max(a[0], b[0])) *
  Math.max(0, Math.min(a[3], b[3]) - Math.max(a[1], b[1]));

/**
 * Names keep a readable size at every zoom. A name goes below its tile. Where rows are packed it goes above if that covers
 * less, and side by side in a row it steps down under its neighbour. Where there is still no room, the less important
 * one is left out.
 */
function names(pen: Pen, scene: Scene) {
  const { view, boxes, camera, selected, lit, width: wide } = scene;
  const all =
    view.kind === 'follow' || (view.tiles.length <= 40 && view.kind === 'tables') || camera.zoom > 0.72;
  const near = new Set(
    selected === null ? [] : [selected, ...view.tiles[selected].in, ...view.tiles[selected].out],
  );
  // every tile takes part, on screen or not, so that no name comes or goes while you drag
  const wanted = view.tiles.filter((t) => {
    if (t.more || !isLive(scene, t.index)) return false;
    return all || t.status === 'failed' || near.has(t.index) || (!!lit && lit.size < 20);
  });
  const rows = all && scene.picture.vertical;
  wanted.sort(
    (a, b) =>
      (rows ? boxes[a.index].x - boxes[b.index].x : 0) ||
      Number(b.index === selected) - Number(a.index === selected) ||
      Number(b.status === 'failed') - Number(a.status === 'failed') ||
      b.out.length - a.out.length,
  );
  pen.textAlign = 'center';
  pen.textBaseline = 'top';
  const taken: Area[] = [];
  const tiles = view.tiles
    .filter((t) => isLive(scene, t.index))
    .map((t): Area => {
      const { x, y, size } = boxes[t.index];
      const [left, top, half] = [
        x * camera.zoom + camera.x,
        y * camera.zoom + camera.y,
        (size * camera.zoom) / 2,
      ];
      return [left - half, top - half, left + half, top + half];
    });
  for (const t of wanted) {
    const box = boxes[t.index];
    const size = Math.min(17, Math.max(13, 14 * camera.zoom));
    const middle = box.x * camera.zoom + camera.x;
    const centre = box.y * camera.zoom + camera.y;
    const reach = box.size * 0.62 * camera.zoom + 5;
    pen.font = `600 ${size}px ${look.FONT}`;
    const room = rows ? 116 : Math.max(96, 128 * camera.zoom);
    const lines = wrap(pen, t.label, room, rows ? 1 : 2);
    const width = Math.max(...lines.map((line) => pen.measureText(line).width));
    const high = lines.length * size * 1.1;
    // a name at the edge of the window moves in as long as its tile is in view
    const edge = width / 2 + 4;
    const x = middle > 0 && middle < wide ? Math.max(edge, Math.min(wide - edge, middle)) : middle;
    const at = (y: number): Area => [x - width / 2 - 2, y, x + width / 2 + 2, y + high];
    const places = [at(centre + reach)];
    if (view.kind === 'lanes') places.push(at(centre - reach - high));
    if (rows) {
      const above = taken.filter((o) => shared(places[0], o)).map((o) => o[3]);
      const lower = at(Math.max(...above) + 1);
      if (above.length && !tiles.some((o) => shared(lower, o))) places.push(lower);
    }
    const free = places.filter((area) => !taken.some((o) => shared(area, o)));
    if (!free.length) continue;
    const covered = free.map((area) => tiles.reduce((sum, o) => sum + shared(area, o), 0));
    const least = Math.min(...covered);
    const matters = t.index === selected || t.status === 'failed';
    if (view.kind === 'lanes' && least > 0 && !matters) continue;
    const area = free[covered.indexOf(least)];
    const y = area[1];
    taken.push(area);
    pen.fillStyle = t.status === 'failed' ? look.FAILED_TEXT : look.INK;
    lines.forEach((line, i) => outlined(pen, line, x, y + i * size * 1.1));
  }
}

function outlined(pen: Pen, text: string, x: number, y: number) {
  pen.strokeStyle = look.GROUND;
  pen.lineWidth = 5;
  pen.lineJoin = 'round';
  pen.strokeText(text, x, y);
  pen.fillText(text, x, y);
}

const wrapped = new Map<string, string[]>();
/** Broken after a separator, and shortened where it needs more lines than it may have. */
function wrap(pen: Pen, text: string, room: number, most: number): string[] {
  const key = `${pen.font}|${Math.round(room)}|${most}|${text}`;
  const known = wrapped.get(key);
  if (known) return known;
  const lines = [''];
  let cut = false;
  for (const part of text.split(/(?<=[_. ])/)) {
    const last = lines.length - 1;
    if (!lines[last] || pen.measureText(lines[last] + part).width <= room) lines[last] += part;
    else if (lines.length < most) lines.push(part);
    else {
      cut = true;
      break;
    }
  }
  const result = lines.map((line, i) => {
    let s = line.trim() + (cut && i === most - 1 ? '…' : '');
    while (pen.measureText(s).width > room && s.length > 3) s = `${s.replace(/…$/, '').slice(0, -1)}…`;
    return s;
  });
  if (wrapped.size > 6000) wrapped.clear();
  wrapped.set(key, result);
  return result;
}

/** A red cross on the way out of a failure: nothing gets past it. */
function breaks(pen: Pen, { boxes, picture, camera, view, lit }: Scene, seen: Tile[]) {
  if (view.kind === 'lanes' && !lit) return;
  pen.strokeStyle = look.FAILED;
  pen.lineCap = 'round';
  for (const t of seen) {
    const box = boxes[t.index];
    if (t.status !== 'failed' || !t.out.length || box.size * camera.zoom < 22) continue;
    const arm = Math.max(7, 4.5 / camera.zoom);
    const ahead = box.size / 2 + 16 + arm;
    const [x, y] = picture.vertical ? [box.x, box.y + ahead] : [box.x + ahead, box.y];
    pen.globalAlpha = 1;
    pen.lineWidth = arm * 0.7;
    pen.beginPath();
    pen.moveTo(x - arm, y - arm);
    pen.lineTo(x + arm, y + arm);
    pen.moveTo(x + arm, y - arm);
    pen.lineTo(x - arm, y + arm);
    pen.stroke();
  }
}
