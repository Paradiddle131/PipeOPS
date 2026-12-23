import { Clock, OctagonX, Unlink } from 'lucide-react';
import { useState } from 'react';
import { Hint } from '../panels/Hint.tsx';
import { iconOf, stateOf } from './Bar.tsx';
import type { Changed } from './types.ts';
import { doing, short, titleOf } from './words.ts';

const FEW = 6;
const DAY = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short' });

/** Its own changes: one that breaks it in front, then what changes its data, the newest first. */
export function ownOf(changes: Changed[] = []): Changed[] {
  const weight = ({ touch, breaks }: Changed) => (breaks ? 0 : touch?.how === 'config' ? 2 : 1);
  return changes.filter((c) => c.touch || c.breaks).sort((a, b) => weight(a) - weight(b));
}

/** The change to the code of a table that matters most, and a way to the others. */
export function Last({ own, onChange }: { own: Changed[]; onChange: (id: string) => void }) {
  const [shown, setShown] = useState(1);
  const rest = own.length - shown;
  return (
    <>
      {own.slice(0, shown).map(({ change, touch, breaks }) => {
        const red = change.state === 'open' && change.checks?.state === 'failed';
        const Icon = breaks ? Unlink : iconOf(change);
        return (
          <Hint
            key={change.id}
            side="top"
            tip={
              <>
                <b>{titleOf(change)}</b>
                <span>{stateOf(change)}</span>
                {breaks && <span>Still reads {breaks}, which it takes away</span>}
                {touch && doing(touch).map((line) => <span key={line}>{line}</span>)}
                {red && <span>Its checks failed</span>}
                {change.not_yet && <span>No run has used it yet</span>}
                <small>Press to see all it touches</small>
              </>
            }
          >
            <button className={breaks ? 'breaks' : undefined} onClick={() => onChange(change.id)}>
              <Icon size={16} />
              {short(change)}
              <span className="when">
                {change.state === 'open' ? 'open' : DAY.format(Date.parse(change.at))}
              </span>
              {red && <OctagonX size={15} />}
              {change.not_yet && <Clock size={15} />}
              <span className="unseen">{titleOf(change)}</span>
            </button>
          </Hint>
        );
      })}
      {rest > 0 && (
        <Hint side="top" tip="Earlier and smaller changes to its code">
          <button aria-label={`+${rest} more changes`} onClick={() => setShown(shown + FEW)}>
            +{rest}
          </button>
        </Hint>
      )}
    </>
  );
}
