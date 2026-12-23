import {
  ChevronDown,
  Download,
  EyeOff,
  Glasses,
  KeyRound,
  Lock,
  LockOpen,
  UserRoundX,
  UserRound,
  Users,
  type LucideIcon,
} from 'lucide-react';
import { useState, type ReactElement } from 'react';
import { closedLine, labelOf, wordFor } from '../graph/filter.ts';
import type { Tile } from '../graph/types.ts';
import { ago } from '../panels/ago.ts';
import { Hint } from '../panels/Hint.tsx';
import { plural } from '../panels/Tips.tsx';
import { fewOf } from '../trace/words.ts';
import type { Access, May, Read } from './types.ts';

const FEW = 5;

interface GuardProps {
  tile: Tile;
  nameOf: (table: string) => string;
  /** Shows where the first column that is stricter than the label comes from. */
  onColumn: ((column: string) => void) | null;
}

/** One line on who may see a table. An open lock is one that shows more than its label says. */
export function Guard({ tile, nameOf, onColumn }: GuardProps) {
  const node = tile.node!;
  const loose = node.carries;
  const closed = tile.access?.closed ?? [];
  if (!tile.guarded && !loose) return null;
  const Icon = loose ? LockOpen : Lock;
  const line = (
    <>
      <Icon size={13} />
      {node.restricted ? closedLine(tile) : wordFor({ field: 'level', value: labelOf(tile) })}
      {loose && `, shows ${loose[0].level}`}
    </>
  );
  const own = loose?.find((c) => c.table === tile.key);
  return (
    <Hint
      side="left"
      tip={
        <>
          <b>{loose ? `Labelled ${labelOf(tile)}, but shows more` : `Label: ${labelOf(tile)}`}</b>
          {loose?.slice(0, FEW).map((c) => (
            <span key={`${c.table}|${c.column}`}>
              {c.column} has values of {nameOf(c.from[0])}, {c.level}
            </span>
          ))}
          {!loose && node.sensitivity === 'unclassified' && (
            <span>It has no label of its own, so it is as strict as what it is built from</span>
          )}
          {closed.map(({ to, hidden }) => (
            <span className="state" key={to}>
              {hidden ? <EyeOff size={14} /> : <Lock size={14} />}
              {hidden
                ? `People cleared for ${to} don't know it exists`
                : `People cleared for ${to} see its name only`}
            </span>
          ))}
          {own && onColumn && <small>Press to see where {own.column} comes from</small>}
        </>
      }
    >
      {own && onColumn ? (
        <button className="guard" onClick={() => onColumn(own.column)}>
          {line}
        </button>
      ) : (
        <p>{line}</p>
      )}
    </Hint>
  );
}

export const initials = (who: string) => {
  const [name] = who.split('@');
  const words = name.split(/[._\s-]+/).filter(Boolean);
  return (words.length > 1 ? words[0][0] + words[1][0] : name.slice(0, 2)).toUpperCase();
};

/** How many read a table and how many more may. A press shows who, the last one to read it first. */
export function Readers({ access, onReader }: { access: Access; onReader: (who: string) => void }) {
  const [open, setOpen] = useState(false);
  const { reads, may = [], since } = access;
  const others = may.filter((m) => !reads.some((r) => r.who === m.who));
  if (!reads.length && !others.length) return null;
  const read = reads.filter((r) => !r.refused || r.columns.length).length;
  const said = [
    (read > 0 || since) && `Read by ${read || 'nobody'}`,
    others.length > 0 && `${others.length} ${read || since ? 'more ' : ''}may`,
  ];
  const saved = reads.some((r) => r.exported || r.copied_to);
  const above = others.some((m) => m.above);
  return (
    <div className="who">
      <button className="opens" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span>{said.filter(Boolean).join(', ')}</span>
        {saved && <Download size={15} role="img" aria-label="Someone saved it" />}
        {above && (
          <LockOpen size={15} role="img" aria-label="Its label is stricter than some are cleared for" />
        )}
        <ChevronDown size={16} />
      </button>
      {open && (
        <>
          <Few
            icon={Glasses}
            name="Read by"
            list={reads.map((r) => (
              <Hint key={r.who} side="top" tip={<Reading {...r} press />}>
                <button className={r.personal ? 'personal' : ''} onClick={() => onReader(r.who)}>
                  <span className="unseen">{r.who} read it</span>
                  {r.refused && !r.columns.length ? (
                    <UserRoundX size={16} />
                  ) : (
                    <span aria-hidden="true">{initials(r.who)}</span>
                  )}
                  {(r.exported || r.copied_to) && <Download size={12} />}
                </button>
              </Hint>
            ))}
          />
          <Few
            icon={KeyRound}
            name="Others who may read it"
            list={others.map((m) => (
              <Hint
                key={m.who}
                side="top"
                tells
                tip={
                  <>
                    <b>{m.who}</b>
                    <MayLines may={m} since={access.since} />
                  </>
                }
              >
                <span className="may" role="img" tabIndex={0} aria-label={`${m.who} may read it`}>
                  {m.group ? <Users size={16} /> : initials(m.who)}
                  {m.above && <LockOpen size={12} />}
                </span>
              </Hint>
            ))}
          />
        </>
      )}
    </div>
  );
}

