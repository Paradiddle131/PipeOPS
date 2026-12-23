import { CalendarX2, ChevronRight } from 'lucide-react';
import { Fragment, useMemo } from 'react';
import type { Problem } from '../trace/types.ts';
import { STATUS_LABEL, STATUSES, type Status, type Tile } from '../graph/types.ts';
import { lacking } from '../trace/words.ts';
import { Hint } from './Hint.tsx';
import { STATUS_ICON } from './icons.ts';
import { TileIcon } from './TileIcon.tsx';

interface Props {
  tiles: Tile[];
  chosen: ReadonlySet<Status>;
  /** Whether it went wrong since the last visit. */
  isNew: (problem?: Problem) => boolean;
  onChange: (chosen: Set<Status>) => void;
  /** The selected table, and a way to the next one in a state. */
  at: string | null;
  onGo: (key: string) => void;
}

const MEANS: Record<Status, string> = {
  failed: 'The last run or one of its tests failed.',
  blocked: 'Something before them failed, so they did not run.',
  stale: 'No new data in the time agreed.',
  ok: 'The last run and its tests passed.',
  unknown: 'Nothing reports on these.',
};
const NAMED = 4;

/** How many tables are in each state. A press brings those to the front and dims everything else. */
export function Health({ tiles, chosen, isNew, onChange, at, onGo }: Props) {
  const by = useMemo(() => {
    const lists = new Map<Status, Tile[]>(STATUSES.map((s) => [s, []]));
    for (const t of tiles) lists.get(t.status)!.push(t);
    for (const list of lists.values()) list.sort((a, b) => b.feeds - a.feeds);
    return lists;
  }, [tiles]);
  const holes = useMemo(() => tiles.filter((t) => t.gap).sort((a, b) => b.feeds - a.feeds), [tiles]);
  const hole = holes[(holes.findIndex((t) => t.key === at) + 1) % holes.length];
  return (
    <div className="health" role="group" aria-label="Show only">
      {STATUSES.filter((s) => by.get(s)!.length).map((s) => {
        const Icon = STATUS_ICON[s];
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
                    {count} {STATUS_LABEL[s].toLowerCase()}
                  </b>
                  <span>{MEANS[s]}</span>
                  {fresh > 0 && <span>{fresh.toLocaleString('en')} since you were last here</span>}
                  {list.slice(0, NAMED).map((t) => (
                    <span className="state" key={t.key}>
                      <TileIcon tile={t} size={20} />
                      {t.name}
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
                aria-label={`${count} ${STATUS_LABEL[s]}`}
                onClick={() => {
                  const next = new Set(chosen);
                  if (!next.delete(s)) next.add(s);
                  onChange(next);
                }}
              >
                <Icon size={17} />
                {count}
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
                  aria-label={`Next ${STATUS_LABEL[s].toLowerCase()} table`}
                  onClick={() => onGo(next.key)}
                >
                  <ChevronRight size={18} />
                </button>
              </Hint>
            )}
          </Fragment>
        );
      })}
      {hole && (
        <Hint
          tip={
            <>
              <b>{holes.length.toLocaleString('en')} with something missing in between</b>
              {holes.slice(0, NAMED).map((t) => (
                <span className="state" key={t.key}>
                  <TileIcon tile={t} size={20} />
                  {t.name}, {lacking(t.gap!)}
                </span>
              ))}
              {holes.length > NAMED && <span>and {(holes.length - NAMED).toLocaleString('en')} more</span>}
              <small>Press to go to {hole.name}</small>
            </>
          }
        >
          <button
            className="pill"
            aria-label={`${holes.length} with missing days or hours, go to ${hole.name}`}
            onClick={() => onGo(hole.key)}
          >
            <CalendarX2 size={17} />
            {holes.length.toLocaleString('en')}
          </button>
        </Hint>
      )}
    </div>
  );
}
