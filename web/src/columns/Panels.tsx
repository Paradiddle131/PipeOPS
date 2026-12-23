import { BellOff, ChartGantt, Clock, Code, Columns3, Hash, Search, Table2, X } from 'lucide-react';
import { useState } from 'react';
import type { Box } from '../canvas/layout.ts';
import { Turning } from '../changes/Turning.tsx';
import type { Tile, View } from '../graph/types.ts';
import { Hint } from '../panels/Hint.tsx';
import { Prose } from '../panels/Prose.tsx';
import { TileIcon } from '../panels/TileIcon.tsx';
import { UNWATCHED, Wrong } from '../panels/Wrong.tsx';
import { Beside, Name, plural } from '../panels/Tips.tsx';
import type { Asked, Cell } from './types.ts';
import { howOf, neat, rowOf } from './words.ts';

const FEW = 6;
/** Numbers in front, the last ones asked for. */
const LAST = 3;

/** The columns of a table, and the numbers in it that were followed. A press follows one. */
export function Columns({
  tile,
  all: map,
  onChange,
  drawn,
  asked,
  onColumn,
  onNumber,
  onAsk,
}: {
  tile: Tile;
  all: View;
  onChange: (id: string) => void;
  /** The columns are already on show above. */
  drawn: boolean;
  asked: Asked[];
  onColumn: ((column: string) => void) | null;
  onNumber: (id: string) => void;
  onAsk: (() => void) | null;
}) {
  const [all, setAll] = useState(false);
  const turning = tile.turning ?? [];
  const old = new Set(turning.flatMap(({ turn }) => (turn.is === 'new' ? [] : turn.column)));
  const columns = ((onColumn && !drawn && tile.node!.columns) || []).filter((c) => !old.has(c.name));
  const turns = all || turning.length <= FEW + 1 ? turning : turning.slice(0, FEW);
  const shown = all || columns.length <= FEW + 1 ? columns : columns.slice(0, FEW);
  const numbers = all || asked.length <= LAST + 1 ? asked : asked.slice(0, LAST);
  const more = columns.length - shown.length + asked.length - numbers.length + turning.length - turns.length;
  /** A table, or what is made from one. A lock leaves nothing to look in. */
  const open = !tile.node!.restricted && (!!tile.node!.columns?.length || tile.stage === 'output');
  if (!columns.length && !turning.length && !asked.length && !(onAsk && open)) return null;
  return (
    <div className="columns">
      {onAsk && open && (
        <Hint side="top" tip="Find a number you see somewhere, and go to the rows it was made from">
          <button className="number" onClick={onAsk}>
            <Search size={14} />A number
          </button>
        </Hint>
      )}
      {numbers.map((a) => (
        <Hint key={a.id} side="top" tip={`${a.column}, ${rowOf(a.row)}. Press to see what it is made of`}>
          <button className="number" onClick={() => onNumber(a.id)}>
            <Hash size={14} />
            {a.value === undefined ? a.column : neat(a.value)}
          </button>
        </Hint>
      ))}
      {turns.map((t) => (
        <Turning key={`${t.change.id} ${t.turn.column}`} {...{ tile, all: map, onChange }} {...t} />
      ))}
      {shown.map((c) => (
        <Hint
          key={c.name}
          side="top"
          tip={
            <>
              <b>{c.name}</b>
              {c.description && (
                <span>
                  <Prose text={c.description} />
                </span>
              )}
              {c.formula && <code>{c.formula}</code>}
              {c.unwatched && <span>{UNWATCHED}</span>}
              <small>Press to follow this column</small>
            </>
          }
        >
          <button onClick={() => onColumn!(c.name)}>
            {c.name}
            <Wrong tile={tile} name={c.name} />
          </button>
        </Hint>
      ))}
      {more > 0 && (
        <button className="rest" onClick={() => setAll(true)}>
          +{more} more
        </button>
      )}
    </div>
  );
}

