import { ChevronRight, TriangleAlert } from 'lucide-react';
import { Fragment, useMemo } from 'react';
import type { Problem } from '../trace/types.ts';
import { STATUS_LABEL, type Tile } from '../graph/types.ts';
import { isIn, PICKS, watch, type Picked } from '../trace/words.ts';
import { Hint } from './Hint.tsx';
import { STATUS_ICON } from './icons.ts';
import { TileIcon } from './TileIcon.tsx';

interface Props {
  tiles: Tile[];
  chosen: ReadonlySet<Picked>;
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
 * for a failure is counted with that failure.
 */
export function Health({ tiles, chosen, isNew, onChange, at, onGo }: Props) {
  const by = useMemo(() => {
    const most = [...tiles].sort((a, b) => b.feeds - a.feeds);
    return new Map(PICKS.map((p) => [p, most.filter((t) => isIn(t, new Set([p])))]));
  }, [tiles]);
  const calm = !PICKS.some((s) => !CALM.has(s) && by.get(s)!.length);
  const waiting = by.get('blocked')!.length;
  const counts = (s: Picked) => {
    if (!by.get(s)!.length) return false;
    if (chosen.has(s)) return true;
    return s === 'blocked' ? !by.get('failed')!.length : calm || !CALM.has(s);
  };
  return (
    <div className="health" role="group" aria-label="Show only">
      {PICKS.filter(counts).map((s) => {
        const Icon = ICON[s];
        const list = by.get(s)!;
        const count = list.length.toLocaleString('en');
        const now = list.findIndex((t) => t.key === at);
        const next = list[(now + 1) % list.length];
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
                onClick={() => {
                  const next = new Set(chosen);
                  if (!next.delete(s)) next.add(s);
                  onChange(next);
                }}
              >
                <Icon size={17} />
                {count} <span className="word">{WORD[s]}</span>
              </button>
            </Hint>
            {chosen.has(s) && next.key !== at && (
              <Hint
                tip={
                  <>
                    <b>{next.name}</b>
                    <small>
                      Press to go there, {((now + 1) % list.length) + 1} of {count}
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
            )}
          </Fragment>
        );
      })}
    </div>
  );
}