function Few({ icon: Icon, name, list }: { icon: LucideIcon; name: string; list: ReactElement[] }) {
  const [all, setAll] = useState(false);
  if (!list.length) return null;
  const shown = all || list.length <= FEW + 1 ? list : list.slice(0, FEW);
  return (
    <div className="readers" role="group" aria-label={name}>
      <Icon size={18} />
      {shown}
      {list.length > shown.length && (
        <button aria-label={`Show ${list.length - shown.length} more`} onClick={() => setAll(true)}>
          +{list.length - shown.length}
        </button>
      )}
    </div>
  );
}

/** What someone may read of a table, and why. */
export function MayLines({ may, since }: { may: May; since?: string }) {
  const by = may.by?.filter((role) => role !== 'everyone') ?? [];
  return (
    <>
      <span>
        {may.everything
          ? 'May read every table'
          : `May read ${may.columns ? fewOf(may.columns) : 'all of it'}`}
        {by.length > 0 && `, through ${fewOf(by)}`}
        {since && `. Did not since ${since.slice(0, 10)}`}
      </span>
      {may.by && by.length < may.by.length && <span>Open to everyone who can sign in</span>}
      {may.unsure && <span>{fewOf(may.unsure)}: only with rights on its policy tag</span>}
      {may.some_rows && <span>Some rows can be hidden from them</span>}
      {may.above && (
        <span className="state">
          <LockOpen size={14} />
          Its label is stricter than they are cleared for
        </span>
      )}
    </>
  );
}

/** The personal columns that a person read, table by table. */
export function Saw({
  did,
  nameOf,
  onStep,
}: {
  did: Read[];
  nameOf: GuardProps['nameOf'];
  onStep: (key: string) => void;
}) {
  const [all, setAll] = useState(false);
  const saw = did.filter((r) => r.personal);
  if (!saw.length) return null;
  const shown = all || saw.length <= FEW + 1 ? saw : saw.slice(0, FEW);
  return (
    <div className="saw-list" role="group" aria-label="Personal data they saw">
      {shown.map((r) => (
        <Hint key={r.table} side="left" tip={<Reading {...r} />}>
          <button onClick={() => onStep(r.table)}>
            <UserRound size={16} />
            <span>
              {fewOf(r.personal!)}
              <small>
                {nameOf(r.table)}, {ago(r.last, Date.now())}
              </small>
            </span>
            {(r.exported || r.copied_to) && <Download size={16} aria-label="saved" />}
          </button>
        </Hint>
      ))}
      {saw.length > shown.length && (
        <button className="further" onClick={() => setAll(true)}>
          +{saw.length - shown.length} more
        </button>
      )}
    </div>
  );
}

export function Reading({
  who,
  columns,
  personal,
  days,
  last,
  through,
  copied_to,
  exported,
  refused,
  press,
}: Read & { press?: boolean }) {
  const times = Object.values(days).reduce((a, b) => a + b, 0);
  return (
    <>
      <b>{who}</b>
      <span>
        {plural(times, 'query', 'queries')}, the last {ago(last, Date.now())}
        {through && `, with ${fewOf(through)}`}
      </span>
      <span>{columns.length ? `Saw ${fewOf(columns)}` : 'Saw no values, only counted or was refused'}</span>
      {personal && (
        <span className="state">
          <UserRound size={14} />
          Personal: {fewOf(personal)}
        </span>
      )}
      {(exported || copied_to) && (
        <span className="state">
          <Download size={14} />
          {[
            exported && `saved as a file ${plural(exported, 'time')}`,
            copied_to && `copied to ${fewOf(copied_to)}`,
          ]
            .filter(Boolean)
            .join(', ')}
        </span>
      )}
      {refused && (
        <span className="state">
          <UserRoundX size={14} />
          Refused {plural(refused, 'time')}
        </span>
      )}
      {press && <small>Press for everything {who} read</small>}
    </>
  );
}
