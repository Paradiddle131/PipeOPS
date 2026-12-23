import { ChevronLeft, ChevronRight, ChevronsUpDown, Clock, Columns3, Hash, X } from 'lucide-react';
import { Hint } from '../panels/Hint.tsx';
import type { Asked, ValueFile } from './types.ts';
import { doubt, neat, rowOf } from './words.ts';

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
  onClose: () => void;
}

/** What is being followed: a column, or one number in it. */
export function Way(props: Props) {
  const { column, table, about, number, others, nameOf, onColumn, onNumber, onAsk, onDoubt, onClose } = props;
  const value = number?.asked.value;
  const wrong = number && doubt(number, nameOf);
  const at = others.findIndex((o) => o.id === number?.id);
  const [before, after] = [others[at - 1], others[at + 1]];
  const step = (to: Asked | undefined, name: string, Icon: typeof ChevronLeft) => (
    <Hint
      side="top"
      tip={to ? `${rowOf(to.row)}: ${neat(to.value)}` : 'No other number of this column was followed'}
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
          ? `${value === undefined ? '' : `${column}, `}${rowOf(number.asked.row)}`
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
