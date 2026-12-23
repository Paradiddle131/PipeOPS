import type { OddRows, Run } from './types.ts';
import { amount } from './words.ts';

interface Props {
  node: string;
  odd: OddRows;
  runs: Run[];
  most: number;
  /** The run on show, else all are alike. */
  open?: string;
}

/** How many rows each of the last runs left, each under its own bar in `Visits`, and a line at what is usual. */
export function Rows({ node, odd, runs, most, open }: Props) {
  const wrote = runs.filter((r) => r.visits.has(node)).slice(0, most);
  const counts = wrote.map((r) => r.visits.get(node)!.rows);
  const top = Math.max(1, odd.usual ?? 0, ...counts.map((n) => n ?? 0));
  return (
    <span className="rows" role="img" aria-label={amount(odd)}>
      {counts
        .map((n, i) => (
          <i
            key={wrote[i].id}
            className={open && open !== wrote[i].id ? 'aside' : undefined}
            style={{ height: n === undefined ? 0 : `max(2px, ${(100 * n) / top}%)` }}
          />
        ))
        .reverse()}
      {odd.usual !== undefined && <b style={{ bottom: `${(100 * odd.usual) / top}%` }} />}
    </span>
  );
}
