import {
  CalendarX2,
  ChartGantt,
  ChevronRight,
  Clock,
  Code,
  FlaskConical,
  History,
  Route,
  X,
} from 'lucide-react';
import { useMemo, useState, type ReactNode } from 'react';
import { Answers } from '../access/Answers.tsx';
import { Guard, Readers, Saw } from '../access/Guard.tsx';
import { ToPlan } from '../again/Again.tsx';
import type { Plan } from '../again/types.ts';
import { HUE } from '../canvas/look.ts';
import { Last, ownOf } from '../changes/Last.tsx';
import { capital } from '../graph/filter.ts';
import type { Changed } from '../changes/types.ts';
import { firstWith } from '../changes/words.ts';
import { Columns } from '../columns/Panels.tsx';
import { Sheet } from '../columns/Sheet.tsx';
import type { Asked } from '../columns/types.ts';
import type { Ask } from '../columns/useNumbers.ts';
import { STATUS_LABEL, type Run as PastRun, type Status, type Tile, type View } from '../graph/types.ts';
import { reach } from '../graph/views.ts';
import { Days } from '../trace/Days.tsx';
import { Rows } from '../trace/Rows.tsx';
import { pastOf } from '../trace/past.ts';
import { oddIn } from '../trace/paint.ts';
import type { Gap, LateFile, Past, Problem, Run, Trace } from '../trace/types.ts';
import {
  amount,
  day,
  due,
  fixed,
  holes,
  usually,
  lacking,
  lasting,
  lateness,
  missing,
  origin,
  SURE,
  wentWrong,
  took,
} from '../trace/words.ts';
import { looked } from '../trace/carried.ts';
import { Warned } from '../trace/Warned.tsx';
import { Whom } from '../trace/Whom.tsx';
import { whomOf } from '../trace/whom.ts';
import { Visits, Work } from '../trace/Work.tsx';
import { ToWay } from './Between.tsx';
import { Hint } from './Hint.tsx';
import { Loader } from './Loader.tsx';
import { instead, oddIcon, STATUS_ICON, wrongIcon } from './icons.ts';
import { TileIcon } from './TileIcon.tsx';
import { Parts } from './Parts.tsx';
import { brokenTests, Name, plural, TableFacts, TableName } from './Tips.tsx';

/** Neighbours are shown from this much room on. With less there is none for their names, and the map has them. */
const NAMED = 300;

const Close = ({ onClick }: { onClick: () => void }) => (
  <button className="close" onClick={onClick} aria-label="Close">
    <X size={20} />
  </button>
);

interface TableProps {
  tile: Tile;
  /** How wide its contents can be. */
  room: number;
  all: View;
  following: boolean;
  /** Runs of the platform, and the open one with all its spans. */
  runs: Run[];
  run: Run | null;
  trace: Trace | null;
  problems: ReadonlyMap<string, Problem>;
  onRun: (id: string) => void;
  /** Numbers in it that were followed. */
  asked: Asked[];
  /** The page or chart whose tables are lit. */
  part: string | null;
  onPart: (name: string | null) => void;
  nameOf: (table: string) => string;
  /** Null when nobody knows what its columns are made of. */
  onColumn: ((column: string) => void) | null;
  onNumber: (id: string) => void;
  /** Looks for another number in it. Null when nothing here can look into the warehouse. */
  onAsk: (() => void) | null;
  ask: Ask | null;
  /** Shows what someone just asked for. */
  onAsked: (asked: Asked) => void;
  /** Shows everything that someone read. */
  onReader: (who: string) => void;
  /** Shows the runs that led to what is in the table. */
  onPast: () => void;
  /** Shows what went wrong, or what keeps it from coming in time. */
  onHold: (hold: Problem | LateFile) => void;
  /** What puts it right, when it failed or lacks something. */
  plan: Plan | null;
  onPlan: (plan: Plan) => void;
  /** Shows the days its pipeline left out. */
  onGap: (gap: Gap) => void;
  /** Shows all that a change to the code touches. */
  onChange: (id: string) => void;
  /** The changes to the code that may be behind a failure. */
  blame: (ids?: string[]) => ReactNode;
  /** The run is on show along time, so its steps are drawn already. */
  drawn: boolean;
  /** Someone came here to know why it failed. */
  why: boolean;
  /** Back to the open run, which this card hides on a phone. */
  onShowRun: (() => void) | null;
  /** What lies between it and the table that is followed. */
  between: false | Parameters<typeof ToWay>[0];
  onFollow: () => void;
  onStep: (key: string) => void;
  onClose: () => void;
}

