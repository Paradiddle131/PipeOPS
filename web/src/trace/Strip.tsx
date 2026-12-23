import { ChartGantt, ChevronLeft, ChevronRight, Clock, Map as MapIcon, Rows2, X } from 'lucide-react';
import { capital } from '../graph/filter.ts';
import { useMemo, useState, type ReactNode } from 'react';
import type { As } from '../address.ts';
import type { Stage } from '../graph/types.ts';
import { Hint } from '../panels/Hint.tsx';
import { STATUS_ICON } from '../panels/icons.ts';
import type { Cause, Problem, Run, Spent } from './types.ts';
import { SpentBar } from './Spent.tsx';
import { lineOf } from './timeline.ts';
import { Wall } from './Wall.tsx';
import {
  about,
  clock,
  day,
  fixed,
  gist,
  lasting,
  missing,
  origin,
  took,
  BY_HAND,
  UNKNOWN,
  wentWrong,
  when,
} from './words.ts';

interface Props {
  run: Run;
  /** Why it failed or cannot go on, how long it usually takes and what its time went to. These arrive with its steps. */
  causes: Cause[];
  problems: ReadonlyMap<string, Problem>;
  /** The selected table, whose own failure is named first. */
  table: string | null;
  usual?: number;
  spent: Spent[];
  /** Runs of the same pipeline, newest first. */
  others: Run[];
  as: As;
  /** Whether there is room for the map and time together. */
  tall: boolean;
  head: number | null;
  stageOf: (node: string) => Stage | undefined;
  onHead: (at: number | null) => void;
  onRun: (id: string) => void;
  onCause: (cause: Cause) => void;
  /** The changes to the code that may be behind it. */
  blame: (ids?: string[]) => ReactNode;
  onTable: (node: string) => void;
  onAs: (as: As) => void;
  onClose: () => void;
}

const WAYS = [
  { as: 'map', name: 'Map', tip: 'This run on the map of the platform', Icon: MapIcon },
  {
    as: 'both',
    name: 'Both',
    tip: 'Only the tables of this run, above the same tables along time',
    Icon: Rows2,
  },
  { as: 'time', name: 'Time', tip: 'This run along time', Icon: ChartGantt },
] as const;

