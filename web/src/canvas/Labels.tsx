import { FlaskConical, FoldHorizontal, FoldVertical } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import type { Group } from '../graph/arrange.ts';
import { STAGE_LABEL, STAGES, type Stage, type View } from '../graph/types.ts';
import { Grip } from '../panels/Grip.tsx';
import { Hint } from '../panels/Hint.tsx';
import { Counts } from '../panels/Tips.tsx';
import { PageNames } from './PageNames.tsx';
import { BUTTONS, THIN, type Picture } from './layout.ts';
import { HUE, ownIcon } from './look.ts';
import { asBlocks } from './paint.ts';
import type { Painter } from './Painter.ts';
import { sides } from '../size.ts';

interface Props {
  all: View;
  view: View;
  picture: Picture;
  painter: Painter;
  top: number;
  /** How much of the bottom a card covers. */
  low: number;
  /** What covers the map from below. */
  end: number;
  onDomain: (domain: string) => void;
  by?: Group;
  onStage: (column: number) => void;
  onFold?: (stage: Stage) => void;
  /** Without a width the stage is as wide as it is by itself. */
  onWidth: (stage: Stage, width?: number) => void;
}
/** So many names are still quicker to read than a number. */
const FEW = 3;
const LIST = new Intl.ListFormat('en');
const LANE = { x: 8, width: 116, line: 16, slim: 24, grid: 98 };

/** A word that is too long for its room gets smaller letters, because it can't be broken. */
const wordSize = (name: string, size: number, letters: number) => {
  const long = Math.max(...name.split(/\s/).map((word) => word.length));
  return long > letters ? Math.max(11, (size * letters) / long) : undefined;
};

