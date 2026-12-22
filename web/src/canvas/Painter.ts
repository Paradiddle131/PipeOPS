import { easeCubicOut } from 'd3-ease';
import { interpolate } from 'd3-interpolate';
import { select } from 'd3-selection';
import 'd3-transition';
import { zoom as d3zoom, zoomIdentity, type D3ZoomEvent, type ZoomBehavior } from 'd3-zoom';
import type { View } from '../graph/types.ts';
import { extent, type Box, type Picture } from './layout.ts';
import { paint, type Scene } from './paint.ts';

export interface Inset {
  top: number;
  right: number;
  bottom: number;
  left: number;
}

/** What the browser tests read, because painted tiles are not in the page. */
declare global {
  interface Window {
    lineage?: { scene: Scene };
  }
}

/** Long enough to see where a table went, and nothing else moves. */
const TURN = 320;
const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;

/** Owns the camera and the frame loop, outside React so that nothing renders while you pan. */
export class Painter {
  private stage: HTMLElement;
  private canvas: HTMLCanvasElement;
  private scene: Scene | null = null;
  private zoom: ZoomBehavior<HTMLElement, unknown>;
  private listeners = new Set<(scene: Scene) => void>();
  private morph: { from: Map<number, Box>; start: number } | null = null;
  private dirty = true;
  private shot: { camera: Scene['camera']; at: number } | null = null;
  private lastMove = 0;
  private frameId = 0;

  constructor(stage: HTMLElement, canvas: HTMLCanvasElement) {
    this.stage = stage;
    this.canvas = canvas;
    this.zoom = d3zoom<HTMLElement, unknown>()
      .scaleExtent([0.02, 3])
      .clickDistance(6)
      .interpolate(interpolate)
      .on('zoom', (e: D3ZoomEvent<HTMLElement, unknown>) => {
        if (!this.scene) return;
        this.scene.camera = { x: e.transform.x, y: e.transform.y, zoom: e.transform.k };
        this.lastMove = performance.now();
        this.dirty = true;
      });
    select(stage).call(this.zoom).on('dblclick.zoom', null);
    document.fonts?.ready.then(() => (this.dirty = true));
    this.frameId = requestAnimationFrame(this.tick);
  }

  get camera() {
    return this.scene!.camera;
  }

  stop() {
    cancelAnimationFrame(this.frameId);
    select(this.stage).on('.zoom', null);
  }

  /** Calls back whenever something on screen moved, and once right away. */
  onFrame(listener: (scene: Scene) => void) {
    this.listeners.add(listener);
    this.dirty = true;
    return () => void this.listeners.delete(listener);
  }

  /**
   * Puts a new picture on screen, where every table travels from its old place to the new one. With `steady`, the
   * first table of that cell stays put on screen and the rest makes room around it.
   */
  show(view: View, picture: Picture, screen: { width: number; height: number }, steady?: string) {
    const old = this.scene;
    const from = new Map<number, Box>();
    let camera = old?.camera ?? { x: 0, y: 0, zoom: 1 };
    if (old) {
      const anchor = steady && view.tiles.find((t) => t.cell === steady);
      const before = anchor ? old.view.byKey.get(anchor.key) : undefined;
      const shift = { x: 0, y: 0 };
      if (anchor && before !== undefined) {
        shift.x = picture.boxes[anchor.index].x - old.boxes[before].x;
        shift.y = picture.boxes[anchor.index].y - old.boxes[before].y;
        camera = { ...camera, x: camera.x - shift.x * camera.zoom, y: camera.y - shift.y * camera.zoom };
      }
      for (const t of view.tiles) {
        // a table that was folded away comes out of the tile that stood for it
        const was = old.view.byKey.get(t.key) ?? old.view.byKey.get(`more|${t.cell}`);
        if (was === undefined) continue;
        const { x, y, size } = old.boxes[was];
        from.set(t.index, { x: x + shift.x, y: y + shift.y, size });
      }
    }
    this.morph = from.size && !calm ? { from, start: performance.now() } : null;
    this.scene = {
      view,
      picture,
      boxes: picture.boxes,
      camera,
      ...screen,
      density: Math.min(2, devicePixelRatio || 1),
      selected: null,
      hovered: null,
      lit: null,
      hits: null,
      arrival: 1,
    };
    window.lineage = { scene: this.scene };
    if (steady) this.fly(camera, 0);
    this.dirty = true;
  }

  update(change: Partial<Pick<Scene, 'selected' | 'hovered' | 'lit' | 'hits'>>) {
    if (!this.scene) return;
    Object.assign(this.scene, change);
    this.dirty = true;
  }

  fly({ x, y, zoom }: Scene['camera'], ms = TURN) {
    const target = zoomIdentity.translate(x, y).scale(zoom);
    const stage = select(this.stage);
    if (ms && !calm) stage.transition().duration(ms).ease(easeCubicOut).call(this.zoom.transform, target);
    else stage.interrupt().call(this.zoom.transform, target);
  }

