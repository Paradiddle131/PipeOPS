import { Clock, FlaskConical, History, Lock, Route, X } from 'lucide-react';
import { Fragment, useMemo, useState } from 'react';
import { HUE } from '../canvas/look.ts';
import { Columns } from '../columns/Panels.tsx';
import type { Asked } from '../columns/types.ts';
import { STATUS_LABEL, type Run as PastRun, type Status, type Tile, type View } from '../graph/types.ts';
import { reach } from '../graph/views.ts';
import { pastOf } from '../trace/past.ts';
import type { LateFile, Run, Trace } from '../trace/types.ts';
import { lateness, missing, origin, SURE } from '../trace/words.ts';
import { Visits, Work } from '../trace/Work.tsx';
import { ago } from './ago.ts';
import { Hint } from './Hint.tsx';
import { STATUS_ICON } from './icons.ts';
import { TileIcon } from './TileIcon.tsx';
import { TableFacts } from './Tips.tsx';

const NEIGHBOURS = 5;

/** Lets a long name break after its separators instead of inside a word. */
export const Name = ({ children }: { children: string }) =>
  children.split(/(?<=[_./-])/).map((part, i) => (
    <Fragment key={i}>
      {part}
      <wbr />
    </Fragment>
  ));

const Close = ({ onClick }: { onClick: () => void }) => (
  <button className="close" onClick={onClick} aria-label="Close">
    <X size={20} />
  </button>
);

interface TableProps {
  tile: Tile;
  all: View;
  following: boolean;
  /** Runs of the platform, and the open one with all its spans. */
  runs: Run[];
  run: Run | null;
  trace: Trace | null;
  onRun: (id: string) => void;
  /** Numbers in it that were followed. */
  asked: Asked[];
  /** Null when nobody knows what its columns are made of. */
  onColumn: ((column: string) => void) | null;
  onNumber: (id: string) => void;
  /** Shows the runs that led to what is in the table. */
  onPast: () => void;
  /** Shows what keeps it from coming in time. */
  onHold: (late: LateFile) => void;
  onFollow: () => void;
  onStep: (key: string) => void;
  onClose: () => void;
}

