import { ChartGantt, ChevronDown, ExternalLink, Hourglass, Pencil, X } from 'lucide-react';
import { useState } from 'react';
import { Hint } from '../panels/Hint.tsx';
import type { Change } from '../changes/types.ts';
import { short, titleOf } from '../changes/words.ts';
import type { Box } from '../canvas/layout.ts';
import type { Status, Tile } from '../graph/types.ts';
import { Beside, Counts, Name, plural, State } from '../panels/Tips.tsx';
import { logOf, type Log } from './log.ts';
import { testsIn, triesOf } from './timeline.ts';
import type { Run, Span, Trace, Visit } from './types.ts';
import { about, clock, gist, RAN, took, unusual, wentWrong } from './words.ts';

/** The last runs of one table as bars, taller when slower. A press opens that run. */
export function Visits({
  node,
  hue,
  runs,
  most,
  first,
  open,
  onRun,
}: {
  node: string;
  hue: string;
  runs: Run[];
  /** How many fit. */
  most: number;
  /** Changes to the code, by the first run that had them. */
  first: ReadonlyMap<string, Change[]>;
  open: string | null;
  onRun: (id: string) => void;
}) {
  const seen = runs.flatMap((run): [Run, Visit][] => {
    const visit = run.visits.get(node);
    return visit ? [[run, visit]] : [];
  });
  const last = seen.slice(0, most).reverse();
  const size = (v: Visit) => (v.end ?? 0) - (v.start ?? 0);
  const several = new Set(last.map(([run]) => run.name)).size > 1;
  const slowest = Math.max(1, ...last.map(([, v]) => size(v)));
  return (
    <div
      className={last.some(([r]) => first.has(r.id)) ? 'runs marked' : 'runs'}
      role="group"
      aria-label="Runs of this table"
      style={{ color: hue }}
    >
      {last.map(([run, visit]) => (
        <Hint
          key={run.id}
          side="top"
          tip={
            <>
              {several && <b>{run.name}</b>}
              <span>{about(run)}</span>
              <span>
                {sentence(RAN[visit.status])}
                {visit.start !== undefined && ` in ${took(size(visit))}`}
              </span>
              {first.get(run.id)?.map((c) => (
                <span className="state" key={c.id}>
                  <Pencil size={14} />
                  <span>
                    First with {short(c)} {titleOf(c)}
                  </span>
                </span>
              ))}
            </>
          }
        >
          <button
            aria-current={run.id === open}
            aria-label={`Open the run of ${about(run)}`}
            onClick={() => onRun(run.id)}
          >
            <i className={visit.status} style={{ height: `${14 + (86 * size(visit)) / slowest}%` }} />
            {first.has(run.id) && <Pencil size={12} aria-label="First with new code" />}
          </button>
        </Hint>
      ))}
    </div>
  );
}

const ROWS = 5;

/** What went wrong in a step: what the collector found there says more than what the scheduler says. */
function reasonOf(trace: Trace, span: Span): string | undefined {
  const inside = (id: string) => {
    for (let up = trace.byId.get(id); up; up = up.parent) if (up === span) return true;
    return false;
  };
  const cause = trace.causes.find((c) => !c.trace && inside(c.span));
  const said = cause ? (cause.quote ?? cause.text) : span.reason;
  // dbt says how many rows it found, and the name of the test what is wrong with them
  return span.kind === 'test' && /^Got \d+ results?, configured to/.test(said ?? '') ? span.name : said;
}

