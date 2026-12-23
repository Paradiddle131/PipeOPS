import {
  ArrowDown,
  ArrowUp,
  Check,
  ChevronLeft,
  ChevronRight,
  ChevronsUpDown,
  Clock,
  Columns3,
  Hash,
  ListX,
  Repeat2,
  Scissors,
  X,
} from 'lucide-react';
import { useState } from 'react';
import { Hint } from '../panels/Hint.tsx';
import { plural } from '../panels/Tips.tsx';
import type { Asked, Parting, ValueFile } from './types.ts';
import { dayOf, daysBetween, doubt, neat, nothingLost, partings, rowOf, whichOf } from './words.ts';

interface Props {
  /** Follows how high it is, because the map makes room for it. */
  sized: (el: HTMLElement) => () => void;
  column: string;
  table: string;
  /** How far it goes, such as `5 tables`. */
  about: string;
  number: ValueFile | null;
  /** Other numbers of this column that were followed. */
  others: Asked[];
  nameOf: (table: string) => string;
  onColumn: () => void;
  onNumber: (id: string) => void;
  /** Looks for another row. Null when nothing here can look into the warehouse. */
  onAsk: (() => void) | null;
  onDoubt: (table: string, column: string) => void;
  /** Puts the number of another day next to it. Null when nobody can look it up. */
  onCompare: ((id: string, week: boolean) => Promise<void>) | null;
  /** Leaves the open number alone again. */
  onAlone: () => void;
  onTable: (table: string) => void;
  onClose: () => void;
}

/** What is being followed: a column, or one number in it. */
export function Way(props: Props) {
  const {
    column,
    table,
    about,
    number,
    others,
    nameOf,
    onColumn,
    onNumber,
    onAsk,
    onDoubt,
    onCompare,
    onClose,
  } = props;
  const value = number?.asked.value;
  const wrong = number && doubt(number, nameOf);
  const at = others.findIndex((o) => o.id === number?.id);
  const [before, after] = [others[at - 1], others[at + 1]];
  const comparing =
    number && (number.against || (onCompare && !number.asked.over && dayOf(number.asked.row)));
  const step = (to: Asked | undefined, name: string, Icon: typeof ChevronLeft) => (
    <Hint
      side="top"
      tip={to ? `${whichOf(to)}: ${neat(to.value)}` : 'No other number of this column was followed'}
    >
      <button className="step" aria-label={name} aria-disabled={!to} onClick={() => to && onNumber(to.id)}>
        <Icon size={20} />
      </button>
    </Hint>
  );
  const which = (
    <>
      <b>
        {value === undefined ? column : neat(value)}
        {number && onAsk && <ChevronsUpDown size={14} />}
      </b>
      <span>
        {number
          ? `${value === undefined ? '' : `${column}, `}${whichOf(number.asked)}`
          : `${table}, ${about}`}
      </span>
    </>
  );
  return (
    <section ref={props.sized} className="strip way" aria-label={number ? 'Open number' : 'Open column'}>
      {wrong && (
        <div className="why late">
          <Hint side="top" tip="Press to go there">
            <button onClick={() => onDoubt(wrong.step.table, wrong.step.column)}>
              <Clock size={15} />
              <span>{wrong.text}</span>
            </button>
          </Hint>
        </div>
      )}
      {comparing && <Other key={number.id} {...props} number={number} />}
      {others.length > 1 && number && step(before, 'Number before', ChevronLeft)}
      {number && onAsk ? (
        <Hint side="top" tip="Press to follow another row">
          <button className="which" onClick={onAsk}>
            {which}
          </button>
        </Hint>
      ) : (
        <div className="which">{which}</div>
      )}
      {others.length > 1 && number && step(after, 'Next number', ChevronRight)}
      <span className="gap" />
      {(others.length > 0 || onAsk) && (
        <div className="ways" role="group" aria-label="Follow">
          <Hint side="top" tip="Everything this column is made of, and what is made of it">
            <button aria-pressed={!number} aria-label="Column" onClick={onColumn}>
              <Columns3 size={18} />
              <span>Column</span>
            </button>
          </Hint>
          <Hint side="top" tip="One number of it, back to the rows it was made from">
            <button
              aria-pressed={!!number}
              aria-label="Number"
              onClick={() => number || (onAsk ? onAsk() : onNumber(others[0].id))}
            >
              <Hash size={18} />
              <span>Number</span>
            </button>
          </Hint>
        </div>
      )}
      <Hint side="top" tip="Back to the map (Esc)">
        <button className="step" aria-label="Close" onClick={onClose}>
          <X size={20} />
        </button>
      </Hint>
    </section>
  );
}

