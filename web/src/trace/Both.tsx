import { useEffect, useRef } from 'react';
import type { Painter } from '../canvas/Painter.ts';
import { Hint } from '../panels/Hint.tsx';

/** How much of the height the map gets, and how far that can go. */
export const EVEN = 0.46;
const [LEAST, MOST] = [0.28, 0.68];

/** Between the map of a run and its time. Dragging gives one of them more room. */
export function Divider({ share, onShare }: { share: number; onShare: (share: number) => void }) {
  /** How far from its middle it was taken, so that it does not jump to the pointer. */
  const held = useRef(0);
  const set = (next: number) => onShare(Math.max(LEAST, Math.min(MOST, next)));
  return (
    <Hint side="top" tip="Drag to give one half more room. Press twice for even halves">
      <div
        className="divider"
        role="separator"
        aria-orientation="horizontal"
        aria-label="Room for the map"
        aria-valuemin={LEAST * 100}
        aria-valuemax={MOST * 100}
        aria-valuenow={Math.round(share * 100)}
        tabIndex={0}
        style={{ top: `${share * 100}%` }}
        onPointerDown={(e) => {
          e.currentTarget.setPointerCapture(e.pointerId);
          held.current = e.clientY / innerHeight - share;
        }}
        onPointerMove={(e) => e.buttons && set(e.clientY / innerHeight - held.current)}
        onDoubleClick={() => set(EVEN)}
        onKeyDown={(e) => {
          const way = { ArrowUp: -1, ArrowDown: 1 }[e.key];
          if (!way) return;
          e.preventDefault();
          e.stopPropagation();
          set(share + way * 0.04);
        }}
      />
    </Hint>
  );
}

/** A line from a table on the map to its bar along time, for the one someone points at. */
export function Tie({
  map,
  time,
  table,
}: {
  map: Painter | null;
  time: Painter | null;
  table: string | null;
}) {
  const line = useRef<SVGPathElement>(null);
  useEffect(() => {
    if (!map || !time) return;
    const draw = () => {
      const [a, b] = [map.find(table), time.find(table)];
      const [up, down] = [map.area, time.area];
      // no line to a half that has the table out of view
      const seen =
        a && b && a.y > 60 && a.y < up.height && b.y > 0 && b.y < down.height && b.x > 0 && b.x < down.width;
      if (!seen) return void line.current?.setAttribute('d', '');
      const [y1, y2] = [a.y + a.height / 2, down.top - up.top + b.y - b.height / 2];
      const x2 = b.x - b.width / 2 + Math.min(b.width / 2, 14);
      const bend = (y2 - y1) / 2;
      line.current?.setAttribute('d', `M${a.x} ${y1}C${a.x} ${y1 + bend} ${x2} ${y2 - bend} ${x2} ${y2}`);
    };
    const stop = [map.onFrame(draw), time.onFrame(draw)];
    draw();
    return () => stop.forEach((s) => s());
  }, [map, time, table]);
  return (
    <svg className="tie" aria-hidden="true">
      <path ref={line} />
    </svg>
  );
}