/** What a hover on a column shows. */
export function PartTip({ tile, table, at }: { tile: Tile; table: string; at: Box }) {
  const part = tile.part!;
  const about = tile.node?.columns?.find((c) => c.name === part.column);
  const [first] = part.step?.cells ?? [];
  return (
    <Beside at={at}>
      <b>{part.unknown ? table : `${tile.name} of ${table}`}</b>
      {about?.description && (
        <span>
          <Prose text={about.description} />
        </span>
      )}
      <span>{howOf(part)}</span>
      {about?.formula && <code>{about.formula}</code>}
      {part.late && <span>Came after the number was built, so it is not in there</span>}
      {first?.check === 'different' && (
        <span>
          Built as {neat(first.value)}, now it would be {neat(first.now)}
        </span>
      )}
    </Beside>
  );
}

interface CardProps {
  tile: Tile;
  table: string;
  /** What is being followed right now. */
  open: boolean;
  onColumn: () => void;
  onTable: () => void;
  /** To the run that filled it, when that is known. */
  onRun: ((id: string) => void) | null;
  onClose: () => void;
}

/** One column on the way: how it is made, and the rows that are in the number. */
export function PartCard({ tile, table, open, onColumn, onTable, onRun, onClose }: CardProps) {
  const { part, node } = tile;
  const { step, column } = part!;
  const [shown, setShown] = useState(FEW);
  const about = node?.columns?.find((c) => c.name === column);
  const cells = step?.cells ?? [];
  const sorted = [...cells].sort((a, b) => Number(b.value) - Number(a.value) || a.id - b.id);
  const run = step?.run?.trace ?? cells.find((c) => c.run)?.run!.trace;
  const code = step?.code;
  return (
    <>
      <div className="head">
        <Hint side="left" tip={about?.description ? <Prose text={about.description} /> : howOf(part!)}>
          <span className="emblem">
            <TileIcon tile={tile} size={52} />
          </span>
        </Hint>
        <div>
          <h2>
            <Name>{tile.name}</Name>
          </h2>
          <p>
            <Name>{table}</Name>
          </p>
        </div>
        <button className="close" onClick={onClose} aria-label="Close">
          <X size={20} />
        </button>
      </div>
      {about?.formula ? <code>{about.formula}</code> : <p className="facts">{howOf(part!)}</p>}
      {about?.unwatched && (
        <p className="facts state">
          <BellOff size={14} />
          {UNWATCHED}
        </p>
      )}
      {cells.length > 0 && !step!.personal && (
        <ul className="cells">
          {sorted.slice(0, shown).map((c) => (
            <Row key={c.id} cell={c} />
          ))}
          {sorted.length > shown && (
            <li>
              <button className="rest" onClick={() => setShown(shown + 30)}>
                +{sorted.length - shown} more
              </button>
            </li>
          )}
        </ul>
      )}
      {step?.personal && (
        <p className="facts">{plural(cells.length, 'row')}, left out because it is personal</p>
      )}
      <div className="act">
        {!open && column !== '*' && !part!.unknown && (
          <button className="main" onClick={onColumn}>
            <Columns3 size={18} />
            Follow
          </button>
        )}
        <Hint side="top" tip={`Show ${table} on the map`}>
          <button className="pill square" aria-label="Show the table" onClick={onTable}>
            <Table2 size={18} />
          </button>
        </Hint>
        {run && onRun && (
          <Hint side="top" tip="Open the run that filled it">
            <button className="pill square" aria-label="Open its run" onClick={() => onRun(run)}>
              <ChartGantt size={18} />
            </button>
          </Hint>
        )}
        {code?.url && (
          <Hint
            side="top"
            tip={
              <>
                <b>{code.file}</b>
                <span>{code.subject ?? 'The SQL that filled it'}</span>
                {code.newer && <span>{plural(code.newer, 'change')} since</span>}
              </>
            }
          >
            <a
              className="pill square"
              aria-label="Open its SQL"
              href={code.url}
              target="_blank"
              rel="noreferrer"
            >
              <Code size={18} />
            </a>
          </Hint>
        )}
      </div>
    </>
  );
}

function Row({ cell }: { cell: Cell }) {
  return (
    <li className={cell.late === true ? 'late' : undefined}>
      <span>
        {rowOf(cell.row)}
        {cell.again && <small>Loaded again since</small>}
        {cell.late === 'maybe' && <small>Maybe not in the number</small>}
      </span>
      {cell.late && <Clock size={13} />}
      <b>{neat(cell.value)}</b>
    </li>
  );
}
