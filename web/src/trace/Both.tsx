import { useEffect, useRef } from 'react';
import type { Painter } from '../canvas/Painter.ts';
import type { As } from '../address.ts';
import { Grip } from '../panels/Grip.tsx';
import { windowSize } from '../size.ts';

/** How much of the height the map gets at first when it can fill that, and how far that can go. */
export const EVEN = 0.46;
const [LEAST, MOST] = [0.28, 0.7];
/** The other half has to be worth looking at, in pixels. */
const HALF = 170;
const mostIn = (end: number, high: number) => Math.max(LEAST, Math.min(MOST, (end - HALF) / high));
/** The share someone chose, as far as this window has room for it. */
export const shareIn = (wished: number, end: number, high: number) =>
  Math.max(LEAST, Math.min(mostIn(end, high), wished));
/** Under the buttons at the top. */
const START = 60;

interface Props {
  as: As;
  share: number;
  /** Where the lower edge of the map is without a half below it. */
  end: number;
  /** What a card covers on the right. */
  right: number;
  /** Null is as much as the map can fill. */
  onShare: (as: As, share: number | null) => void;
}

/** Between the map of a run and its time. At either end one of them has all of the screen. */
export function Divider({ as, share, end, right, onShare }: Props) {
  const { height } = windowSize();
  const most = mostIn(end, height);
  const at = as === 'map' ? end : as === 'time' ? START : share * height;
  return (
    <Grip
      name="Room for the map"
      tip={
        as === 'both'
          ? 'Drag to give one half more room'
          : as === 'map'
            ? 'Pull up for its time'
            : 'Pull down for its map'
      }
      axis="y"
      className={as === 'both' ? 'divider' : 'divider end'}
      at={at}
      range={[START, end]}
      style={as === 'both' ? { top: at, right } : { top: at }}
      onTo={(px, byKey) => {
        if (px === at) return;
        const next = px / height;
        // a key goes on from the last size there is, and a pointer has to go nearly all the way
        const [low, high] = byKey
          ? as === 'both'
            ? [share > LEAST ? 0 : LEAST, share < most ? 1 : most]
            : [0, 1]
          : [LEAST / 2, Math.max(most, (end - 48) / height)];
        onShare(next < low ? 'time' : next > high ? 'map' : 'both', shareIn(next, end, height));
      }}
      onReset={() => onShare('both', null)}
    />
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
