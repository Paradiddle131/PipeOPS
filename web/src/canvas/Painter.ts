import { easeCubicOut } from 'd3-ease';
import { interpolate } from 'd3-interpolate';
import { select } from 'd3-selection';
import 'd3-transition';
import {
  zoom as d3zoom,
  zoomIdentity,
  type D3ZoomEvent,
  type ZoomBehavior,
  type ZoomTransform,
} from 'd3-zoom';
import type { View } from '../graph/types.ts';
import { extent, NAME, READABLE, spread, type Block, type Box, type Picture } from './layout.ts';
import type { Frame, TimePicture } from '../trace/timeline.ts';
import * as look from './look.ts';
import { asBlocks, measureAgain, paint, type Scene } from './paint.ts';
import { density, scale } from '../size.ts';

export interface Inset {
  top: number;
  right: number;
  bottom: number;
  left: number;
}

/** What the browser tests read, because painted tiles are not in the page. */
declare global {
  interface Window {
    lineage?: { scene: Scene; panes: Map<HTMLElement, Scene> };
  }
}

/** Long enough to see where a table went, and nothing else moves. */
const TURN = 320;
/** So much of the map cannot be dragged off the screen, in pixels. */
const STAYS = 90;
/** Time can be stretched this far. */
const MOST = 400;
/** The closest anyone gets to the map: names are twice as large as in text, and nothing new shows beyond that. */
const NEAREST = 2;
/** The most that one notch of a wheel zooms, as a power of two. */
const NOTCH = 0.4;
/** To the next page, when a thumb lets go. */
const SWIPED = 200;
/** Two fingers that change the zoom by more than this want something else than another page. */
const PINCH = 0.12;
const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;

/** The tile that shows a table, or stands for it. */
export const indexOf = (view: View, key: string): number | undefined =>
  view.byKey.get(key) ?? view.tiles.find((t) => t.more?.keys.includes(key))?.index;

/** Owns the camera and the frame loop, outside React so that nothing renders while you pan. */
export class Painter {
  private stage: HTMLElement;
  private canvas: HTMLCanvasElement;
  private scene: Scene | null = null;
  private zoom: ZoomBehavior<HTMLElement, unknown>;
  private listeners = new Set<(scene: Scene) => void>();
  private morph: { from: Map<number, Box>; start: number } | null = null;
  private dirty = true;
  private frameId = 0;
  /** Where the map was when a run took its place. */
  private left: Scene['camera'] | null = null;
  private room: Inset = { top: 0, right: 0, bottom: 0, left: 0 };
  /** Someone moved the map since it last moved by itself. */
  moved = false;
  /** Where the camera is on its way to. */
  private goal: Scene['camera'] | null = null;
  /** All plates together. */
  private all = { x: 0, y: 0, width: 0, height: 0 };

  /** How far down the names at the top cover the map. */
  header = 0;

  constructor(stage: HTMLElement, canvas: HTMLCanvasElement) {
    this.stage = stage;
    this.canvas = canvas;
    this.zoom = d3zoom<HTMLElement, unknown>()
      .scaleExtent([0.02, NEAREST])
      .clickDistance(6)
      // a mouse wheel with Ctrl counts as a pinch, and one notch of it would go from the whole map to a single table
      .wheelDelta((e: WheelEvent) => {
        const turn = -e.deltaY * (e.deltaMode ? 0.05 : 0.002);
        return e.ctrlKey ? Math.max(-NOTCH, Math.min(NOTCH, turn * 10)) : turn;
      })
      // names of domains lie over the map and move with it, but an edge that can be dragged goes by itself
      .filter((e) => (e.type === 'wheel' || !e.ctrlKey) && !e.button && !e.target.closest?.('.grip, .pages'))
      .constrain((to) => this.near(to))
      .interpolate(interpolate)
      .on('zoom', (e: D3ZoomEvent<HTMLElement, unknown>) => {
        if (!this.scene) return;
        this.moved = !!e.sourceEvent;
        if (this.scene.view.kind === 'time') return this.alongTime(e);
        this.scene.camera = { x: e.transform.x, y: e.transform.y, zoom: e.transform.k };
        this.dirty = true;
      })
      .on('start.page', (e: D3ZoomEvent<HTMLElement, unknown>) => {
        if (e.sourceEvent && this.scene?.picture.pages)
          this.swipe = { ...this.camera, page: this.page, axis: null };
      })
      .on('end.page', (e: D3ZoomEvent<HTMLElement, unknown>) => e.sourceEvent && this.letGo());
    // d3 asks an element for this to find out where a pointer is on one that is drawn at another size
    Object.assign(stage, {
      createSVGPoint: () => new DOMPoint(),
      getScreenCTM: () => {
        const { left, top } = stage.getBoundingClientRect();
        return new DOMMatrix([scale(), 0, 0, scale(), left, top]);
      },
    });
    select(stage).call(this.zoom).on('dblclick.zoom', null);
    document.fonts?.addEventListener('loadingdone', this.letters);
    // Safari does not say when letters arrive that are only painted, and nothing in the page may have this weight
    document.fonts?.load(`500 16px ${look.FONT}`).then(this.letters, () => {});
    this.frameId = requestAnimationFrame(this.tick);
  }

