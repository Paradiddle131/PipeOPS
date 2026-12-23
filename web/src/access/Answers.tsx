import { ChevronDown, MessageSquareWarning } from 'lucide-react';
import { useState } from 'react';
import { Hint } from '../panels/Hint.tsx';
import { plural } from '../panels/Tips.tsx';
import { day, fewOf } from '../trace/words.ts';
import type { Answered } from './types.ts';

const FEW = 4;

/** Answers an agent gave with figures that were wrong right then, newest first. A press on one lights what its metric is made of. */
export function Answers({
  given,
  wrong,
  last,
  nameOf,
  onMetric,
}: Answered & { nameOf: (table: string) => string; onMetric: (name: string) => void }) {
  const [shown, setShown] = useState(0);
  if (!wrong) return null;
  return (
    <div className="answers" role="group" aria-label="Answers with wrong figures">
      <button aria-expanded={shown > 0} onClick={() => setShown(shown ? 0 : FEW)}>
        <MessageSquareWarning size={16} />
        <b>
          {wrong} of {plural(given, 'answer')} used wrong figures
        </b>
        <ChevronDown size={16} />
      </button>
      {last.slice(0, shown).map((one, i) => (
        <Hint
          key={i}
          side="top"
          tip={
            <>
              <b>{fewOf(one.metrics)}</b>
              {one.who && <span>Asked by {one.who}</span>}
              <span>Wrong because of {fewOf(one.from.map(nameOf))}</span>
              <small>Press to see what it is made of</small>
            </>
          }
        >
          <button onClick={() => onMetric(one.metrics[0])}>
            <time dateTime={one.at}>{day(Date.parse(one.at))}</time>
            <span>{fewOf(one.metrics, 2)}</span>
          </button>
        </Hint>
      ))}
      {shown > 0 && last.length > shown && (
        <button className="rest" onClick={() => setShown(last.length)}>
          +{last.length - shown} more
        </button>
      )}
    </div>
  );
}
