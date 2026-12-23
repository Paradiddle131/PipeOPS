import { BellOff, ChartGantt, Clock, Code, Columns3, Search, Table2, X } from 'lucide-react';
import { useState } from 'react';
import type { Box } from '../canvas/layout.ts';
import { Turning } from '../changes/Turning.tsx';
import type { Tile, View } from '../graph/types.ts';
import { Hint } from '../panels/Hint.tsx';
import { Prose } from '../panels/Prose.tsx';
import { TileIcon } from '../panels/TileIcon.tsx';
import { UNWATCHED } from '../panels/Wrong.tsx';
import { Beside, Name, plural } from '../panels/Tips.tsx';
import type { Asked, Cell, Part } from './types.ts';
import { howOf, neat, rowOf, told, whichOf } from './words.ts';

const FEW = 6;
/** Numbers in front, the last ones asked for. */
const LAST = 3;

/** The numbers of a table that were followed, and the columns a change touches. */
export function Columns({
  tile,
  all: map,
  onChange,
  asked,
  onNumber,
  onAsk,
}: {
  tile: Tile;
  all: View;
  onChange: (id: string) => void;
  asked: Asked[];
  onNumber: (id: string) => void;
  onAsk: (() => void) | null;
}) {
  const [all, setAll] = useState(false);
  const turning = tile.turning ?? [];
  const turns = all || turning.length <= FEW + 1 ? turning : turning.slice(0, FEW);
  const numbers = all || asked.length <= LAST + 1 ? asked : asked.slice(0, LAST);
  const more = asked.length - numbers.length + turning.length - turns.length;
  /** A table, or what is made from one. A lock leaves nothing to look in. */
  const open = !tile.node!.restricted && (!!tile.node!.columns?.length || tile.stage === 'output');
  if (!turning.length && !asked.length && !(onAsk && open)) return null;
  return (
    <div className="columns">
      {onAsk && open && (
        <Hint side="top" tip="Find a number you see somewhere, and go to the rows it was made from">
          <button className="number" onClick={onAsk}>
            <Search size={14} />A number
          </button>
        </Hint>
      )}
      {[...new Set(numbers.map((a) => a.column))].map((column) => (
        <div className="asked" key={column} role="group" aria-label={column}>
          <span>
            <Name>{column}</Name>
          </span>
          {numbers
            .filter((a) => a.column === column)
            .map((a) => (
              <Hint key={a.id} side="top" tip="Press to see what it is made of">
                <button className="number" onClick={() => onNumber(a.id)}>
                  {a.value !== undefined && neat(a.value)}
                  <small>{whichOf(a)}</small>
                </button>
              </Hint>
            ))}
        </div>
      ))}
      {turns.map((t) => (
        <Turning key={`${t.change.id} ${t.turn.column}`} {...{ tile, all: map, onChange }} {...t} />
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
export function PartTip({ tile, at, nameOf }: { tile: Tile; at: Box; nameOf: (table: string) => string }) {
  const part = tile.part!;
  const table = nameOf(part.table);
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
      {rowsThen(part) && <span>{rowsThen(part)}</span>}
      {part.beside?.stayed.map((p) => (
        <span key={p.how}>{told(p, part.beside!.day, nameOf)}</span>
      ))}
    </Beside>
  );
}

/** How many rows were here on both days. */
const rowsThen = ({ beside, step }: Part) =>
  beside?.rows && !step?.personal
    ? `${plural(beside.rows[0], 'row')}, and ${beside.rows[1]} on ${beside.day}`
    : null;

interface CardProps {
  tile: Tile;
  nameOf: (table: string) => string;
  /** What is being followed right now. */
  open: boolean;
  onColumn: () => void;
  onTable: () => void;
  /** To the run that filled it, when that is known. */
  onRun: ((id: string) => void) | null;
  onClose: () => void;
}

/** One column on the way: how it is made, and the rows that are in the number. */
export function PartCard({ tile, nameOf, open, onColumn, onTable, onRun, onClose }: CardProps) {
  const { part, node } = tile;
  const { step, column } = part!;
  const table = nameOf(part!.table);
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
      {rowsThen(part!) && <p className="facts">{rowsThen(part!)}</p>}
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
      {part!.beside?.stayed.map((p) => (
        <div key={p.how}>
          <p className="facts">{told(p, part!.beside!.day, nameOf)}</p>
          <ul className="cells">
            {p.cells?.slice(0, FEW).map((c, i) => (
              <Row key={i} cell={c} />
            ))}
          </ul>
        </div>
      ))}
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

function Row({ cell }: { cell: Pick<Cell, 'row' | 'value' | 'again' | 'late'> }) {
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