  /** The right letters arrived, which are not as wide as the ones before. */
  private letters = () => {
    measureAgain();
    this.dirty = true;
  };

  get camera() {
    return this.scene!.camera;
  }

  /** Where the camera is, or will be in a moment. */
  get bound() {
    return this.goal ?? this.camera;
  }

  stop() {
    cancelAnimationFrame(this.frameId);
    document.fonts?.removeEventListener('loadingdone', this.letters);
    select(this.stage).on('.zoom', null);
    window.lineage?.panes.delete(this.stage);
  }

  /** Calls back whenever something on screen moved, and once right away. */
  onFrame(listener: (scene: Scene) => void) {
    this.listeners.add(listener);
    this.dirty = true;
    return () => void this.listeners.delete(listener);
  }

  /**
   * Puts a new picture on screen, where every table travels from its old place to the new one. With `steady`, the
   * first table of that cell stays put on screen and the rest makes room around it. A layer keeps its corner, so that
   * its name stays under the pointer. When `still`, nothing travels. When `anchored`, the table nearest to the middle
   * of the screen stays put.
   * A run along time starts at the `inset`, and the map comes back where it was.
   */
  show(
    view: View,
    picture: Picture,
    screen: { width: number; height: number },
    {
      steady,
      still,
      anchored,
      inset,
    }: { steady?: string; still?: boolean; anchored?: boolean; inset: Inset },
  ) {
    this.room = inset;
    this.all = picture.pages ? spread(picture, screen).all : extent(picture.boxes);
    const free = {
      width: screen.width - inset.left - inset.right,
      height: screen.height - inset.top - inset.bottom,
    };
    // further away than the whole map there is nothing to see
    this.zoom.scaleExtent(view.kind === 'time' ? [1, MOST] : [spread(picture, free).zoom, NEAREST]);
    const old = this.scene;
    const time = view.kind === 'time' ? (picture as TimePicture) : null;
    const other = !!old && !!time !== (old.view.kind === 'time');
    const from = new Map<number, Box>();
    let camera = old?.camera ?? { x: 0, y: 0, zoom: 1 };
    let stretch = 1;
    let moved = false;
    const goal = other || time ? null : this.goal;
    const shift = { x: 0, y: 0 };
    if (time) {
      if (other) this.left = this.bound;
      const was = old?.picture as TimePicture;
      const again = !other && old && was.trace.run.id === time.trace.run.id;
      const long = (of: TimePicture) => of.x(of.to, 1) * of.zoom;
      // where someone looks closer, a second keeps its width in another room
      if (again && was.boxes.length)
        stretch = old.stretch > 1 ? Math.max(1, (old.stretch * long(was)) / long(time)) : 1;
      else {
        camera = { x: inset.left, y: inset.top, zoom: time.zoom };
        // the map may still be on its way somewhere
        select(this.stage).interrupt();
      }
      if (stretch > 1) picture.boxes = time.at(stretch);
    } else if (other && this.left) camera = this.left;
    if (old) {
      if (steady && !time && !other) {
        const corner = (of: Picture) => of.regions.find((r) => r.stage === steady);
        const first = view.tiles.find((t) => t.cell === steady);
        const to = corner(picture) ?? (first && picture.boxes[first.index]);
        const was = corner(old.picture) ?? (first && old.boxes[old.view.byKey.get(first.key) ?? -1]);
        if (to && was) [shift.x, shift.y] = [to.x - was.x, to.y - was.y];
        if (picture.vertical && corner(picture)) shift.x = this.aside(old, picture);
        camera = { ...camera, x: camera.x - shift.x * camera.zoom, y: camera.y - shift.y * camera.zoom };
      }
      const held = anchored && !time && !other ? this.nearest(old, view) : undefined;
      if (held !== undefined) {
        const [to, was] = [picture.boxes[view.byKey.get(old.view.tiles[held].key)!], old.boxes[held]];
        [shift.x, shift.y] = [to.x - was.x, to.y - was.y];
        camera = { ...camera, x: camera.x - shift.x * camera.zoom, y: camera.y - shift.y * camera.zoom };
        moved = !!shift.x || !!shift.y;
      }
      for (const t of view.tiles) {
        // a table that was folded away comes out of the tile that stood for it
        const was = old.view.byKey.get(t.key) ?? old.view.byKey.get(`more|${t.cell}`);
        if (was === undefined) continue;
        const box = old.boxes[was];
        if (other) {
          // between the map and a run along time, tables leave from where they were on the screen
          const now = this.placeOf(box);
          const [x, y] = [(now.x - camera.x) / camera.zoom, (now.y - camera.y) / camera.zoom];
          from.set(t.index, { x, y, width: now.width / camera.zoom, height: now.height / camera.zoom });
        } else from.set(t.index, { ...box, x: box.x + shift.x, y: box.y + shift.y });
      }
    }
    this.morph = from.size && !calm && !still ? { from, start: performance.now() } : null;
    this.scene = {
      view,
      picture,
      boxes: picture.boxes,
      camera,
      ...screen,
      density: density(),
      selected: null,
      hovered: null,
      lit: null,
      hits: null,
      arrival: 1,
      run: null,
      head: null,
      top: inset.top,
      stretch,
      stageOf: old?.stageOf ?? (() => undefined),
      nameOf: old?.nameOf ?? ((node) => node),
    };
    const { panes = new Map() } = window.lineage ?? {};
    window.lineage = { scene: this.scene, panes: panes.set(this.stage, this.scene) };
    if (time) this.hold(camera, stretch);
    else if (picture.pages && !other) {
      const middle =
        old?.picture.pages && this.domainsOn(this.pageAt({ ...old, camera: this.bound }), old)[0];
      this.turnTo(this.pageWith(middle), inset, undefined, 0);
    } else if (steady || other || moved) {
      this.fly(camera, 0);
      // a picture that changes on the way must not leave the camera halfway
      if (goal) this.fly({ ...goal, x: goal.x - shift.x * goal.zoom, y: goal.y - shift.y * goal.zoom });
    }
    this.dirty = true;
  }

