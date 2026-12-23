import { Clock, Hexagon } from 'lucide-react';
import { useState, type ReactNode } from 'react';
import { ToPlan } from '../again/Again.tsx';
import { planFor } from '../again/plans.ts';
import type { Plan } from '../again/types.ts';
import { STATUS_LABEL, STATUSES } from '../graph/types.ts';
import { Hint } from '../panels/Hint.tsx';
import { STATUS_ICON } from '../panels/icons.ts';
import { TileIcon } from '../panels/TileIcon.tsx';
import { Counts, plural } from '../panels/Tips.tsx';
import { Whom } from './Whom.tsx';
import type { Whom as Found } from './whom.ts';
import type { Hold } from './holds.ts';
import type { LateFile, Problem } from './types.ts';
import { dueShort, hour, lasting, sinceShort, SURE, UNKNOWN, usually, wentWrong } from './words.ts';

const NAMED = 5;
/** Up to this many are all on show. Of more only the first is, because every line lies over the map. */
const FEW = 2;

const comes = (late: LateFile) =>
  `${late.expected ? `${hour(late.expected)} and not ` : late.missing ? 'due ' : 'usually '}${usually(late)}`;

interface Props {
  holds: Hold[];
  sized: (el: HTMLElement) => () => void;
  isNew: (problem?: Problem) => boolean;
  plans: Plan[];
  onPlan: (plan: Plan) => void;
  onHold: (hold: Problem | LateFile) => void;
  whom: (tiles: Hold['tiles']) => Found;
  /** The changes to the code that may be behind it. */
  blame: (ids?: string[]) => ReactNode;
}

/** What keeps tables from being as they should, over the map while those are picked out. */
export function Holds({ holds, sized, isNew, plans, onPlan, onHold, whom, blame }: Props) {
  const [all, setAll] = useState(false);
  const folded = !all && holds.length > FEW;
  const Failed = STATUS_ICON.failed;
  return (
    <section ref={sized} className="strip holds" aria-label="What holds them up">
      {holds.slice(0, folded ? 1 : undefined).map(({ id, problem, late, tiles }) => {
        const { sure, text, trace } = problem ?? late;
        const said = problem ? wentWrong(problem) : SURE[sure] + text;
        const plan = planFor(plans, tiles[0]);
        const hit = whom(tiles);
        return (
          <div className={problem ? 'why broken' : 'why'} key={id}>
            <Hint
              side="top"
              tip={
                <>
                  <b>{said}</b>
                  {problem?.sure === 'guess' && <span>{UNKNOWN}</span>}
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
              <Hint
                tells
                side="top"
                tip={
                  <>
                    <Counts tiles={tiles} />
                    <Whom {...hit} />
                  </>
                }
              >
                <button className={hit.ends.length ? 'hit' : 'hit none'}>
                  {STATUSES.map((s) => {
                    const [Icon, count] = [STATUS_ICON[s], tiles.filter((t) => t.status === s).length];
                    // one failed is what the line is about
                    return (
                      count > (s === 'failed' && tiles.length > 1 ? 1 : 0) && (
                        <span className="all" key={s}>
                          <Icon size={15} role="img" aria-label={STATUS_LABEL[s]} />
                          {count}
                        </span>
                      )
                    );
                  })}
                  {hit.ends.length > 0 && (
                    <span>
                      <Hexagon size={15} role="img" aria-label="reaches" />
                      {hit.ends.length}
                    </span>
                  )}
                </button>
              </Hint>
              {late && dueShort(late) && (
                <span>
                  <i>since </i>
                  {dueShort(late)}
                </span>
              )}
              {problem && (
                <span>
                  {isNew(problem) ? (
                    'new'
                  ) : (
                    <>
                      <i>since </i>
                      {sinceShort(problem)}
                    </>
                  )}
                </span>
              )}
            </span>
            {folded && (
              <Hint
                side="top"
                tip={holds.slice(1, 1 + NAMED).map((h) => (
                  <span key={h.id}>{(h.problem ?? h.late).text}</span>
                ))}
              >
                <button className="others" onClick={() => setAll(true)}>
                  +{holds.length - 1} more
                </button>
              </Hint>
            )}
          </div>
        );
      })}
    </section>
  );
}
