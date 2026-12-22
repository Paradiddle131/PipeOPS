import { Clock } from 'lucide-react';
import { useState } from 'react';
import type { Tile } from '../graph/types.ts';
import { Hint } from '../panels/Hint.tsx';
import { plural } from '../panels/Tips.tsx';
import type { LateFile } from './types.ts';
import { hour, SURE } from './words.ts';

const NAMED = 5;

export interface Hold {
  late: LateFile;
  tiles: Tile[];
}
/** One entry per thing that holds tables up, the one that holds up most in front. */
export function holdsOf(tiles: Tile[]): Hold[] {
  const by = new Map<string, Hold>();
  for (const t of tiles) {
    if (!t.late) continue;
    const { trace, span, text } = t.late;
    const key = `${trace}|${span}|${text}`;
    if (!by.has(key)) by.set(key, { late: t.late, tiles: [] });
    by.get(key)!.tiles.push(t);
  }
  return [...by.values()].sort((a, b) => b.tiles.length - a.tiles.length);
}

interface Props {
  holds: Hold[];
  /** Lines shown before the rest folds away. */
  most: number;
  onHold: (late: LateFile) => void;
}

/** What keeps tables from coming in time, over the map while the late ones are picked out. */
export function Holds({ holds, most, onHold }: Props) {
  const [all, setAll] = useState(false);
  const rest = holds.length - most;
  return (
    <section className="strip holds" aria-label="What holds them up">
      {holds.slice(0, all ? undefined : most).map(({ late, tiles }) => (
        <div className="why late" key={`${late.trace}|${late.span}|${late.text}`}>
          <Hint
            side="top"
            tip={
              <>
                <b>
                  {SURE[late.sure]}
                  {late.text}
                </b>
                {tiles.slice(0, NAMED).map(({ key, name, late }) => (
                  <span key={key}>
                    {name}, {late!.expected ? `${hour(late!.expected)} and not ` : 'usually '}
                    {hour(late!.usual)}
                  </span>
                ))}
                {tiles.length > NAMED && <span>and {plural(tiles.length - NAMED, 'more', 'more')}</span>}
                {late.trace && <small>Press to go to it in its run</small>}
              </>
            }
          >
            <button onClick={() => onHold(late)}>
              <Clock size={15} />
              <span>
                {SURE[late.sure]}
                {late.text}
              </span>
            </button>
          </Hint>
          <span className="rest">{plural(tiles.length, 'table')}</span>
        </div>
      ))}
      {rest > 0 && !all && (
        <div className="why">
          <button className="rest" onClick={() => setAll(true)}>
            See {rest} more
          </button>
        </div>
      )}
    </section>
  );
}