/** Names of domains and stages. They stay at the edge of the screen while their part of the map is in view. */
export function Labels({
  all,
  view,
  picture,
  painter,
  top,
  low,
  end,
  by = 'domain',
  onDomain,
  onStage,
  onFold,
  onWidth,
}: Props) {
  const lanes = useRef<HTMLDivElement>(null);
  const stages = useRef<HTMLDivElement>(null);
  const edges = useRef<HTMLDivElement>(null);
  const shade = useRef<HTMLDivElement>(null);
  const { vertical } = picture;
  const [near, setNear] = useState<Stage | null>(null);
  const paged = !!picture.pages?.stops.length;
  /** The whole platform on a phone. */
  const grid = !!picture.pages && !paged;
  const row = picture.lanes.length && vertical ? 40 : 0;
  // the same picture beside nearly every name says nothing
  const pictured = picture.lanes.filter(({ domain }) => ownIcon(domain)).length * 2 > picture.lanes.length;
  const plates = useMemo(
    () =>
      picture.lanes.map(({ domain }) => view.tiles.filter((t) => t.domain === domain).map((t) => t.index)),
    [view, picture],
  );

  useEffect(() => {
    const place = (el: Element | undefined, x: number, y: number, visible: boolean) => {
      if (!(el instanceof HTMLElement)) return;
      el.style.transform = `translate(${x}px, ${y}px)`;
      el.style.visibility = visible ? '' : 'hidden';
    };
    // beside the camera of a phone held sideways
    const { left } = sides();
    const start = LANE.x + left;
    return painter.onFrame((scene) => {
      const { width, height } = scene;
      const { x: cx, y: cy, zoom } = scene.camera;
      const far = vertical && asBlocks(scene) > 0.5;
      const overTables = (i: number) => {
        const { x, width } = picture.boxes[i];
        const [from, to] = [(x - width / 2) * zoom + cx, (x + width / 2) * zoom + cx];
        return from < start + LANE.width && to > start;
      };
      // the map goes away under the names at the top
      const edge = vertical ? top - 26 : top - 2;
      const highest = Math.min(...picture.regions.map((r) => r.y * zoom + cy));
      const under = Math.max(0, Math.min(1, (edge - highest) / 12));
      painter.header = under && edge;
      shade.current!.style.height = `${edge}px`;
      shade.current!.style.opacity = `${under}`;
      // over tables a name is one line, in the gap above its own
      const slim = !vertical && !grid && plates.some((tiles) => tiles.some(overTables));
      lanes.current!.classList.toggle('slim', slim);
      let last = -Infinity;
      picture.lanes.forEach(({ at, size }, i) => {
        const el = lanes.current?.children[i];
        if (!(el instanceof HTMLElement)) return;
        const middle = at * zoom + (vertical ? cx : cy);
        const all = size * zoom;
        // a pixel less than there is, because a name that is as low as it can be reaches over the next one
        const room = Math.min(vertical ? 110 : 58, all - 1);
        const high = vertical ? row : slim ? LANE.slim : Math.max(24, room);
        el.style.width = slim ? '' : `${vertical ? room : grid ? LANE.grid : LANE.width}px`;
        el.style.height = `${high}px`;
        if (vertical) return place(el, middle - room / 2, top - row - 24, middle > 0 && middle < width);
        // a narrow screen has the strip of a run below them from edge to edge, but buttons leave the side free
        const most = height - (width < 1100 && end > BUTTONS ? end + high / 2 : end < BUTTONS ? 16 : 30);
        if (!slim) {
          el.style.setProperty('--lines', `${Math.max(1, Math.floor(high / LANE.line))}`);
          return place(el, start, middle - high / 2, middle > top && middle < most);
        }
        // it stays at the top while its tables pass, just under the names of the stages
        const [from, to] = [middle - all / 2 - high / 2, middle + all / 2 - 1.5 * high];
        const y = Math.max(from, top + 8, last + high);
        // a table on the selected path comes before the name of its domain
        const hides = (i: number) => {
          const box = picture.boxes[i];
          const [far, near] = [Math.abs(box.y * zoom + cy - y - high / 2), (box.height * zoom + high) / 2];
          return far < near - 5 && overTables(i);
        };
        const free = ![...(scene.lit ?? [])].some(hides);
        // half a name lower still reads as the name of a low domain
        const seen = free && y <= Math.max(from + high / 2, to) && y + high / 2 < most;
        if (seen) last = y;
        place(el, start, y, seen);
      });
      // one size, because a larger name looks like a layer that matters more
      const narrow = Math.min(...picture.regions.map((r) => r.width)) * zoom;
      const size = vertical ? 15 : Math.max(15, Math.min(24, narrow * 0.15));
      picture.regions.forEach((r, i) => {
        const el = stages.current?.children[i];
        if (!(el instanceof HTMLElement)) return;
        el.style.fontSize = `${size}px`;
        const [x, y] = [r.x * zoom + cx, r.y * zoom + cy];
        const [right, bottom] = [x + r.width * zoom, y + r.height * zoom];
        if (grid) {
          // the longest name is a little wider than its numbers
          el.style.width = `${r.width * zoom + 12}px`;
          return place(el, x - 6, top - 24, true);
        }
        // the name of the first domain goes between it and the tables
        const above = far ? y + r.height * zoom * 0.4 - 25 : y - (slim ? 42 : paged ? 27 : 32);
        const high = Math.max(above, top - 24);
        el.classList.toggle('stuck', high > above + 14);
        const over = paged ? end : low;
        const free = Math.min(bottom - (far ? 10 : 40), over ? height - over - 26 : height);
        // held at the top it would lie on a table of the selected path
        const covers =
          paged &&
          high > above &&
          [...(scene.lit ?? [])].some((i) => {
            const b = picture.boxes[i];
            return (
              view.tiles[i].stage === r.stage &&
              Math.abs(b.y * zoom + cy - high - 13) < (b.height * zoom) / 2 + 9
            );
          });
        const seen = high < free && right > left + 50 && x < width - 20 && !covers;
        place(el, Math.max(x, left + 2), high, seen);
        place(edges.current?.children[i], right - 12, high + 1, seen && right < width);
      });
    });
  }, [painter, picture, top, low, end]);

  const inside = useMemo(() => {
    const domains = new Set(view.tiles.filter((t) => !t.guest).map((t) => t.domain));
    return all.tiles.filter((t) => !t.guest && domains.has(t.domain));
  }, [all, view]);
  return (
    <>
      <div className="shade" ref={shade} />
      {paged && <PageNames {...{ all, view, picture, painter, top, onDomain }} />}
      <div className={`lanes ${grid ? 'grid' : vertical ? 'tall' : ''}`} ref={lanes}>
        {(paged ? [] : picture.lanes).map(({ domain }) => (
          <Hint
            key={domain}
            side={vertical ? 'bottom' : 'right'}
            tip={
              <>
                <b>{domain}</b>
                <Counts tiles={all.tiles.filter((t) => t.domain === domain)} />
                <small>{grid ? 'Press to go there' : 'Press to show only these'}</small>
              </>
            }
          >
            <button
              style={{ fontSize: wordSize(domain, grid ? 13 : 15, grid ? 15 : 12) }}
              onClick={() => (grid ? painter.onWhole!(domain) : onDomain(domain))}
            >
              {by === 'domain' && !grid && pictured && (
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  {ownIcon(domain) && <path d={ownIcon(domain)} />}
                </svg>
              )}
              <span>{domain}</span>
            </button>
          </Hint>
        ))}
      </div>
      <div className={grid ? 'stages grid' : 'stages'} ref={stages}>
        {picture.regions.map(({ stage }) => {
          const tiles = view.tiles.filter((t) => t.stage === stage);
          const folded = tiles.filter((t) => t.more);
          const more = folded.some((t) => t.more!.keys.length);
          const shut = tiles.every((t) => t.more?.all);
          const whole = inside.filter((t) => t.stage === stage);
          const real = whole.filter((t) => !t.node?.stand_in);
          const staged = whole.length - real.length;
          const what = more ? 'Press to show more of each group' : 'Press to show fewer';
          return (
            <div key={stage} data-near={near === stage || undefined} style={{ color: HUE[stage] }}>
              <Hint
                side="bottom"
                tip={
                  <>
                    <b>{STAGE_LABEL[stage]}</b>
                    <Counts tiles={whole} />
                    {staged > 0 && (
                      <span className="state">
                        <FlaskConical size={14} />
                        <span>
                          {real.length > 0 && real.length <= FEW
                            ? `Partly made up, except ${LIST.format(real.map((t) => t.name))}`
                            : `${staged} of ${whole.length} partly made up`}
                        </span>
                      </span>
                    )}
                    {folded.length > 0 && <small>{shut ? 'Press to show its names again' : what}</small>}
                  </>
                }
              >
                <button
                  onClick={() => {
                    setNear(stage);
                    onStage(STAGES.indexOf(stage));
                  }}
                >
                  {STAGE_LABEL[stage]}
                </button>
              </Hint>
              {onFold && !shut && !grid && (
                <Hint
                  side="bottom"
                  tip={
                    <>
                      <b>Fold {STAGE_LABEL[stage]} away</b>
                      <small>The other layers get its room</small>
                    </>
                  }
                >
                  <button
                    className="fold"
                    aria-label={`Fold ${STAGE_LABEL[stage]} away`}
                    onClick={() => onFold(stage)}
                  >
                    {vertical ? <FoldVertical /> : <FoldHorizontal />}
                  </button>
                </Hint>
              )}
            </div>
          );
        })}
      </div>
      <div className="edges" ref={edges}>
        {picture.layers?.map(({ stage, width, beside, fits, shut }) => (
          <Grip
            key={stage}
            name={`Width of ${STAGE_LABEL[stage]}`}
            tip={
              <>
                <b>Drag to resize</b>
                <small>
                  {width === fits ? 'Press twice for its usual width' : 'Press twice to fit them all'}
                </small>
              </>
            }
            axis="x"
            className={shut ? 'gone' : ''}
            at={width}
            range={[THIN, 640]}
            scale={() => beside * painter.camera.zoom}
            onTo={(width) => onWidth(stage, width)}
            onReset={() => onWidth(stage, width === fits ? undefined : fits)}
          />
        ))}
      </div>
    </>
  );
}
