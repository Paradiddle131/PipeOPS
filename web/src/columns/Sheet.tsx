import {
  Asterisk,
  Braces,
  CalendarDays,
  ChevronDown,
  Columns3,
  Combine,
  Fingerprint,
  KeyRound,
  Link2,
  List,
  ListChecks,
  ToggleLeft,
  type LucideIcon,
} from 'lucide-react';
import { useState } from 'react';
import type { Column, Promised, Tile, View } from '../graph/types.ts';
import { Last } from '../changes/Last.tsx';
import type { Changed } from '../changes/types.ts';
import { capital } from '../graph/filter.ts';
import { Hint } from '../panels/Hint.tsx';
import { STATUS_ICON } from '../panels/icons.ts';
import { Prose } from '../panels/Prose.tsx';
import { Name, plural } from '../panels/Tips.tsx';
import { UNWATCHED, Wrong } from '../panels/Wrong.tsx';
import { fewOf } from '../trace/words.ts';
import { Joins } from './Joins.tsx';

const FEW = 12;
const VALUES = 6;
const PERSONAL = 'Personal data';

/** Three letters, or a picture, for what is in a column. */
const SORTS: [RegExp, LucideIcon | string][] = [
  [/^(array|struct|record|json|variant|object|map|super)|\[\]|</, Braces],
  [/^bool/, ToggleLeft],
  [/^(date|time|datetime)/, CalendarDays],
  [/^(float|double|real|decimal|numeric|bignumeric|number|money)/, '1.2'],
  [/int|serial/, '123'],
  [/char|text|string|uuid|clob/, 'abc'],
];
const sortOf = (type = '') => SORTS.find(([is]) => is.test(type.toLowerCase()))?.[1] ?? '?';

const KINDS: Record<string, [LucideIcon, string]> = {
  unique: [KeyRound, 'Unique'],
  not_null: [Asterisk, 'Never empty'],
  relationships: [Link2, 'Always one of'],
  accepted_values: [List, 'One of'],
};

interface Props {
  tile: Tile;
  all: View;
  onStep: (key: string) => void;
  nameOf: (table: string) => string;
  onColumn: ((column: string) => void) | null;
  /** Changes to its code that are no news. */
  older: Changed[];
  onChange: (id: string) => void;
}

/** What a table is, in one line. A press unfolds the rest of it and draws the table: what is in each column, what always holds and what it joins. */
export function Sheet({ tile, all: map, nameOf, onColumn, onStep, older, onChange }: Props) {
  const [open, setOpen] = useState(false);
  const [all, setAll] = useState(false);
  const { description, columns = [], tests = [], joins = [] } = tile.node!;
  if (!description && !columns.length && !joins.length && !older.length) return null;
  // a question mark in every row says less than none
  const typed = columns.some((c) => c.type);
  const tables = `joins ${plural(new Set(joins.map((j) => j.to)).size, 'table')}`;
  const holds = [
    columns.length && plural(columns.length, 'column'),
    joins.length && tables,
    older.length && plural(older.length, 'earlier change'),
  ].filter(Boolean);
  const line = description ? <Prose text={description} /> : capital(holds.join(', '));
  const shown = all || columns.length <= FEW + 1 ? columns : columns.slice(0, FEW);
  return (
    <div className="sheet">
      <Hint
        side="left"
        tip={
          open ? (
            'Fold it away'
          ) : (
            <>
              {description && (
                <span>
                  <Prose text={description} />
                </span>
              )}
              <small>{['Press to unfold it', ...holds].join(', ')}</small>
            </>
          )
        }
      >
        <button className="opens about" aria-expanded={open} onClick={() => setOpen(!open)}>
          <span>{line}</span>
          {!open && description && columns.length > 0 && (
            <small>
              <Columns3 size={15} role="img" aria-label="Columns" />
              {columns.length}
            </small>
          )}
          {!open && description && joins.length > 0 && (
            <small>
              <Combine size={15} role="img" aria-label="Joins" />
              {joins.length}
            </small>
          )}
          <ChevronDown size={16} />
        </button>
      </Hint>
      {open && columns.length + tests.length > 0 && (
        <ul className="entries">
          {shown.map((c) => (
            <li key={c.name}>
              <Row {...{ tile, nameOf, onColumn, typed }} column={c} />
            </li>
          ))}
          {columns.length > shown.length && (
            <li>
              <button className="rest" onClick={() => setAll(true)}>
                +{columns.length - shown.length} more
              </button>
            </li>
          )}
          {tests.length > 0 && (
            <li className="whole">
              <Hint side="left" tells tip={<Promises {...{ tests, nameOf }} />}>
                <button>
                  {typed && (
                    <i>
                      <ListChecks size={15} />
                    </i>
                  )}
                  <span>{plural(tests.length, 'test')} on the whole table</span>
                  <Broken tests={tests} />
                </button>
              </Hint>
            </li>
          )}
        </ul>
      )}
      {open && joins.length > 0 && <Joins {...{ tile, all: map, onStep }} />}
      {open && older.length > 0 && (
        <div className="times">
          <Last own={older} onChange={onChange} />
        </div>
      )}
    </div>
  );
}

