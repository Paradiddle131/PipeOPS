import { ChevronLeft, ChevronRight, Map as MapIcon, ChartGantt, X } from 'lucide-react';
import type { Stage } from '../graph/types.ts';
import { Hint } from '../panels/Hint.tsx';
import { STATUS_ICON } from '../panels/icons.ts';
import type { Run } from './types.ts';
import { about, clock, day, took } from './words.ts';
import { Wall } from './Wall.tsx';

interface Props {
  run: Run;
  /** Runs of the same pipeline, newest first. */
  others: Run[];
  along: boolean;
  head: number | null;
  stageOf: (node: string) => Stage | undefined;
  onHead: (at: number | null) => void;
  onRun: (id: string) => void;
  onAlong: (along: boolean) => void;
  onClose: () => void;
}

/** The open run at the lower edge of the screen: a picture of it to drag through, and the runs before and after. */
export function Strip({ run, others, along, head, stageOf, onHead, onRun, onAlong, onClose }: Props) {
  const at = others.findIndex((r) => r.id === run.id);
  const [older, newer] = [others[at + 1], others[at - 1]];
  const failed = run.status === 'failed';
  const Failed = STATUS_ICON.failed;
  const length = run.end - run.start;
  const point = (e: React.PointerEvent) => {
    const { left, width } = e.currentTarget.getBoundingClientRect();
    onHead(run.start + Math.max(0, Math.min(1, (e.clientX - left) / width)) * length);
  };
  const step = (e: React.KeyboardEvent) => {
    const way = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!way) return;
    e.preventDefault();
    e.stopPropagation();
    const next = (head ?? (way > 0 ? run.start : run.end)) + (way * length) / 40;
    onHead(next >= run.end ? null : Math.max(run.start, next));
  };
  return (
    <section className="strip" aria-label="Open run">
      <Hint side="top" tip={older ? `The run before: ${about(older)}` : 'No earlier run is known'}>
        <button
          className="step"
          aria-label="Run before"
          aria-disabled={!older}
          onClick={() => older && onRun(older.id)}
        >
          <ChevronLeft size={20} />
        </button>
      </Hint>
      <Hint
        side="top"
        tip={
          <>
            <b>{run.name}</b>
            <span>{about(run)}</span>
            {run.reason && <span>{run.reason}</span>}
          </>
        }
      >
        <button className={failed ? 'which failed' : 'which'} onClick={() => onHead(null)}>
          <b>
            {failed && <Failed size={15} />}
            {run.name}
          </b>
          <span>{head === null ? `${day(run.start)}, ${took(length)}` : clock(head)}</span>
        </button>
      </Hint>
      <div
        className="wall"
        role="slider"
        tabIndex={0}
        aria-label="Moment in the run"
        aria-valuemin={0}
        aria-valuemax={Math.round(length / 1000)}
        aria-valuenow={Math.round(((head ?? run.end) - run.start) / 1000)}
        aria-valuetext={head === null ? 'The end' : clock(head)}
        onKeyDown={step}
        onPointerDown={(e) => {
          e.currentTarget.setPointerCapture(e.pointerId);
          point(e);
        }}
        onPointerMove={(e) => e.buttons && point(e)}
        onDoubleClick={() => onHead(null)}
      >
        <Wall run={run} stageOf={stageOf} head={head} />
        {head !== null && <i style={{ left: `${((head - run.start) / length) * 100}%` }} />}
      </div>
      <Hint side="top" tip={newer ? `The run after: ${about(newer)}` : 'This is the newest run'}>
        <button
          className="step"
          aria-label="Run after"
          aria-disabled={!newer}
          onClick={() => newer && onRun(newer.id)}
        >
          <ChevronRight size={20} />
        </button>
      </Hint>
      <Hint side="top" tip={along ? 'Show this run on the map' : 'Lay this run along time'}>
        <button className="pill" onClick={() => onAlong(!along)}>
          {along ? <MapIcon size={18} /> : <ChartGantt size={18} />}
          {along ? 'Map' : 'Time'}
        </button>
      </Hint>
      <Hint side="top" tip="Close this run (Esc)">
        <button className="step" aria-label="Close this run" onClick={onClose}>
          <X size={20} />
        </button>
      </Hint>
    </section>
  );
}
