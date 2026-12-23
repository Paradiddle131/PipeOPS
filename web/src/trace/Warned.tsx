import { TriangleAlert } from 'lucide-react';
import { Hint } from '../panels/Hint.tsx';
import type { Warning } from './types.ts';
import { day } from './words.ts';

const MOST = 3;
const BARS = 10;

/** What its tests let through, each with how many rows it was in the last runs. */
export function Warned({ warnings, onRun }: { warnings: Warning[]; onRun: (id: string) => void }) {
  return (
    <div className="warned">
      {warnings.slice(0, MOST).map((w) => {
        const last = w.runs.slice(-BARS).map((r) => r.rows);
        return (
          <Hint
            key={w.test}
            side="top"
            tip={
              <>
                <b>{w.test}</b>
                <span>Only warns, since {day(Date.parse(w.since))}</span>
                {last.length > 1 && <span>{last.join(', ')} in the last runs</span>}
                <small>Press to see the last one</small>
              </>
            }
          >
            <button onClick={() => onRun(w.trace)}>
              <TriangleAlert size={16} />
              <span>{w.text}</span>
              {last.length > 1 && (
                <span className="spark" aria-hidden>
                  {last.map((n, i) => (
                    <i key={i} style={{ height: `max(2px, ${(100 * n) / Math.max(...last)}%)` }} />
                  ))}
                </span>
              )}
            </button>
          </Hint>
        );
      })}
      {warnings.length > MOST && <small>and {warnings.length - MOST} more</small>}
    </div>
  );
}
