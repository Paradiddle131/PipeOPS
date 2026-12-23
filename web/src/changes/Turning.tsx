import { Minus, Plus, Unlink } from 'lucide-react';
import type { Tile, View } from '../graph/types.ts';
import { Hint } from '../panels/Hint.tsx';
import { fewOf } from '../trace/words.ts';
import { TileIcon } from '../panels/TileIcon.tsx';
import { plural } from '../panels/Tips.tsx';
import type { Change, Turn } from './types.ts';
import { GROWS, short, titleOf, turned } from './words.ts';

const FEW = 5;

/** A column that is about to come, go or get another name. Its hover says who reads it. A press opens the change. */
export function Turning({
  tile,
  all,
  change,
  turn,
  onChange,
}: {
  tile: Tile;
  all: View;
  change: Change;
  turn: Turn;
  onChange: (id: string) => void;
}) {
  const { is, column, to, readers = [], unsure = [], metrics = [], grows } = turn;
  const broken = new Set(
    change.breaks?.flatMap((b) => (b.from === tile.key && b.column === column ? b.node : [])),
  );
  const read = [...readers].sort((a, b) => Number(broken.has(b)) - Number(broken.has(a)));
  const asked = tile.access?.reads.filter((r) => r.columns.includes(column)).length ?? 0;
  const line = (key: string) => {
    const at = all.tiles[all.byKey.get(key)!];
    return (
      at && (
        <span className="state" key={key}>
          <TileIcon tile={at} size={20} />
          {at.name}
          {broken.has(key) && <Unlink size={14} aria-label="It breaks" role="img" />}
        </span>
      )
    );
  };
  return (
    <Hint
      side="top"
      tip={
        <>
          <b>{turned(turn)}</b>
          <span>
            {short(change)} {titleOf(change)}
          </span>
          {turn.not_yet ? (
            <span>A run used it, but the table is still as it was</span>
          ) : (
            <span>{change.state === 'open' ? 'Once it is merged and has run' : 'With the next run'}</span>
          )}
          {!turn.not_yet && grows && <span>{GROWS[grows]}</span>}
          {is !== 'new' && (
            <>
              {read.length > 0 && <span>Read by</span>}
              {read.slice(0, FEW).map(line)}
              {read.length > FEW && <span>and {read.length - FEW} more</span>}
              {metrics.length > 0 && (
                <span>
                  Part of the {metrics.length === 1 ? 'metric' : 'metrics'} {fewOf(metrics, FEW)}
                </span>
              )}
              {unsure.length > 0 && <span>Maybe read by, nobody knows their columns</span>}
              {unsure.slice(0, FEW).map(line)}
              {unsure.length > FEW && <span>and {unsure.length - FEW} more</span>}
              {asked > 0 && <span>{plural(asked, 'account')} asked for it</span>}
              {!read.length && !unsure.length && !asked && <span>No known reader</span>}
            </>
          )}
          <small>Press to see all it changes</small>
        </>
      }
    >
      <button
        className={is === 'new' ? 'comes' : broken.size || grows === 'fails' ? 'goes breaks' : 'goes'}
        onClick={() => onChange(change.id)}
      >
        {is === 'new' ? <Plus size={14} /> : <Minus size={14} />}
        <span>{column}</span>
        {to && <b>{to}</b>}
      </button>
    </Hint>
  );
}
