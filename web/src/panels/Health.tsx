import { ChevronRight, TriangleAlert } from 'lucide-react';
import { Fragment, useMemo } from 'react';
import { Reason } from '../trace/Runs.tsx';
import type { Problem, Run } from '../trace/types.ts';
import { STATUS_LABEL, type Tile } from '../graph/types.ts';
import { isIn, PICKS, watch, type Picked } from '../trace/words.ts';
import { Hint } from './Hint.tsx';
import { STATUS_ICON } from './icons.ts';
import { TileIcon } from './TileIcon.tsx';
import { plural } from './Tips.tsx';

interface Props {
  tiles: Tile[];
  /** Pipelines that failed although no table did, and whether some of these tables wait for them. */
  stopped: { run: Run; holds: boolean }[];
  problems: ReadonlyMap<string, Problem>;
  /** To where they went wrong. */
  onStopped: () => void;
  chosen: ReadonlySet<Picked>;
  /** The problems are on show below, each a way to its table. */
  listed: boolean;
  /** Whether to say so when all is well. */
  calm: boolean;
  /** Whether it went wrong since the last visit. */
  isNew: (problem?: Problem) => boolean;
  onChange: (chosen: Set<Picked>) => void;
  /** The selected table, and a way to the next one of those that were picked. */
  at: string | null;
  onGo: (key: string) => void;
}

const MEANS: Record<Picked, string> = {
  failed: 'The last run or one of its tests failed.',
  blocked: 'Something before them failed, so they did not run.',
  stale: 'No new data in the time agreed.',
  ok: 'The last run and its tests passed.',
  unknown: 'Nothing reports on these.',
  look: 'They ran well, but something is not as it should be.',
};
const ICON = { ...STATUS_ICON, look: TriangleAlert };
const LABEL = { ...STATUS_LABEL, look: 'To look at' };
/** Beside the number, where there is room. */
const WORD: Record<Picked, string> = {
  failed: 'failed',
  blocked: 'waiting',
  stale: 'late',
  ok: 'healthy',
  unknown: 'not known',
  look: 'to look at',
};
const CALM = new Set<Picked>(['ok', 'unknown']);
const NAMED = 4;

/**
 * How many tables need someone. A press brings those to the front and dims everything else. What is healthy or not
 * known is only counted when that is all there is, or when someone came here for it. What waits
 * for a failure is counted with that failure, also when that is a pipeline that failed before any table.
 */
