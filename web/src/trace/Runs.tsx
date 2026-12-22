import { ChevronRight } from 'lucide-react';
import { useMemo, useState } from 'react';
import type { Stage } from '../graph/types.ts';
import { Hint } from '../panels/Hint.tsx';
import { STATUS_ICON } from '../panels/icons.ts';
import { plural } from '../panels/Tips.tsx';
import { lineOf, stack } from './timeline.ts';
import type { Run } from './types.ts';
import { about, SURE, when } from './words.ts';
import { Wall } from './Wall.tsx';

interface Props {
  runs: Run[];
  stageOf: (node: string) => Stage | undefined;
  /** How many runs of one pipeline fit next to each other. */
  slots: number;
  onRun: (id: string) => void;
}

/** How many runs an open row starts with, and how many more each press shows. */
const OPEN = 12;

/** Every pipeline with its last runs, newest first. Each run is a picture of itself, on one scale per pipeline. */
export function Runs({ runs, stageOf, slots, onRun }: Props) {
  const pipelines = useMemo(() => {
    const by = new Map<string, Run[]>();
    for (const r of runs) by.set(r.name, [...(by.get(r.name) ?? []), r]);
    const trouble = (list: Run[]) => Number(list[0].status === 'failed');
    return [...by].sort(([, a], [, b]) => trouble(b) - trouble(a) || b[0].start - a[0].start);
  }, [runs]);
  /** Pipelines whose pictures are large, and how many of them are shown. */
  const [open, setOpen] = useState<ReadonlyMap<string, number>>(
    () => new Map(pipelines.length === 1 ? [[pipelines[0][0], OPEN]] : []),
  );
  const show = (name: string, count: number) => {
    const next = new Map(open);
    if (count) next.set(name, count);
    else next.delete(name);
    setOpen(next);
  };
  const [Failed, Waiting] = [STATUS_ICON.failed, STATUS_ICON.blocked];
  // with few pipelines there is room for larger pictures
  const most = pipelines.length < 3 ? 3 : Math.max(3, ...pipelines.map(([, list]) => list.length));
  const across = Math.min(slots, most);
  const high = Math.max(26, Math.min(most > 3 ? 64 : 140, (innerHeight - 150) / pipelines.length - 62));
  return (
    <div className="runs-map" role="region" aria-label="Runs">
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
        const failed = list.filter((r) => r.status === 'failed').length;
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
                onClick={() => show(name, count ? 0 : Math.max(OPEN, fit))}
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
                  <button
                    className={`run ${r.status}`}
                    onClick={() => onRun(r.id)}
                    aria-label={`${r.name}, ${about(r)}`}
                  >
                    <Wall run={r} stageOf={stageOf} span={longest} />
                    <span>
                      {r.status === 'failed' && <Failed size={14} />}
                      {(r.status === 'queued' || r.status === 'running') && <Waiting size={14} />}
                      {when(r)}
                    </span>
                  </button>
                </Hint>
              ))}
              {shown.length < list.length && (
                <button className="run rest" onClick={() => show(name, fit + OPEN)}>
                  +{list.length - shown.length} more
                </button>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}