  /** On a tall screen a layer is as wide as the map, so there it is the domain in the middle that stays. */
  private aside({ picture: { lanes }, camera, width }: Scene, next: Picture): number {
    if (!lanes.length) return 0;
    const off = ({ at }: Picture['lanes'][number]) => Math.abs(at * camera.zoom + camera.x - width / 2);
    const middle = lanes.reduce((a, b) => (off(b) < off(a) ? b : a));
    const now = next.lanes.find((lane) => lane.domain === middle.domain);
    return now ? now.at - middle.at : 0;
  }

  /** The table in the middle of the screen that is also in the next picture. */
  private nearest({ view, boxes, camera, width, height }: Scene, next: View): number | undefined {
    const [x, y] = [(width / 2 - camera.x) / camera.zoom, (height / 2 - camera.y) / camera.zoom];
    const far = (i: number) => Math.hypot(boxes[i].x - x, boxes[i].y - y);
    const there = view.tiles.filter((t) => next.byKey.has(t.key)).map((t) => t.index);
    return there.length ? there.reduce((a, b) => (far(b) < far(a) ? b : a)) : undefined;
  }

  /** Keeps a piece of the map on the screen, however far someone drags. */
  private near(to: ZoomTransform): ZoomTransform {
    if (!this.scene || this.scene.view.kind === 'time') return to;
    if (this.paged(to.k)) return this.onPage(to);
    const { x, y, width, height } = this.all;
    const { room, scene } = this;
    const { k } = to;
    const within = (at: number, start: number, size: number, low: number, high: number) =>
      Math.max(low + STAYS - (start + size) * k, Math.min(high - STAYS - start * k, at));
    return zoomIdentity
      .translate(
        within(to.x, x, width, room.left, scene.width - room.right),
        within(to.y, y, height, room.top, scene.height - room.bottom),
      )
      .scale(k);
  }

  /** A thumb turns pages until two fingers go closer or further away. */
  private paged(zoom = this.camera.zoom) {
    const pages = this.scene?.picture.pages;
    return pages && Math.abs(zoom / pages.zoom - 1) < PINCH ? pages : null;
  }