/** What happened to one table in the open run, piece by piece along its own time. */
export function Work({
  trace,
  node,
  hue,
  why,
  drawn,
}: {
  trace: Trace;
  node: string;
  hue: string;
  /** Something else draws its steps already. */
  drawn: boolean;
  /** Someone came here to know why it failed. */
  why: boolean;
}) {
  const visit = trace.run.visits.get(node);
  const main = visit && trace.byId.get(visit.span);
  // a failure further on can have begun here
  const cause = trace.causes.find((c) => c.node === node && !c.trace);
  const step = trace.byId.get(cause?.span ?? '');
  if (!main)
    return cause ? <Reason text={wentWrong(cause)} log={step ? logOf(step) : null} open={why} /> : null;
  const tests = trace.tests.get(node) ?? [];
  const broken = [main, ...tests, ...main.children].find((s) => s.status === 'failed' && s.reason);
  const began = broken ? undefined : cause;
  const reason = broken ? reasonOf(trace, broken) : began && wentWrong(began);
  if (main.start === undefined) return null;
  const tries = main.children.filter((s) => s.kind === 'attempt');
  const parts = [...(tries.length ? tries : [main]), ...tests].filter((s) => s.start !== undefined);
  const from = Math.min(main.queued ?? main.start, main.start);
  const to = Math.max(...parts.map((s) => s.end!));
  const x = (ms: number) => `${((ms - from) / Math.max(1, to - from)) * 100}%`;
  const wide = (s: Span) => `max(4px, ${((s.end! - s.start!) / Math.max(1, to - from)) * 100}%)`;
  // several tests share a row, as there can be dozens
  const rows: Span[][] = [];
  for (const s of parts) {
    const free = s.kind === 'test' ? rows.slice(1).find((r) => r[r.length - 1].end! <= s.start!) : undefined;
    if (free) free.push(s);
    else rows.push([s]);
  }
  const waited = main.start - from;
  return (
    <>
      {!drawn && (
        <div
          className="work"
          role="img"
          aria-label={`${plural(parts.length, 'step')} along time`}
          style={{ color: hue }}
        >
          {rows.slice(0, ROWS).map((row, i) => (
            <div key={i}>
              {i === 0 && waited > 0 && (
                <Hint side="top" tip={`Waited ${took(waited)} before it could start`}>
                  <i className="waited" style={{ left: 0, width: x(main.start!) }} />
                </Hint>
              )}
              {row.map((s) => (
                <Hint
                  key={s.id}
                  side="top"
                  tip={
                    <>
                      <b>{s.name}</b>
                      <span>
                        {clock(s.start!)}, {RAN[s.status]} in {took(s.end! - s.start!)}
                      </span>
                      {s.reason && <span>{s.reason}</span>}
                    </>
                  }
                >
                  <i className={`${s.kind} ${s.status}`} style={{ left: x(s.start!), width: wide(s) }} />
                </Hint>
              ))}
            </div>
          ))}
        </div>
      )}
      <Reason key={main.id} text={reason} log={logOf(broken ?? (began && step) ?? main)} open={why} />
    </>
  );
}

/** Why it failed. A press shows what the log says about it, or all of a long message. */
function Reason({ text, log, open }: { text?: string; log: Log | null; open: boolean }) {
  const [whole, setWhole] = useState(open);
  const link = log?.url && (
    <Hint side="top" tip={`Opens the log of ${log.step}`}>
      <a href={log.url} target="_blank" rel="noreferrer">
        Log
        <ExternalLink size={13} />
      </a>
    </Hint>
  );
  if (!text) return link && <p className="log">{link}</p>;
  const lines = log?.lines ?? [];
  const short = gist(text);
  if (short === text && !lines.length)
    return (
      <>
        <p className="reason">{text}</p>
        {link && <p className="log">{link}</p>}
      </>
    );
  return (
    <>
      <button className="reason" aria-expanded={whole} onClick={() => setWhole(!whole)}>
        {whole && !lines.length ? text : short}
        <ChevronDown size={16} />
      </button>
      {whole && (
        <div className="log">
          {lines.length > 0 && (
            <pre tabIndex={0} aria-label={`From the log of ${log!.step}`}>
              {lines.join('\n')}
            </pre>
          )}
          <p>
            {lines.length > 0 && log!.of && (
              <span>{`${lines.length} of ${log!.of.toLocaleString('en')} lines`}</span>
            )}
            {link}
          </p>
        </div>
      )}
    </>
  );
}

const oddities = (trace: Trace, span: Span) =>
  (trace.changes.get(span.id) ?? []).map(unusual).filter((text) => text !== undefined);

/** A step that writes no table, such as a check that waits for a file. */
export function StepCard({
  trace,
  id,
  runs,
  why,
  onRun,
  onClose,
}: {
  trace: Trace;
  id: string;
  runs: Run[];
  /** Someone came here to know why it failed. */
  why: boolean;
  onRun: (id: string) => void;
  onClose: () => void;
}) {
  const span = trace.byId.get(id);
  if (!span) return null;
  const reason = reasonOf(trace, span);
  const odd = oddities(trace, span);
  const links = [span, ...span.children].flatMap((s) => s.after);
  const others = runs.filter((r) => r.id !== trace.run.id && links.some((l) => l.trace === r.id));
  const tests = triesOf(span).length ? 0 : testsIn(span).length;
  const verb = span.kind === 'wait' && span.status === 'ok' ? 'Waited' : `${sentence(RAN[span.status])} in`;
  return (
    <>
      <div className="head">
        <span className="emblem step">
          {span.kind === 'wait' ? <Hourglass size={26} /> : <ChartGantt size={26} />}
        </span>
        <div>
          <h2>
            <Name>{span.name}</Name>
          </h2>
          <p className={span.status}>
            {span.start === undefined
              ? sentence(RAN[span.status])
              : `${verb} ${took(span.end! - span.start)}${tests ? `, ${plural(tests, 'test')}` : ''}`}
          </p>
        </div>
        <button className="close" onClick={onClose} aria-label="Close">
          <X size={20} />
        </button>
      </div>
      {others.length > 0 && (
        <div className="times">
          {others.map((r) => (
            <Hint
              key={r.id}
              side="top"
              tip={
                <>
                  <b>{span.kind === 'wait' ? 'It waited for this run' : 'It came after this run'}</b>
                  <span>{about(r)}</span>
                  <small>Press to open it</small>
                </>
              }
            >
              <button onClick={() => onRun(r.id)}>
                <ChartGantt size={16} />
                {r.name}
              </button>
            </Hint>
          ))}
        </div>
      )}
      <Reason key={id} text={reason} log={logOf(span)} open={why} />
      {odd.map((text) => (
        <p className="facts" key={text}>
          {text}
        </p>
      ))}
    </>
  );
}

