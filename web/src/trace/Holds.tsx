import { Clock } from 'lucide-react';
import { useState, type ReactNode } from 'react';
import { ToPlan } from '../again/Again.tsx';
import { planFor } from '../again/plans.ts';
import type { Plan } from '../again/types.ts';
import { Hint } from '../panels/Hint.tsx';
import { STATUS_ICON } from '../panels/icons.ts';
import { TileIcon } from '../panels/TileIcon.tsx';
import { plural } from '../panels/Tips.tsx';
import type { Hold } from './holds.ts';
import type { LateFile, Problem } from './types.ts';
import { hour, lasting, sinceShort, SURE } from './words.ts';

const NAMED = 5;

const comes = ({ expected, usual }: LateFile) =>
  `${expected ? `${hour(expected)} and not ` : 'usually '}${hour(usual)}`;

interface Props {
  holds: Hold[];
  /** Lines shown before the rest folds away. */
  most: number;
  isNew: (problem?: Problem) => boolean;
  plans: Plan[];
  onPlan: (plan: Plan) => void;
  onHold: (hold: Problem | LateFile) => void;
  /** The changes to the code that may be behind it. */
  blame: (ids?: string[]) => ReactNode;
}

/** What keeps tables from being as they should, over the map while those are picked out. */
export function Holds({ holds, most, isNew, plans, onPlan, onHold, blame }: Props) {
  const [all, setAll] = useState(false);
  const rest = holds.length - most;
  const Failed = STATUS_ICON.failed;
  return (
    <section className="strip holds" aria-label="What holds them up">
      {holds.slice(0, all ? undefined : most).map(({ id, problem, late, tiles }) => {
        const { sure, text, trace } = problem ?? late;
        const said = SURE[sure] + text;
        const plan = planFor(plans, tiles[0]);
        return (
          <div className={problem ? 'why broken' : 'why'} key={id}>
            <Hint
              side="top"
              tip={
                <>
                  <b>{said}</b>
                  {problem && <span>{lasting(problem)}</span>}
                  {tiles.slice(0, NAMED).map((t) => (
                    <span className="state" key={t.key}>
                      <TileIcon tile={t} size={20} />
                      {t.name}
                      {late && `, ${comes(t.late!)}`}
                    </span>
                  ))}
                  {tiles.length > NAMED && <span>and {plural(tiles.length - NAMED, 'more', 'more')}</span>}
                  {trace && <small>Press to go to it in its run</small>}
                </>
              }
            >
              <button onClick={() => onHold(problem ?? late)}>
                {problem ? <Failed size={15} /> : <Clock size={15} />}
                <span title={said}>{said}</span>
              </button>
            </Hint>
            {blame(problem?.changes)}
            <span className="rest">
              {plan && <ToPlan {...{ plan, onPlan }} />}
              <span>{plural(tiles.length, 'table')}</span>
              {problem && <span>{isNew(problem) ? 'new' : `since ${sinceShort(problem)}`}</span>}
            </span>
          </div>
        );
      })}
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
