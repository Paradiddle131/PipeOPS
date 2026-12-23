import { Download, EyeOff, Glasses, Lock, LockOpen, UserRoundX, UserRound } from 'lucide-react';
import { useState } from 'react';
import { closedLine, labelOf, wordFor } from '../graph/filter.ts';
import type { Tile } from '../graph/types.ts';
import { ago } from '../panels/ago.ts';
import { Hint } from '../panels/Hint.tsx';
import { plural } from '../panels/Tips.tsx';
import { fewOf } from '../trace/words.ts';
import type { Read } from './types.ts';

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

const initials = (who: string) => {
  const [name] = who.split('@');
  const words = name.split(/[._\s-]+/).filter(Boolean);
  return (words.length > 1 ? words[0][0] + words[1][0] : name.slice(0, 2)).toUpperCase();
};

/** Who read a table lately, the last one first. A press shows everything that one read. */
export function Readers({ reads, onReader }: { reads: Read[]; onReader: (who: string) => void }) {
  const [all, setAll] = useState(false);
  if (!reads.length) return null;
  const shown = all || reads.length <= FEW + 1 ? reads : reads.slice(0, FEW);
  return (
    <div className="readers" role="group" aria-label="Read by">
      <Glasses size={18} />
      {shown.map((r) => (
        <Hint key={r.who} side="top" tip={<Reading {...r} />}>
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
      {reads.length > shown.length && (
        <button aria-label={`Show ${reads.length - shown.length} more`} onClick={() => setAll(true)}>
          +{reads.length - shown.length}
        </button>
      )}
    </div>
  );
}

function Reading({ who, columns, personal, days, last, through, copied_to, exported, refused }: Read) {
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
      <small>Press for everything {who} read</small>
    </>
  );
}
