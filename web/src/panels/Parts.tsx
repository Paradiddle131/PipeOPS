import { AppWindow, Table2 } from 'lucide-react';
import { useState } from 'react';
import type { Inside, Tile } from '../graph/types.ts';
import { Hint } from './Hint.tsx';
import { Wrong } from './Wrong.tsx';
import { plural } from './Tips.tsx';

const FEW = 6;

/** The pages of a dashboard, or the tables of a source system. A press lights what one of them reads or fills. */
export function Parts({
  tile,
  open,
  nameOf,
  onPart,
  now,
}: {
  tile: Tile;
  open: string | null;
  nameOf: (table: string) => string;
  onPart: (name: string | null) => void;
  /** Not in a past run. */
  now: boolean;
}) {
  const [all, setAll] = useState(false);
  const parts = tile.node!.parts ?? [];
  const shown = all || parts.length <= FEW + 1 ? parts : parts.slice(0, FEW);
  if (!parts.length) return null;
  const Icon = tile.stage === 'source' ? Table2 : AppWindow;
  const says = ({ tables = [], source_unknown }: Inside) => (
    <>
      {tables.slice(0, 5).map((t) => (
        <span key={t}>{nameOf(t)}</span>
      ))}
      {tables.length > 5 && <span>and {plural(tables.length - 5, 'more table')}</span>}
      {source_unknown && <span>{tables.length ? 'And something' : 'Shows something'} nobody named</span>}
    </>
  );
  return (
    <div className="columns parts">
      {shown.map((p, i) => (
        <Hint
          key={i}
          side="top"
          tip={
            <>
              <b>{p.name}</b>
              {says(p)}
            </>
          }
        >
          <button
            className={p.source_unknown ? 'unsure' : undefined}
            disabled={!p.tables}
            aria-pressed={open === p.name}
            onClick={() => onPart(open === p.name ? null : p.name)}
          >
            <Icon size={14} />
            {p.name}
            {now && <Wrong tile={tile} name={p.name} />}
          </button>
        </Hint>
      ))}
      {shown.length < parts.length && (
        <button className="rest" onClick={() => setAll(true)}>
          +{parts.length - shown.length} more
        </button>
      )}
    </div>
  );
}