export function TableCard(props: TableProps) {
  const {
    tile,
    room,
    all,
    why,
    drawn,
    following,
    runs,
    run,
    trace,
    onRun,
    onPast,
    onHold,
    onFollow,
    onStep,
    onClose,
  } = props;
  const visit = run?.visits.get(tile.key);
  const status = visit && visit.status in STATUS_LABEL ? (visit.status as Status) : tile.status;
  const odd = run ? visit && oddIn(run, trace?.changes, visit) : tile.odd;
  const wrong = instead(status, odd, run ? undefined : tile);
  const Icon = wrong?.Icon ?? STATUS_ICON[status];
  const Failed = STATUS_ICON.failed;
  const OddIcon = odd ? oddIcon(odd) : Icon;
  const node = tile.node!;
  const { before, after, delivered } = useMemo(() => {
    const down = [...reach(all, tile.index, 'out').keys()].slice(1);
    return {
      before: reach(all, tile.index, 'in').size - 1,
      after: down.length,
      delivered: down.filter((i) => all.tiles[i].stage === 'output').length,
    };
  }, [all, tile]);
  const touched = run ? undefined : tile.touched;
  const [worst = { from: tile }] = touched ?? [];
  const OriginIcon = wrongIcon(worst);
  const where = [
    touched && worst.from.gap && holes(worst.from.gap),
    worst.tell && [...(worst.in ?? [])].join(', '),
  ]
    .filter(Boolean)
    .join(' in ');
  const past = useMemo(() => pastOf(all, runs, tile.key), [all, runs, tile]);
  const tallest = Math.max(0.001, ...tile.runs.map((r) => r.size));
  const visited = runs.filter((r) => r.visits.has(tile.key)).length;
  const bars = Math.floor(room / 27);
  const failedRuns = tile.runs.filter((r) => r.state === 'failed').length;
  const worked = trace?.byId.get(visit?.span ?? '');
  const came = run?.past?.node === tile.key ? null : past;
  /** Newer data that waits, or old data in what failed, is news. Else the date is beside the state. */
  const chip = came && (!!came.behind || status === 'failed');
  /** Why the open run failed, when that was here or began here. */
  const cause = run?.status === 'failed' && trace?.causes.find((c) => c.node === tile.key);
  const began = cause && status !== 'failed';
  const over = cause && fixed(props.problems.get(cause.problem ?? ''), run!.id);
  /** On a phone nothing else says why the run failed while this card is up. */
  const alone = began && !!props.onShowRun;
  const broke = began
    ? (props.problems.get(cause.problem ?? '')?.failed ?? []).filter(
        (key) => run!.visits.get(key)?.status === 'failed' && all.byKey.has(key),
      )
    : [];
  const problem = !run && tile.problem;
  /** Its own name is above it already. */
  const reason =
    problem &&
    wentWrong({
      ...problem,
      text: problem.text.startsWith(`${tile.name} `)
        ? capital(problem.text.slice(tile.name.length + 1))
        : problem.text,
    });
  const plan = (!run || (cause && !over)) && props.plan;
  const late = !run && !problem && tile.late;
  const loader = !run && node.loader;
  const blamed = problem ? problem.changes : alone ? cause.changes : undefined;
  const own = useMemo(
    () => (run ? [] : ownOf(tile.changes).filter((c) => !blamed?.includes(c.change.id))),
    [run, tile, blamed],
  );
  const first = useMemo(() => firstWith(tile.key, tile.changes, runs, blamed), [tile, runs, blamed]);
  /** The bars on show began with these, so they are news. The others are where the table is told about. */
  const [news, older] = useMemo(() => {
    const seen = runs.filter((r) => r.visits.has(tile.key)).slice(0, bars);
    const recent = new Set(seen.flatMap((r) => first.get(r.id) ?? []));
    const isNews = ({ change, breaks }: Changed) =>
      !!breaks || change.state === 'open' || !!change.not_yet || recent.has(change);
    return [own.filter(isNews), own.filter((c) => !isNews(c))];
  }, [own, first, runs, tile, bars]);
  return (
    <>
      <div className="head">
        <Hint
          side="left"
          tip={
            <>
              <b>{tile.name}</b>
              <TableFacts tile={tile} />
              {node.owner && <span>Owned by {node.owner}</span>}
            </>
          }
        >
          <span className="emblem">
            <TileIcon tile={tile} size={52} />
          </span>
        </Hint>
        <div>
          <h2>
            <TableName of={tile} />
          </h2>
          <div className="now">
            <p className={began ? 'failed' : status}>
              {began ? <Failed size={15} /> : <Icon size={15} />}
              {began
                ? 'Began here'
                : visit?.status === 'skipped'
                  ? 'Did not run'
                  : (wrong?.text ?? STATUS_LABEL[status])}
              {!run && tile.failedTests > 0 && (
                <>
                  , <Name>{brokenTests(tile)!}</Name>
                </>
              )}
              {over ? `, ${over}` : worked?.start !== undefined && `, ${took(worked.end! - worked.start)}`}
            </p>
            {came && !chip && !run && <Came {...{ came, onPast }} />}
            <Guard
              tile={tile}
              nameOf={(key) => all.tiles[all.byKey.get(key)!]?.name ?? key}
              onColumn={props.onColumn}
            />
            {node.stand_in && (
              <Hint
                side="left"
                tells
                tip={
                  <>
                    <b>Partly made up</b>
                    <span>{node.stand_in}</span>
                  </>
                }
              >
                <button className="made-up" aria-label="Partly made up">
                  <FlaskConical size={15} />
                </button>
              </Hint>
            )}
          </div>
        </div>
        <Close onClick={onClose} />
      </div>
      <div className="body">
        {problem && (
          <Hint
            side="left"
            tip={
              <>
                <b>{wentWrong(problem)}</b>
                <span>{lasting(problem)}</span>
                <Whom {...whomOf(all, [tile])} />
                <small>Press to go to where it went wrong</small>
              </>
            }
          >
            <button className={`reason ${status}`} onClick={() => onHold(problem)}>
              <span>{reason}</span>
              <ChevronRight size={16} />
            </button>
          </Hint>
        )}
        {visited > 1 ? (
          <Visits
            node={tile.key}
            hue={HUE[tile.stage]}
            runs={runs}
            most={bars}
            first={first}
            open={run?.id ?? null}
            onRun={onRun}
          />
        ) : (
          !visited &&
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
        {!run && tile.gap && (
          <Hint
            side="top"
            tip={
              <>
                <b>{lacking(tile.gap)}</b>
                <span>Nothing was written to it for {holes(tile.gap)}</span>
                <small>Press to see the runs of {tile.gap.pipeline}</small>
              </>
            }
          >
            <button
              className="gap-days"
              style={{ color: HUE[tile.stage] }}
              onClick={() => props.onGap(tile.gap!)}
            >
              <Days gap={tile.gap} />
              <span className="holes">
                <CalendarX2 size={16} />
                {holes(tile.gap)}
              </span>
            </button>
          </Hint>
        )}
        {odd && (odd.usual !== undefined || odd.cut) && (
          <Hint
            side="top"
            tip={
              <>
                <b>Since {day(Date.parse(odd.since))}</b>
                {odd.follows && <span>Going by the rows of {props.nameOf(odd.follows)}</span>}
                <small>Press to see the run that wrote it</small>
              </>
            }
          >
            <button className="gap-days" style={{ color: HUE[tile.stage] }} onClick={() => onRun(odd.trace)}>
              <Rows node={tile.key} odd={odd} runs={runs} most={bars} open={run?.id} />
              <span className="holes">
                <OddIcon size={16} />
                {capital(amount(odd))}
              </span>
            </button>
          </Hint>
        )}
        {(!run || trace?.tests.get(tile.key)?.some((t) => t.status === 'failed')) && (
          <Warned
            key={`tests ${tile.key}`}
            {...{ tile, ask: props.ask, onRun, onAsked: props.onAsked }}
            inRun={!!run}
          />
        )}
        {(broke.length > 0 ||
          chip ||
          late ||
          !!blamed?.length ||
          plan ||
          touched ||
          loader ||
          news.length > 0 ||
          props.onShowRun) && (
          <div className="times">
            {props.onShowRun && (
              <button onClick={props.onShowRun}>
                <ChartGantt size={16} />
                {run!.name}
              </button>
            )}
            {broke.length > 0 && (
              <Hint
                side="top"
                tip={
                  <>
                    <b>{broke.length > 1 ? 'What it broke' : 'It broke this'}</b>
                    {broke.slice(0, 6).map((key) => (
                      <span key={key}>{props.nameOf(key)}</span>
                    ))}
                    {broke.length > 6 && <span>and {broke.length - 6} more</span>}
                    <small>Press to go to {props.nameOf(broke[0])}</small>
                  </>
                }
              >
                <button className="due" onClick={() => onStep(broke[0])}>
                  <Failed size={16} />
                  <span>
                    <TableName of={all.tiles[all.byKey.get(broke[0])!]} />
                    {broke.length > 1 && ` +${broke.length - 1}`}
                  </span>
                </button>
              </Hint>
            )}
            {props.blame(blamed)}
            {plan && <ToPlan {...{ plan, onPlan: props.onPlan }} />}
            {late && (
              <Hint
                side="top"
                tip={
                  <>
                    <b>{lateness(late)}</b>
                    <span>{SURE[late.sure] + late.text}</span>
                    {late.trace && <small>Press to go to what holds it up</small>}
                  </>
                }
              >
                <button className="due" onClick={() => onHold(late)}>
                  <span className="unseen">{lateness(late)}</span>
                  <Clock size={16} />
                  <s>{usually(late)}</s>
                  {due(late)}
                </button>
              </Hint>
            )}
            {touched && (
              <Hint
                side="top"
                tip={
                  <>
                    <b>
                      {touched.every((t) => t.was)
                        ? `Built before ${touched.length > 1 ? 'tables were' : 'a table was'} loaded again`
                        : `Built on ${touched.length > 1 ? 'tables that look' : 'a table that looks'} wrong`}
                    </b>
                    {touched.slice(0, 4).map((touch) => (
                      <span key={touch.from.key}>
                        {touch.from.name}, {looked(touch)}
                      </span>
                    ))}
                    {touched.length > 4 && <span>and {touched.length - 4} more</span>}
                    {where && <span>{capital(where)}</span>}
                    <small>Press to go to {worst.from.name}</small>
                  </>
                }
              >
                <button onClick={() => onStep(worst.from.key)}>
                  <OriginIcon size={16} />
                  <span>
                    <TableName of={worst.from} />
                    {touched.length > 1 && ` +${touched.length - 1}`}
                  </span>
                </button>
              </Hint>
            )}
            {came && chip && <Came {...{ came, onPast }} failed={status === 'failed'} />}
            {loader && <Loader key={`loader ${tile.key}`} {...{ tile, all }} />}
            {news.length > 0 && <Last key={tile.key} own={news} onChange={props.onChange} />}
          </div>
        )}
        {!run && (
          <Sheet
            key={`sheet ${tile.key}`}
            {...{ tile, all, older, onStep }}
            nameOf={props.nameOf}
            onColumn={props.onColumn}
            onChange={props.onChange}
          />
        )}
        {trace && (visit || alone) && (
          <Work {...{ trace, why, drawn }} node={tile.key} hue={HUE[tile.stage]} />
        )}
        {room >= NAMED && tile.fed + tile.feeds > 0 && (
          <div className="beside">
            <Neighbours tiles={tile.in.map((i) => all.tiles[i])} onStep={onStep} />
            <TileIcon tile={tile} size={22} />
            <Neighbours tiles={tile.out.map((i) => all.tiles[i])} onStep={onStep} />
          </div>
        )}
        {!run && tile.access?.answered && (
          <Answers {...tile.access.answered} nameOf={props.nameOf} onMetric={props.onPart} />
        )}
        <Parts now={!run} tile={tile} open={props.part} nameOf={props.nameOf} onPart={props.onPart} />
        {!run && tile.access && (
          <>
            <Saw did={tile.access.did} nameOf={props.nameOf} onStep={onStep} />
            <Readers access={tile.access} onReader={props.onReader} />
          </>
        )}
        {!run && (
          <Columns
            {...{ tile, all, asked: props.asked, onChange: props.onChange }}
            onNumber={props.onNumber}
            onAsk={props.onAsk}
          />
        )}
      </div>
      {(!following || node.sql) && (
        <div className="act">
          {!following && (
            <Hint
              side="top"
              tip={
                <>
                  <b>Show only what is connected to it</b>
                  <span>
                    {plural(before, 'table')} before it, {after.toLocaleString('en')} after it
                    {delivered > 0 && `, ${delivered} of them delivered`}
                  </span>
                </>
              }
            >
              <button className="main" onClick={onFollow}>
                {!props.between && <b>{before}</b>}
                <Route size={18} />
                Follow
                {!props.between && <b>{after}</b>}
              </button>
            </Hint>
          )}
          {props.between && <ToWay {...props.between} />}
          {node.sql && (
            <Hint side="top" tip="Open its SQL">
              <a
                className="pill square"
                aria-label="Open its SQL"
                href={node.sql}
                target="_blank"
                rel="noreferrer"
              >
                <Code size={18} />
              </a>
            </Hint>
          )}
        </div>
      )}
    </>
  );
}

/** How new its data is. A press shows the runs it came through. */
const Came = ({ came, failed, onPast }: { came: Past; failed?: boolean; onPast: () => void }) => (
  <Hint
    side="top"
    tip={
      <>
        <b>{origin(came)}</b>
        {came.behind && <span>{missing(came)}</span>}
        <small>Press to see how its data got here</small>
      </>
    }
  >
    <button className="past" onClick={onPast}>
      <span className="unseen">{origin(came)}</span>
      {(came.behind || failed) && <History size={16} />}
      {failed && 'Data from '}
      {day(came.asOf)}
      {came.behind && <Clock size={16} />}
    </button>
  </Hint>
);

const RAN = { ok: 'passed', failed: 'failed', skipped: 'did not run' };
const runLine = ({ at, size, state }: PastRun) =>
  `${day(Date.parse(at))}, ${RAN[state]}${size ? ` in ${size.toLocaleString('en')} s` : ''}`;

function Neighbours({ tiles, onStep }: { tiles: Tile[]; onStep: (key: string) => void }) {
  const [shown, setShown] = useState(tiles.length > 5 ? 4 : 5);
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
            <TileIcon tile={t} size={26} />
            <span>
              <TableName of={t} />
            </span>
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
    </div>
  );
}
