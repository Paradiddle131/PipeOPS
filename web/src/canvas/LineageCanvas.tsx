import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { PartTip } from '../columns/Panels.tsx';
import type { Stage, Tile, View } from '../graph/types.ts';
import { markOf, type OnMap } from '../trace/paint.ts';
import type { Frame, TimePicture } from '../trace/timeline.ts';
import { TaskTip, WorkTip } from '../trace/Work.tsx';
import { useKept } from '../panels/Grip.tsx';
import { BlockTip, TileTip } from '../panels/Tips.tsx';
import type { Group } from '../graph/arrange.ts';
import type { Way } from './phone.ts';
import { Labels } from './Labels.tsx';
import {
  below,
  HEAD,
  isFlat,
  layout,
  renew,
  type Block,
  type Box,
  type Picture,
  type Screen,
  type Widths,
} from './layout.ts';
import type { Scene } from './paint.ts';
import { indexOf, Painter, type Inset } from './Painter.ts';
import { scale, sides } from '../size.ts';

interface Props {
  view: View;
  /** Where the tables of a run along time go. The map works that out here. */
  time: TimePicture | null;
  /** The run on show, and a moment in it. */
  run: OnMap | null;
  all: View;
  /** Every table as last reported. When only this changed there is news, and nothing may move for it. */
  news: View;
  /** The camera shows everything again when this changes. */
  scope: string;
  /** The platform, which keeps its own widths. */
  name: string;
  selected: number | null;
  /** Tiles on the selected path. */
  lit: Set<number> | null;
  /** Tiles that pass the filter. */
  hits: Set<number> | null;
  /** The cell someone just asked to see more or less of. */
  turned: string | null;
  /** Room taken by whatever floats above the canvas. */
  inset: Inset;
  /** Changes when someone asks to see everything again. */
  fitted: number;
  /** Says when asking to see all of it would change something, and when not any more. */
  onLoose?: (loose: boolean) => void;
  /** What the controls leave for the map. */
  room?: (screen: Screen) => Screen;
  /** The table someone points at in the other half of the screen, and a way to tell it the same. */
  pointed?: string | null;
  onPoint?: (key: string | null) => void;
  onPainter?: (painter: Painter | null) => void;
  onPick: (index: number | null) => void;
  onOpen: (index: number) => void;
  onDomain: (domain: string) => void;
  /** Lanes are domains unless this says so. */
  by?: Group;
  onStage: (column: number) => void;
  onFold?: (stage: Stage) => void;
  /** A thumb goes from domain to domain. */
  paged?: boolean;
}

/** Two presses within this many milliseconds are one double press. */
export const TWICE = 380;
const LONG_PRESS = 420;
/** The names of domains beside their numbers, on a phone. */
const GUTTER = 106;
const scopeOn = (scope: string, { width, height }: Screen, way?: Way) => `${scope}|${width}|${height}|${way}`;

/** What the floating controls leave of the screen. */
export const mapRoom = (screen: Screen): Screen => {
  const { width, height } = screen;
  const { left, right } = sides();
  const taken = (isFlat(screen) ? HEAD.flat : HEAD.usual) + below(screen);
  return {
    width: Math.max(200, width - (width >= height ? 158 : 16) - left - right),
    height: Math.max(200, height - taken - 22),
  };
};