function Row({
  tile,
  column: c,
  typed,
  nameOf,
  onColumn,
}: Pick<Props, 'tile' | 'nameOf' | 'onColumn'> & { column: Column; typed: boolean }) {
  const Sort = sortOf(c.type);
  const tests = c.tests ?? [];
  const known = Object.keys(KINDS).filter((kind) => tests.some((t) => t.is === kind));
  // a key is never empty, so that needs no mark of its own
  const marks = known.filter((kind) => kind !== 'not_null' || !known.includes('unique'));
  return (
    <Hint
      side="left"
      tells={!onColumn}
      tip={
        <>
          <b>{c.name}</b>
          <span>{c.type ?? 'Type not known'}</span>
          {!!c.pii && (
            <span className="state">
              <Fingerprint size={14} />
              {PERSONAL}
            </span>
          )}
          {c.description && (
            <span>
              <Prose text={c.description} />
            </span>
          )}
          {c.formula && <code>{c.formula}</code>}
          {tests.length > 0 && <Promises {...{ tests, nameOf }} />}
          {c.unwatched && <span>{UNWATCHED}</span>}
          {onColumn && <small>Press to follow this column</small>}
        </>
      }
    >
      <button onClick={() => onColumn?.(c.name)}>
        {typed && <i>{typeof Sort === 'string' ? Sort : <Sort size={15} />}</i>}
        <span>
          <Name>{c.name}</Name>
        </span>
        <Wrong tile={tile} name={c.name} />
        <Broken tests={tests} />
        {!!c.pii && <Fingerprint size={14} aria-label={PERSONAL} role="img" />}
        {marks.map((kind) => {
          const Icon = KINDS[kind][0];
          return <Icon key={kind} size={14} aria-label={KINDS[kind][1]} role="img" />;
        })}
        {tests.length > known.length && <ListChecks size={14} aria-label="More tests" role="img" />}
      </button>
    </Hint>
  );
}

/** A test that did not hold when it last ran. */
function Broken({ tests }: { tests: Promised[] }) {
  if (!tests.some((t) => t.state === 'fail')) return null;
  const Failed = STATUS_ICON.failed;
  return <Failed className="red" size={14} aria-label="A test failed" role="img" />;
}

/** What always holds, in words. */
function Promises({ tests, nameOf }: { tests: Promised[]; nameOf: Props['nameOf'] }) {
  return (
    <>
      {tests.map((t, i) => {
        const [Icon, word] = KINDS[t.is] ?? [ListChecks, t.is.replaceAll('_', ' ')];
        const more = t.to ? nameOf(t.to) : fewOf(t.values ?? t.columns ?? [], VALUES);
        const went = { fail: ', failed', warn: ', only warned', pass: '' }[t.state ?? 'pass'];
        return (
          <span className="state" key={i}>
            <Icon size={14} />
            {[word, more].filter(Boolean).join(' ') + went + (t.state ? '' : ', never ran')}
          </span>
        );
      })}
    </>
  );
}
