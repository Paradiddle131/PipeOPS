import {
  ChartGantt,
  ChevronLeft,
  ChevronRight,
  CircleCheck,
  Clock,
  Columns3,
  ExternalLink,
  OctagonX,
  Pencil,
  Plus,
  Unlink,
  Waypoints,
  X,
} from 'lucide-react';
import { useState } from 'react';
import type { Tile } from '../graph/types.ts';
import { Hint } from '../panels/Hint.tsx';
import { TileIcon } from '../panels/TileIcon.tsx';
import { plural } from '../panels/Tips.tsx';
import type { Run } from '../trace/types.ts';
import { about, day } from '../trace/words.ts';
import type { Change, Turn } from './types.ts';
import { harms, iconOf, short, stateOf, titleOf, turned } from './words.ts';

const CHECKS = { ok: 'passed', failed: 'failed', running: 'still running' };
const FEW = 6;

interface Props {
  change: Change;
  /** Of the same state, newest first. */
  others: Change[];
  /** Tables on the map that it changes, and those that only get other data. */
  touched: number;
  reached: number;
  /** Dashboards, files and others at the end that get other data. */
  ends: Tile[];
  /** The first run with it, when that is known. */
  first?: Run;
  onRun: (id: string) => void;
  nameOf: (node: string) => string;
  onChange: (id: string) => void;
  onTable: (node: string) => void;
  onClose: () => void;
}