  /** Where a thumb came down, and which way it went from there. */
  private swipe: { x: number; y: number; page: number; axis: 'x' | 'y' | null } | null = null;

  /** Pages end where the platform does, and move across or down but never both. */
  private onPage({ x, y, k }: ZoomTransform): ZoomTransform {
    const { room, all, swipe, scene } = this;
    const { width, height, picture } = scene!;
    const { stops } = picture.pages!;
    const within = (at: number, low: number, high: number) => Math.max(low, Math.min(high, at));
    const top = room.top - all.y * k;
    const end = Math.min(top, height - room.bottom - (all.y + all.height) * k);
    if (!stops.length) return zoomIdentity.translate(room.left - all.x * k, within(y, end, top)).scale(k);
    if (swipe && k === scene!.camera.zoom) {
      const [across, down] = [Math.abs(x - swipe.x), Math.abs(y - swipe.y)];
      if (Math.max(across, down) > 6) swipe.axis ??= across > down ? 'x' : 'y';
      if (swipe.axis === 'y') x = swipe.x;
      if (swipe.axis === 'x') y = swipe.y;
    }
    const middle = (page: number) => width / 2 - stops[page] * k;
    return zoomIdentity
      .translate(within(x, middle(stops.length - 1), middle(0)), within(y, end, top))
      .scale(k);
  }

  /** The page in the middle of the screen, or the one that is on its way there. */
  get page() {
    return this.pageAt({ ...this.scene!, camera: this.bound });
  }
  private pageAt({ picture, camera, width }: Scene): number {
    const far = (stop: number) => Math.abs(stop * camera.zoom + camera.x - width / 2);
    return (picture.pages?.stops ?? []).reduce(
      (best, stop, i, all) => (far(stop) < far(all[best]) ? i : best),
      0,
    );
  }

  /** To somewhere between two pages, while a thumb drags their names. */
  slide(at: number) {
    const { picture, camera, width } = this.scene!;
    const { stops, zoom } = picture.pages!;
    this.fly({ x: width / 2 - (at * 2 + 1) * stops[0] * zoom, y: camera.y, zoom }, 0);
  }

  /** Goes to a page, and down it as far as it takes to show a tile. */
  turnTo(page: number, inset = this.room, tile?: number, ms = SWIPED) {
    this.room = inset;
    const { picture, width, height, camera } = this.scene!;
    const { zoom, stops } = picture.pages!;
    let y = this.paged() ? camera.y : inset.top - this.all.y * zoom;
    if (tile !== undefined) {
      const box = picture.boxes[tile];
      const [top, end] = [(box.y - box.height / 2) * zoom, (box.y + box.height / 2) * zoom];
      y = Math.max(inset.top + 24 - top, Math.min(height - inset.bottom - 40 - end, y));
    }
    const at = zoomIdentity.translate(stops.length ? width / 2 - stops[page] * zoom : 0, y).scale(zoom);
    const to = this.onPage(at);
    this.fly({ x: to.x, y: to.y, zoom }, ms);
  }

  /** The page of a domain, or the first one. */
  pageWith(domain?: string) {
    const { lanes, pages } = this.scene!.picture;
    return pages!.of[lanes.findIndex((lane) => lane.domain === domain)] ?? 0;
  }
  private domainsOn(page: number, { picture }: Scene) {
    return picture.lanes.filter((_, i) => picture.pages!.of[i] === page).map((lane) => lane.domain);
  }
  private pageOf(tile: number) {
    return this.pageWith(this.scene!.view.tiles[tile].domain);
  }

  /** Two fingers went so far that someone wants the whole platform, or one domain of it. */
  onWhole: ((domain: string | null) => void) | null = null;

  private letGo() {
    const { swipe, scene } = this;
    this.swipe = null;
    const pages = scene?.picture.pages;
    if (!swipe || !pages) return;
    const { camera, picture, height } = scene;
    if (this.paged()) {
      const [now, went] = [this.page, swipe.x - camera.x];
      const next = now === swipe.page && Math.abs(went) > 36 ? now + Math.sign(went) : now;
      return this.turnTo(Math.max(0, Math.min(pages.stops.length - 1, next)));
    }
    if (pages.stops.length) return void (camera.zoom < pages.zoom && this.onWhole?.(null));
    if (camera.zoom < pages.zoom) return this.turnTo(0);
    const far = ({ at }: { at: number }) => Math.abs(at * camera.zoom + camera.y - height / 2);
    this.onWhole?.(picture.lanes.reduce((a, b) => (far(b) < far(a) ? b : a)).domain);
  }