/** The same number of the day before or the week before, and where on the way the two part. */
function Other({ number, nameOf, onCompare, onAlone, onNumber, onTable }: Props & { number: ValueFile }) {
  const { asked, against } = number;
  const [busy, setBusy] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);
  const week = against && daysBetween(asked.row, against.row) === 7;
  const compare = (other: boolean) => {
    if (busy !== null) return;
    setError(null);
    if (against && other === week) return onAlone();
    setBusy(other);
    onCompare!(number.id, other)
      .catch((e: Error) => setError(e.message))
      .finally(() => setBusy(null));
  };
  const parted = against ? partings(against, nameOf) : [];
  const fine = against && nothingLost(against, nameOf);
  const [now, then] = [Number(asked.value), Number(against?.value)];
  const change = against && then ? Math.round((now / then - 1) * 100) : NaN;
  const pick = (other: boolean, name: string, tip: string) => (
    <Hint side="top" tip={tip}>
      <button
        aria-pressed={busy === null ? !!against && week === other : busy === other}
        onClick={() => compare(other)}
      >
        {busy === other ? 'Looking…' : name}
      </button>
    </Hint>
  );
  return (
    <div className="pair">
      {onCompare && (
        <div className="ways" role="group" aria-label="Compare with">
          {pick(false, 'Day before', 'Put the last day before it next to it')}
          {pick(true, 'Week before', 'Put the same day of the week before next to it')}
        </div>
      )}
      {error && <span role="status">{error}</span>}
      {against && (
        <Hint side="top" tip={`${rowOf(against.row)}. Press to follow that number`}>
          <button className="other" onClick={() => onNumber(against.id)}>
            <b>{neat(against.value ?? null)}</b>
            <span>{rowOf(against.row)}</span>
            {Number.isFinite(change) && (
              <small>{`${change > 0 ? '+' : change < 0 ? '−' : ''}${Math.abs(change)}%`}</small>
            )}
          </button>
        </Hint>
      )}
      {parted.map(({ part, text, adds, broken }) => (
        <Hint
          key={`${part.how} ${part.table} ${part.from}`}
          side="top"
          tip={<Rows {...{ part, text }} day={rowOf(against!.row)} />}
        >
          <button className={broken ? 'parting broken' : 'parting'} onClick={() => onTable(part.table)}>
            {icon({
              how: part.how,
              less: adds ? adds.startsWith('−') : !!part.rows && part.rows[0] < part.rows[1],
            })}
            <span>{text}</span>
            {adds && <b>{adds}</b>}
          </button>
        </Hint>
      ))}
      {fine && (
        <span className="fine">
          {!against.not_known.length && <Check size={15} />}
          {fine}
        </span>
      )}
    </div>
  );
}

const WHERE = { lost: Scissors, left_out: ListX, repeated: Repeat2, not_built: Clock };
function icon({ how, less }: { how: Parting['how']; less: boolean }) {
  const Icon = how !== 'came_in' ? WHERE[how] : less ? ArrowDown : ArrowUp;
  return <Icon size={15} />;
}

const FEW = 6;
/** The rows behind it, by name. */
function Rows({ part, text, day }: { part: Parting; text: string; day: string }) {
  const { cells = [], how, rows, wider } = part;
  return (
    <>
      <b>{text}</b>
      {how === 'came_in' && rows && <span>{`${plural(rows[0], 'row')}, and ${rows[1]} on ${day}`}</span>}
      {wider && <span>Of that day. Whether they belong to this number is not known</span>}
      {cells.slice(0, FEW).map((c, i) => (
        <span key={i}>
          {rowOf(c.row)}
          {c.value && `: ${neat(c.value)}`}
        </span>
      ))}
      {rows && rows[0] > FEW && cells.length > 0 && <span>and {rows[0] - FEW} more</span>}
      <small>Press to go there</small>
    </>
  );
}