  /** The whole picture, in the space that is left. */
  fit(inset: Inset) {
    const { picture, width, height, view } = this.scene!;
    const all = extent(picture.boxes);
    for (const r of picture.regions) {
      const right = Math.max(all.x + all.width, r.x + r.width);
      const bottom = Math.max(all.y + all.height, r.y + r.height);
      all.x = Math.min(all.x, r.x);
      all.y = Math.min(all.y, r.y);
      all.width = right - all.x;
      all.height = bottom - all.y;
    }
    // names hang below the last row, and stick out at the sides where there is no band around the tiles
    const below = view.kind === 'follow' || (view.kind === 'tables' && picture.vertical) ? 38 : 0;
    const beside = view.kind === 'follow' ? 40 : 0;
    const free = {
      width: width - inset.left - inset.right - 2 * beside,
      height: height - inset.top - inset.bottom - below,
    };
    const zoom = Math.min(1.3, free.width / all.width, free.height / all.height);
    const x = inset.left + beside + (free.width - all.width * zoom) / 2 - all.x * zoom;
    const y = inset.top + (free.height - all.height * zoom) / 2 - all.y * zoom;
    this.fly({ x, y, zoom }, this.morph ? TURN : 0);
  }

  /** Brings a set of tiles into the free space, moving no more than needed. */
  frame(tiles: Iterable<number>, inset: Inset) {
    const { picture, width, height, camera } = this.scene!;
    const area = extent([...tiles].map((i) => picture.boxes[i]));
    const margin = 30;
    const free = {
      width: width - inset.left - inset.right - 2 * margin,
      height: height - inset.top - inset.bottom - 2 * margin,
    };
    const zoom = Math.min(camera.zoom, free.width / area.width, free.height / area.height);
    const middle = { x: (width / 2 - camera.x) / camera.zoom, y: (height / 2 - camera.y) / camera.zoom };
    const slide = (start: number, size: number, low: number, room: number) =>
      Math.min(Math.max(start, low), low + room - size) - start;
    let x = width / 2 - middle.x * zoom;
    let y = height / 2 - middle.y * zoom;
    x += slide(area.x * zoom + x, area.width * zoom, inset.left + margin, free.width);
    y += slide(area.y * zoom + y, area.height * zoom, inset.top + margin, free.height);
    this.fly({ x, y, zoom });
  }

  /** On a phone the zoom stays; the map only slides when the card would cover the tapped tile. */
  reveal(index: number, inset: Inset) {
    const { picture, height, camera } = this.scene!;
    const y = picture.boxes[index].y * camera.zoom + camera.y;
    const lowest = height - inset.bottom - 60;
    if (y > lowest) this.fly({ ...camera, y: camera.y - (y - lowest) });
  }

  tileAt(clientX: number, clientY: number): number | null {
    if (!this.scene) return null;
    const { camera, boxes } = this.scene;
    const area = this.stage.getBoundingClientRect();
    const x = (clientX - area.left - camera.x) / camera.zoom;
    const y = (clientY - area.top - camera.y) / camera.zoom;
    let best: number | null = null;
    let nearest = 14 / camera.zoom;
    boxes.forEach((b, i) => {
      const outside = Math.max(Math.abs(x - b.x), Math.abs(y - b.y)) - b.size / 2;
      if (outside < nearest) [best, nearest] = [i, outside];
    });
    return best;
  }

  /** Where a tile is in the window right now. */
  placeOf(index: number): Box {
    const { camera, boxes } = this.scene!;
    const { x, y, size } = boxes[index];
    return { x: x * camera.zoom + camera.x, y: y * camera.zoom + camera.y, size: size * camera.zoom };
  }

  private tick = (now: number) => {
    this.frameId = requestAnimationFrame(this.tick);
    const { scene, canvas } = this;
    if (!scene) return;
    if (this.morph) this.step(scene, now);
    const [w, h] = [scene.width * scene.density, scene.height * scene.density];
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
      this.dirty = true;
    }
    if (!this.dirty) return;
    this.paint(scene, now);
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
        size: from.size + (to.size - from.size) * k,
      };
    });
    scene.arrival = k;
    this.dirty = true;
    if (t < 1) return;
    scene.boxes = scene.picture.boxes;
    this.morph = null;
  }

  /** While a large map moves, the last picture slides along and is painted again only now and then. */
  private paint(scene: Scene, now: number) {
    const links = scene.view.links.length;
    const heavy = links > 150 && !this.morph;
    const pause = links > 900 ? 420 : 160;
    const settling = now - this.lastMove < (links > 900 ? 220 : 110);
    if (heavy && settling && this.shot && now - this.shot.at < pause) {
      const k = scene.camera.zoom / this.shot.camera.zoom;
      const x = scene.camera.x - this.shot.camera.x * k;
      const y = scene.camera.y - this.shot.camera.y * k;
      this.canvas.style.transform = `translate(${x}px, ${y}px) scale(${k})`;
      return;
    }
    paint(this.canvas.getContext('2d')!, scene);
    this.canvas.style.transform = '';
    this.shot = { camera: scene.camera, at: now };
    this.dirty = false;
  }
}
