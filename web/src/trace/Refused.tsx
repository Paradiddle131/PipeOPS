import { ChevronDown, TriangleAlert, type LucideIcon } from 'lucide-react';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import type { Asked } from '../columns/types.ts';
import type { Ask, RefusedRow } from '../columns/useNumbers.ts';
import { neat, rowOf } from '../columns/words.ts';
import type { Promised, Tile } from '../graph/types.ts';
import { Hint } from '../panels/Hint.tsx';
import { STATUS_ICON } from '../panels/icons.ts';
import { fewOf } from './words.ts';

/** A test that did not hold, and whose rows can be asked for. */
export interface Broken {
  test: string;
  state: Promised['state'];
  text: string;
}

const SAID: Record<string, ((column: string) => string) | undefined> = {
  not_null: (c) => `Rows without ${c}`,
  unique: (c) => `Rows with the same ${c}`,
  accepted_values: (c) => `Rows with a new kind of ${c}`,
  relationships: (c) => `Rows whose ${c} points at nothing`,
  accepted_range: (c) => `Rows with ${c} out of range`,
};

/** Those that failed in front. */
export function brokenOf({ node }: Tile): Broken[] {
  const found = [
    ...(node?.columns ?? []).flatMap((c) => (c.tests ?? []).map((t) => [c.name, t] as const)),
    ...(node?.tests ?? []).map((t) => [fewOf(t.columns ?? [], 3), t] as const),
  ].flatMap(([about, { is, state, columns, test }]) => {
    if (!test) return [];
    const say = SAID[is] ?? (columns && SAID.unique);
    return [
      { test, state, text: say && about ? say(about) : `Rows that ${is.replaceAll('_', ' ')} refuses` },
    ];
  });
  return found.sort((a, b) => Number(b.state === 'fail') - Number(a.state === 'fail'));
}

interface RowsProps {
  table: string;
  ask: Ask;
  /** Someone wants to know where one of them came from. */
  onAsked: (asked: Asked) => void;
}

/** A line about a test, and behind a press the rows it refuses. */
export function Refused({ of, ...props }: RowsProps & { of: Broken }) {
  const [open, setOpen] = useState(false);
  const Icon: LucideIcon = of.state === 'fail' ? STATUS_ICON.failed : TriangleAlert;
  return (
    <div>
      <Unfold open={open} onOpen={setOpen} test={of.test}>
        <Icon size={16} className={of.state === 'fail' ? 'red' : undefined} />
        <span>{of.text}</span>
      </Unfold>
      {open && <Rows test={of.test} {...props} />}
    </div>
  );
}

export function Unfold({
  open,
  onOpen,
  test,
  children,
}: {
  open: boolean;
  onOpen: (open: boolean) => void;
  test: string;
  children?: ReactNode;
}) {
  return (
    <Hint
      side="top"
      tip={
        open ? (
          'Fold them away'
        ) : (
          <>
            <b>{test}</b>
            <small>Press to see which rows it refuses, as the table is now</small>
          </>
        )
      }
    >
      <button
        className="unfold"
        aria-expanded={open}
        aria-label={children ? undefined : 'Which rows'}
        onClick={() => onOpen(!open)}
      >
        {children}
        <ChevronDown size={16} />
      </button>
    </Hint>
  );
}

/** What the loader wrote into a row says little about which one it is. */
function nameOf(row: Asked['row']): string {
  const own = Object.entries(row).filter(([name]) => !name.startsWith('_'));
  return rowOf(own.length ? Object.fromEntries(own) : row) || 'A row without a name';
}

export function Rows({ table, test, ask, onAsked }: RowsProps & { test: string }) {
  const [rows, setRows] = useState<RefusedRow[]>([]);
  const [said, setSaid] = useState<{ all: number; most: number } | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const here = useRef(true);
  /** Waits for an answer, unless the rows were folded away meanwhile. */
  const wait = <T,>(answer: Promise<T>, then: (found: T) => void) => {
    setBusy(true);
    setError(null);
    answer
      .then(
        (found) => here.current && then(found),
        (e: Error) => here.current && setError(e.message),
      )
      .finally(() => here.current && setBusy(false));
  };
  const more = (skip: number) =>
    wait(ask.refused(table, test, skip), (found) => {
      setRows((was) => [...was.slice(0, skip), ...found.rows]);
      setSaid(found);
    });
  useEffect(() => {
    here.current = true;
    more(0);
    return () => {
      here.current = false;
    };
  }, []);
  const left = said ? said.all - rows.length : 0;
  return (
    <ul className="cells refused" aria-busy={busy}>
      {rows.map((r) => (
        <li key={r.hit}>
          <Hint
            side="left"
            tip={
              <>
                {Object.entries({ ...r.row, ...r.beside }).map(([name, value]) => (
                  <span key={name}>
                    {name}: {value ?? 'empty'}
                  </span>
                ))}
                {r.times > 1 && <span>There {r.times} times</span>}
                <small>Press to see where it comes from</small>
              </>
            }
          >
            <button disabled={busy} onClick={() => wait(ask.follow(r.hit), onAsked)}>
              <span>{nameOf(r.row)}</span>
              {r.times > 1 && <small>×{r.times}</small>}
              <b>
                {Object.values(r.beside)
                  .map((value) => rowOf({ value }))
                  .join(', ')}
              </b>
            </button>
          </Hint>
        </li>
      ))}
      {error && <li role="alert">{error}.</li>}
      {!error && !rows.length && <li>{busy ? 'Looking' : 'None any more, as the table is now'}</li>}
      {left > 0 && (
        <li>
          {rows.length < said!.most ? (
            <button className="rest" disabled={busy} onClick={() => more(rows.length)}>
              +{neat(String(left))} more
            </button>
          ) : (
            `and ${neat(String(left))} more`
          )}
        </li>
      )}
    </ul>
  );
}
