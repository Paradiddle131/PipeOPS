import { TriangleAlert } from 'lucide-react';
import { useState } from 'react';
import type { Asked } from '../columns/types.ts';
import type { Ask } from '../columns/useNumbers.ts';
import type { Tile } from '../graph/types.ts';
import { Hint } from '../panels/Hint.tsx';
import { brokenOf, Refused, Rows, Unfold } from './Refused.tsx';
import type { Warning } from './types.ts';
import { day } from './words.ts';

const MOST = 3;
const BARS = 10;

interface Props {
  tile: Tile;
  /** Null when nothing here can look into the warehouse. */
  ask: Ask | null;
  onRun: (id: string) => void;
  onAsked: (asked: Asked) => void;
  /** In a run only what failed belongs to it. */
  inRun: boolean;
}

/** What its tests refuse or let through, and which rows those are. */
export function Warned({ tile, ask, onRun, onAsked, inRun }: Props) {
  const [all, setAll] = useState(false);
  const warnings = inRun ? [] : (tile.warnings ?? []);
  const broken = ask ? brokenOf(tile).filter((b) => !inRun || b.state === 'fail') : [];
  const rows = ask && { table: tile.key, ask, onAsked };
  const lines = [
    ...broken
      .filter((b) => !warnings.some((w) => w.test === b.test))
      .map((b) => <Refused key={b.test} of={b} {...rows!} />),
    ...warnings.map((w) => (
      <Let
        key={w.test}
        warning={w}
        onRun={onRun}
        rows={broken.some((b) => b.test === w.test) ? rows : null}
      />
    )),
  ];
  if (!lines.length) return null;
  const shown = all || lines.length <= MOST + 1 ? lines : lines.slice(0, MOST);
  return (
    <div className="warned">
      {shown}
      {lines.length > shown.length && (
        <button className="rest" onClick={() => setAll(true)}>
          +{lines.length - shown.length} more
        </button>
      )}
    </div>
  );
}

/** A test that only warns, with how many rows it was in the last runs. */
function Let({
  warning: w,
  onRun,
  rows,
}: {
  warning: Warning;
  onRun: (id: string) => void;
  rows: Pick<Parameters<typeof Rows>[0], 'table' | 'ask' | 'onAsked'> | null;
}) {
  const [open, setOpen] = useState(false);
  const last = w.runs.slice(-BARS).map((r) => r.rows);
  return (
    <div>
      <div className="line">
        <Hint
          side="top"
          tip={
            <>
              <b>{w.test}</b>
              <span>Only warns, since {day(Date.parse(w.since))}</span>
              {last.length > 1 && <span>{last.join(', ')} in the last runs</span>}
              <small>Press to see the last one</small>
            </>
          }
        >
          <button onClick={() => onRun(w.trace)}>
            <TriangleAlert size={16} />
            <span>{w.text}</span>
            {last.length > 1 && (
              <span className="spark" aria-hidden>
                {last.map((n, i) => (
                  <i key={i} style={{ height: `max(2px, ${(100 * n) / Math.max(...last)}%)` }} />
                ))}
              </span>
            )}
          </button>
        </Hint>
        {rows && <Unfold open={open} onOpen={setOpen} test={w.test} />}
      </div>
      {open && rows && <Rows test={w.test} {...rows} />}
    </div>
  );
}
