import { CalendarX2, ChevronRight } from 'lucide-react';
import { useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { Stage } from '../graph/types.ts';
import { Hint } from '../panels/Hint.tsx';
import { STATUS_ICON } from '../panels/icons.ts';
import { plural } from '../panels/Tips.tsx';
import { lineOf, stack } from './timeline.ts';
import type { Gap, Problem, Run } from './types.ts';
import { Days } from './Days.tsx';
import { about, holes, lacking, lasting, ran, RAN, stretches, SURE, unlike, whenShort } from './words.ts';
import { Wall } from './Wall.tsx';

/** What was open and how far down it was. */
export interface Left {
  open?: ReadonlyMap<string, number>;
  scroll: number;
  /** The pipeline whose last missing days to begin at, instead of where it was. */
  at?: string;
}
interface Props {
  runs: Run[];
  problems: ReadonlyMap<string, Problem>;
  /** What pipelines left out. */
  gaps: ReadonlyMap<string, Gap>;
  /** Written here, so that the way back leads to the same place. */
  kept: Left;
  stageOf: (node: string) => Stage | undefined;
  /** How many runs of one pipeline fit next to each other. */
  slots: number;
  onRun: (id: string) => void;
}

/** Why a run failed, and how long that goes on. */
export const Reason = ({ cause, problem }: { cause: Run['cause']; problem?: Problem }) =>
  cause && (
    <>
      <span>{SURE[cause.sure] + cause.text}</span>
      {problem && <span>{lasting(problem)}</span>}
    </>
  );

/** How many runs an open row starts with, and how many more each press shows. */
const OPEN = 12;
/** The width of a long wait in a large picture, as a share of the longest run. */
const WAIT = 0.22;

/** A run, or the first and last period of a stretch without any. */
type Item = Run | number[];
const isRun = (x: Item): x is Run => !Array.isArray(x);

/** The runs of a pipeline in the order of the days they are for, newest first, and in between what it left out. */
function inOrder(runs: Run[], gap: Gap | undefined): Item[] {
  const of = (x: Item) => (isRun(x) ? (x.period ?? x.start) : x[0]);
  return [...runs, ...(gap ? stretches(gap) : [])].sort((a, b) => of(b) - of(a));
}

/** Every pipeline with its last runs, newest first. Each run is a picture of itself, on one scale per pipeline. */
export function Runs({ runs, problems, gaps, kept, stageOf, slots, onRun }: Props) {
  const pipelines = useMemo(() => {
    const by = new Map<string, Run[]>();
    for (const r of runs) by.set(r.name, [...(by.get(r.name) ?? []), r]);
    const trouble = (list: Run[]) => Number(list[0].status === 'failed');
    return [...by]
      .sort(([, a], [, b]) => trouble(b) - trouble(a) || b[0].start - a[0].start)
      .map(([name, list]) => ({ name, list, items: inOrder(list, gaps.get(name)) }));
  }, [runs, gaps]);
  /** Pipelines whose pictures are large, and how many of them are shown. */
  const [open, setOpen] = useState<ReadonlyMap<string, number>>(
    () => kept.open ?? new Map(pipelines.length === 1 ? [[pipelines[0].name, OPEN]] : []),
  );
  const list = useRef<HTMLDivElement>(null);
  /** The name that was pressed, and where it was. */
  const pressed = useRef<{ button: Element; y: number } | null>(null);
  useLayoutEffect(() => {
    const at = pipelines.findIndex(({ name }) => name === kept.at);
    kept.at = undefined;
    const box = list.current!;
    if (at < 0) box.scrollTop = kept.scroll;
    else box.children[at].querySelector('.hole')?.scrollIntoView({ block: 'center' });
    return () => void (kept.scroll = box.scrollTop);
  }, []);
  // it stays under the pointer, also when a long row folds from far down
  useLayoutEffect(() => {
    const { button, y } = pressed.current ?? {};
    if (button) list.current!.scrollTop += button.getBoundingClientRect().y - y!;
    pressed.current = null;
  }, [open]);
  const show = (name: string, count: number) => {
    const next = new Map(open);
    if (count) next.set(name, count);
    else next.delete(name);
    setOpen((kept.open = next));
  };
  const [Failed, Waiting] = [STATUS_ICON.failed, STATUS_ICON.blocked];
  // with few pipelines there is room for larger pictures
  const most = pipelines.length < 3 ? 3 : Math.max(3, ...pipelines.map(({ items }) => items.length));
  const across = Math.min(slots, most);
  const high = Math.max(26, Math.min(most > 3 ? 64 : 140, (innerHeight - 150) / pipelines.length - 62));
  return (
    <div className="runs-map" role="region" aria-label="Runs" ref={list}>
      {pipelines.map(({ name, list, items }) => {
        const count = open.get(name);
        const fit = count ?? slots;
        const gap = gaps.get(name);
        const row = items.length <= fit ? items : items.slice(0, fit - 1);
        const shown = row.filter(isRun);
        const longest = (room = 0) => Math.max(...shown.map((r) => lineOf(r, room).length));
        // a large picture says in its hatching how long nothing worked
        const room = count ? longest() * WAIT : 0;
        const rows = Math.max(
          ...shown.flatMap((r) => [[...r.visits.values()], r.steps]).map((l) => stack(l).rows),
        );
        const large = {
          '--slots': Math.max(2, Math.min(4, Math.floor(across / 2))),
          '--high': `${Math.max(70, Math.min(130, rows * 44))}px`,
        };
        const small = { '--slots': across, '--high': `${high}px` };
        const failures = (some: Run[]) => some.filter((r) => r.status === 'failed').length;
        const failed = failures(list);
        const hidden = failed - failures(shown);
        const unseen = gap
          ? [...gap.lacks].filter((at) => !row.some((x) => !isRun(x) && x[0] <= at && at <= x.at(-1)!))
          : [];
        const causes = shown.flatMap((r) => r.cause?.text ?? []);
        // neighbours often fail for one reason, which is said once
        const said = new Map(
          shown.filter((r) => r.cause).map((r, i) => [r.id, unlike(causes[i], causes[i - 1])]),
        );
        return (
          <div className="pipeline" key={name} style={(count ? large : small) as React.CSSProperties}>
            <Hint
              side="right"
              tip={
                <>
                  <b>
                    {plural(list.length, 'run')}
                    {failed > 0 && `, ${failed} failed`}
                  </b>
                  {gap && gap.lacks.size > 0 && (
                    <span>
                      {lacking(gap)}: {holes(gap)}
                    </span>
                  )}
                  <small>{count ? 'Press for small pictures' : 'Press for large pictures'}</small>
                </>
              }
            >
              <button
                className="unfold"
                aria-expanded={!!count}
                onClick={(e) => {
                  const button = e.currentTarget;
                  pressed.current = { button, y: button.getBoundingClientRect().y };
                  show(name, count ? 0 : Math.max(OPEN, fit));
                }}
              >
                <ChevronRight size={18} />
                <b>{name}</b>
                {gap && <Days gap={gap} />}
              </button>
            </Hint>
            <div>
              {row.map((r) =>
                !isRun(r) ? (
                  <Hint
                    key={r[0]}
                    tip={
                      <>
                        <b>{holes(gap!, [r])}</b>
                        <span>{name} did not run</span>
                      </>
                    }
                  >
                    <span className="run hole">{holes(gap!, [r])}</span>
                  </Hint>
                ) : (
                  <Hint
                    key={r.id}
                    tip={
                      <>
                        <b>{r.name}</b>
                        <span>{about(r)}</span>
                        <Reason cause={r.cause} problem={problems.get(r.cause?.problem ?? '')} />
                        <span>
                          {plural(r.visits.size, 'table')}, {plural(r.spans, 'step')}
                        </span>
                      </>
                    }
                  >
                    <button className={`run ${r.status}`} onClick={() => onRun(r.id)}>
                      <Wall run={r} stageOf={stageOf} span={longest(room)} room={room} />
                      <span className="unseen">
                        {r.name}, {RAN[r.status]}
                      </span>
                      <span>
                        {r.status === 'failed' && <Failed size={14} />}
                        {(r.status === 'queued' || r.status === 'running') && <Waiting size={14} />}
                        {whenShort(r)}
                        {count && <em>{ran(r)}</em>}
                      </span>
                      {count && said.get(r.id) && <span className="cause">{said.get(r.id)}</span>}
                    </button>
                  </Hint>
                ),
              )}
              {row.length < items.length && (
                <button className="run rest" onClick={() => show(name, fit + OPEN)}>
                  +{list.length - shown.length} more
                  {hidden > 0 && (
                    <span className="red">
                      <Failed size={14} />
                      {hidden}
                      <span className="unseen">failed</span>
                    </span>
                  )}
                  {unseen.length > 0 && (
                    <span>
                      <CalendarX2 size={14} />
                      {unseen.length}
                      <span className="unseen">{gap!.every}s missing</span>
                    </span>
                  )}
                </button>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}
