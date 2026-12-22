import { ChevronRight } from 'lucide-react';
import { useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { Stage } from '../graph/types.ts';
import { Hint } from '../panels/Hint.tsx';
import { STATUS_ICON } from '../panels/icons.ts';
import { plural } from '../panels/Tips.tsx';
import { lineOf, stack } from './timeline.ts';
import type { Run } from './types.ts';
import { about, RAN, SURE, took, unlike, whenShort } from './words.ts';
import { Wall } from './Wall.tsx';

/** What was open and how far down it was. */
export interface Left {
  open?: ReadonlyMap<string, number>;
  scroll: number;
}
interface Props {
  runs: Run[];
  /** Written here, so that the way back leads to the same place. */
  kept: Left;
  stageOf: (node: string) => Stage | undefined;
  /** How many runs of one pipeline fit next to each other. */
  slots: number;
  onRun: (id: string) => void;
}

/** How many runs an open row starts with, and how many more each press shows. */
const OPEN = 12;

/** Every pipeline with its last runs, newest first. Each run is a picture of itself, on one scale per pipeline. */
export function Runs({ runs, kept, stageOf, slots, onRun }: Props) {
  const pipelines = useMemo(() => {
    const by = new Map<string, Run[]>();
    for (const r of runs) by.set(r.name, [...(by.get(r.name) ?? []), r]);
    const trouble = (list: Run[]) => Number(list[0].status === 'failed');
    return [...by].sort(([, a], [, b]) => trouble(b) - trouble(a) || b[0].start - a[0].start);
  }, [runs]);
  /** Pipelines whose pictures are large, and how many of them are shown. */
  const [open, setOpen] = useState<ReadonlyMap<string, number>>(
    () => kept.open ?? new Map(pipelines.length === 1 ? [[pipelines[0][0], OPEN]] : []),
  );
  const list = useRef<HTMLDivElement>(null);
  /** The name that was pressed, and where it was. */
  const pressed = useRef<{ button: Element; y: number } | null>(null);
  useLayoutEffect(() => void (list.current!.scrollTop = kept.scroll), []);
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
  const most = pipelines.length < 3 ? 3 : Math.max(3, ...pipelines.map(([, list]) => list.length));
  const across = Math.min(slots, most);
  const high = Math.max(26, Math.min(most > 3 ? 64 : 140, (innerHeight - 150) / pipelines.length - 62));
  return (
    <div
      className="runs-map"
      role="region"
      aria-label="Runs"
      ref={list}
      onScroll={(e) => void (kept.scroll = e.currentTarget.scrollTop)}
    >
      {pipelines.map(([name, list]) => {
        const count = open.get(name);
        const fit = count ?? slots;
        const shown = list.length <= fit ? list : list.slice(0, fit - 1);
        const longest = Math.max(...shown.map((r) => lineOf(r).length));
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
        const hidden = failures(list.slice(shown.length));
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
              </button>
            </Hint>
            <div>
              {shown.map((r) => (
                <Hint
                  key={r.id}
                  tip={
                    <>
                      <b>{r.name}</b>
                      <span>{about(r)}</span>
                      {r.cause && <span>{SURE[r.cause.sure] + r.cause.text}</span>}
                      <span>
                        {plural(r.visits.size, 'table')}, {plural(r.spans, 'step')}
                      </span>
                    </>
                  }
                >
                  <button className={`run ${r.status}`} onClick={() => onRun(r.id)}>
                    <Wall run={r} stageOf={stageOf} span={longest} />
                    <span className="unseen">
                      {r.name}, {RAN[r.status]}
                    </span>
                    <span>
                      {r.status === 'failed' && <Failed size={14} />}
                      {(r.status === 'queued' || r.status === 'running') && <Waiting size={14} />}
                      {whenShort(r)}
                      {count && <em>{took(r.end - r.start)}</em>}
                    </span>
                    {count && said.get(r.id) && <span className="cause">{said.get(r.id)}</span>}
                  </button>
                </Hint>
              ))}
              {shown.length < list.length && (
                <button className="run rest" onClick={() => show(name, fit + OPEN)}>
                  +{list.length - shown.length} more
                  {hidden > 0 && (
                    <span className="red">
                      <Failed size={14} />
                      {hidden}
                      <span className="unseen">failed</span>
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
