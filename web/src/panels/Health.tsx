import { ChevronRight, TriangleAlert } from 'lucide-react';
import { Fragment, useMemo } from 'react';
import type { Problem } from '../trace/types.ts';
import { STATUS_LABEL, STATUSES, type Status, type Tile } from '../graph/types.ts';
import { watch } from '../trace/words.ts';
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

/**
 * How many tables are in each state. A press brings those to the front and dims everything else. Beside them how many
 * ran well and still look wrong, one after the other with every press.
 */
export function Health({ tiles, chosen, isNew, onChange, at, onGo }: Props) {
  const by = useMemo(() => {
    const lists = new Map<Status, Tile[]>(STATUSES.map((s) => [s, []]));
    for (const t of tiles) lists.get(t.status)!.push(t);
    for (const list of lists.values()) list.sort((a, b) => b.feeds - a.feeds);
    return lists;
  }, [tiles]);
  const wrong = useMemo(() => tiles.filter(watch).sort((a, b) => b.feeds - a.feeds), [tiles]);
  const next = wrong[(wrong.findIndex((t) => t.key === at) + 1) % wrong.length];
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
      {next && (
        <Hint
          tip={
            <>
              <b>{wrong.length.toLocaleString('en')} to look at</b>
              <span>They ran well, but something is not as it should be.</span>
              {wrong.slice(0, NAMED).map((t) => (
                <span className="state" key={t.key}>
                  <TileIcon tile={t} size={20} />
                  {t.name}, {watch(t)}
                </span>
              ))}
              {wrong.length > NAMED && <span>and {(wrong.length - NAMED).toLocaleString('en')} more</span>}
              <small>Press to go to {next.name}</small>
            </>
          }
        >
          <button
            className="pill look"
            aria-label={`${wrong.length} to look at, go to ${next.name}`}
            onClick={() => onGo(next.key)}
          >
            <TriangleAlert size={17} />
            {wrong.length.toLocaleString('en')}
          </button>
        </Hint>
      )}
    </div>
  );
}
