import {
  ChartGantt,
  ChevronLeft,
  ChevronRight,
  CircleCheck,
  Clock,
  ExternalLink,
  GitCommitHorizontal,
  GitPullRequest,
  GitPullRequestDraft,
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
import type { Change } from './types.ts';
import { short, titleOf } from './words.ts';

export const iconOf = ({ state, draft }: Change) =>
  state === 'merged' ? GitCommitHorizontal : draft ? GitPullRequestDraft : GitPullRequest;

/** When it landed, or that it has not. */
export const stateOf = ({ state, draft, at }: Change) =>
  state === 'merged'
    ? `Merged ${day(Date.parse(at))}`
    : `${draft ? 'Draft' : 'Open'}, last changed ${day(Date.parse(at))}`;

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
  const { checks, breaks = [], adds = [] } = change;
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
      {breaks.length > 0 && <Broken key={change.id} {...{ breaks, nameOf, onTable }} />}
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

function Broken({
  breaks,
  nameOf,
  onTable,
}: {
  breaks: NonNullable<Change['breaks']>;
  nameOf: Props['nameOf'];
  onTable: Props['onTable'];
}) {
  const [at, setAt] = useState(0);
  const { node, from, column } = breaks[at];
  const go = (next: number) => {
    setAt(next);
    onTable(breaks[next].node);
  };
  return (
    <div className="why">
      <Hint side="top" tip="Press to go there">
        <button onClick={() => go(at)}>
          <Unlink size={15} />
          <span>
            {nameOf(node)} still reads {column}, which it takes out of {nameOf(from)}
          </span>
        </button>
      </Hint>
      {breaks.length > 1 && (
        <button className="rest" onClick={() => go((at + 1) % breaks.length)}>
          {at + 1} of {breaks.length}
        </button>
      )}
    </div>
  );
}