  /** Tells the zoom where the camera is without moving it. */
  private hold({ x, y }: Scene['camera'], k: number) {
    (this.stage as HTMLElement & { __zoom: ZoomTransform }).__zoom = zoomIdentity.translate(x, y).scale(k);
  }

  /** On a run laid along time a zoom stretches time and nothing else: names keep their size and rows their place. */
  private alongTime({ transform, sourceEvent }: D3ZoomEvent<HTMLElement, unknown>) {
    const scene = this.scene!;
    const time = scene.picture as TimePicture;
    const { width, height, camera } = scene;
    const zooms = sourceEvent?.type === 'wheel' || sourceEvent?.touches?.length > 1;
    const stretch = Math.max(1, transform.k);
    const { left, right, top, bottom } = this.room;
    const within = (n: number, low: number, high: number) => Math.max(Math.min(low, high), Math.min(high, n));
    const long = time.x(time.to, stretch) * time.zoom;
    scene.camera = {
      x: within(transform.x, width - right - long, left),
      y: within(zooms ? camera.y : transform.y, height - bottom - time.height * time.zoom, top),
      zoom: time.zoom,
    };
    if (stretch !== scene.stretch) {
      scene.stretch = stretch;
      scene.boxes = scene.picture.boxes = time.at(stretch);
      this.morph = null;
    }
    this.hold(scene.camera, stretch);
    this.dirty = true;
  }

  /** Slides a run along time only as far as it takes to keep a bar out from under the card. */
  uncover(index: number | null, inset: Inset) {
    this.room = inset;
    const { boxes, camera, stretch, width, height } = this.scene!;
    let { x, y } = camera;
    if (index !== null) {
      const at = this.placeOf(this.boxOf(index));
      const [right, low] = [width - inset.right - 12, height - inset.bottom - 24];
      x -= Math.max(0, Math.min(at.x + at.width / 2 - right, at.x - at.width / 2 - inset.left));
      // when it has to move at all, what comes after the bar shows too, as far as there is room
      const end = Math.max(
        ...boxes.map((_, i) => this.placeOf(this.boxOf(i))).map((b) => b.y + b.height / 2),
      );
      if (at.y > low)
        y -= Math.max(at.y - low, Math.min(end + 12 - (height - inset.bottom), at.y - inset.top - 40));
    }
    this.fly({ x, y, zoom: stretch });
  }

  /** Slides the map up as far as it takes to keep tiles out from under what lies over its lower edge. */
  lift(list: number[], inset: Inset): boolean {
    this.room = inset;
    const { height } = this.scene!;
    // it may still be on its way to them
    const camera = this.bound;
    const ends = list.map((i) => this.boxOf(i)).map((b) => (b.y + b.height / 2) * camera.zoom + camera.y);
    // what is outside the window was not on show before either
    const over = Math.max(...ends.filter((y) => y < height)) + 8 - (height - inset.bottom);
    if (over > 0) this.fly({ ...camera, y: camera.y - over });
    return over > 0;
  }

  /** Stretches time until this part of the run fills the screen. */
  stretchTo(from: number, to: number) {
    const time = this.scene!.picture as TimePicture;
    const { left, right } = this.room;
    const free = this.scene!.width - left - right;
    const part = (time.x(to, 1) - time.x(from, 1)) * time.zoom;
    const k = Math.max(1, Math.min(MOST, (free / Math.max(1, part)) * 0.9));
    const x = left + free / 2 - ((time.x(from, k) + time.x(to, k)) / 2) * time.zoom;
    this.fly({ x, y: this.camera.y, zoom: k });
  }

  update(
    change: Partial<
      Pick<Scene, 'selected' | 'hovered' | 'lit' | 'hits' | 'run' | 'head' | 'stageOf' | 'nameOf'>
    >,
  ) {
    if (!this.scene) return;
    Object.assign(this.scene, change);
    this.dirty = true;
  }

