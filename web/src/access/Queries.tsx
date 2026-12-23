import { Hourglass } from 'lucide-react';
import { useState } from 'react';
import { cost } from '../graph/spent.ts';
import { ago } from '../panels/ago.ts';
import { Hint } from '../panels/Hint.tsx';
import { plural } from '../panels/Tips.tsx';
import type { Query } from './types.ts';

const FEW = 3;

/** The heaviest queries that read a table. A press shows one as SQL. */
export function Queries({ queries }: { queries: Query[] }) {
  const [open, setOpen] = useState<string | null>(null);
  if (!queries.length) return null;
  const shown = queries.slice(0, FEW);
  return (
    <div className="columns queries" role="group" aria-label="Heaviest queries">
      {shown.map((q) => (
        <Hint
          key={q.sql}
          side="top"
          tip={
            <>
              <b>
                {cost(q)} for {plural(q.times, 'query', 'queries')}
              </b>
              <span>{q.who.length > 3 ? plural(q.who.length, 'reader') : q.who.join(', ')}</span>
              <span>The last {ago(q.last, Date.now())}</span>
              <small>Press for its SQL</small>
            </>
          }
        >
          <button aria-pressed={open === q.sql} onClick={() => setOpen(open === q.sql ? null : q.sql)}>
            <Hourglass size={14} />
            {cost(q)}
            {q.times > 1 && <small>×{q.times.toLocaleString('en')}</small>}
          </button>
        </Hint>
      ))}
      {shown.some((q) => q.sql === open) && <code>{open}</code>}
    </div>
  );
}