/** Pan, pinch and zoom come from d3-zoom, and the picture is painted. */
export function LineageCanvas(props: Props) {
  const { view, time, run, all, news, scope, name, selected, lit, hits, turned, fitted, onPick, onOpen } =
    props;
  /** On a phone the whole platform is on one screen as numbers, until a table is chosen. */
  const [whole, setWhole] = useState(false);
  const way =
    !props.paged || view.kind !== 'lanes'
      ? undefined
      : whole && !run && selected === null
        ? 'whole'
        : 'pages';
  const inset = useMemo(
    () =>
      way === 'whole' ? { ...props.inset, left: GUTTER, right: 10, top: props.inset.top - 20 } : props.inset,
    [props.inset, way],
  );
  /** The domain to open when the numbers go away. */
  const goal = useRef<string | null>(null);
  const goTo = (domain: string | null) => {
    goal.current = domain;
    setWhole(domain === null);
  };
  const { room = mapRoom, pointed: other = null, onPoint, onPainter, onLoose } = props;
  /** Everything that moves the map when dragged: the stage, and the names over it. */
  const map = useRef<HTMLDivElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [painter, setPainter] = useState<Painter | null>(null);
  const [screen, setScreen] = useState<{ width: number; height: number } | null>(null);
  const [tip, setTip] = useState<number | Block | Frame | null>(null);
  const lastTap = useRef({ key: '', at: 0, x: 0, y: 0 });
  const press = useRef({ timer: 0, x: 0, y: 0, held: false });
  const pointer = useRef({ x: 0, y: 0 });
  const returnTo = useRef<Scene['camera'] | null>(null);
  /** The run the camera went to, and where it was there before a table was chosen. */
  const within = useRef<{ run: string; from?: Scene['camera'] } | null>(null);
  /** Where the camera was before it made room for what lies over the lower edge. */
  const lifted = useRef<Scene['camera'] | null>(null);
  const shown = useRef('');
  const opened = useRef('');
  /** The table the camera went to last, and where it was before that. */
  const went = useRef<{ to: string; from: Scene['camera'] } | null>(null);
  const failure = useRef('');
  /** Where the camera was in the views left so far, to come back to. */
  const cameras = useRef(new Map<string, Scene['camera']>());

  useLayoutEffect(() => {
    const p = new Painter(map.current!, canvas.current!);
    const observer = new ResizeObserver(([e]) =>
      setScreen({ width: Math.round(e.contentRect.width), height: Math.round(e.contentRect.height) }),
    );
    observer.observe(map.current!);
    setPainter(p);
    onPainter?.(p);
    return () => {
      observer.disconnect();
      p.stop();
      onPainter?.(null);
    };
  }, []);

  const wide = screen && screen.width >= screen.height;
  const [widths, setWidths] = useKept<Widths>(`layers of ${name}`, {});
  const drawn = useRef(widths);
  const before = useRef<{ news: View; view: View; picture?: Picture | null }>({ news, view });
  const fresh = before.current.news !== news;
  /** All rows of numbers stay above whatever lies over the lower edge. */
  const low = way === 'whole' || !screen ? inset.bottom : below(screen);
  const free = ({ width, height }: Screen) =>
    way
      ? { width: width - inset.left - inset.right, height: height - inset.top - low }
      : room({ width, height });
  const picture = useMemo(() => {
    if (!screen || time) return screen && time;
    const { view: was, picture: old } = before.current;
    const same = fresh && old && drawn.current === widths && shown.current === scopeOn(scope, screen, way);
    return (same && renew(old, was, view)) || layout(view, free(screen), widths, way);
  }, [view, time, screen, widths, way, low]);

  // before the next press, which would otherwise look for its table in the picture before this one
  useLayoutEffect(() => {
    if (!picture || !screen || !painter) return;
    const { view: old, picture: drew } = before.current;
    setTip((on) =>
      !fresh ? null : typeof on === 'number' ? (indexOf(view, old.tiles[on]?.key) ?? null) : on,
    );
    const now = scopeOn(scope, screen, way);
    const same = shown.current === now;
    const dragged = same && drawn.current !== widths;
    drawn.current = widths;
    if (shown.current && !same && !time) cameras.current.set(shown.current, painter.camera);
    painter.show(view, picture, screen, {
      steady: same && !dragged && !fresh ? (turned ?? view.tiles[0]?.cell) : undefined,
      anchored: same && fresh,
      still: dragged || fresh,
      inset,
    });
    if (dragged && !Object.keys(widths).length) painter.fit(inset, false);
    if (time || dragged) return;
    shown.current = now;
    if (!same) {
      returnTo.current = went.current = null;
      if (within.current) within.current.from = undefined;
      const before = cameras.current.get(now);
      if (before) painter.fly(before, 0);
      else {
        within.current = null;
        const waits = (t: Tile) => t.why?.waits ?? 0;
        const began = view.tiles
          .filter((t) => t.why || t.status === 'failed')
          .sort((a, b) => waits(b) - waits(a))
          .map((t) => t.index);
        painter.fit(inset, true, view.centre === undefined ? began : [view.centre]);
      }
      if (goal.current && picture.pages?.stops.length) painter.turnTo(painter.pageWith(goal.current), inset);
      goal.current = null;
    } else if (!fresh) {
      const cell = view.tiles.filter((t) => t.cell === turned).map((t) => t.index);
      if (cell.length) painter.frame(cell, inset);
      // the others get what a folded layer leaves
      const shut = (of?: Picture | null) => of?.layers?.filter((l) => l.shut).length;
      const at = view.tiles.findIndex((t) => t.stage === turned);
      if (at >= 0 && shut(picture) !== shut(drew)) painter.frame(view.tiles.keys(), inset, at);
      else if (at >= 0 && picture.vertical) painter.settle(at, inset);
    }
  }, [picture, screen, painter]);

  useLayoutEffect(() =>
    painter?.update({
      selected,
      lit,
      hits,
      run,
      head: run?.head ?? null,
      hovered: typeof tip === 'number' ? tip : other === null ? null : (indexOf(view, other) ?? null),
      stageOf: (node) => all.tiles[all.byKey.get(node)!]?.stage,
      nameOf: (node) => all.tiles[all.byKey.get(node)!]?.name ?? node,
    }),
  );

  /** Brings an open run into view, by what failed in it. */
  const goToRun = (run: OnMap) => {
    const part = view.tiles.filter((t) => !markOf(run, t).absent);
    const alone = view.tiles.every((t) => t.stage === 'source' || part.includes(t));
    const main = part.find((t) => markOf(run, t).status === 'failed') ?? part[0];
    if (!main) return;
    within.current = { run: run.run.id };
    returnTo.current ??= painter!.bound;
    // a map of this run alone shows all of itself, with what it reads from
    if (alone) return painter!.fit(inset, true, [main.index]);
    painter!.frame(
      part.map((t) => t.index),
      inset,
      main.index,
    );
  };
  // the card is beside the map or below it, and can be given more room there
  const covered = `${inset.right} ${inset.bottom}`;
  // a tap frames the lit path in the space that is left, and letting go returns to where you were
  useEffect(() => {
    const arrived = opened.current !== shown.current;
    opened.current = shown.current;
    if (!picture || !painter || time) return;
    if (view.kind === 'follow') {
      // it fits the screen as it is, and only the card can be in the way
      if (selected === null) return;
      // how high that is may be known only when the camera is on its way
      if (painter.bound !== painter.camera) painter.fit(inset, true, [view.centre ?? selected]);
      else if (!arrived) painter.reveal(selected, inset);
    } else if (selected !== null) {
      returnTo.current ??= painter.bound;
      if (within.current) within.current.from ??= painter.bound;
      const { key } = view.tiles[selected];
      // when only the room beside the card changed, the map takes back what it gave
      if (went.current?.to !== key || painter.moved) went.current = { to: key, from: painter.bound };
      if (wide && lit) painter.frame(lit, inset, selected, went.current.from);
      else painter.reveal(selected, inset);
    } else if (run) {
      // a link can open a table of a run, and nobody has seen the run itself then
      if (within.current?.run !== run.run.id) goToRun(run);
      else if (within.current.from) painter.fly(within.current.from);
      if (within.current) within.current.from = undefined;
    } else if (returnTo.current) {
      painter.fly(returnTo.current);
      returnTo.current = null;
    }
    // another map with the same table chosen, such as that of a run, has to keep it clear as well
  }, [selected === null ? null : view.tiles[selected].key, covered, screen, scope, !picture, painter]);
  useEffect(() => {
    if (!picture || !painter || !time) return;
    // a run that failed opens on where that began
    const fresh = failure.current !== time.trace.run.id;
    failure.current = time.trace.run.id;
    const [cause] = fresh ? (run?.origin ?? []) : [];
    painter.uncover(selected ?? (cause === undefined ? undefined : indexOf(view, cause)) ?? null, inset);
  }, [selected === null ? null : view.tiles[selected].key, covered, !picture, time?.trace.run.id, painter]);
  // a run opened on the map comes into view, and closing it returns to where you were
  useEffect(() => {
    if (!run) within.current = null;
    if (!picture || !painter || time || selected !== null || view.kind === 'follow') return;
    if (run) {
      if (within.current?.run !== run.run.id) goToRun(run);
    } else if (returnTo.current) {
      painter.fly(returnTo.current);
      returnTo.current = null;
    }
  }, [run?.run.id, !time, !picture, painter]);
  // a state asked for shows at least one of its tables, and none of them is under what says why
  useEffect(() => {
    if (!picture || !painter || selected !== null || time || fresh) return;
    if (!hits?.size) {
      if (lifted.current && !painter.moved) painter.fly(lifted.current);
      lifted.current = null;
      return;
    }
    const list = [...hits];
    if (!list.some((i) => painter.sees(i, inset))) return painter.frame(list, inset, list[0]);
    const from = painter.bound;
    if (painter.lift(list, inset)) lifted.current ??= from;
  }, [hits && [...hits].map((i) => view.tiles[i].key).join(), inset.bottom, !picture, painter]);
  /** Layers have another width than usual. */
  const resized = !time && Object.keys(widths).length > 0;
  useEffect(() => {
    setTip(null);
    // a map that opens later was not asked
    if (!fitted || !painter) return;
    if (picture?.pages) setWhole(!whole);
    else if (resized && painter.fits(inset)) setWidths({});
    else painter.fit(inset, false);
  }, [fitted]);
  useEffect(() => {
    if (!painter || !onLoose) return;
    const stop = painter.onFrame(() => onLoose(resized || !painter.fits(inset)));
    return () => {
      stop();
      onLoose(false);
    };
  }, [painter, inset, resized]);

  useEffect(() => void (painter && (painter.onWhole = goTo)));
  useEffect(() => void (before.current = { news, view, picture }));

  const under = (e: React.MouseEvent) =>
    painter!.blockAt(e.clientX, e.clientY) ??
    painter!.tileAt(e.clientX, e.clientY) ??
    painter!.frameAt(e.clientX, e.clientY);
  function tap(e: React.MouseEvent) {
    if (press.current.held) return void (press.current.held = false);
    const block = painter!.blockAt(e.clientX, e.clientY);
    if (block) {
      setTip(null);
      return picture!.pages ? goTo(block.domain) : painter!.enter(block, inset);
    }
    const now = performance.now();
    const { key, x, y, at } = lastTap.current;
    // the first press may have moved the map, and the second is still meant for the same table
    const again = key && now - at < TWICE && Math.hypot(e.clientX - x, e.clientY - y) < 12;
    const index = again ? (view.byKey.get(key) ?? null) : painter!.tileAt(e.clientX, e.clientY);
    if (index === null || !view.tiles[index].more) setTip(null);
    const task = index === null && selected === null && painter!.frameAt(e.clientX, e.clientY);
    if (task) return painter!.stretchTo(task.span!.start!, task.span!.end!);
    const first = !again && index !== null && !view.tiles[index].more;
    lastTap.current = { key: first ? view.tiles[index].key : '', at: now, x: e.clientX, y: e.clientY };
    if (index !== null && (again || view.tiles[index].more)) onOpen(index);
    else onPick(index === selected ? null : index);
  }
  function down(e: React.PointerEvent) {
    clearTimeout(press.current.timer);
    press.current = { timer: 0, x: e.clientX, y: e.clientY, held: false };
    if (e.pointerType === 'mouse' || !e.isPrimary) return;
    const index = under(e);
    if (index === null) return;
    pointer.current = { x: e.clientX / scale(), y: e.clientY / scale() };
    press.current.timer = window.setTimeout(() => {
      press.current.held = true;
      setTip(index);
    }, LONG_PRESS);
  }
  function move(e: React.PointerEvent) {
    const { x, y, held } = press.current;
    if (e.pointerType !== 'mouse') {
      if (Math.hypot(e.clientX - x, e.clientY - y) < 9) return;
      clearTimeout(press.current.timer);
      if (held) setTip(null);
      return;
    }
    const index = e.buttons ? null : under(e);
    if (index !== tip) pointer.current = { x: e.clientX / scale(), y: e.clientY / scale() };
    stage.current!.style.cursor = index === null ? '' : 'pointer';
    setTip(index);
  }
  useEffect(() => {
    if (tip === null) return;
    const close = () => setTip(null);
    addEventListener('pointerdown', close, { capture: true, once: true });
    return () => removeEventListener('pointerdown', close, { capture: true });
  }, [tip]);
  const pointed = typeof tip === 'number' ? (view.tiles[tip] ?? null) : null;
  useEffect(() => onPoint?.(pointed && pointed.key), [pointed?.key]);
  const group = tip !== null && typeof tip === 'object' && 'box' in tip ? tip : null;
  const task = tip !== null && typeof tip === 'object' && 'span' in tip ? tip.span! : null;
  /** In the window, where tips float. */
  const inWindow = (box: Box) => ({ ...box, y: box.y + painter!.area.top });
  const place = (index: number) => inWindow(painter!.placeOf(painter!.boxOf(index)));

  return (
    <div className="map" ref={map}>
      <div
        ref={stage}
        className="stage"
        tabIndex={0}
        role="application"
        aria-label="Lineage map. Arrow keys walk from table to table, Tab goes to the card of a table, Enter opens, Escape goes back."
        onClick={tap}
        onContextMenu={(e) => e.preventDefault()}
        onWheelCapture={() => setTip(null)}
        onPointerDown={down}
        onPointerMove={move}
        onPointerUp={() => clearTimeout(press.current.timer)}
        onPointerLeave={(e) => e.pointerType === 'mouse' && setTip(null)}
      >
        <canvas ref={canvas} aria-hidden="true" />
      </div>
      {picture && painter && (
        <Labels
          {...{ all, view, picture, painter, top: inset.top, end: inset.bottom }}
          low={!wide && selected !== null ? inset.bottom : 0}
          onDomain={props.onDomain}
          by={props.by}
          onStage={props.onStage}
          onFold={view.kind === 'lanes' ? props.onFold : undefined}
          onWidth={(stage, width) => setWidths({ ...widths, [stage]: width })}
        />
      )}
      {pointed && painter && !time && !pointed.part && (
        <TileTip key={pointed.key} tile={pointed} at={place(pointed.index)} />
      )}
      {pointed?.part && painter && (
        <PartTip
          key={pointed.key}
          tile={pointed}
          nameOf={(table) => all.tiles[all.byKey.get(table)!].name}
          at={place(pointed.index)}
        />
      )}
      {pointed && time && (
        <WorkTip key={pointed.key} tile={pointed} trace={time.trace} at={place(pointed.index)} />
      )}
      {task && <TaskTip key={task.id} span={task} at={{ ...pointer.current, width: 0, height: 10 }} />}
      {group && painter && (
        <BlockTip
          key={group.cell}
          block={group}
          tiles={all.tiles}
          at={inWindow(painter.placeOf(group.box))}
        />
      )}
    </div>
  );
}