export function Health({
  tiles,
  stopped,
  problems,
  onStopped,
  chosen,
  listed,
  calm: says,
  isNew,
  onChange,
  at,
  onGo,
}: Props) {
  const by = useMemo(() => {
    const most = [...tiles].sort((a, b) => b.feeds - a.feeds);
    return new Map(PICKS.map((p) => [p, most.filter((t) => isIn(t, new Set([p])))]));
  }, [tiles]);
  const calm = says && !stopped.length && !PICKS.some((s) => !CALM.has(s) && by.get(s)!.length);
  const waiting = by.get('blocked')!.length;
  const behind = new Set(stopped.map(({ run }) => run.cause?.problem));
  const explained = !!stopped.length && by.get('blocked')!.every((t) => behind.has(t.problem?.id));
  /** Pressing it picks out what waits, and that says why. */
  const picks = explained && waiting > 0 && stopped.every(({ holds }) => holds);
  const counts = (s: Picked) => {
    if (!by.get(s)!.length) return false;
    if (s === 'blocked' && explained) return false;
    if (chosen.has(s)) return true;
    return s === 'blocked' ? !by.get('failed')!.length : calm || !CALM.has(s);
  };
  const toggle = (s: Picked) => {
    const next = new Set(chosen);
    if (!next.delete(s)) next.add(s);
    onChange(next);
  };
  const further = (s: Picked) => {
    const list = by.get(s)!;
    const now = list.findIndex((t) => t.key === at);
    const next = list[(now + 1) % list.length];
    if (!chosen.has(s) || next.key === at) return null;
    if (listed && !CALM.has(s) && list.every((t) => t.problem)) return null;
    return (
      <Hint
        tip={
          <>
            <b>{next.name}</b>
            <small>
              Press to go there, {((now + 1) % list.length) + 1} of {list.length.toLocaleString('en')}
            </small>
          </>
        }
      >
        <button
          className="pill square"
          aria-label={`Next ${s === 'look' ? 'table to look at' : `${LABEL[s].toLowerCase()} table`}`}
          onClick={() => onGo(next.key)}
        >
          <ChevronRight size={18} />
        </button>
      </Hint>
    );
  };
  const problemOf = (run: Run) => problems.get(run.cause?.problem ?? '');
  const recent = stopped.some(({ run }) => isNew(problemOf(run)));
  return (
    <div className="health" role="group" aria-label="Show only">
      {stopped.length > 0 && (
        <>
          <Hint
            tip={
              <>
                <b>{plural(stopped.length, 'pipeline')} failed</b>
                {stopped.slice(0, NAMED).map(({ run }) => (
                  <Fragment key={run.id}>
                    <span className="state failed">
                      <ICON.failed size={14} />
                      {run.name}
                    </span>
                    <Reason cause={run.cause} problem={problemOf(run)} />
                  </Fragment>
                ))}
                {stopped.length > NAMED && <span>and {stopped.length - NAMED} more</span>}
                {explained && waiting > 0 && (
                  <span>{plural(waiting, 'table')} did not run because of it</span>
                )}
                {!picks && <small>Press to see {stopped.length > 1 ? 'the runs' : 'where'}</small>}
                {picks && (
                  <small>
                    {chosen.has('blocked') ? 'Press to show everything' : 'Press to show what waits'}
                  </small>
                )}
              </>
            }
          >
            <button
              className={`pill failed${recent ? ' new' : ''}`}
              aria-pressed={picks ? chosen.has('blocked') : undefined}
              onClick={() => (picks ? toggle('blocked') : onStopped())}
              aria-label={`${plural(stopped.length, 'pipeline')} failed`}
            >
              <ICON.failed size={17} />
              {stopped.length}{' '}
              <span className="word">{stopped.length > 1 ? 'pipelines' : 'pipeline'} failed</span>
            </button>
          </Hint>
          {picks && further('blocked')}
        </>
      )}
      {PICKS.filter(counts).map((s) => {
        const Icon = ICON[s];
        const list = by.get(s)!;
        const count = list.length.toLocaleString('en');
        const fresh = s === 'failed' ? list.filter((t) => isNew(t.problem)).length : 0;
        return (
          <Fragment key={s}>
            <Hint
              tip={
                <>
                  <b>
                    {count} {LABEL[s].toLowerCase()}
                  </b>
                  <span>{MEANS[s]}</span>
                  {s === 'failed' && waiting > 0 && (
                    <span>{waiting.toLocaleString('en')} more did not run because of it</span>
                  )}
                  {fresh > 0 && <span>{fresh.toLocaleString('en')} since you were last here</span>}
                  {list.slice(0, NAMED).map((t) => (
                    <span className="state" key={t.key}>
                      <TileIcon tile={t} size={20} />
                      {t.name}
                      {s === 'look' && `, ${watch(t)}`}
                    </span>
                  ))}
                  {list.length > NAMED && <span>and {(list.length - NAMED).toLocaleString('en')} more</span>}
                  <small>{chosen.has(s) ? 'Press to show everything' : 'Press to show only these'}</small>
                </>
              }
            >
              <button
                className={`pill ${s}${fresh ? ' new' : ''}`}
                aria-pressed={chosen.has(s)}
                aria-label={`${count} ${LABEL[s]}`}
                onClick={() => toggle(s)}
              >
                <Icon size={17} />
                {count} <span className="word">{WORD[s]}</span>
              </button>
            </Hint>
            {further(s)}
          </Fragment>
        );
      })}
    </div>
  );
}
