import { Waypoints, X } from 'lucide-react';
import { between, reach } from '../graph/views.ts';
import type { Tile, View } from '../graph/types.ts';
import { Hint } from './Hint.tsx';
import { plural } from './Tips.tsx';

const sayWay = (passage: Set<number>) =>
  passage.size > 2 ? `${(passage.size - 2).toLocaleString('en')} between` : 'nothing between';

/** Where another table is, seen from the one that is followed. */
export function sideOf(all: View, centre: string, { key }: Tile): string {
  if (key === centre) return 'Followed now';
  const way = between(all, centre, key);
  if (!way) return 'Not connected';
  const after = reach(all, all.byKey.get(centre)!, 'out').has(all.byKey.get(key)!);
  return `${after ? 'After' : 'Before'} it, ${sayWay(way)}`;
}

interface Props {
  all: View;
  /** Everything on the way, with both ends. */
  passage: Set<number>;
  /** The table that is followed, and the other end. */
  ends: [string, string];
  onEnd: () => void;
  onClose: () => void;
}

/** Says that only what lies between two tables is on show, and leads back to all around the first of them. */
export function Between({ all, passage, ends, onEnd, onClose }: Props) {
  const [own, other] = ends.map((key) => all.tiles[all.byKey.get(key)!]);
  const ahead = reach(all, own.index, 'out').get(other.index);
  const [first, last] = ahead === undefined ? [other, own] : [own, other];
  const steps = ahead ?? reach(all, own.index, 'in').get(other.index)!;
  return (
    <span className="pill rule">
      <Hint
        tip={
          <>
            <b>
              {first.name} to {last.name}
            </b>
            <span>{plural(steps, 'step')} by the shortest way</span>
            <small>Press to find another end</small>
          </>
        }
      >
        <button onClick={onEnd}>
          <Waypoints size={16} />
          <span>{sayWay(passage)}</span>
        </button>
      </Hint>
      <Hint tip={`Show all around ${own.name}`}>
        <button aria-label={`Show all around ${own.name}`} onClick={onClose}>
          <X size={16} />
        </button>
      </Hint>
    </span>
  );
}

/** On the card of a table while another one is followed. */
export function ToWay({ count, name, onWay }: { count: number; name: string; onWay: () => void }) {
  return (
    <Hint
      side="top"
      tip={
        <>
          <b>Show only what is between the two</b>
          <span>
            {plural(count, 'table')} between it and {name}
          </span>
        </>
      }
    >
      <button className="pill" onClick={onWay}>
        <Waypoints size={18} />
        {count.toLocaleString('en')} between
      </button>
    </Hint>
  );
}