  fly({ x, y, zoom }: Scene['camera'], ms = TURN) {
    // a card can take so much room that the map goes further away
    const [least, most] = this.zoom.scaleExtent();
    this.zoom.scaleExtent([Math.min(least, zoom), most]);
    const target = zoomIdentity.translate(x, y).scale(zoom);
    const stage = select(this.stage);
    if (ms && !calm) {
      const goal = (this.goal = { x, y, zoom });
      stage
        .transition()
        .duration(ms)
        .ease(easeCubicOut)
        .call(this.zoom.transform, target)
        .on('end.goal interrupt.goal cancel.goal', () => {
          if (this.goal === goal) this.goal = null;
        });
    } else stage.interrupt().call(this.zoom.transform, target);
  }

  /** Whether all of it is in the space that is left, and no smaller than it takes. */
  fits(inset: Inset) {
    const { view, picture, width, height } = this.scene!;
    const { x, y, zoom } = this.bound;
    if (view.kind === 'time') return zoom === 1 && Math.abs(y - inset.top) < 2;
    const free = { width: width - inset.left - inset.right, height: height - inset.top - inset.bottom };
    const { all, zoom: far } = spread(picture, free);
    const [left, top] = [all.x * zoom + x, all.y * zoom + y];
    return (
      zoom > Math.min(far * 0.9, READABLE / NAME) &&
      left > inset.left - 2 &&
      top > inset.top - 2 &&
      left + all.width * zoom < width - inset.right + 2 &&
      top + all.height * zoom < height - inset.bottom + 2
    );
  }

  /**
   * The whole picture, in the space that is left. When `readable`, never so small that names cannot be read: then the
   * picture starts at its beginning and runs on past the edge, unless more of the `wanted` tables show further on.
   */
  fit(inset: Inset, readable: boolean, wanted: number[] = []) {
    if (this.scene!.view.kind === 'time') return this.fly({ x: inset.left, y: inset.top, zoom: 1 });
    const { view, picture, width, height } = this.scene!;
    if (picture.pages) {
      // where nothing is wrong, the domain with the most tables says more than an empty one
      const tables = view.tiles.flatMap((t) => Array<number>(t.more?.keys.length ?? 1).fill(t.index));
      const on = (wanted.length ? wanted : tables).map((i) => this.pageOf(i));
      const count = picture.pages.stops.map(() => 0);
      for (const page of on) count[page]++;
      const page = on.reduce((best, p) => (count[p] > count[best] ? p : best), on[0] ?? 0);
      return this.turnTo(page, inset, wanted[on.indexOf(page)], this.morph ? TURN : 0);
    }
    const free = { width: width - inset.left - inset.right, height: height - inset.top - inset.bottom };
    const { all, zoom: far } = spread(picture, free);
    const zoom = readable ? Math.max(far, READABLE / NAME) : far;
    let x = inset.left + Math.max(0, free.width - all.width * zoom) / 2 - all.x * zoom;
    let y = inset.top + Math.max(0, free.height - all.height * zoom) / 2 - all.y * zoom;
    if (wanted.length) {
      const { vertical, lanes } = picture;
      const on = wanted.map((i) => picture.boxes[i]);
      /** Moves on by whole lanes, or no further than it takes. */
      const along = (at: number, ends: [number, number][], low: number, high: number, by: typeof lanes) => {
        const shows = (at: number) => ends.filter(([a, b]) => a * zoom + at >= low && b * zoom + at <= high);
        const stops = by.length
          ? by.map((lane) => low - (lane.at - lane.size / 2) * zoom)
          : ends.map(([, b]) => high - 12 - b * zoom);
        return stops
          .filter((stop) => stop < at)
          .sort((a, b) => b - a)
          .reduce((best, stop) => (shows(stop).length > shows(best).length ? stop : best), at);
      };
      const [across, down] = [
        on.map((b): [number, number] => [b.x - b.width / 2, b.x + b.width / 2]),
        on.map((b): [number, number] => [b.y - b.height / 2, b.y + b.height / 2]),
      ];
      x = along(x, across, inset.left, width - inset.right, vertical ? lanes : []);
      y = along(y, down, inset.top + 14, height - inset.bottom, vertical ? [] : lanes);
    }
    this.fly({ x, y, zoom }, this.morph || !readable ? TURN : 0);
  }

