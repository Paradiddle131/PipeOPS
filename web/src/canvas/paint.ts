import { paintPart } from '../columns/paint.ts';
import { amountOf, rowsOf } from '../columns/words.ts';
import { has, tells } from '../graph/details.ts';
import { briefOf } from '../graph/names.ts';
import type { Link, Stage, Tile, View } from '../graph/types.ts';
import {
  markOf,
  notch,
  OPEN_END,
  ranInto,
  paintTime,
  ring,
  unfinished,
  type Mark,
  type OnMap,
} from '../trace/paint.ts';
import { shown } from '../trace/carried.ts';
import { compared, hour } from '../trace/words.ts';
import { FULL, NAME, SLIM, THIN, type Block, type Box, type Picture } from './layout.ts';
import * as look from './look.ts';
import { withGuests, type Sheet } from './phone.ts';

interface Camera {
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
  /** A run shown on the map. */
  run: OnMap | null;
  /** Room at the upper edge that controls take. */
  top: number;
  /** A moment of the run someone points at, in milliseconds. */
  head: number | null;
  /** How far time is stretched while a run is laid along it. */
  stretch: number;
  stageOf: (node: string) => Stage | undefined;
  nameOf: (node: string) => string;
}
type Curve = [number, number, number, number, number, number, number, number];
export type Pen = CanvasRenderingContext2D;

/** Over this many links, ribbons get one flat colour instead of a gradient each. */
const RICH = 600;

const paths = new Map<string, Path2D>();
function shape(d: string): Path2D {
  let p = paths.get(d);
  if (!p) paths.set(d, (p = new Path2D(d)));
  return p;
}
/** No text gets smaller than this on screen, in pixels. */
const SMALLEST = 11;
/** Marks on a 24 by 24 box, drawn as lines. */
const CROSS = 'M5 5l14 14M19 5L5 19';
const LEFT_OUT =
  'M16 2v3 M8 2v3 M3 9h18 M17 16l5 5 M17 21l5-5 M21 12V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h8';
const FEWER = 'M12 4v16 M5 13l7 7 7-7';
const MORE = 'M12 20V4 M5 11l7-7 7 7';
const NONE = 'M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16z M4 20L20 4';
const WARNS = 'M12 4L2.500 20.500h19z M12 10v5 M12 17.900v.1';
const CLOCK = 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M12 7v5l3.500 2.500';
const HOURGLASS = 'M6 3h12 M6 21h12 M7 3v4l5 5-5 5v4 M17 3v4l-5 5 5 5v4';
const LOCK = 'M5 11h14v9.500H5z M8 11V8a4 4 0 0 1 8 0v3';
const OPEN = 'M5 11h14v9.500H5z M8 11V7a4 4 0 0 1 7.500-1.900';
const PENCIL = 'M4 20l1-4.500L16.500 4a2.100 2.100 0 0 1 3 0l.5.5a2.100 2.100 0 0 1 0 3L8.500 19z';
const PLUS = 'M5 12h14 M12 5v14';
const UNLINKED = 'M9 17H7A5 5 0 0 1 7 7 M15 7h2a5 5 0 0 1 4 8 M3 3l18 18';

export const isLive = ({ lit, hits }: Scene, i: number) => (!lit || lit.has(i)) && (!hits || hits.has(i));

