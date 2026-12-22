import type { Gap } from './types.ts';
import { holes, lacking } from './words.ts';

/** The most cells that can still be told apart. Beyond that, one stands for several periods. */
const CELLS = 62;

/** Every day a table or pipeline should have, oldest first: a full cell when it came, an empty one when not. */
export function Days({ gap }: { gap: Gap }) {
  const { due, lacks } = gap;
  const each = Math.ceil(due.length / CELLS);
  const cells = Array.from({ length: Math.ceil(due.length / each) }, (_, i) =>
    due.slice(i * each, (i + 1) * each).some((at) => lacks.has(at)),
  );
  return (
    <span className="days" role="img" aria-label={`${lacking(gap)}: ${holes(gap)}`}>
      {cells.map((empty, i) => (
        <i key={i} className={empty ? 'empty' : undefined} />
      ))}
    </span>
  );
}