  /**
   * Brings a set of tiles into the free space, moving no more than needed. Names stay readable, so if there is too
   * little room for them all, it is `main` that comes into view. Goes by where the camera was at `camera`.
   */
  frame(tiles: Iterable<number>, inset: Inset, main?: number, camera = this.camera) {
    const { picture, width, height } = this.scene!;
    if (picture.pages) return this.reveal(main ?? Math.min(...tiles), inset);
    const area = extent([...tiles].map((i) => picture.boxes[i]));
    const least = Math.min(camera.zoom, READABLE / NAME);
    const [wide, high] = [width - inset.left - inset.right, height - inset.top - inset.bottom];
    const margin = 30;
    // a long path needs all the room there is
    const side = area.width * least > wide - 2 * margin ? 4 : margin;
    const free = { width: wide - 2 * side, height: high - 2 * margin };
    const zoom = Math.max(least, Math.min(camera.zoom, free.width / area.width, free.height / area.height));
    if (main !== undefined) {
      // when not all of it fits, then the main one, and after it as much as there is room for
      const centre = extent([picture.boxes[main]]);
      const from = (start: number, size: number, own: number, ownSize: number, room: number) => {
        // what fits to the pixel can come out a hair too long
        if (size * zoom < room + 0.5) return [start, size];
        const rest = Math.min(start + size - own, room / zoom);
        return [own, Math.max(ownSize, rest)];
      };
      [area.x, area.width] = from(area.x, area.width, centre.x, centre.width, free.width);
      [area.y, area.height] = from(area.y, area.height, centre.y, centre.height, free.height);
    }
    const middle = { x: (width / 2 - camera.x) / camera.zoom, y: (height / 2 - camera.y) / camera.zoom };
    const slide = (start: number, size: number, low: number, room: number, margin: number) =>
      start > low - margin && start + size < low + room + margin
        ? 0
        : Math.min(Math.max(start, low), low + room - size) - start;
    let x = width / 2 - middle.x * zoom;
    let y = height / 2 - middle.y * zoom;
    x += slide(area.x * zoom + x, area.width * zoom, inset.left + side, free.width, side);
    y += slide(area.y * zoom + y, area.height * zoom, inset.top + margin, free.height, margin);
    this.fly({ x, y, zoom });
  }

  /** On a tall screen a folded layer leaves room, which goes to the first layers when both can be in view. */
  settle(folded: number, inset: Inset) {
    const { view, picture, height, camera } = this.scene!;
    if (picture.pages) {
      const { stage } = view.tiles[folded];
      const here = this.domainsOn(this.page, this.scene!);
      const own = view.tiles.find((t) => t.stage === stage && here.includes(t.domain));
      return this.turnTo(this.page, inset, own?.index);
    }
    const y = inset.top - spread(picture, this.scene!).all.y * camera.zoom;
    const there = picture.boxes[folded].y * camera.zoom + y;
    if (y > camera.y && there < height - inset.bottom) this.fly({ ...camera, y });
  }

  /** On a phone the zoom stays; the map only slides when the tile is off the screen, under the card or under a name. */
  reveal(index: number, inset: Inset) {
    const { picture, width, height } = this.scene!;
    // where it is on its way to, not where it happens to be
    const camera = this.bound;
    if (picture.pages) return this.turnTo(this.pageOf(index), inset, index);
    const box = picture.boxes[index];
    const [x, y] = [box.x * camera.zoom + camera.x, box.y * camera.zoom + camera.y];
    const half = (box.width * camera.zoom) / 2 + 8;
    const under = inset.top + 12 + (box.height * camera.zoom) / 2 - y;
    const over = Math.max(0, y - (height - inset.bottom - 60)) || -Math.max(0, under);
    const aside = Math.max(0, x + half - width + inset.right) - Math.max(0, half - x);
    if (over || aside) this.fly({ ...camera, x: camera.x - aside, y: camera.y - over });
  }

  /** Whether the middle of a tile is in the free part of the screen. */
  sees(index: number, inset: Inset) {
    const { width, height } = this.scene!;
    const { x, y } = this.placeOf(this.boxOf(index));
    return x > inset.left && x < width - inset.right && y > inset.top && y < height - inset.bottom;
  }

  tileAt(clientX: number, clientY: number): number | null {
    if (!this.scene) return null;
    const { camera, boxes } = this.scene;
    const { left, top } = this.inStage(clientX, clientY);
    const [x, y] = [(left - camera.x) / camera.zoom, (top - camera.y) / camera.zoom];
    if (asBlocks(this.scene) > 0.5 || top < this.header) return null;
    let best: number | null = null;
    // along time the rows are close together, and the name of a task is right above its first bar
    let nearest = (this.scene.view.kind === 'time' ? 2 : 8) / camera.zoom;
    const near = (b: Box, i: number) => {
      const outside = Math.max(Math.abs(x - b.x) - b.width / 2, Math.abs(y - b.y) - b.height / 2);
      if (outside < nearest) [best, nearest] = [i, outside];
    };
    boxes.forEach(near);
    this.guests?.forEach(near);
    return best;
  }

