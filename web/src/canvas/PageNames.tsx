import { useEffect, useRef } from 'react';
import type { Group } from '../graph/arrange.ts';
import type { View } from '../graph/types.ts';
import { Hint } from '../panels/Hint.tsx';
import { Counts } from '../panels/Tips.tsx';
import type { Picture } from './layout.ts';
import { ownIcon } from './look.ts';
import type { Painter } from './Painter.ts';
import { markOf, type OnMap } from '../trace/paint.ts';
import { scale } from '../size.ts';

interface Props {
  all: View;
  view: View;
  picture: Picture;
  painter: Painter;
  top: number;
  by: Group;
  onDomain: (domain: string) => void;
}

/** The names of all pages, which go along with the thumb. */
export function PageNames({ all, view, picture, painter, top, by, onDomain }: Props) {
  const strip = useRef<HTMLDivElement>(null);
  const { of, zoom } = picture.pages!;
  /** Names that share a page stand apart, so that each is near its own tables. */
  const apart = (i: number) =>
    of.filter((page) => page === of[i]).length > 1 ? picture.lanes[i].size * zoom * 0.7 : undefined;
  /** Where a thumb came down on the names, and which page was there. */
  const drag = useRef({ x: 0, page: 0, held: false, moved: false }).current;
  const slide = (e: React.PointerEvent) => {
    if (!drag.held) return;
    drag.moved ||= Math.abs(e.clientX - drag.x) > 6;
    if (!drag.moved) return;
    strip.current!.setPointerCapture(e.pointerId);
    const { length } = picture.pages!.stops;
    const at = drag.page - ((e.clientX - drag.x) * length) / (strip.current!.scrollWidth * scale());
    painter.slide(Math.max(0, Math.min(length - 1, at)));
  };
  const drop = () => {
    if (drag.held && drag.moved) painter.turnTo(painter.page);
    drag.held = false;
  };
  useEffect(() => {
    const bar = strip.current!;
    const names = [...bar.children] as HTMLElement[];
    const { stops, of } = picture.pages!;
    // small domains share a page, and their names are in the middle together
    const middles = stops.map((_, page) => {
      const on = names.filter((_, i) => of[i] === page);
      const last = on[on.length - 1];
      return (on[0].offsetLeft + last.offsetLeft + last.offsetWidth) / 2;
    });
    const long = bar.scrollWidth;
    const tiles = picture.lanes.map((l) =>
      view.tiles.filter((t) => t.domain === l.domain).map((t) => t.index),
    );
    let ran: { of: OnMap | null; on: Set<number> | null } = { of: null, on: null };
    const inRun = (run: OnMap | null) => {
      if (run === ran.of) return ran.on;
      const on = run && new Set(view.tiles.filter((t) => !markOf(run, t).absent).map((t) => t.index));
      return (ran = { of: run, on }).on;
    };
    return painter.onFrame((scene) => {
      const { width, camera, lit, hits, run } = scene;
      const at = (width / 2 - camera.x) / camera.zoom / (stops[0] * 2) - 0.5;
      const before = Math.max(0, Math.min(stops.length - 1, Math.floor(at)));
      const after = Math.min(stops.length - 1, before + 1);
      const middle = middles[before] + (middles[after] - middles[before]) * Math.max(0, at - before);
      const x = long < width ? (width - long) / 2 : Math.max(width - long, Math.min(0, width / 2 - middle));
      bar.style.transform = `translate(${x}px, ${top - 62}px)`;
      const on = lit ?? inRun(run) ?? hits;
      const page = Math.max(0, Math.min(stops.length - 1, Math.round(at)));
      names.forEach((el, i) => {
        el.toggleAttribute('data-off', !!on && !tiles[i].some((t) => on.has(t)));
        if (of[i] === page) el.setAttribute('aria-current', 'true');
        else el.removeAttribute('aria-current');
      });
    });
  }, [painter, picture, top]);
  return (
    <div
      className="pages"
      ref={strip}
      onPointerDown={(e) =>
        Object.assign(drag, { x: e.clientX, page: painter.page, held: true, moved: false })
      }
      onPointerMove={slide}
      onPointerUp={drop}
      onPointerCancel={drop}
    >
      {picture.lanes.map(({ domain }, i) => {
        const failed = view.tiles.some(
          (t) => t.domain === domain && (t.status === 'failed' || t.more?.statuses.has('failed')),
        );
        return (
          <Hint
            key={domain}
            side="bottom"
            tip={
              <>
                <b>{domain}</b>
                <Counts tiles={all.tiles.filter((t) => t.domain === domain)} />
                <small>Press its name again to show only these</small>
              </>
            }
          >
            <button
              className={failed ? 'failed' : ''}
              style={{ minWidth: apart(i) }}
              onFocus={(e) => e.currentTarget.matches(':focus-visible') && painter.turnTo(of[i])}
              onClick={() =>
                drag.moved || (of[i] === painter.page ? onDomain(domain) : painter.turnTo(of[i]))
              }
            >
              {by === 'domain' && ownIcon(domain) && (
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d={ownIcon(domain)} />
                </svg>
              )}
              {domain}
            </button>
          </Hint>
        );
      })}
    </div>
  );
}
