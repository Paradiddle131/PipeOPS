import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { View } from '../graph/types.ts';
import { BlockTip, TileTip } from '../panels/Tips.tsx';
import { Labels } from './Labels.tsx';
import { layout, type Block, type Screen } from './layout.ts';
import type { Scene } from './paint.ts';
import { Painter, type Inset } from './Painter.ts';

interface Props {
  view: View;
  all: View;
  /** The camera shows everything again when this changes. */
  scope: string;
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
  onPick: (index: number | null) => void;
  onOpen: (index: number) => void;
  onDomain: (domain: string) => void;
  onStage: (column: number) => void;
}

const LONG_PRESS = 420;

/** What the floating controls leave of the screen. */
export const mapRoom = ({ width, height }: Screen): Screen => ({
  width: Math.max(200, width - (width >= height ? 158 : 16)),
  height: Math.max(200, height - 198),
});

/** Pan, pinch and zoom come from d3-zoom, and the picture is painted. */
export function LineageCanvas(props: Props) {
  const { view, all, scope, selected, lit, hits, turned, inset, fitted, onPick, onOpen } = props;
  const stage = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [painter, setPainter] = useState<Painter | null>(null);
  const [screen, setScreen] = useState<{ width: number; height: number } | null>(null);
  const [tip, setTip] = useState<number | Block | null>(null);
  const lastTap = useRef({ index: -1, at: 0 });
  const press = useRef({ timer: 0, x: 0, y: 0, held: false });
  const returnTo = useRef<Scene['camera'] | null>(null);
  const shown = useRef('');

  useLayoutEffect(() => {
    const p = new Painter(stage.current!, canvas.current!);
    const observer = new ResizeObserver(([e]) =>
      setScreen({ width: Math.round(e.contentRect.width), height: Math.round(e.contentRect.height) }),
    );
    observer.observe(stage.current!);
    setPainter(p);
    return () => {
      observer.disconnect();
      p.stop();
    };
  }, []);

  const wide = screen && screen.width >= screen.height;
  const picture = useMemo(() => screen && layout(view, mapRoom(screen)), [view, screen]);

  useEffect(() => {
    if (!picture || !screen || !painter) return;
    setTip(null);
    const now = `${scope}|${screen.width}|${screen.height}`;
    const same = shown.current === now;
    shown.current = now;
    painter.show(view, picture, screen, same ? (turned ?? view.tiles[0]?.cell) : undefined);
    if (!same) {
      returnTo.current = null;
      painter.fit(inset, true);
    } else if (turned)
      painter.frame(
        view.tiles.filter((t) => t.cell === turned).map((t) => t.index),
        inset,
      );
  }, [picture, painter]);

  useEffect(() => painter?.update({ selected, lit, hits, hovered: typeof tip === 'number' ? tip : null }));

  // a tap frames the lit path in the space that is left, and letting go returns to where you were
  useEffect(() => {
    if (!picture || !painter || view.kind === 'follow') return;
    if (selected !== null) {
      returnTo.current ??= painter.camera;
      if (wide && lit) painter.frame(lit, inset, selected);
      else painter.reveal(selected, inset);
    } else if (returnTo.current) {
      painter.fly(returnTo.current);
      returnTo.current = null;
    }
  }, [selected === null ? null : view.tiles[selected].key, !picture, painter]);
  useEffect(() => {
    setTip(null);
    if (fitted) painter!.fit(inset, false);
  }, [fitted]);

  const under = (e: React.MouseEvent) =>
    painter!.blockAt(e.clientX, e.clientY) ?? painter!.tileAt(e.clientX, e.clientY);
  function tap(e: React.MouseEvent) {
    if (press.current.held) return void (press.current.held = false);
    const block = painter!.blockAt(e.clientX, e.clientY);
    if (block) {
      setTip(null);
      return painter!.enter(block, inset);
    }
    const index = painter!.tileAt(e.clientX, e.clientY);
    if (index === null || !view.tiles[index].more) setTip(null);
    const now = performance.now();
    const twice = index !== null && index === lastTap.current.index && now - lastTap.current.at < 380;
    lastTap.current = { index: index ?? -1, at: now };
    if (index !== null && (twice || view.tiles[index].more)) onOpen(index);
    else onPick(index === selected && view.kind !== 'follow' ? null : index);
  }
  function down(e: React.PointerEvent) {
    clearTimeout(press.current.timer);
    press.current = { timer: 0, x: e.clientX, y: e.clientY, held: false };
    if (e.pointerType === 'mouse' || !e.isPrimary) return;
    const index = under(e);
    if (index === null) return;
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
    stage.current!.style.cursor = index === null ? '' : 'pointer';
    setTip(index);
  }
  useEffect(() => {
    if (tip === null) return;
    const close = () => setTip(null);
    addEventListener('pointerdown', close, { capture: true, once: true });
    return () => removeEventListener('pointerdown', close, { capture: true });
  }, [tip]);
  const pointed = typeof tip === 'number' ? view.tiles[tip] : null;
  const group = typeof tip === 'object' ? tip : null;

  return (
    <div className="map">
      <div
        ref={stage}
        className="stage"
        tabIndex={0}
        role="application"
        aria-label="Lineage map. Arrow keys walk from table to table, Enter opens, Escape goes back."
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
          {...{ all, view, picture, painter, top: inset.top }}
          onDomain={props.onDomain}
          onStage={props.onStage}
        />
      )}
      {pointed && painter && (
        <TileTip key={pointed.key} tile={pointed} at={painter.placeOf(painter.boxOf(pointed.index))} />
      )}
      {group && painter && (
        <BlockTip key={group.cell} block={group} tiles={all.tiles} at={painter.placeOf(group.box)} />
      )}
    </div>
  );
}
