import { useEffect, useMemo, useRef } from 'react';
import { STAGE_LABEL, STAGES, type Stage, type View } from '../graph/types.ts';
import { Grip } from '../panels/Grip.tsx';
import { Hint } from '../panels/Hint.tsx';
import { Counts } from '../panels/Tips.tsx';
import type { Picture } from './layout.ts';
import { domainIcon, HUE } from './look.ts';
import { asBlocks } from './paint.ts';
import type { Painter } from './Painter.ts';

interface Props {
  all: View;
  view: View;
  picture: Picture;
  painter: Painter;
  top: number;
  /** How much of the bottom a card covers. */
  low: number;
  onDomain: (domain: string) => void;
  onStage: (column: number) => void;
  /** Without a width the stage is as wide as it is by itself. */
  onWidth: (stage: Stage, width?: number) => void;
}
const LANE = { x: 8, width: 116, small: 32 };

/** Names of domains and stages. They stay at the edge of the screen while their part of the map is in view. */
export function Labels({ all, view, picture, painter, top, low, onDomain, onStage, onWidth }: Props) {
  const lanes = useRef<HTMLDivElement>(null);
  const stages = useRef<HTMLDivElement>(null);
  const edges = useRef<HTMLDivElement>(null);
  const { vertical } = picture;
  const row = picture.lanes.length && vertical ? 40 : 0;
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
    return painter.onFrame((scene) => {
      const { width, height } = scene;
      const { x: cx, y: cy, zoom } = scene.camera;
      const far = vertical && asBlocks(scene) > 0.5;
      picture.lanes.forEach(({ at, size }, i) => {
        const el = lanes.current?.children[i];
        const middle = at * zoom + (vertical ? cx : cy);
        const room = Math.min(vertical ? 110 : 60, size * zoom);
        if (!(el instanceof HTMLElement)) return;
        // over tables there is only room for the icon
        const over = (i: number) => {
          const { x, width } = picture.boxes[i];
          const [from, to] = [(x - width / 2) * zoom + cx, (x + width / 2) * zoom + cx];
          return from < LANE.x + LANE.width && to > LANE.x;
        };
        const small = !vertical && plates[i].some(over);
        const high = vertical ? row : Math.max(24, Math.min(room, small ? LANE.small : 60));
        el.lastElementChild!.classList.toggle('unseen', small);
        el.style.width = `${vertical ? room : small ? LANE.small : LANE.width}px`;
        el.style.height = `${high}px`;
        if (vertical) place(el, middle - room / 2, top - row - 24, middle > 0 && middle < width);
        else place(el, LANE.x, middle - high / 2, middle > top && middle < height - 30);
      });
      picture.regions.forEach((r, i) => {
        const el = stages.current?.children[i];
        if (!(el instanceof HTMLElement)) return;
        const size = vertical ? 15 : Math.max(15, Math.min(24, r.width * zoom * 0.15));
        el.style.fontSize = `${size}px`;
        const [x, y] = [r.x * zoom + cx, r.y * zoom + cy];
        const [right, bottom] = [x + r.width * zoom, y + r.height * zoom];
        const above = far ? y + r.height * zoom * 0.4 - 25 : y - 32;
        const high = Math.max(above, top - 24);
        el.classList.toggle('stuck', high > above + 14);
        const free = Math.min(bottom - (far ? 10 : 40), low ? height - low - 26 : height);
        const seen = high < free && right > 50 && x < width - 20;
        place(el, Math.max(x, 2), high, seen);
        place(edges.current?.children[i], right - 12, high + 1, seen && right < width);
      });
    });
  }, [painter, picture, top, low]);

  const inside = useMemo(() => {
    const domains = new Set(view.tiles.filter((t) => !t.guest).map((t) => t.domain));
    return all.tiles.filter((t) => domains.has(t.domain));
  }, [all, view]);
  return (
    <>
      <div className={vertical ? 'lanes tall' : 'lanes'} ref={lanes}>
        {picture.lanes.map(({ domain }) => (
          <Hint
            key={domain}
            side={vertical ? 'bottom' : 'right'}
            tip={
              <>
                <b>{domain}</b>
                <Counts tiles={all.tiles.filter((t) => t.domain === domain)} />
                <small>Press to open this domain</small>
              </>
            }
          >
            <button onClick={() => onDomain(domain)}>
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d={domainIcon(domain)} />
              </svg>
              <span>{domain}</span>
            </button>
          </Hint>
        ))}
      </div>
      <div className="stages" ref={stages}>
        {picture.regions.map(({ stage }) => {
          const tiles = view.tiles.filter((t) => t.stage === stage);
          const folded = tiles.filter((t) => t.more);
          const more = folded.some((t) => t.more!.keys.length);
          const what = more ? 'Press to show more of each group' : 'Press to show fewer';
          return (
            <Hint
              key={stage}
              side="bottom"
              tip={
                <>
                  <b>{STAGE_LABEL[stage]}</b>
                  <Counts tiles={inside.filter((t) => t.stage === stage)} />
                  {folded.length > 0 && <small>{what}</small>}
                </>
              }
            >
              <button style={{ color: HUE[stage] }} onClick={() => onStage(STAGES.indexOf(stage))}>
                {STAGE_LABEL[stage]}
              </button>
            </Hint>
          );
        })}
      </div>
      <div className="edges" ref={edges}>
        {picture.layers?.map(({ stage, width, beside, fits }) => (
          <Grip
            key={stage}
            name={`Width of ${STAGE_LABEL[stage]}`}
            tip={
              <>
                <b>Drag to give its names more room</b>
                <small>
                  {width === fits ? 'Press twice for its usual width' : 'Press twice to fit them all'}
                </small>
              </>
            }
            axis="x"
            className=""
            at={width}
            range={[150, 640]}
            scale={() => beside * painter.camera.zoom}
            onTo={(width) => onWidth(stage, width)}
            onReset={() => onWidth(stage, width === fits ? undefined : fits)}
          />
        ))}
      </div>
    </>
  );
}
