import { useMemo } from 'react';
import { STATUS_LABEL, STATUSES, type Status, type Tile } from '../graph/types.ts';
import { Hint } from './Hint.tsx';
import { STATUS_ICON } from './icons.ts';
import { TileIcon } from './TileIcon.tsx';

interface Props {
  tiles: Tile[];
  chosen: ReadonlySet<Status>;
  onChange: (chosen: Set<Status>) => void;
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
export function Health({ tiles, chosen, onChange }: Props) {
  const by = useMemo(() => {
    const lists = new Map<Status, Tile[]>(STATUSES.map((s) => [s, []]));
    for (const t of tiles) lists.get(t.status)!.push(t);
    for (const list of lists.values()) list.sort((a, b) => b.feeds - a.feeds);
    return lists;
  }, [tiles]);
  return (
    <div className="health" role="group" aria-label="Show only">
      {STATUSES.filter((s) => by.get(s)!.length).map((s) => {
        const Icon = STATUS_ICON[s];
        const list = by.get(s)!;
        const count = list.length.toLocaleString('en');
        return (
          <Hint
            key={s}
            tip={
              <>
                <b>
                  {count} {STATUS_LABEL[s].toLowerCase()}
                </b>
                <span>{MEANS[s]}</span>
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
              className={`pill ${s}`}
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
        );
      })}
    </div>
  );
}