/** The change that is on the map, at the lower edge of the screen. */
export function Bar({
  change,
  others,
  touched,
  reached,
  ends,
  first,
  onRun,
  nameOf,
  onChange,
  onTable,
  onClose,
}: Props) {
  const at = others.findIndex((c) => c.id === change.id);
  const Icon = iconOf(change);
  const { checks, columns = [], adds = [] } = change;
  const wrong = harms(change, nameOf);
  /** Metrics have no readers of their own. */
  const counts = new Set(change.touches?.flatMap((t) => (t.how === 'metric' ? [t.node] : [])));
  const count = (is: Turn['is']) => columns.filter((c) => c.is === is).length;
  const [goes, comes] = [count('gone') + count('renamed'), count('new') + count('renamed')];
  const step = (to: Change | undefined, name: string, Arrow: typeof ChevronLeft) => (
    <Hint
      side="top"
      tip={
        to ? (
          <>
            <b>{titleOf(to)}</b>
            <span>{stateOf(to)}</span>
          </>
        ) : (
          'There is no other'
        )
      }
    >
      <button className="step" aria-label={name} aria-disabled={!to} onClick={() => to && onChange(to.id)}>
        <Arrow size={20} />
      </button>
    </Hint>
  );
  return (
    <section className="strip change" aria-label="Open change">
      {wrong.length > 0 && <Harms key={change.id} {...{ wrong, onTable }} />}
      {step(others[at + 1], 'Older change', ChevronLeft)}
      <Hint
        side="top"
        tip={
          <>
            <b>{titleOf(change)}</b>
            <span>{stateOf(change)}</span>
            {change.not_yet && (
              <span className="state">
                <Clock size={14} /> No run has used it yet
              </span>
            )}
            {checks && (
              <span className="state">
                {checks.state === 'failed' ? <OctagonX size={14} /> : <CircleCheck size={14} />}
                {plural(checks.ran, 'check')}, {checks.failed.join(', ')} {CHECKS[checks.state]}
              </span>
            )}
            {change.url && <small>Press to open it</small>}
          </>
        }
      >
        <a className="which" href={change.url} target="_blank" rel="noreferrer">
          <b>
            <Icon size={15} />
            {short(change)}
            {checks?.state === 'failed' && (
              <OctagonX className="failed" size={15} aria-label="Checks failed" />
            )}
            {change.not_yet && <Clock size={15} aria-label="Not used yet" />}
            {change.url && <ExternalLink size={13} />}
          </b>
          <span title={titleOf(change)}>{titleOf(change)}</span>
        </a>
      </Hint>
      {step(others[at - 1], 'Newer change', ChevronRight)}
      <div className="counts">
        {first && (
          <Hint
            side="top"
            tip={
              <>
                <b>First used {day(first.start)}</b>
                <span>{about(first)}</span>
                <small>Press to open this run</small>
              </>
            }
          >
            <button
              className={first.status === 'failed' ? 'failed' : undefined}
              aria-label={`First run with it, ${first.status === 'failed' ? 'failed' : 'went well'}`}
              onClick={() => onRun(first.id)}
            >
              <ChartGantt size={15} />
              {first.status === 'failed' ? <OctagonX size={15} /> : <CircleCheck size={15} />}
            </button>
          </Hint>
        )}
        <Hint side="top" tip={`Changes the code of ${plural(touched, 'table')} on the map`}>
          <span tabIndex={0} aria-label={`Changes ${touched}`}>
            <Pencil size={15} />
            {touched}
          </span>
        </Hint>
        <Hint
          side="top"
          tip={
            <>
              <b>{plural(reached, 'more table gets', 'more tables get')} other data</b>
              {ends.slice(0, FEW).map((t) => (
                <span className="state" key={t.key}>
                  <TileIcon tile={t} size={20} />
                  {t.name}
                </span>
              ))}
              {ends.length > FEW && <span>and {ends.length - FEW} more that are delivered</span>}
            </>
          }
        >
          <span tabIndex={0} aria-label={`Reaches ${reached}`}>
            <Waypoints size={15} />
            {reached}
          </span>
        </Hint>
        {columns.length > 0 && (
          <Hint
            side="top"
            tip={
              <>
                {columns.slice(0, FEW).map((c) => (
                  <span key={`${c.node}|${c.column}`}>
                    <b>{turned(c)}</b> in {nameOf(c.node)}
                    {c.is !== 'new' && !c.readers && !c.unsure && !counts.has(c.node) && ', no known reader'}
                  </span>
                ))}
                {columns.length > FEW && <span>and {columns.length - FEW} more</span>}
              </>
            }
          >
            <span tabIndex={0} aria-label={`Columns: ${goes} go, ${comes} come`}>
              <Columns3 size={15} />
              {[goes && `−${goes}`, comes && `+${comes}`].filter(Boolean).join(' ')}
            </span>
          </Hint>
        )}
        {adds.length > 0 && (
          <Hint
            side="top"
            tip={
              <>
                <b>{plural(adds.length, 'new table')}</b>
                {adds.slice(0, FEW).map((a) => (
                  <span key={a.name}>{a.name}</span>
                ))}
                {adds.length > FEW && <span>and {adds.length - FEW} more</span>}
              </>
            }
          >
            <span tabIndex={0} aria-label={`Adds ${adds.length}`}>
              <Plus size={15} />
              {adds.length}
            </span>
          </Hint>
        )}
      </div>
      <Hint side="top" tip="Back to the whole map (Esc)">
        <button className="step" aria-label="Close this change" onClick={onClose}>
          <X size={20} />
        </button>
      </Hint>
    </section>
  );
}

function Harms({ wrong, onTable }: { wrong: ReturnType<typeof harms>; onTable: Props['onTable'] }) {
  const [at, setAt] = useState(0);
  const { text } = wrong[at];
  const go = (next: number) => {
    setAt(next);
    onTable(wrong[next].node);
  };
  return (
    <div className="why">
      <Hint side="top" tip="Press to go there">
        <button onClick={() => go(at)}>
          <Unlink size={15} />
          <span>{text}</span>
        </button>
      </Hint>
      {wrong.length > 1 && (
        <button className="rest" onClick={() => go((at + 1) % wrong.length)}>
          {at + 1} of {wrong.length}
        </button>
      )}
    </div>
  );
}