const sentence = (text: string) => text[0].toUpperCase() + text.slice(1);

/** The facts of one bar in the open run. */
export function WorkTip({ tile, trace, at }: { tile: Tile; trace: Trace; at: Box }) {
  if (tile.more)
    return (
      <Beside at={at}>
        <b>{tile.name}</b>
        <Counts of={tile.more.statuses} />
        <small>{tile.more.keys.length ? 'Press to show them' : 'Press to fold them'}</small>
      </Beside>
    );
  const visit = trace.run.visits.get(tile.key);
  const span = trace.byId.get(visit?.span ?? tile.key.split('#')[1])!;
  const tests = visit ? (trace.tests.get(tile.key) ?? []) : [];
  const failed = tests.filter((t) => t.status === 'failed');
  const waited = span.start === undefined ? 0 : span.start - (span.queued ?? span.start);
  const { past } = trace.run;
  const reason = reasonOf(trace, span) ?? (failed[0] && reasonOf(trace, failed[0]));
  return (
    <Beside at={at}>
      <b>{tile.name}</b>
      <State status={tile.status}>
        {span.start === undefined
          ? sentence(RAN[span.status])
          : `${took(span.end! - span.start)}, from ${clock(span.start)}`}
      </State>
      {span.kind === 'wait' && <span>Only waiting, no work in this time</span>}
      {waited > 500 && <span>Waited {took(waited)} before that</span>}
      {oddities(trace, span).map((text) => (
        <span key={text}>{text}</span>
      ))}
      {span.rows !== undefined && <span>{plural(span.rows, 'row')}</span>}
      {tests.length > 0 && (
        <span>
          {plural(tests.length, 'test')}
          {failed.length > 0 && `, ${failed.length} failed`}
        </span>
      )}
      {reason && <span>{reason}</span>}
      {past && span.parent?.parent && <span>{span.parent.name}</span>}
      {span.later && <span>Came after it was read, so it is not in {trace.run.name}</span>}
      {!span.later && trace.behind.has(tile.key) && <span>Newer data is waiting before it</span>}
      {trace.slow.has(span.id) && (
        <span>
          {past ? 'It is only as new as what came this way' : 'Part of what decided how long the run took'}
        </span>
      )}
    </Beside>
  );
}

/** A task of the open run: how long it took, and how much of that no table was worked on. */
export function TaskTip({ span, at }: { span: Span; at: Box }) {
  const busy: [number, number][] = [];
  const inside = (s: Span): Span[] => (s.children.length ? s.children.flatMap(inside) : [s]);
  const work = inside(span).filter((s) => s.start !== undefined && (s.writes.length || s.checks.length));
  for (const s of work.sort((a, b) => a.start! - b.start!)) {
    const last = busy[busy.length - 1];
    if (last && s.start! <= last[1]) last[1] = Math.max(last[1], s.end!);
    else busy.push([s.start!, s.end!]);
  }
  const idle = span.end! - span.start! - busy.reduce((sum, [a, b]) => sum + b - a, 0);
  const waiting = (s: Span): Span[] => (s.kind === 'wait' ? [s] : s.children.flatMap(waiting));
  const waits = new Map<string, number>();
  for (const s of waiting(span))
    if (s.start !== undefined) waits.set(s.name, (waits.get(s.name) ?? 0) + s.end! - s.start);
  const long = [...waits].filter(([, ms]) => ms > Math.max(500, (span.end! - span.start!) * 0.1));
  return (
    <Beside at={at}>
      <b>{span.name}</b>
      <State status={span.status === 'failed' ? 'failed' : ('ok' as Status)}>
        {took(span.end! - span.start!)}, from {clock(span.start!)}
      </State>
      {triesOf(span)
        .filter((s) => s.status === 'failed')
        .map((s) => (
          <span key={s.id}>
            {sentence(s.name)} failed after {took(s.end! - s.start!)}
            {s.reason && `: ${gist(s.reason)}`}
          </span>
        ))}
      {busy.length > 0 && idle > 500 && <span>{took(idle)} of that without work on a table</span>}
      {long.map(([name, ms]) => (
        <span key={name}>
          {name}, {took(ms)}
        </span>
      ))}
      <small>Press its name to zoom in</small>
    </Beside>
  );
}
