import { useMemo, useState } from 'react';
import type { Stage } from '../graph/types.ts';
import { Hint } from '../panels/Hint.tsx';
import { STATUS_ICON } from '../panels/icons.ts';
import { plural } from '../panels/Tips.tsx';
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

/** Every pipeline with its last runs, newest first. Each run is a picture of itself, on one scale per pipeline. */
export function Runs({ runs, stageOf, slots, onRun }: Props) {
  const [more, setMore] = useState<ReadonlySet<string>>(new Set());
  const pipelines = useMemo(() => {
    const by = new Map<string, Run[]>();
    for (const r of runs) by.set(r.name, [...(by.get(r.name) ?? []), r]);
    const trouble = (list: Run[]) => Number(list[0].status === 'failed');
    return [...by].sort(([, a], [, b]) => trouble(b) - trouble(a) || b[0].start - a[0].start);
  }, [runs]);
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
      style={{ '--slots': across, '--high': `${high}px` } as React.CSSProperties}
    >
      {pipelines.map(([name, list]) => {
        const shown = more.has(name) || list.length <= slots ? list : list.slice(0, slots - 1);
        const longest = Math.max(...shown.map((r) => r.end - r.start));
        return (
          <div className="pipeline" key={name}>
            <h2>{name}</h2>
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
                      <small>Press to open this run</small>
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
                <button className="run rest" onClick={() => setMore(new Set([...more, name]))}>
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
