import { useId } from 'react';
import type { Spent } from './types.ts';
import { SPENT, took } from './words.ts';

const NAMED = 3;
const [WIDE, GAP] = [260, 2];

/** Where the time of a run went: one bar with the work in front, and after it, hatched, what it stood still for. */
export function SpentBar({ spent }: { spent: Spent[] }) {
  const hatch = useId();
  const all = spent.reduce((sum, s) => sum + s.seconds, 0);
  const still = ({ what }: Spent) => Number(SPENT[what].look === 'waits');
  const inOrder = (parts: Spent[]) => [...parts].sort((a, b) => still(a) - still(b));
  const named = spent.length > NAMED + 1 ? NAMED : spent.length;
  const left = spent.slice(named);
  const work = left.every((s) => SPENT[s.what].look === 'work');
  const paint = ({ what }: Spent) => {
    const { look } = SPENT[what];
    return look === 'waits' ? { fill: `url(#${hatch})` } : { className: look };
  };
  let x = 0;
  return (
    <span className="spent">
      <svg width={WIDE} height="18" aria-hidden="true">
        <defs>
          <pattern
            id={hatch}
            width="5"
            height="5"
            patternUnits="userSpaceOnUse"
            patternTransform="rotate(45)"
          >
            <rect width="1.6" height="5" />
          </pattern>
        </defs>
        {inOrder(spent).map((s) => {
          const wide = Math.max(2, (s.seconds / all) * (WIDE - GAP * spent.length));
          const from = x;
          x += wide + GAP;
          return <rect key={s.what} x={from} width={wide} height="18" rx="2" {...paint(s)} />;
        })}
      </svg>
      {inOrder(spent.slice(0, named)).map((s) => (
        <span className="part" key={s.what}>
          <svg width="14" height="14" aria-hidden="true">
            <rect width="14" height="14" rx="3" {...paint(s)} />
          </svg>
          {SPENT[s.what].name}
          <b>{took(s.seconds * 1000)}</b>
        </span>
      ))}
      {left.length > 0 && (
        <span className="part">
          <svg width="14" height="14" aria-hidden="true">
            {work && <rect width="14" height="14" rx="3" className="work" />}
          </svg>
          {work ? 'Loading, building, testing' : `${left.length} more`}
          <b>{took(left.reduce((sum, s) => sum + s.seconds, 0) * 1000)}</b>
        </span>
      )}
    </span>
  );
}