function curveOf(l: Link, boxes: Box[], { ports, vertical }: Picture): Curve {
  const [a, b, port] = [boxes[l.from], boxes[l.to], ports[l.index]];
  const [ax, ay, bx, by] = vertical
    ? [a.y + a.height / 2 - 3, a.x + port.from, b.y - b.height / 2 + 3, b.x + port.to]
    : [a.x + a.width / 2 - 3, a.y + port.from, b.x - b.width / 2 + 3, b.y + port.to];
  // tables beside each other in the same line: around the edge they share, not through what lies between them
  if (Math.abs(vertical ? a.y - b.y : a.x - b.x) < 1) {
    const out = Math.min(16 + Math.abs(by - ay) / 5, 54);
    return vertical
      ? [ay, ax, ay, ax + out, by, ax + out, by, ax]
      : [ax, ay, ax + out, ay, ax + out, by, ax, by];
  }
  const bend = Math.max(Math.abs(bx - ax) / 2, bx < ax ? 60 : 0);
  // back to an earlier stage and in the same line: past the side of both, not over their names
  const [wideA, wideB] = vertical ? [a.width / 2, b.width / 2] : [a.height / 2, b.height / 2];
  const [midA, midB] = vertical ? [a.x, b.x] : [a.y, b.y];
  if (bx < ax && Math.abs(midA - midB) < wideA + wideB) {
    const middle = (ay + by) / 2;
    const [low, high] = [Math.min(midA - wideA, midB - wideB), Math.max(midA + wideA, midB + wideB)];
    const past = ((middle - low < high - middle ? low - 12 : high + 12) - middle) / 0.75;
    return vertical
      ? [ay, ax, ay + past, ax + bend, by + past, bx - bend, by, bx]
      : [ax, ay, ax + bend, ay + past, bx - bend, by + past, bx, by];
  }
  return vertical
    ? [ay, ax, ay, ax + bend, by, bx - bend, by, bx]
    : [ax, ay, ax + bend, ay, bx - bend, by, bx, by];
}

function lineOf([x, y, ...rest]: Curve): Path2D {
  const line = new Path2D();
  line.moveTo(x, y);
  line.bezierCurveTo(...rest);
  return line;
}

/** Ground, ribbons, tiles and names. Painted again only when something changes, so nothing moves on its own. */
export function paint(pen: Pen, scene: Scene): void {
  const { camera, density, width, height } = scene;
  pen.setTransform(density, 0, 0, density, 0, 0);
  pen.globalAlpha = 1;
  pen.fillStyle = look.GROUND;
  pen.fillRect(0, 0, width, height);
  pen.setTransform(
    camera.zoom * density,
    0,
    0,
    camera.zoom * density,
    camera.x * density,
    camera.y * density,
  );
  if (scene.view.kind === 'time') return paintTime(pen, scene);
  const marks = scene.run && scene.view.tiles.map((t) => markOf(scene.run!, t));
  const parts = inSight(scene);
  const { hovered } = scene;
  each(pen, parts, (part, links) => ribbons(pen, part, links, marks));
  bands(pen, scene);
  if (!scene.lit && !scene.run) each(pen, parts, (part, links) => held(pen, part, links));
  if (hovered !== null)
    each(pen, parts, (part, links) => {
      const near = links.filter((l) => l.from === hovered || l.to === hovered);
      ribbons(pen, part, near, marks);
    });
  const size = NAME * camera.zoom;
  const whole = asBlocks(scene);
  if (whole < 1) {
    const [strength, named] = [1 - whole, share(size, 10.7, SMALLEST)];
    for (const { scene, tiles } of parts) loose(pen, scene, tiles, strength);
    for (const { scene, tiles, sheet } of parts) {
      for (const t of tiles)
        if (onScreen(scene, scene.boxes[t.index])) plate(pen, scene, t, strength, named, marks?.[t.index]);
      for (const [i, { label }] of sheet?.guests ?? []) {
        const guest = { ...scene.view.tiles[i], label, guest: true, why: undefined };
        plate(pen, scene, guest, strength * scene.arrival, named, marks?.[i]);
      }
    }
  }
  if (whole) for (const b of scene.picture.blocks) block(pen, scene, b, whole);
  breaks(pen, scene, marks);
  pen.globalAlpha = 1;
}

/** A page of the map with its own guests in place, or all of it. */
interface Part {
  scene: Scene;
  tiles: Tile[];
  links: Link[];
  sheet?: Sheet;
  /** From its left to its right side. */
  ends?: [number, number];
}
function inSight(scene: Scene): Part[] {
  const { view, picture, camera, width } = scene;
  if (!picture.pages?.sheets.length) return [{ scene, tiles: view.tiles, links: view.links }];
  const { stops, sheets } = picture.pages;
  return sheets.flatMap((sheet, i) => {
    const ends: [number, number] = [stops[i] - stops[0], stops[i] + stops[0]];
    if (ends[0] * camera.zoom + camera.x > width || ends[1] * camera.zoom + camera.x < 0) return [];
    const boxes = withGuests(scene.boxes, sheet.guests);
    const own = { ...scene, boxes, picture: { ...picture, ports: sheet.ports } };
    return { scene: own, tiles: sheet.tiles.map((t) => view.tiles[t]), links: sheet.links, sheet, ends };
  });
}