  /** From far away the map shows whole groups, and this finds the one under the pointer. */
  blockAt(clientX: number, clientY: number): Block | null {
    if (!this.scene || asBlocks(this.scene) <= 0.5) return null;
    const { left, top } = this.inStage(clientX, clientY);
    if (top < this.header) return null;
    const { camera, picture } = this.scene;
    const [x, y] = [(left - camera.x) / camera.zoom, (top - camera.y) / camera.zoom];
    const reach = 6 / camera.zoom;
    const inside = ({ box: b }: Block) =>
      Math.abs(x - b.x) < b.width / 2 + reach && Math.abs(y - b.y) < b.height / 2 + reach;
    return picture.blocks.find(inside) ?? null;
  }

  /** Goes near enough to a group to read its names. */
  enter({ box }: Block, inset: Inset) {
    const { width, height } = this.scene!;
    const zoom = (READABLE + 2) / NAME;
    const x = (inset.left + width - inset.right) / 2 - box.x * zoom;
    const y = Math.max(
      (inset.top + height - inset.bottom) / 2 - box.y * zoom,
      inset.top - (box.y - box.height / 2) * zoom,
    );
    this.fly({ x, y, zoom });
  }

  /** The task whose name is under the pointer, while a run is laid along time. */
  frameAt(clientX: number, clientY: number): Frame | null {
    if (this.scene?.view.kind !== 'time') return null;
    const { camera, picture, stretch } = this.scene;
    const { frames, x: at } = picture as TimePicture;
    const { left, top } = this.inStage(clientX, clientY);
    const [x, y] = [(left - camera.x) / camera.zoom, (top - camera.y) / camera.zoom];
    const inside = ({ span, y: start, height }: Frame) =>
      span?.start !== undefined &&
      y > start &&
      y < start + height &&
      x > at(span.start, stretch) &&
      x < at(span.end!, stretch);
    return frames.find(inside) ?? null;
  }

  /** Where the stage is in the window, in pixels of the app. */
  get area() {
    const { left, top, width, height } = this.stage.getBoundingClientRect();
    const by = scale();
    return { left: left / by, top: top / by, width: width / by, height: height / by };
  }

  private inStage(clientX: number, clientY: number) {
    const { left, top } = this.area;
    return { left: clientX / scale() - left, top: clientY / scale() - top };
  }

  /** Where a table is in this stage, or the tile it is folded into. */
  find(key: string | null): Box | null {
    const { view, boxes } = this.scene ?? {};
    const index = key === null || !view ? undefined : indexOf(view, key);
    return index === undefined ? null : this.placeOf(boxes![index]);
  }

  /** Tables of other pages that are shown on this one. */
  private get guests() {
    return this.scene!.picture.pages?.sheets[this.page]?.guests;
  }

  boxOf(index: number): Box {
    return this.guests?.get(index) ?? this.scene!.boxes[index];
  }

  /** Where something on the map is in the window right now. */
  placeOf(box: Box): Box {
    const { x, y, zoom } = this.scene!.camera;
    return { x: box.x * zoom + x, y: box.y * zoom + y, width: box.width * zoom, height: box.height * zoom };
  }

  private tick = (now: number) => {
    this.frameId = requestAnimationFrame(this.tick);
    const { scene, canvas } = this;
    if (!scene) return;
    if (this.morph) this.step(scene, now);
    const [w, h] = [scene.width, scene.height].map((side) => Math.round(side * scene.density));
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
      this.dirty = true;
    }
    if (!this.dirty) return;
    this.dirty = false;
    paint(canvas.getContext('2d')!, scene);
    for (const listener of this.listeners) listener(scene);
  };

  private step(scene: Scene, now: number) {
    const t = Math.min(1, (now - this.morph!.start) / TURN);
    const k = easeCubicOut(t);
    scene.boxes = scene.picture.boxes.map((to, i) => {
      const from = this.morph!.from.get(i);
      if (!from) return to;
      return {
        x: from.x + (to.x - from.x) * k,
        y: from.y + (to.y - from.y) * k,
        width: from.width + (to.width - from.width) * k,
        height: from.height + (to.height - from.height) * k,
      };
    });
    scene.arrival = k;
    this.dirty = true;
    if (t < 1) return;
    scene.boxes = scene.picture.boxes;
    this.morph = null;
  }
}