/** The open run at the lower edge of the screen: a picture of it to drag through, and the runs before and after. */
export function Strip(props: Props) {
  const {
    run,
    causes,
    problems,
    table,
    usual,
    spent,
    others,
    as,
    tall,
    head,
    stageOf,
    onHead,
    onRun,
    onCause,
    blame,
    onTable,
    onAs,
    onClose,
  } = props;
  const at = others.findIndex((r) => r.id === run.id);
  const [older, newer] = [others[at + 1], others[at - 1]];
  const one = run.past ? 'version' : 'run';
  const failed = run.status === 'failed';
  const Failed = STATUS_ICON.failed;
  const length = run.end - run.start;
  const line = useMemo(() => lineOf(run), [run]);
  const point = (e: React.PointerEvent) => {
    const { left, width } = e.currentTarget.getBoundingClientRect();
    onHead(line.back(Math.max(0, Math.min(1, (e.clientX - left) / width)) * line.length));
  };
  const own = table ? causes.findIndex((c) => c.node === table) : -1;
  const step = (e: React.KeyboardEvent) => {
    const way = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!way) return;
    e.preventDefault();
    e.stopPropagation();
    const next = line.back(line.at(head ?? (way > 0 ? run.start : run.end)) + (way * line.length) / 40);
    onHead(next >= run.end ? null : Math.max(run.start, next));
  };
  return (
    <section className={as === 'time' ? 'strip timed' : 'strip'} aria-label="Open run">
      {run.past?.behind && (
        <div className="why late">
          <Hint side="top" tip="Press to go to the table with the newer data">
            <button onClick={() => onTable(run.past!.behind!.by)}>
              <Clock size={15} />
              <span>{missing(run.past)}</span>
            </button>
          </Hint>
        </div>
      )}
      {run.cause && <Why key={run.id} start={own} {...{ run, causes, problems, onCause, blame }} />}
      <Hint side="top" tip={older ? `Before: ${about(older)}` : `No earlier ${one} known`}>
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
            <span>{run.past ? origin(run.past) : about(run)}</span>
            {usual !== undefined && <span>Usually runs {took(usual)}</span>}
            {spent.length > 0 && <SpentBar spent={spent} />}
          </>
        }
      >
        <button className={failed ? 'which failed' : 'which'} onClick={() => onHead(null)}>
          <b>
            {failed && <Failed size={15} />}
            {run.name}
          </b>
          <span>{head !== null ? clock(head) : run.past ? `As of ${day(run.past.asOf)}` : when(run)}</span>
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
        {head !== null && <i style={{ left: `${(line.at(head) / line.length) * 100}%` }} />}
      </div>
      <Hint side="top" tip={newer ? `After: ${about(newer)}` : `Newest ${one}`}>
        <button
          className="step"
          aria-label="Run after"
          aria-disabled={!newer}
          onClick={() => newer && onRun(newer.id)}
        >
          <ChevronRight size={20} />
        </button>
      </Hint>
      <div className="ways" role="group" aria-label="Show this run">
        {WAYS.filter((w) => tall || w.as !== 'both').map(({ as: way, name, tip, Icon }) => (
          <Hint side="top" tip={tip} key={way}>
            <button aria-pressed={as === way} aria-label={name} onClick={() => onAs(way)}>
              <Icon size={18} />
              <span>{name}</span>
            </button>
          </Hint>
        ))}
      </div>
      <Hint side="top" tip="Close this run (Esc)">
        <button className="step" aria-label="Close this run" onClick={onClose}>
          <X size={20} />
        </button>
      </Hint>
    </section>
  );
}

/** Why the run failed, one cause at a time. */
function Why({
  run,
  start,
  causes,
  problems,
  onCause,
  blame,
}: {
  run: Run;
  /** The one of the selected table, or -1. */
  start: number;
  causes: Cause[];
  problems: ReadonlyMap<string, Problem>;
  onCause: (cause: Cause) => void;
  blame: Props['blame'];
}) {
  const [{ at, from }, setAt] = useState({ at: Math.max(0, start), from: start });
  if (from !== start) setAt({ at: start < 0 ? at : start, from: start });
  const cause = causes[at];
  const [Waiting, Fine] = [STATUS_ICON.blocked, STATUS_ICON.ok];
  // the causes come later than the run, which has the text of the first one
  const { text, sure, problem: id } = cause ?? run.cause!;
  const problem = problems.get(id ?? '');
  const over = fixed(problem, run.id);
  /** Otherwise it is what a run that is still going waits for. */
  const failed = run.status === 'failed';
  const show = (next: number) => {
    setAt({ at: next, from: start });
    onCause(causes[next]);
  };
  return (
    <div className={failed ? 'why' : 'why late'}>
      <Hint
        side="top"
        tip={
          <>
            <b>{cause?.quote ? gist(cause.quote) : text}</b>
            {sure === 'guess' && <span>{UNKNOWN}</span>}
            {(cause ?? run.cause)?.by_hand && <span>{BY_HAND}</span>}
            {problem && <span>{lasting(problem)}</span>}
            <small>Press to go to where it began</small>
          </>
        }
      >
        <button onClick={() => cause && onCause(cause)}>
          {!failed && <Waiting size={15} />}
          <span title={text}>{wentWrong({ sure, text })}</span>
        </button>
      </Hint>
      {blame(cause?.changes)}
      {over && (
        <span className="over">
          <Fine size={15} />
          {capital(over)}
        </span>
      )}
      {causes.length > 1 && (
        <Hint side="top" tip={failed ? 'Press for the next failure' : 'Press for what else it waits for'}>
          <button className="rest" onClick={() => show((at + 1) % causes.length)}>
            {at + 1} of {causes.length}
          </button>
        </Hint>
      )}
    </div>
  );
}
