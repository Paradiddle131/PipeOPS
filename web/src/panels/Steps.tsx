import { Minus, Plus } from 'lucide-react';
import { Hint } from './Hint.tsx';
import { plural } from './Tips.tsx';

interface Props {
  label: 'before' | 'after';
  value: number;
  /** Tables at each number of steps, nearest first. */
  sizes: number[];
  onChange: (value: number) => void;
}

/** How far to look in one direction while following a table. */
export function Steps({ label, value, sizes, onChange }: Props) {
  const farthest = sizes.length;
  const next =
    value < farthest ? `Show ${plural(sizes[value], 'table')} one step further` : 'Nothing further';
  const now = Math.min(value, farthest);
  return (
    <div className="pill steps" role="group" aria-label={`Steps ${label}`}>
      <Hint tip={now ? `Hide the ${plural(sizes[now - 1], 'table')} farthest ${label}` : 'Nothing to hide'}>
        <button
          onClick={() => now && onChange(now - 1)}
          aria-disabled={!now}
          aria-label={`Fewer steps ${label}`}
        >
          <Minus size={16} />
        </button>
      </Hint>
      <b>{now}</b>
      <small>{label}</small>
      <Hint tip={next}>
        <button
          onClick={() => value < farthest && onChange(value + 1)}
          aria-disabled={value >= farthest}
          aria-label={`More steps ${label}`}
        >
          <Plus size={16} />
        </button>
      </Hint>
    </div>
  );
}
