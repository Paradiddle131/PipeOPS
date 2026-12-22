import { useEffect, useRef } from 'react';
import type { Painter } from '../canvas/Painter.ts';
import type { As } from '../address.ts';
import { Grip } from '../panels/Grip.tsx';

/** How much of the height the map gets, and how far that can go. */
export const EVEN = 0.46;
const [LEAST, MOST] = [0.28, 0.7];
/** Under the buttons at the top. */
const START = 60;

interface Props {
  as: As;
  share: number;
  /** Where the lower edge of the map is without a half below it. */
  end: number;
  onShare: (as: As, share: number) => void;
}

/** Between the map of a run and its time. At either end one of them has all of the screen. */
export function Divider({ as, share, end, onShare }: Props) {
  // what is left for the other half has to be worth looking at
  const most = Math.min(MOST, (end - 170) / innerHeight);
  const at = as === 'map' ? end : as === 'time' ? START : share * innerHeight;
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
      style={{ top: at }}
      onTo={(px) => {
        const next = px / innerHeight;
        const way = px < innerHeight * LEAST * 0.5 ? 'time' : px > end - 48 && next > most ? 'map' : 'both';
        onShare(way, Math.max(LEAST, Math.min(most, next)));
      }}
      onReset={() => onShare('both', EVEN)}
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