/** Lines of one page end where it ends, because the next one shows the same tables somewhere else. */
function each(pen: Pen, parts: Part[], draw: (scene: Scene, links: Link[]) => void) {
  for (const { scene, links, ends } of parts) {
    pen.save();
    if (ends) {
      pen.beginPath();
      pen.rect(ends[0], -1e6, ends[1] - ends[0], 2e6);
      pen.clip();
    }
    draw(scene, links);
    pen.restore();
  }
}

const share = (n: number, from: number, to: number) => Math.max(0, Math.min(1, (n - from) / (to - from)));

/**
 * From far away names cannot be read, so each group of tables is one block with its count. This is how far that change
 * is, 0 to 1. It follows the zoom and not the clock.
 */
export function asBlocks({ camera, picture }: Scene): number {
  if (picture.pages) return picture.blocks.length ? 1 : 0;
  return picture.blocks.length ? 1 - share(NAME * camera.zoom, 9.8, 10.9) : 0;
}

/** One line through all that waits for the same thing, always or while someone points at a part of it. */
function held(pen: Pen, scene: Scene, links: Link[]) {
  const { boxes, picture, camera } = scene;
  pen.strokeStyle = look.INK;
  pen.lineWidth = Math.max(3, 1.4 / camera.zoom);
  pen.globalAlpha = 0.8;
  const asked = scene.hovered === null ? undefined : scene.view.tiles[scene.hovered]?.problem;
  for (const l of links) {
    const from = scene.view.tiles[l.from];
    if (!has(from, 'waiting') && (!asked || from.problem !== asked)) continue;
    if (l.held && isLive(scene, l.from) && isLive(scene, l.to))
      pen.stroke(lineOf(curveOf(l, boxes, picture)));
  }
  pen.globalAlpha = 1;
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

export function onScreen({ camera, width, height }: Scene, b: Box): boolean {
  const [x, y] = [b.x * camera.zoom + camera.x, b.y * camera.zoom + camera.y];
  const [right, down] = [b.width * camera.zoom + 20, b.height * camera.zoom + 20];
  return x > -right && x < width + right && y > -down && y < height + down;
}

function ribbons(pen: Pen, scene: Scene, links: Link[], marks: Mark[] | null) {
  const { view, boxes, picture, camera, hovered } = scene;
  const lit = scene.lit ?? view.kind === 'path';
  const rich = view.links.length <= RICH;
  const near = (l: Link) => l.from === hovered || l.to === hovered;
  const { pages } = picture;
  /** Someone picked tables out, and then every link between those counts. */
  const asked = lit || !!scene.hits;
  for (const l of links) {
    const [a, b] = [boxes[l.from], boxes[l.to]];
    const [from, to] = [view.tiles[l.from], view.tiles[l.to]];
    const live = near(l) || (isLive(scene, l.from) && isLive(scene, l.to));
    // on a page only what leaves it is out of the way
    const side = pages
      ? Math.abs(a.x - b.x) > 2 * pages.stops[0]
      : view.kind === 'lanes' && from.domain !== to.domain;
    const [before, after] = [marks?.[l.from], marks?.[l.to]];
    // with a run on the map, a ribbon fills once the table before it is done, and the slow way through stands out
    const outside = !!before && !!after && (after.absent || (before.absent && from.stage !== 'source'));
    const slow = !!before && scene.run!.slow.has(from.key) && scene.run!.slow.has(to.key);
    const waits = !!after?.behind && scene.run!.behind.get(to.key) === from.key;
    if (picture.quiet?.has(l.index) && !asked && !near(l) && !slow && !waits) continue;
    const fresh = waits
      ? 0
      : !before || before.absent
        ? l.share
        : before.status !== 'failed' && before.share === 1
          ? 1
          : 0;
    const width = Math.max(
      picture.ports[l.index].width * (from.stage === to.stage ? 0.6 : 1),
      1.1 / camera.zoom,
    );
    const curve = curveOf(l, boxes, picture);
    const line = lineOf(curve);
    // dashed past something hidden, dotted past tables that a filter leaves out
    pen.setLineDash(l.restricted ? [width * 1.5 + 4, width + 4] : l.through ? [width, width * 2 + 3] : []);
    // a dry bed under the part that no longer carries fresh data
    if (fresh < 1) {
      pen.globalAlpha = !live || outside ? 0.08 : near(l) || lit ? 0.95 : side ? 0.3 : 0.6;
      pen.strokeStyle = look.DRY;
      pen.lineWidth = width;
      pen.stroke(line);
      pen.strokeStyle = look.GROUND;
      pen.lineWidth = Math.max(width - 2.4 / Math.max(camera.zoom, 0.5), width * 0.35);
      pen.stroke(line);
    }
    if (!fresh) continue;
    const end = (after ?? to).status === 'failed' ? look.FAILED : look.HUE[to.stage];
    if (rich && from.stage !== to.stage) {
      const flow = picture.vertical
        ? pen.createLinearGradient(0, a.y, 0, b.y)
        : pen.createLinearGradient(a.x, 0, b.x, 0);
      flow.addColorStop(0.1, look.HUE[from.stage]);
      flow.addColorStop(0.9, end);
      pen.strokeStyle = flow;
    } else pen.strokeStyle = look.mix(look.HUE[from.stage], end);
    pen.globalAlpha = !live || outside ? 0.05 : near(l) || slow ? 1 : lit ? 0.85 : side ? 0.2 : 0.5;
    pen.lineWidth = Math.max(width * fresh, 1 / camera.zoom);
    pen.stroke(line);
  }
  pen.setLineDash([]);
  pen.globalAlpha = 1;
}

/** A dashed end where something fills a table and nobody told what, a closed one where nobody reads it. */
function loose(pen: Pen, scene: Scene, tiles: Tile[], strength: number) {
  const { boxes, camera } = scene;
  const { vertical } = scene.picture;
  const long = 30;
  pen.strokeStyle = look.DRY_INK;
  pen.lineWidth = Math.max(2.5, 1.2 / camera.zoom);
  for (const t of tiles) {
    if (!t.node || t.more || t.part || !has(t, 'warnings')) continue;
    const box = boxes[t.index];
    const half = (vertical ? box.height : box.width) / 2;
    const live = isLive(scene, t.index);
    pen.globalAlpha = strength * (live ? 1 : 0.13);
    for (const [unknown, way] of [
      [t.node.source_unknown, -1],
      [t.node.unused_since, 1],
    ] as const) {
      if (!unknown) continue;
      const [near, ring] = [(half + 2) * way, (half + long) * way];
      const at = (along: number): [number, number] =>
        vertical ? [box.x + box.width * 0.3, box.y + along] : [box.x + along, box.y];
      // in a stack that is read downwards it would lie on the next table
      const [x, y] = at(ring);
      if (vertical && boxes.some((b) => Math.abs(b.x - x) < b.width / 2 && Math.abs(b.y - y) < b.height / 2))
        continue;
      const over = way > 0;
      pen.setLineDash(over ? [] : [6, 5]);
      pen.beginPath();
      pen.moveTo(...at(near));
      pen.lineTo(...at(ring - 6 * way));
      pen.stroke();
      pen.setLineDash([]);
      pen.beginPath();
      if (over) {
        pen.moveTo(x - (vertical ? 9 : 6), y - (vertical ? 6 : 9));
        pen.lineTo(x + (vertical ? 9 : -6), y + (vertical ? -6 : 9));
      } else pen.arc(x, y, 5, 0, 7);
      pen.stroke();
    }
  }
  pen.globalAlpha = 1;
}

/** The table as a plate with its name on it. */
function plate(pen: Pen, scene: Scene, t: Tile, strength: number, named: number, mark?: Mark) {
  const { camera, selected, hovered, lit } = scene;
  const { x, y, width, height } = scene.boxes[t.index];
  const live = isLive(scene, t.index);
  const pixel = 1 / camera.zoom;
  const status = mark?.status ?? t.status;
  /** It came too late for the number, or the number is no longer what its SQL gives. */
  const late = !!(mark?.behind || t.part?.late || t.part?.step?.cells.some((c) => c.check === 'different'));
  const done = mark?.share ?? 1;
  const failed = !t.more && status === 'failed';
  const steers = !!t.part?.steers;
  const dry = !t.more && (status === 'blocked' || status === 'unknown' || !done || steers);
  const hue = failed ? look.FAILED : look.HUE[t.stage];
  const body = shape(look.plate(t.stage, Math.round(width), Math.round(height)));
  /** It belongs somewhere else, so it is darker, with a name as clear as the others. */
  const aside = t.guest && !lit;
  const alpha = strength * (!live ? 0.13 : mark?.absent ? 0.35 : aside ? 0.75 : 1);
  pen.globalAlpha = alpha;
  pen.save();
  pen.translate(x, y);

  const filled = !dry && !t.more;
  if (mark?.origin) ring(pen, body);
  if (aside && live) {
    // no line shows through its name
    pen.globalAlpha = strength;
    pen.fillStyle = look.GROUND;
    pen.fill(body);
    pen.globalAlpha = alpha;
  }
  pen.fillStyle = filled && done === 1 && !aside ? hue : look.mix(look.GROUND, hue, filled ? 0.35 : 0.1);
  pen.fill(body);
  if (filled && mark?.visit) {
    pen.save();
    pen.clip(body);
    pen.fillStyle = hue;
    pen.fillRect(-width / 2, -height / 2, width * done, height);
    if (done === 1 && mark.visit.status === 'running') unfinished(pen, -width / 2, width / 2, 0, height);
    // on a low tile it would cut through the name
    else if (done === 1 && height > SLIM + 10) notch(pen, scene.run!, mark.visit, scene.boxes[t.index], hue);
    pen.restore();
  }
  const busy = !!t.busy && !mark;
  if (busy) {
    pen.save();
    pen.clip(body);
    unfinished(pen, -width / 2, width / 2, 0, height);
    pen.restore();
  }
  if (t.more || dry) {
    pen.strokeStyle = t.more
      ? look.fade(hue, 0.7)
      : status !== 'unknown' && !steers
        ? look.DRY_INK
        : look.fade(hue, 0.75);
    pen.lineWidth = Math.max(2, pixel);
    if (status === 'unknown' && !mark) pen.setLineDash([7, 7]);
    pen.stroke(body);
    pen.setLineDash([]);
  }
  const { centre, other } = scene.view;
  if ([selected, hovered, centre, other].includes(t.index)) {
    pen.globalAlpha = t.index === selected ? 1 : 0.6;
    pen.strokeStyle = look.INK;
    pen.lineWidth = Math.max(3.5, 2.2 * pixel);
    pen.stroke(body);
    pen.globalAlpha = alpha;
  }
  const ink = filled && live && !aside ? look.GROUND : look.INK;
  // a table that is out of the way keeps a name that can be read
  const words = live ? alpha : strength * ASIDE;
  const full = height > SLIM + 10;
  /** A run that failed for something else says so in its own way. */
  const detailed = !t.more && !!(t.part || t.takes);
  const why =
    full && !detailed && (!mark || (failed && ranInto(t, scene.run!))) && tells(t) ? t.why : undefined;
  const path = scene.view.kind === 'path';
  const facts = full && !path && !why && !t.more && t.runs.length > 0 && has(t, 'runs');
  const inset = t.stage === 'source' || t.stage === 'output' ? 18 : 12;
  let from = inset - width / 2;
  let to = width / 2 - (busy || (filled && mark?.visit?.status === 'running') ? OPEN_END + 8 : inset);
  pen.font = `600 ${NAME}px ${look.FONT}`;
  const count = t.more?.keys.length;
  const label = scene.picture.brief?.has(t.stage) ? briefOf(t) : t.label;
  const rest = t.more?.all
    ? width < THIN
      ? String(count)
      : `${count} folded`
    : count
      ? `+${count} ${t.more!.word ?? 'more'}`
      : 'Show fewer';
  /** Without a second line, the table of a column stands beside it, and for a column nobody knows instead of it. */
  const table = t.part && !full && !t.more ? scene.nameOf(t.part.table) : '';
  const text = t.more ? rest : t.part?.unknown && table ? table : label;
  const broken = !!t.more && (mark ? status === 'failed' : t.more.statuses.has('failed'));
  // here its name matters, and what it does with the column
  const signs = !t.takes;
  const { gap, odd } = !signs ? {} : mark ? { odd: mark.odd } : shown(t);
  /** Not beside words that say why. */
  const crossed = broken || (failed && !(why && live));
  const clock = !failed && !broken && (status === 'stale' || !!late || (!mark && !!t.late?.ahead));
  /** It shows more than its label says. */
  const loose = signs && !!t.node?.carries && has(t, 'warnings');
  const guarded = signs && (t.locked || loose);
  const warns = signs && !!t.warnedTests && !mark && has(t, 'warnings');
  const marks =
    Number(crossed || clock) +
    Number(!!gap) +
    Number(!!odd) +
    Number(warns) +
    Number(guarded) +
    Number(!!t.turned);
  const pictured = !t.more && (!!t.nth || !look.isPlain(t));
  const free = to - from - (pictured ? 29 : 0) - marks * 27 - (t.nth ? 12 * (t.nth.length - 1) : 0);
  /** The number that is followed, where there is only one line for it. */
  const amount = t.part && !full && free > 110 ? amountOf(t.part) : null;
  const expected =
    !mark && t.stage === 'output' && t.late?.expected && has(t, 'runs') ? hour(t.late.expected) : '';
  const both = amount && rowsOf(t.part!);
  let due = (both || amount?.text) ?? (free > 160 && !t.more ? (t.say ?? expected) : '');
  let wide = due ? Math.max(48, pen.measureText(due).width) + 6 : 0;
  // the clock says that it is late, so the hour gives way to the name
  const fits = (full ? wrap(pen, text, free - wide) : [cut(pen, text, free - wide)]).join('') === text;
  if (due === expected && !fits) [due, wide] = ['', 0];
  const room = free - wide;
  // the lower edge says when it ran, so in a run the reason has one line for itself
  const waits = why?.waits && !mark ? pen.measureText(String(why.waits)).width + 33 : 0;
  const lines =
    full && !detailed && !(why && height < FULL)
      ? wrap(pen, text, room, room - waits)
      : [cut(pen, text, room)];
  /** Something is below the name. */
  const under = facts || why || (full && detailed);
  const top = under ? (height < FULL ? 17 : 20) - height / 2 : ((lines.length - 1) * -LINE) / 2;
  /** Marks stand beside the first line, or beside both. */
  const mid = under ? top : 0;
  pen.globalAlpha = words;
  if (pictured) {
    if (t.nth) from += turn(pen, t.nth, from, mid, ink, filled ? hue : look.GROUND);
    else line(pen, look.iconOf(t), from, mid - 11, 22 / 24, ink);
    from += 29;
  }
  const sign = (path: string, colour: string) => {
    to -= 21;
    line(pen, { path }, to, mid - 10.5, 21 / 24, colour, 3);
    to -= 6;
  };
  if (named && due) {
    pen.globalAlpha = words * named;
    pen.fillStyle = ink;
    pen.textAlign = 'right';
    pen.textBaseline = 'middle';
    pen.fillText(due, to, mid + 1.5);
    if (amount?.old && !both) pen.fillRect(to - wide + 6, mid, wide - 6, 2);
    pen.globalAlpha = words;
    to -= wide;
  }
  if (t.turned) sign(t.turned.added ? PLUS : t.turned.breaks ? UNLINKED : PENCIL, ink);
  if (crossed) sign(CROSS, filled ? ink : look.FAILED);
  else if (clock) sign(CLOCK, ink);
  if (gap) sign(LEFT_OUT, ink);
  if (warns) sign(WARNS, ink);
  if (odd) sign({ none: NONE, fewer: FEWER, more: MORE }[compared(odd)], ink);
  if (guarded) sign(loose ? OPEN : LOCK, ink);

  if (named) {
    pen.globalAlpha = words * named;
    pen.fillStyle = t.more ? look.mix(look.INK, hue, 0.3) : dry ? look.mix(look.INK, look.DRY_INK, 0.4) : ink;
    pen.textAlign = 'left';
    pen.textBaseline = 'middle';
    lines.forEach((line, i) => pen.fillText(line, from, top + 1.5 + i * LINE));
    const after = from + pen.measureText(lines[0]).width + 10;
    pen.font = `500 ${NAME}px ${look.FONT}`;
    // a few letters of it would say nothing
    if (table && text !== table && to - after > pen.measureText(table).width * 0.7) {
      pen.globalAlpha = words * named * 0.7;
      pen.fillText(cut(pen, table, to - after), after, top + 1.5);
    }
  }
  pen.globalAlpha = alpha;
  if (named && full && detailed)
    paintPart(pen, t, t.part ? scene.nameOf(t.part.table) : '', { width, height, inset, ink, pixel });
  // too faint to read, it would only be in the way
  if (named && why && live) {
    // beside the second line of the name, or else beside the last line of the reason
    const low = lines.length > 1 ? top + LINE : height / 2 - 15;
    // on a low tile the lines move together, so that the last one keeps clear of the edge
    const step = lines.length > 1 ? LINE : Math.min(LINE, (low - top) / 2);
    if (waits) {
      line(pen, { path: HOURGLASS }, width / 2 - inset - waits + 8, low - 10.5, 21 / 24, ink, 2.5);
      pen.textAlign = 'right';
      pen.fillText(String(why.waits), width / 2 - inset, low + 1.5);
    }
    pen.textAlign = 'left';
    pen.font = `500 ${NAME}px ${look.FONT}`;
    const wide = width - 2 * inset;
    const single = lines.length > 1 || !!mark;
    const said = single ? [cut(pen, why.text, wide)] : wrap(pen, why.text, wide, wide - waits, wide - waits);
    said.forEach((line, i) => pen.fillText(line, inset - width / 2, top + 1.5 + (lines.length + i) * step));
  }
  if (facts) paintRuns(pen, t, width / 2 - inset, height / 2 - 9, ink, failed);
  pen.restore();
}

/** The number of the step that writes it again, in place of its icon. Returns how much wider that is. */
function turn(pen: Pen, text: string, x: number, y: number, ink: string, under: string): number {
  const high = 24;
  const wide = Math.max(high, pen.measureText(text).width + 14);
  pen.fillStyle = ink;
  pen.beginPath();
  pen.roundRect(x - 2, y - high / 2, wide, high, high / 2);
  pen.fill();
  pen.fillStyle = under;
  pen.textAlign = 'center';
  pen.textBaseline = 'middle';
  pen.fillText(text, x - 2 + wide / 2, y + 1.5);
  return wide - high;
}

/** Runs as bars, taller when slower. */
function paintRuns(pen: Pen, t: Tile, side: number, base: number, ink: string, onRed: boolean) {
  const runs = t.runs.slice(-7);
  const tallest = Math.max(...runs.map((r) => r.size)) || 1;
  runs.forEach((run, i) => {
    const height = 4 + (18 * run.size) / tallest;
    pen.fillStyle =
      run.state !== 'ok' && !onRed ? look.FAILED : i === runs.length - 1 ? ink : look.fade(ink, 0.5);
    pen.fillRect(i * 11 - side, base - height, 8, height);
  });
}

export function line(
  pen: Pen,
  icon: look.Icon,
  x: number,
  y: number,
  scale: number,
  colour: string,
  width = 2,
) {
  pen.save();
  pen.translate(x, y);
  pen.scale(scale, scale);
  pen.fillStyle = pen.strokeStyle = colour;
  pen.lineWidth = width;
  pen.lineCap = pen.lineJoin = 'round';
  if (icon.solid) pen.fill(shape(icon.path));
  else pen.stroke(shape(icon.path));
  pen.restore();
}

const cuts = new Map<string, string>();
/** Widths change once the right letters are loaded. */
export const measureAgain = () => cuts.clear();
/** Cuts a long name in the middle, because names that look alike differ at the start or at the end. */
export function cut(pen: Pen, text: string, room: number): string {
  const key = `${Math.round(room)}|${text}`;
  const known = cuts.get(key);
  if (known !== undefined) return known;
  let short = text;
  for (let keep = text.length - 1; keep > 2 && pen.measureText(short).width > room; keep--) {
    const end = Math.ceil(keep * 0.55);
    short = `${text.slice(0, keep - end)}…${text.slice(-end)}`;
  }
  cuts.set(key, short);
  return short;
}

const LINE = 25;
/** How strong the name is on a table that is not lit. */
export const ASIDE = 0.45;
/** Two lines at most, broken between words. The last one can have less room, and so can a text of one line. */
function wrap(pen: Pen, text: string, room: number, last = room, whole = room): string[] {
  if (pen.measureText(text).width <= whole) return [text];
  const words = text.match(/[^_\s-]+[_\s-]*|[_\s-]+/g)!;
  let first = '';
  while (words.length > 1 && pen.measureText(first + words[0]).width <= room) first += words.shift();
  return first ? [first, cut(pen, words.join(''), last)] : [cut(pen, text, whole)];
}

/** All tables of one domain in one stage, once their names are too small to read. */
function block(pen: Pen, scene: Scene, { cell, stage, box }: Block, strength: number) {
  const tiles = scene.view.tiles.filter((t) => t.cell === cell);
  const count = tiles.reduce((sum, t) => sum + (t.more ? t.more.keys.length : 1), 0);
  const failed = tiles.some((t) => t.status === 'failed' || t.more?.statuses.has('failed'));
  const live = tiles.some((t) => isLive(scene, t.index));
  const pixel = 1 / scene.camera.zoom;
  const { x, y, width, height } = box;
  pen.globalAlpha = strength * (live ? 1 : 0.13);
  pen.fillStyle = look.mix(look.GROUND, look.HUE[stage], 0.8);
  pen.beginPath();
  pen.roundRect(x - width / 2, y - height / 2, width, height, Math.min(height / 2, 9 * pixel));
  pen.fill();
  const size = Math.max(SMALLEST * pixel, Math.min(22 * pixel, height * 0.7));
  pen.font = `600 ${size}px ${look.FONT}`;
  pen.textAlign = 'center';
  pen.textBaseline = 'middle';
  pen.fillStyle = look.GROUND;
  pen.fillText(String(count), x, y + size * 0.06);
  if (!failed) return;
  const r = 7 * pixel;
  const [cx, cy] = [x + width / 2 - r * 0.6, y - height / 2 + r * 0.6];
  pen.fillStyle = look.GROUND;
  pen.beginPath();
  pen.arc(cx, cy, r * 1.35, 0, 7);
  pen.fill();
  pen.fillStyle = look.FAILED;
  pen.beginPath();
  pen.arc(cx, cy, r, 0, 7);
  pen.fill();
  line(pen, { path: CROSS }, cx - r * 0.65, cy - r * 0.65, (r * 1.3) / 24, look.GROUND, 4);
}

/** A red cross on the way in, where a run failed before its first table. */
function breaks(pen: Pen, scene: Scene, marks: Mark[] | null) {
  const { boxes, picture, camera, view, run } = scene;
  if (asBlocks(scene) || !marks) return;
  const early = run!.run.status === 'failed' && !marks.some((m) => m.status === 'failed');
  const held = (i: number) => marks[i].status === 'blocked';
  pen.strokeStyle = look.FAILED;
  pen.lineCap = 'round';
  for (const t of view.tiles) {
    const before = early && run!.run.visits.has(t.key) && held(t.index) && !t.in.some(held);
    if (!before || !isLive(scene, t.index)) continue;
    const box = boxes[t.index];
    const arm = Math.max(7, 4.5 / camera.zoom);
    // tables of one stage can stand close together, so it lies on the edge, and never on another name
    const down = picture.vertical && view.kind === 'follow';
    const half = (down ? box.height : box.width) / 2;
    const ahead = -half - arm / 2;
    const [x, y] = down ? [box.x, box.y + ahead] : [box.x + ahead, box.y];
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