export function TableCard(props: TableProps) {
  const { tile, all, following, runs, run, trace, onRun, onPast, onHold, onFollow, onStep, onClose } = props;
  const visit = run?.visits.get(tile.key);
  const status = visit && visit.status in STATUS_LABEL ? (visit.status as Status) : tile.status;
  const Icon = STATUS_ICON[status];
  const node = tile.node!;
  const { before, after, delivered } = useMemo(() => {
    const down = [...reach(all, tile.index, 'out').keys()].slice(1);
    return {
      before: reach(all, tile.index, 'in').size - 1,
      after: down.length,
      delivered: down.filter((i) => all.tiles[i].stage === 'output').length,
    };
  }, [all, tile]);
  const facts = [node.owner, node.last_run_at && `ran ${ago(node.last_run_at, Date.now())}`].filter(Boolean);
  const past = useMemo(() => pastOf(all, runs, tile.key), [all, runs, tile]);
  const tallest = Math.max(0.001, ...tile.runs.map((r) => r.size));
  const visited = runs.some((r) => r.visits.has(tile.key));
  const failedRuns = tile.runs.filter((r) => r.state === 'failed').length;
  return (
    <>
      <div className="head">
        <TileIcon tile={tile} size={52} />
        <div>
          <h2>
            <Name>{tile.name}</Name>
          </h2>
          <p className={status}>
            <Icon size={15} />
            {STATUS_LABEL[status]}
            {!run && tile.failedTests > 0 && `, ${tile.failedTests} of ${tile.tests} tests`}
          </p>
          {tile.guarded && (
            <p>
              <Lock size={13} />
              {node.restricted ? 'Contents hidden' : node.sensitivity_inherited}
            </p>
          )}
          {node.stand_in && (
            <p>
              <FlaskConical size={13} />
              {node.stand_in}
            </p>
          )}
        </div>
        <Close onClick={onClose} />
      </div>
      {visited ? (
        <Visits node={tile.key} hue={HUE[tile.stage]} runs={runs} open={run?.id ?? null} onRun={onRun} />
      ) : (
        tile.runs.length > 1 && (
          <div
            className="runs"
            role="img"
            aria-label={`Last ${tile.runs.length} runs, ${failedRuns} failed`}
            style={{ color: HUE[tile.stage] }}
          >
            {tile.runs.map((r, i) => (
              <Hint key={i} side="top" tip={runLine(r)}>
                <i className={r.state} style={{ height: `${14 + (86 * r.size) / tallest}%` }} />
              </Hint>
            ))}
          </div>
        )
      )}
      {!run && tile.late && (
        <Hint side="top" tip={tile.late.trace ? 'Press to go to it in its run' : lateness(tile.late)}>
          <button className="past" onClick={() => onHold(tile.late!)}>
            <Clock size={16} />
            <span>
              {lateness(tile.late)}
              <small>
                {SURE[tile.late.sure]}
                {tile.late.text}
              </small>
            </span>
          </button>
        </Hint>
      )}
      {past && run?.past?.node !== tile.key && (
        <Hint side="top" tip="Press to see how its data got here">
          <button className="past" onClick={onPast}>
            {past.behind ? <Clock size={16} /> : <History size={16} />}
            <span>
              {origin(past)}
              {past.behind && <small>{missing(past)}</small>}
            </span>
          </button>
        </Hint>
      )}
      {trace && visit && <Work trace={trace} node={tile.key} hue={HUE[tile.stage]} />}
      <div className="beside">
        <Neighbours tiles={tile.in.map((i) => all.tiles[i])} onStep={onStep} />
        <TileIcon tile={tile} size={22} />
        <Neighbours tiles={tile.out.map((i) => all.tiles[i])} onStep={onStep} />
      </div>
      {!run && (
        <Columns {...{ tile, asked: props.asked, onColumn: props.onColumn, onNumber: props.onNumber }} />
      )}
      {!visit && facts.length > 0 && <p className="facts">{facts.join(', ')}</p>}
      <div className="act">
        {!following && (
          <button className="main" onClick={onFollow}>
            <Route size={18} />
            Follow
          </button>
        )}
        <span>
          <b>{before}</b> before
        </span>
        <span>
          <b>{after}</b> after
        </span>
        <span>
          <b>{delivered}</b> delivered
        </span>
      </div>
    </>
  );
}

const RAN = { ok: 'passed', failed: 'failed', skipped: 'did not run' };
const day = new Intl.DateTimeFormat('en', {
  day: 'numeric',
  month: 'short',
  hour: '2-digit',
  minute: '2-digit',
});
const runLine = ({ at, size, state }: PastRun) =>
  `${day.format(new Date(at))}, ${RAN[state]}${size ? ` in ${size.toLocaleString('en')} s` : ''}`;

function Neighbours({ tiles, onStep }: { tiles: Tile[]; onStep: (key: string) => void }) {
  const [shown, setShown] = useState(NEIGHBOURS);
  const failedFirst = [...tiles].sort(
    (a, b) => Number(b.status === 'failed') - Number(a.status === 'failed'),
  );
  return (
    <div>
      {failedFirst.slice(0, shown).map((t) => (
        <Hint
          key={t.key}
          tip={
            <>
              <b>{t.name}</b>
              <TableFacts tile={t} />
            </>
          }
        >
          <button onClick={() => onStep(t.key)} aria-label={t.name}>
            <TileIcon tile={t} size={34} />
          </button>
        </Hint>
      ))}
      {tiles.length > shown && (
        <button
          className="more"
          onClick={() => setShown(shown + 20)}
          aria-label={`Show ${tiles.length - shown} more`}
        >
          +{tiles.length - shown}
        </button>
      )}
      {!tiles.length && <em>none</em>}
    </div>
  );
}
